"""Command line: python -m gradebench <command>

  serve                    start the web app (default host 0.0.0.0, port 8000)
  create-user NAME         create a grader or admin (asks for the password)
  import FILE              import items from CSV or JSON
  judge [--judge NAME] ... run the judge without the web UI
"""
from __future__ import annotations

import argparse
import getpass
import logging
import sys
from pathlib import Path

from sqlalchemy import select

from .auth import hash_password
from .config import load_settings
from .db import init_engine, session_scope


def _setup(settings) -> None:  # noqa: ANN001
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_engine(settings.database_url)
    from .seed import seed_rubrics, seed_sample_items
    with session_scope() as db:
        seed_rubrics(db)
        seed_sample_items(db)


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
    args = parser.parse_args(argv)

    settings = load_settings()

    if args.cmd == "serve":
        import uvicorn

        from .web import create_app
        logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="warning")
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
        print(f"{result.created} new, {result.updated} updated, {len(result.skipped_graded)} left unchanged (already graded).")
        return 0

    if args.cmd == "judge":
        from .judge.client import ChatClient
        from .judge.profiles import load_profiles
        from .judge.runner import create_run, execute_run
        from .models import JudgeRun
        profiles = load_profiles(settings)
        for problem in profiles.errors:
            print(f"Judge profiles: {problem}", file=sys.stderr)
        profile = profiles.get(args.judge) if args.judge else (profiles.profiles[0] if profiles.profiles else None)
        if profile is None:
            names = ", ".join(p.name for p in profiles.profiles) or "none"
            print(f"No judge profile '{args.judge}'. Configured: {names}." if args.judge else
                  "No judge is configured. Set JUDGE_BASE_URL and JUDGE_MODEL, or add judges.json.", file=sys.stderr)
            return 1
        with session_scope() as db:
            if db.scalar(select(JudgeRun).where(JudgeRun.status.in_(["queued", "running"]))):
                print("Another judge run is in progress.", file=sys.stderr)
                return 1
            try:
                run = create_run(db, model=profile.model, base_url=profile.base_url,
                                 task_type=args.task, repeats=args.repeats, swap=not args.no_swap,
                                 temperature=args.temperature)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 1
            run_id = run.id
        print(f"Run #{run_id} with judge '{profile.name}' ({profile.model}).")
        execute_run(run_id, lambda: ChatClient(profile.base_url, profile.api_key(), profile.model,
                                               rpm=profile.rpm, timeout_s=profile.timeout_s))
        with session_scope() as db:
            run = db.get(JudgeRun, run_id)
            print(f"Run #{run.id}: {run.status}, {run.done_calls}/{run.total_calls} calls, {run.failed_calls} failed.")
            if run.error:
                print(run.error, file=sys.stderr)
            return 0 if run.status == "done" else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
