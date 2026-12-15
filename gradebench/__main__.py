"""Command line: python -m gradebench <command>

  serve                    start the web app (default host 0.0.0.0, port 8000)
  create-user NAME         create a grader or admin (asks for the password)
  import FILE              import items from CSV or JSON
  judge [--judge NAME] ... run the judge without the web UI (--resume RUN_ID to continue one)
  report --out FILE        write the study report as one HTML file
  sheet --user NAME ...    download (--out) or upload (--upload) a grading sheet for that grader
"""
from __future__ import annotations

import argparse
import getpass
import logging
import sys
import threading
import time
from pathlib import Path

from sqlalchemy import select

from .auth import hash_password
from .config import load_settings
from .db import init_engine, session_scope


def configure_logging(settings) -> None:  # noqa: ANN001
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs every request at INFO; the judge client already logs failures and retries itself.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _setup(settings) -> None:  # noqa: ANN001
    configure_logging(settings)
    init_engine(settings.database_url)
    from .seed import seed_rubrics, seed_sample_items
    with session_scope() as db:
        seed_rubrics(db)
        seed_sample_items(db, settings.load_sample_data)


def _warm_analytics() -> None:
    """Build the Analytics reports in the background after a start, so the first visit to the page is fast."""
    from . import analytics
    from .db import session_scope
    log = logging.getLogger("gradebench")
    started = time.monotonic()
    try:
        with session_scope() as db:
            analytics.warm_cache(db)
        log.info("Analytics reports ready in %.1f s", time.monotonic() - started)
    except Exception:
        log.exception("Could not prepare the Analytics reports in advance; they will be built on first view")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gradebench")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("create-user")
    p.add_argument("username")
    p.add_argument("--admin", action="store_true")
    p = sub.add_parser("import")
    p.add_argument("file", type=Path)
    p = sub.add_parser("judge")
    p.add_argument("--task", choices=["law", "tax", "support"])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--no-swap", action="store_true")
    p.add_argument("--judge", default="", metavar="NAME", help="judge profile (default: the first one)")
    p.add_argument("--resume", type=int, metavar="RUN_ID", help="continue a failed or cancelled run")
    p = sub.add_parser("report")
    p.add_argument("--out", type=Path, default=Path("study_report.html"))
    p.add_argument("--runs", default="", metavar="ID,ID", help="judge runs to include (default: latest per model)")
    p = sub.add_parser("sheet")
    p.add_argument("--user", required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="write the grader's remaining items to this CSV")
    group.add_argument("--upload", type=Path, help="save the scores filled in on this CSV")
    p.add_argument("--task", choices=["law", "tax", "support"])
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except ValueError as exc:  # a setting in .env or the environment has a value that cannot be read
        print(f"Setting error: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "serve":
        import uvicorn

        from .web import create_app
        configure_logging(settings)
        app = create_app(settings)
        threading.Thread(target=_warm_analytics, daemon=True, name="warm-analytics").start()
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
        return 0

    _setup(settings)

    if args.cmd == "create-user":
        from .models import User
        from .web import _validate_new_user
        password = getpass.getpass("Password (8+ characters): ")
        with session_scope() as db:
            error = _validate_new_user(db, args.username, password)
            if error:
                print(error, file=sys.stderr)
                return 1
            db.add(User(username=args.username.strip().lower(), password_hash=hash_password(password),
                        role="admin" if args.admin else "grader"))
        print(f"Created {'admin' if args.admin else 'grader'} {args.username.strip().lower()}.")
        return 0

    if args.cmd == "import":
        from .importer import import_items
        if not args.file.is_file():
            print(f"File not found: {args.file}", file=sys.stderr)
            return 1
        with session_scope() as db:
            result = import_items(db, args.file.read_bytes(), args.file.name)
            if not result.ok:
                db.rollback()
                print("Nothing was imported:", *result.errors, sep="\n  ", file=sys.stderr)
                return 1
        print(f"{result.created} new, {result.updated} updated, {result.unchanged} already the same, "
              f"{len(result.skipped_graded)} not changed because they already have grades.")
        return 0

    if args.cmd == "judge":
        return _judge(args, settings)

    if args.cmd == "sheet":
        from .models import User
        from .sheet import build_sheet, read_sheet
        from .web import grading_order
        with session_scope() as db:
            user = db.scalar(select(User).where(User.username == args.user.strip().lower()))
            if user is None:
                print(f"No account called '{args.user}'.", file=sys.stderr)
                return 1
            if args.out:
                text, n = build_sheet(db, user, args.task, grading_order)
                args.out.write_bytes(text.encode("utf-8"))
                print(f"Wrote {args.out}: {n} items for {user.username} to grade.")
                return 0
            if not args.upload.is_file():
                print(f"File not found: {args.upload}", file=sys.stderr)
                return 1
            result = read_sheet(db, user, args.upload.read_bytes())
            if not result.ok:
                db.rollback()
                print("Nothing was saved:", *result.errors, sep="\n  ", file=sys.stderr)
                return 1
            logging.getLogger("gradebench").info("Grading sheet for %s uploaded from the command line", user.username)
        print(f"Saved for {user.username}: {result.saved} new, {result.updated} changed, {result.unchanged} already "
              f"the same, {result.blank} rows without a score left for later.")
        return 0

    if args.cmd == "report":
        from jinja2 import Environment, FileSystemLoader, select_autoescape

        from .report import build_report, render_standalone
        try:
            runs = [int(x) for x in args.runs.split(",") if x.strip()]
        except ValueError:
            print("--runs takes run numbers separated by commas, for example 1,2.", file=sys.stderr)
            return 1
        env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                          autoescape=select_autoescape(["html"]))
        with session_scope() as db:
            r = build_report(db, settings, runs or None)
            args.out.write_text(render_standalone(env, r), encoding="utf-8")
            used = ", ".join(f"#{c.run.id} {c.run.model}" for c in r["columns"]) or "none"
        print(f"Wrote {args.out} (judge runs: {used}; author's notes: "
              f"{r['notes_file'] if r['notes_exist'] else 'not written yet'}).")
        return 0
    return 0


def _judge(args, settings) -> int:  # noqa: ANN001
    from .judge.client import ChatClient
    from .judge.profiles import load_profiles
    from .judge.runner import active_run_for, create_run, execute_run
    from .models import JudgeRun
    profiles = load_profiles(settings)
    for problem in profiles.errors:
        print(f"Judge profiles: {problem}", file=sys.stderr)
    with session_scope() as db:
        if args.resume:
            run = db.get(JudgeRun, args.resume)
            if run is None or run.status not in ("failed", "cancelled"):
                print(f"Run #{args.resume} does not exist or is not failed or cancelled.", file=sys.stderr)
                return 1
            profile = profiles.for_run(run.model, run.base_url)
            if profile is None:
                print(f"No judge profile uses {run.model} at {run.base_url}. Add it back to resume.", file=sys.stderr)
                return 1
            if busy := active_run_for(db, run.model, run.base_url):
                print(f"Judge '{profile.name}' is busy with run #{busy.id}. Wait for it or cancel it.", file=sys.stderr)
                return 1
            run.status = "queued"
        else:
            profile = profiles.get(args.judge) if args.judge else (profiles.profiles[0] if profiles.profiles else None)
            if profile is None:
                names = ", ".join(p.name for p in profiles.profiles) or "none"
                print(f"No judge profile '{args.judge}'. Configured: {names}." if args.judge else
                      "No judge is configured. Set JUDGE_BASE_URL and JUDGE_MODEL, or add judges.json.",
                      file=sys.stderr)
                return 1
            if busy := active_run_for(db, profile.model, profile.base_url):
                print(f"Judge '{profile.name}' is busy with run #{busy.id}. Wait for it or cancel it.", file=sys.stderr)
                return 1
            try:
                run = create_run(db, model=profile.model, base_url=profile.base_url, task_type=args.task,
                                 repeats=args.repeats, swap=not args.no_swap, temperature=args.temperature)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 1
        run_id = run.id
    print(f"Run #{run_id} with judge '{profile.name}' ({profile.model}){' resumed' if args.resume else ''}.", flush=True)
    logging.getLogger("gradebench").info("%s judge run %d with profile %s from the command line",
                                         "Resuming" if args.resume else "Starting", run_id, profile.name)
    execute_run(run_id, lambda: ChatClient(profile.base_url, profile.api_key(), profile.model,
                                           rpm=profile.rpm, timeout_s=profile.timeout_s))
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        print(f"Run #{run.id}: {run.status}, {run.done_calls}/{run.total_calls} calls, {run.failed_calls} failed.")
        if run.error:
            print(run.error, file=sys.stderr)
        return 0 if run.status == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
