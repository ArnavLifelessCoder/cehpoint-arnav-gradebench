"""FastAPI app: server-rendered pages for grading, judging and analytics."""
from __future__ import annotations

import hashlib
import logging
import math
import random
import re
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, analytics, assignments, export, report, sheet, stats
from .auth import LoginRequired, admin_user, current_user, hash_password, verify_password
from .config import Settings
from .db import get_session, init_engine, session_scope
from .importer import import_items, item_counts
from .judge.client import ChatClient
from .judge.profiles import JudgeProfile, Profiles, load_profiles
from .judge.prompts import DEFAULT_JUDGE_PROMPT, SYSTEM_PROMPT, check_template, render_prompt
from .judge.runner import active_run_for, create_run, recover_interrupted_runs, start_in_background
from .models import TASK_TYPES, Assignment, HumanGrade, Item, JudgeGrade, JudgeRun, Rubric, User
from .seed import seed_rubrics, seed_sample_items

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{2,50}$")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
FAVICON_SVG = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><defs><linearGradient id='g' x1='0' y1='0' "
               "x2='1' y2='1'><stop offset='0' stop-color='#2b5c8f'/><stop offset='1' stop-color='#4f8fcf'/>"
               "</linearGradient></defs><rect width='32' height='32' rx='9' fill='url(#g)'/></svg>")


def _fmt(value, digits: int = 2) -> str:  # noqa: ANN001
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value:.{digits}f}"


def grading_order(user_id: int, item_ids: list[int]) -> list[int]:
    """Fixed shuffled order per grader, so order effects average out across graders."""
    ids = sorted(item_ids)
    random.Random(user_id).shuffle(ids)
    return ids


def create_app(settings: Settings, client_factory: Callable[[JudgeProfile], ChatClient] | None = None) -> FastAPI:
    init_engine(settings.database_url)
    with session_scope() as db:
        seed_rubrics(db)
        seed_sample_items(db, settings.load_sample_data)
        recover_interrupted_runs(db)

    if client_factory is None:
        def client_factory(profile: JudgeProfile) -> ChatClient:
            return ChatClient(profile.base_url, profile.api_key(), profile.model,
                              rpm=profile.rpm, timeout_s=profile.timeout_s)

    def judges() -> Profiles:
        return load_profiles(settings)  # read on each use, so edits to judges.json show without a restart

    app = FastAPI(title="GradeBench", version=__version__, docs_url=None, redoc_url=None)
    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                       session_cookie="gradebench_session", max_age=14 * 24 * 3600)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["fmt"] = _fmt
    templates.env.globals["version"] = __version__
    # The stylesheet address changes whenever the file does, so browsers never keep an old copy after an update.
    templates.env.globals["css_tag"] = hashlib.sha256((HERE / "static" / "style.css").read_bytes()).hexdigest()[:10]
    templates.env.globals["task_types"] = TASK_TYPES

    def render(request: Request, name: str, user: User | None = None, status_code: int = 200, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, name, {"user": user, **ctx}, status_code=status_code)

    def flash(request: Request, message: str, kind: str = "ok") -> None:
        request.session.setdefault("flash", []).append({"kind": kind, "text": message})

    # An error page for a crash is drawn outside the session middleware, where there may be no session.
    templates.env.globals["pop_flash"] = lambda request: (request.session.pop("flash", [])
                                                          if "session" in request.scope else [])

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, _exc: LoginRequired):  # noqa: ANN202
        return RedirectResponse(f"/login?next={request.url.path}", status_code=303)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):  # noqa: ANN202
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        message = {404: "This page does not exist. Check the address, or use the links at the top.",
                   405: "This address does not accept that kind of request. Use the links at the top."}
        text = exc.detail if isinstance(exc, HTTPException) else message.get(exc.status_code, exc.detail)
        return render(request, "error.html", status_code=exc.status_code, message=text)

    @app.exception_handler(Exception)
    async def _server_error(request: Request, exc: Exception):  # noqa: ANN202
        # The traceback goes to the log; the person sees a plain message, never the exception text.
        log.error("Unexpected error on %s %s", request.method, request.url.path, exc_info=exc)
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Internal error. The details are in the server log."}, status_code=500)
        return render(request, "error.html", status_code=500,
                      message="Something went wrong on our side. Nothing you entered was lost; the details are "
                              "in the server log (docker compose logs). Try again, or go back to the start page.")

    @app.middleware("http")
    async def _log_requests(request: Request, call_next):  # noqa: ANN001, ANN202
        start = time.monotonic()
        response = await call_next(request)
        # Static files and the Docker health check every 30 s would bury everything else in the log.
        quiet = request.url.path.startswith("/static") or (request.url.path == "/health" and response.status_code == 200)
        if not quiet:
            log.info("%s %s -> %d (%d ms)", request.method, request.url.path, response.status_code,
                     (time.monotonic() - start) * 1000)
        return response

    # ---------- setup and login ----------

    def _has_users(db: Session) -> bool:
        return bool(db.scalar(select(func.count()).select_from(User)))

    @app.get("/setup", response_class=HTMLResponse)
    def setup_form(request: Request, db: Session = Depends(get_session)):
        if _has_users(db):
            return RedirectResponse("/login", status_code=303)
        return render(request, "setup.html")

    @app.post("/setup")
    def setup_submit(request: Request, username: str = Form(...), password: str = Form(...),
                     db: Session = Depends(get_session)):
        if _has_users(db):
            return RedirectResponse("/login", status_code=303)
        error = _validate_new_user(db, username, password)
        if error:
            return render(request, "setup.html", status_code=400, error=error, username=username)
        user = User(username=username.strip().lower(), password_hash=hash_password(password), role="admin")
        db.add(user)
        db.flush()
        request.session["user_id"] = user.id
        log.info("Created first admin %s", user.username)
        return RedirectResponse("/", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = "/", db: Session = Depends(get_session)):
        if not _has_users(db):
            return RedirectResponse("/setup", status_code=303)
        return render(request, "login.html", next=next)

    @app.post("/login")
    def login_submit(request: Request, username: str = Form(...), password: str = Form(...),
                     next: str = Form("/"), db: Session = Depends(get_session)):
        user = db.scalar(select(User).where(User.username == username.strip().lower()))
        if user is None or not verify_password(password, user.password_hash):
            log.info("Failed login for %r", username)
            return render(request, "login.html", status_code=400, error="Wrong username or password.",
                          next=next, username=username)
        request.session.clear()
        request.session["user_id"] = user.id
        safe_next = next if next.startswith("/") and not next.startswith("//") else "/"
        return RedirectResponse(safe_next, status_code=303)

    @app.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # ---------- home and status ----------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, user: User = Depends(current_user), db: Session = Depends(get_session)):
        mine = set(assignments.visible_item_ids(db, user.id))
        ctx = {"counts": item_counts(db), "my_done": len(mine & assignments.graded_item_ids(db, user.id)),
               "my_total": len(mine), "assigned": assignments.has_assignments(db)}
        if user.is_admin:
            ctx["progress"] = assignments.progress(db)
            ctx["runs"] = db.scalars(select(JudgeRun).order_by(JudgeRun.id.desc()).limit(5)).all()
            ctx["run_counts"] = dict(db.execute(select(JudgeRun.status, func.count()).group_by(JudgeRun.status)).all())
            ctx["judge_configured"] = judges().configured
        return render(request, "home.html", user, **ctx)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        # Browsers ask for this address even when the page names an icon; answering avoids a 404 on every page.
        return Response(FAVICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})

    @app.get("/health")
    def health(db: Session = Depends(get_session)):
        try:
            db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001
            log.exception("Health check: database error")
            db_ok = False
        running = db.scalar(select(func.count()).select_from(JudgeRun).where(JudgeRun.status == "running")) if db_ok else None
        body = {
            "status": "ok" if db_ok else "error",
            "version": __version__,
            "database": "ok" if db_ok else "error",
            "items": db.scalar(select(func.count()).select_from(Item)) if db_ok else None,
            "judge_configured": judges().configured,
            "judge_runs_running": running,
        }
        return JSONResponse(body, status_code=200 if db_ok else 503)

    # ---------- blind grading ----------

    def _active_rubrics(db: Session) -> dict[str, Rubric]:
        return {r.task_type: r for r in db.scalars(select(Rubric).where(Rubric.is_active))}

    def _check_assigned(db: Session, user: User, item: Item) -> None:
        """Graders grade only their own items once assignments exist. Admins may open any item."""
        if user.is_admin or not assignments.has_assignments(db):
            return
        if not db.scalar(select(func.count()).select_from(Assignment).where(
                Assignment.item_id == item.id, Assignment.grader_id == user.id)):
            raise HTTPException(403, "This item is not assigned to you. Go to Grade to get your next item.")

    def _next_item_id(db: Session, user: User, task: str | None, after: int | None = None) -> int | None:
        """First ungraded item in this grader's order; with `after`, start just past that item (Skip)."""
        ids = assignments.visible_item_ids(db, user.id, task)
        graded = assignments.graded_item_ids(db, user.id)
        order = grading_order(user.id, ids)
        if after in order:
            cut = order.index(after) + 1
            order = order[cut:] + order[:cut]
        return next((i for i in order if i not in graded and i != after), None) or (
            after if after in ids and after not in graded else None)

    @app.get("/grade", response_class=HTMLResponse)
    def grade_next(request: Request, task: str | None = None, after: int | None = None,
                   user: User = Depends(current_user),
                   db: Session = Depends(get_session)):
        if task and task not in TASK_TYPES:
            raise HTTPException(404, "Unknown task type.")
        item_id = _next_item_id(db, user, task, after)
        if item_id is None:
            total = db.scalar(select(func.count()).select_from(Item))
            mine = len(assignments.visible_item_ids(db, user.id, task))
            return render(request, "grade_done.html", user, task=task, total=total, mine=mine,
                          assigned=assignments.has_assignments(db))
        return RedirectResponse(f"/grade/{item_id}" + (f"?task={task}" if task else ""), status_code=303)

    @app.get("/grade/{item_id}", response_class=HTMLResponse)
    def grade_item(request: Request, item_id: int, task: str | None = None, user: User = Depends(current_user),
                   db: Session = Depends(get_session)):
        # Blindness: this handler reads only the item, the rubric and this grader's own grade.
        item = db.get(Item, item_id)
        if item is None:
            raise HTTPException(404, "This item does not exist.")
        rubric = _active_rubrics(db).get(item.task_type)
        if rubric is None:
            raise HTTPException(409, f"There is no active rubric for '{item.task_type}'.")
        _check_assigned(db, user, item)
        mine = db.scalar(select(HumanGrade).where(HumanGrade.item_id == item.id, HumanGrade.grader_id == user.id,
                                                  HumanGrade.rubric_id == rubric.id))
        queue = set(assignments.visible_item_ids(db, user.id, task))
        done = len(queue & assignments.graded_item_ids(db, user.id))
        # Back: the grade this grader made just before this one (or their latest, on a new item).
        active_ids = [r.id for r in _active_rubrics(db).values()]
        back_q = (select(HumanGrade.item_id).where(HumanGrade.grader_id == user.id,
                                                   HumanGrade.rubric_id.in_(active_ids),
                                                   HumanGrade.item_id.in_(queue), HumanGrade.item_id != item.id)
                  .order_by(HumanGrade.id.desc()).limit(1))
        if mine:
            back_q = back_q.where(HumanGrade.id < mine.id)
        back = db.scalar(back_q)
        first_time = not db.scalar(select(func.count()).select_from(HumanGrade).where(HumanGrade.grader_id == user.id))
        return render(request, "grade.html", user, item=item, rubric=rubric, mine=mine, task=task,
                      done=done, total=len(queue), in_queue=item.id in queue, back=back, first_time=first_time,
                      started=int(time.time()))

    @app.post("/grade/{item_id}")
    def grade_submit(request: Request, item_id: int, score: int = Form(...), comment: str = Form(""),
                     rubric_id: int = Form(...), started: int = Form(0), task: str = Form(""),
                     user: User = Depends(current_user), db: Session = Depends(get_session)):
        item = db.get(Item, item_id)
        rubric = db.get(Rubric, rubric_id)
        if item is None or rubric is None or rubric.task_type != item.task_type or not rubric.is_active:
            raise HTTPException(400, "This item or rubric changed. Reload the page and grade again.")
        _check_assigned(db, user, item)
        if not rubric.scale_min <= score <= rubric.scale_max:
            raise HTTPException(400, f"Score must be between {rubric.scale_min} and {rubric.scale_max}.")
        seconds = int(time.time()) - started if started else None
        seconds = seconds if seconds is not None and 0 <= seconds < 3600 else None
        grade = db.scalar(select(HumanGrade).where(HumanGrade.item_id == item_id, HumanGrade.grader_id == user.id,
                                                   HumanGrade.rubric_id == rubric_id))
        if grade is None:
            db.add(HumanGrade(item_id=item_id, grader_id=user.id, rubric_id=rubric_id, score=score,
                              comment=comment.strip()[:2000], seconds_spent=seconds))
        else:
            grade.score, grade.comment = score, comment.strip()[:2000]
        db.flush()
        nxt = "/grade" + (f"?task={task}" if task in TASK_TYPES else "")
        return RedirectResponse(nxt, status_code=303)

    # ---------- grading in a spreadsheet ----------

    @app.get("/grading-sheet", response_class=HTMLResponse)
    def sheet_page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_session)):
        left = {t: len(sheet.sheet_items(db, user, t, grading_order)) for t in TASK_TYPES}
        return render(request, "grade_sheet.html", user, left=left, result=None)

    @app.get("/grading-sheet.csv")
    def sheet_download(task: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_session)):
        task = task if task in TASK_TYPES else None
        text, n = sheet.build_sheet(db, user, task, grading_order)
        log.info("Grading sheet with %d items downloaded by %s", n, user.username)
        name = f"grading-sheet-{user.username}{'-' + task if task else ''}.csv"
        return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/grading-sheet", response_class=HTMLResponse)
    async def sheet_upload(request: Request, file: UploadFile = File(...), user: User = Depends(current_user),
                           db: Session = Depends(get_session)):
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            result = sheet.SheetResult(errors=["The file is larger than 10 MB. Upload one task type at a time."])
        else:
            result = sheet.read_sheet(db, user, data)
        if not result.ok:
            db.rollback()
            log.info("Grading sheet from %s rejected with %d errors", user.username, len(result.errors))
        else:
            log.info("Grading sheet from %s: %d new, %d changed, %d unchanged, %d blank", user.username,
                     result.saved, result.updated, result.unchanged, result.blank)
        left = {t: len(sheet.sheet_items(db, user, t, grading_order)) for t in TASK_TYPES}
        return render(request, "grade_sheet.html", user, left=left, result=result, filename=file.filename,
                      status_code=200 if result.ok else 400)

    # ---------- admin: import, users, judge ----------

    @app.get("/import", response_class=HTMLResponse)
    def import_form(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        return render(request, "import.html", user, counts=item_counts(db))

    @app.post("/import", response_class=HTMLResponse)
    async def import_submit(request: Request, file: UploadFile = File(...), user: User = Depends(admin_user),
                            db: Session = Depends(get_session)):
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            result_errors = ["The file is larger than 10 MB. Split it and import the parts."]
            return render(request, "import.html", user, status_code=400, counts=item_counts(db), errors=result_errors)
        result = import_items(db, data, file.filename or "")
        if not result.ok:
            db.rollback()
            log.info("Import of %s rejected with %d errors", file.filename, len(result.errors))
            return render(request, "import.html", user, status_code=400, counts=item_counts(db),
                          errors=result.errors, filename=file.filename)
        log.info("Imported %s: %d new, %d updated, %d unchanged, %d skipped because graded", file.filename,
                 result.created, result.updated, result.unchanged, len(result.skipped_graded))
        return render(request, "import.html", user, counts=item_counts(db), result=result, filename=file.filename)

    @app.get("/users", response_class=HTMLResponse)
    def users_page(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        return render(request, "users.html", user, progress=assignments.progress(db))

    @app.post("/users")
    def users_create(request: Request, username: str = Form(...), password: str = Form(...),
                     role: str = Form("grader"), user: User = Depends(admin_user), db: Session = Depends(get_session)):
        error = _validate_new_user(db, username, password) or (None if role in ("grader", "admin") else "Unknown role.")
        if error:
            return render(request, "users.html", user, status_code=400, progress=assignments.progress(db),
                          error=error, username=username)
        db.add(User(username=username.strip().lower(), password_hash=hash_password(password), role=role))
        flash(request, f"Created {role} '{username.strip().lower()}'.")
        return RedirectResponse("/users", status_code=303)

    def _assignments_page(request: Request, user: User, db: Session, status_code: int = 200, **ctx) -> HTMLResponse:
        counts = item_counts(db)
        current = assignments.summary(db)
        users = db.scalars(select(User).order_by(User.username)).all()
        chosen = ctx.pop("chosen", None)
        if chosen is None:
            assigned_names = {r["username"] for r in current}
            chosen = {u.id for u in users if not current or u.username in assigned_names}
        overlap = ctx.pop("overlap", None) or {t: min(assignments.DEFAULT_OVERLAP, counts[t]) for t in TASK_TYPES}
        covered = db.scalar(select(func.count(func.distinct(Assignment.item_id))))
        return render(request, "assignments.html", user, status_code=status_code, counts=counts, current=current,
                      users=users, chosen=chosen, overlap=overlap,
                      unassigned=sum(counts.values()) - covered if current else 0, **ctx)

    @app.get("/assignments", response_class=HTMLResponse)
    def assignments_page(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        return _assignments_page(request, user, db)

    @app.post("/assignments")
    async def assignments_submit(request: Request, user: User = Depends(admin_user),
                                 db: Session = Depends(get_session)):
        form = await request.form()
        valid_ids = set(db.scalars(select(User.id)))
        chosen = {int(v) for v in form.getlist("grader") if str(v).isdigit() and int(v) in valid_ids}
        counts = item_counts(db)
        overlap, error = {}, None
        for t in TASK_TYPES:
            raw = str(form.get(f"overlap_{t}", "0")).strip() or "0"
            if not raw.isdigit() or int(raw) > counts[t]:
                error = f"Overlap for {t} must be a whole number from 0 to {counts[t]}."
            overlap[t] = int(raw) if raw.isdigit() else 0
        if not chosen:
            error = "Pick at least one grader."
        if error:
            return _assignments_page(request, user, db, status_code=400, error=error, chosen=chosen, overlap=overlap)
        result = assignments.assign(db, sorted(chosen), overlap)
        msg = (f"Assigned items to {result.graders} grader{'s' if result.graders != 1 else ''}: "
               f"{result.overlap_items} shared by everyone, {result.split_items} split between them.")
        if result.kept:
            msg += f" {result.kept} items a grader had already graded stay assigned to them."
        log.info(msg)
        flash(request, msg)
        return RedirectResponse("/assignments", status_code=303)

    @app.post("/assignments/clear")
    def assignments_clear(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        n = assignments.clear(db)
        flash(request, f"Removed {n} assignments. Every grader now sees every item. No grades were changed.")
        return RedirectResponse("/assignments", status_code=303)

    # ---------- admin: rubrics ----------

    def _rubric_versions(db: Session, task: str) -> list[dict]:
        out = []
        for r in db.scalars(select(Rubric).where(Rubric.task_type == task).order_by(Rubric.version.desc())):
            human = db.scalar(select(func.count()).select_from(HumanGrade).where(HumanGrade.rubric_id == r.id))
            judge = db.scalar(select(func.count()).select_from(JudgeGrade).where(JudgeGrade.rubric_id == r.id))
            out.append({"rubric": r, "human": human, "judge": judge})
        return out

    def _judge_busy(db: Session) -> bool:
        return bool(db.scalar(select(func.count()).select_from(JudgeRun)
                              .where(JudgeRun.status.in_(["queued", "running"]))))

    @app.get("/rubrics", response_class=HTMLResponse)
    def rubrics_page(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        tasks = [{"task": t, "versions": _rubric_versions(db, t)} for t in TASK_TYPES]
        return render(request, "rubrics.html", user, tasks=tasks)

    @app.get("/rubrics/{task}", response_class=HTMLResponse)
    def rubric_edit(request: Request, task: str, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        if task not in TASK_TYPES:
            raise HTTPException(404, "Unknown task type.")
        versions = _rubric_versions(db, task)
        active = next((v for v in versions if v["rubric"].is_active), None)
        form = {"name": "", "scale_min": 1, "scale_max": 5, "criteria": "", "judge_prompt": DEFAULT_JUDGE_PROMPT}
        if active:
            r = active["rubric"]
            form = {"name": r.name, "scale_min": r.scale_min, "scale_max": r.scale_max, "criteria": r.criteria,
                    "judge_prompt": r.judge_prompt}
        return render(request, "rubric_edit.html", user, task=task, versions=versions, active=active, form=form,
                      busy=_judge_busy(db))

    @app.post("/rubrics/{task}", response_class=HTMLResponse)
    def rubric_save(request: Request, task: str, name: str = Form(""), scale_min: str = Form(""),
                    scale_max: str = Form(""), criteria: str = Form(""), judge_prompt: str = Form(""),
                    user: User = Depends(admin_user), db: Session = Depends(get_session)):
        if task not in TASK_TYPES:
            raise HTTPException(404, "Unknown task type.")
        versions = _rubric_versions(db, task)
        active = next((v for v in versions if v["rubric"].is_active), None)
        form = {"name": name.strip(), "scale_min": scale_min.strip(), "scale_max": scale_max.strip(),
                "criteria": criteria.strip().replace("\r\n", "\n"), "judge_prompt": judge_prompt.strip().replace("\r\n", "\n")}
        errors = _rubric_errors(form)
        if not errors and _judge_busy(db):
            errors["form"] = "A judge run is in progress. Wait for it to finish or cancel it, then save."
        if errors:
            return render(request, "rubric_edit.html", user, status_code=400, task=task, versions=versions,
                          active=active, form=form, errors=errors, busy=_judge_busy(db))
        lo, hi = int(form["scale_min"]), int(form["scale_max"])
        if active:
            r = active["rubric"]
            if (r.name, r.scale_min, r.scale_max, r.criteria, r.judge_prompt) == (
                    form["name"], lo, hi, form["criteria"], form["judge_prompt"]):
                flash(request, "Nothing changed, so no new version was made.")
                return RedirectResponse(f"/rubrics/{task}", status_code=303)
            r.is_active = False
            db.flush()
        version = (max(v["rubric"].version for v in versions) + 1) if versions else 1
        db.add(Rubric(task_type=task, version=version, name=form["name"], scale_min=lo, scale_max=hi,
                      criteria=form["criteria"], judge_prompt=form["judge_prompt"], is_active=True))
        log.info("Rubric for %s saved as version %d", task, version)
        flash(request, f"Saved the {task} rubric as version {version}. Grades made with earlier versions are kept "
                       f"but are not mixed into analytics for version {version}.")
        return RedirectResponse(f"/rubrics/{task}", status_code=303)

    @app.get("/judge", response_class=HTMLResponse)
    def judge_page(request: Request, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        runs = db.scalars(select(JudgeRun).order_by(JudgeRun.id.desc())).all()
        profiles = judges()
        return render(request, "judge.html", user, runs=runs, n_items=sum(item_counts(db).values()),
                      profiles=profiles, configured=profiles.configured, rubrics=list(_active_rubrics(db).values()),
                      run_profile={r.id: getattr(profiles.for_run(r.model, r.base_url), "name", None) for r in runs})

    @app.post("/judge")
    def judge_start(request: Request, task_type: str = Form(""), repeats: int = Form(1), swap: bool = Form(False),
                    temperature: float = Form(0.0), profile: str = Form(""), user: User = Depends(admin_user),
                    db: Session = Depends(get_session)):
        profiles = judges()
        chosen = profiles.get(profile) if profile else (profiles.profiles[0] if profiles.profiles else None)
        if chosen is None:
            flash(request, f"There is no judge profile called '{profile}'." if profile else
                  "No judge is configured.", "error")
            return RedirectResponse("/judge", status_code=303)
        if busy := active_run_for(db, chosen.model, chosen.base_url):
            flash(request, f"Judge '{chosen.name}' is busy with run #{busy.id}. Wait for it to finish or cancel it. "
                           "Other judges can run at the same time.", "error")
            return RedirectResponse("/judge", status_code=303)
        try:
            run = create_run(db, model=chosen.model, base_url=chosen.base_url,
                             task_type=task_type or None, repeats=repeats, swap=swap, temperature=temperature)
        except ValueError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/judge", status_code=303)
        db.commit()
        log.info("Starting judge run %d with profile %s (%d calls)", run.id, chosen.name, run.total_calls)
        start_in_background(run.id, lambda: client_factory(chosen))
        return RedirectResponse(f"/judge/{run.id}", status_code=303)

    @app.get("/judge/{run_id}", response_class=HTMLResponse)
    def judge_run_page(request: Request, run_id: int, user: User = Depends(admin_user),
                       db: Session = Depends(get_session)):
        run = db.get(JudgeRun, run_id)
        if run is None:
            raise HTTPException(404, "This judge run does not exist.")
        recent = db.execute(select(JudgeGrade, Item.external_id).join(Item).where(JudgeGrade.run_id == run_id)
                            .order_by(JudgeGrade.id.desc()).limit(20)).all()
        return render(request, "judge_run.html", user, run=run, recent=recent)

    @app.post("/judge/{run_id}/cancel")
    def judge_cancel(run_id: int, user: User = Depends(admin_user), db: Session = Depends(get_session)):
        run = db.get(JudgeRun, run_id)
        if run and run.status in ("queued", "running"):
            run.status = "cancelled"
            log.info("Judge run %d cancelled by %s", run_id, user.username)
        return RedirectResponse(f"/judge/{run_id}", status_code=303)

    @app.post("/judge/{run_id}/resume")
    def judge_resume(request: Request, run_id: int, user: User = Depends(admin_user),
                     db: Session = Depends(get_session)):
        run = db.get(JudgeRun, run_id)
        if run is None or run.status not in ("failed", "cancelled"):
            raise HTTPException(400, "Only failed or cancelled runs can be resumed.")
        chosen = judges().for_run(run.model, run.base_url)
        if chosen is None:
            flash(request, f"No judge profile uses {run.model} at {run.base_url} any more. Add it back to "
                           "judges.json or the JUDGE_* settings to resume this run.", "error")
            return RedirectResponse(f"/judge/{run_id}", status_code=303)
        if busy := active_run_for(db, run.model, run.base_url):
            flash(request, f"Judge '{chosen.name}' is busy with run #{busy.id}. Wait for it or cancel it first.",
                  "error")
            return RedirectResponse(f"/judge/{run_id}", status_code=303)
        run.status = "queued"
        db.commit()
        log.info("Resuming judge run %d with profile %s (%d of %d calls done)", run.id, chosen.name, run.done_calls,
                 run.total_calls)
        start_in_background(run.id, lambda: client_factory(chosen))
        return RedirectResponse(f"/judge/{run_id}", status_code=303)

    # ---------- analytics ----------

    def _pick_run(db: Session, run_id: int | None) -> JudgeRun | None:
        if run_id:
            return db.get(JudgeRun, run_id)
        return db.scalar(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id.desc()))

    @app.get("/analytics", response_class=HTMLResponse)
    def analytics_page(request: Request, run_id: int | None = None, compare_id: int | None = None,
                       user: User = Depends(admin_user), db: Session = Depends(get_session)):
        run = _pick_run(db, run_id)
        reports = [analytics.build_task_report(db, t, run) for t in TASK_TYPES]
        runs = db.scalars(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id.desc())).all()
        other = db.get(JudgeRun, compare_id) if compare_id and run and compare_id != run.id else None
        comparison = analytics.compare_runs(db, run, other) if other else None
        return render(request, "analytics.html", user, reports=reports, run=run, runs=runs, other=other,
                      comparison=comparison,
                      n_items=sum(item_counts(db).values()),
                      thresholds={"gap": analytics.MAX_KAPPA_GAP, "stability": analytics.MIN_STABILITY,
                                  "alpha": analytics.BIAS_ALPHA, "probe_group": analytics.MIN_PROBE_GROUP,
                                  "n_boot": stats.N_BOOT})

    @app.get("/disagreements", response_class=HTMLResponse)
    def disagreements_page(request: Request, run_id: int | None = None, task: str | None = None,
                           direction: str | None = None, agree: str | None = None,
                           user: User = Depends(admin_user), db: Session = Depends(get_session)):
        run = _pick_run(db, run_id)
        direction = direction if direction in ("higher", "lower") else None
        rows = analytics.disagreements(db, task if task in TASK_TYPES else None, run.id, direction=direction,
                                       humans_agree=bool(agree)) if run else []
        runs = db.scalars(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id.desc())).all()
        filtered = bool(direction or agree)
        if run and not rows and filtered:  # say whether the filters hid items or there were none to hide
            filtered = bool(analytics.disagreements(db, task if task in TASK_TYPES else None, run.id, limit=1))
        return render(request, "disagreements.html", user, rows=rows, run=run, runs=runs, task=task,
                      direction=direction, agree=bool(agree), filtered=filtered)

    @app.get("/judge/{run_id}/items/{item_id}", response_class=HTMLResponse)
    def judge_item_page(request: Request, run_id: int, item_id: int, user: User = Depends(admin_user),
                        db: Session = Depends(get_session)):
        run, item = db.get(JudgeRun, run_id), db.get(Item, item_id)
        if run is None or item is None:
            raise HTTPException(404, "This judge run or item does not exist.")
        calls = db.scalars(select(JudgeGrade).where(JudgeGrade.run_id == run_id, JudgeGrade.item_id == item_id)
                           .order_by(JudgeGrade.order.desc(), JudgeGrade.repeat_idx)).all()
        if not calls:
            raise HTTPException(404, f"Run #{run_id} has no calls for item {item.external_id}.")
        # Prompts are rebuilt from the stored rubric version. Items with grades cannot be changed by an import
        # and rubric versions are never edited, so this is the text that was sent.
        prompts = {}
        for g in calls:
            if g.order not in prompts:
                r = db.get(Rubric, g.rubric_id)
                prompts[g.order] = render_prompt(r.judge_prompt, question=item.question,
                                                 reference=item.reference_answer, candidate=item.candidate_answer,
                                                 criteria=r.criteria, scale_min=r.scale_min, scale_max=r.scale_max,
                                                 order=g.order)
        rubric = db.get(Rubric, calls[0].rubric_id)
        humans = db.execute(select(User.username, HumanGrade.score, HumanGrade.comment).select_from(HumanGrade)
                            .join(User, HumanGrade.grader_id == User.id).where(HumanGrade.item_id == item_id, HumanGrade.rubric_id == rubric.id)
                            .order_by(User.username)).all()
        return render(request, "judge_item.html", user, run=run, item=item, calls=calls, prompts=prompts,
                      rubric=rubric, humans=humans, system_prompt=SYSTEM_PROMPT)

    # ---------- study report ----------

    def _report_runs(db: Session, runs: list[int]) -> tuple[list[JudgeRun], list[int]]:
        all_runs = db.scalars(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id)).all()
        chosen = [r.id for r in report.report_runs(db, runs or None)]
        return all_runs, chosen

    @app.get("/report", response_class=HTMLResponse)
    def report_page(request: Request, runs: list[int] = Query(default=[]), user: User = Depends(admin_user),
                    db: Session = Depends(get_session)):
        all_runs, chosen = _report_runs(db, runs)
        r = report.build_report(db, settings, chosen)
        query = ("?" + "&".join(f"runs={i}" for i in chosen)) if runs else ""
        return render(request, "report.html", user, r=r, all_runs=all_runs, chosen_ids=chosen, query=query,
                      notes_file=r["notes_file"], notes_exist=r["notes_exist"])

    @app.get("/report/download")
    def report_download(runs: list[int] = Query(default=[]), user: User = Depends(admin_user),
                        db: Session = Depends(get_session)):
        _, chosen = _report_runs(db, runs)
        page = report.render_standalone(templates.env, report.build_report(db, settings, chosen))
        log.info("Study report downloaded by %s (runs %s)", user.username, chosen)
        return Response(page, media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="study_report.html"'})

    @app.get("/report/notes-template")
    def report_notes_template(user: User = Depends(admin_user)):
        return Response(report.NOTES_TEMPLATE, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="report_notes.md"'})

    # ---------- export ----------

    def _csv_response(name: str, header: list[str], rows) -> Response:  # noqa: ANN001
        return Response(export.to_csv(header, rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/export/human_grades.csv")
    def export_human(user: User = Depends(admin_user), db: Session = Depends(get_session)):
        return _csv_response("human_grades.csv", export.HUMAN_COLUMNS, export.human_rows(db))

    @app.get("/export/judge_grades.csv")
    def export_judge(user: User = Depends(admin_user), db: Session = Depends(get_session)):
        return _csv_response("judge_grades.csv", export.JUDGE_COLUMNS, export.judge_rows(db))

    @app.get("/export/all.zip")
    def export_all(user: User = Depends(admin_user), db: Session = Depends(get_session)):
        name, data = export.full_export(db)
        log.info("Full export by %s (%d bytes)", user.username, len(data))
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return app


MAX_SCALE = 10


def _rubric_errors(form: dict) -> dict[str, str]:
    """Field name -> message for everything wrong with a rubric form. Empty when it can be saved."""
    errors = {}
    if not form["name"]:
        errors["name"] = "Give the rubric a name."
    elif len(form["name"]) > 200:
        errors["name"] = "Keep the name under 200 characters."
    lo, hi = form["scale_min"], form["scale_max"]
    if not (lo.isdigit() and hi.isdigit()):
        errors["scale"] = "The lowest and highest score must be whole numbers."
    elif not 0 <= int(lo) < int(hi) <= MAX_SCALE:
        errors["scale"] = f"The lowest score must be below the highest, both from 0 to {MAX_SCALE}."
    if not form["criteria"]:
        errors["criteria"] = "Describe what each score means. Graders and the judge both read this."
    elif len(form["criteria"]) > 5000:
        errors["criteria"] = "Keep the criteria under 5,000 characters."
    if not form["judge_prompt"]:
        errors["judge_prompt"] = "The judge prompt template is empty."
    else:
        problem = check_template(form["judge_prompt"])
        if problem:
            errors["judge_prompt"] = problem
    return errors


def _validate_new_user(db: Session, username: str, password: str) -> str | None:
    name = username.strip().lower()
    if not USERNAME_RE.match(name):
        return "Usernames are 2 to 50 characters: lowercase letters, digits, dot, dash or underscore."
    if len(password) < 8:
        return "Passwords need at least 8 characters."
    if db.scalar(select(User).where(User.username == name)):
        return f"The username '{name}' is taken."
    return None
