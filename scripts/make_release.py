"""Build the release zip: python -m scripts.make_release [--skip-tests]

Packs only files that git tracks (so .env, var/ and caches can never get in) and refuses to build while any of them
has uncommitted changes, so the zip always matches a commit. Leaves out the dataset build caches
and raw pools, the working plan and editor folders, checks every file for API keys, then unzips the result into a
temporary folder and runs the test suite there, so a missing file fails the build here and not on the reviewer's
machine. Prints the file list. Called by make_release.ps1 (Windows) and make_release.sh.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = ["README.md", "CHANGELOG.md", "DESIGN.md", "DATA_SOURCES.md", "LICENSE", ".env.example",
            "requirements.txt", "Dockerfile", "docker-compose.yml"]
STUDY = ["study_report.html", "STUDY.md"]  # whichever the author committed
LEFT_OUT = re.compile(r"^(scripts/dataset/(cache|raw)/|BUILD_PLAN\.md$|\.claude/|\.vscode/|.*__pycache__/)")
KEY_PATTERNS = re.compile(rb"AIza[0-9A-Za-z_\-]{30,}|gsk_[0-9A-Za-z]{30,}|sk-[0-9A-Za-z_\-]{30,}|hf_[0-9A-Za-z]{30,}"
                          rb"|xai-[0-9A-Za-z]{30,}|ghp_[0-9A-Za-z]{30,}|nvapi-[0-9A-Za-z_\-]{30,}")


def version() -> str:
    text = (ROOT / "gradebench" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return sorted(f for f in out.decode("utf-8").split("\0") if f and not LEFT_OUT.match(f) and (ROOT / f).is_file())


def uncommitted_changes() -> list[str]:
    """Tracked files whose contents differ from the last commit. The zip is read from disk, so these would ship."""
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [line[3:] for line in out.splitlines() if line.strip()]


def local_secret_values() -> list[bytes]:
    """Values of *_API_KEY and SECRET_KEY in the local .env, to make sure none was pasted into a packed file."""
    env = ROOT / ".env"
    if not env.is_file():
        return []
    values = []
    for line in env.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if (key.strip().endswith("_API_KEY") or key.strip() == "SECRET_KEY") and len(value) >= 12:
            values.append(value.encode("utf-8"))
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-tests", action="store_true", help="do not run the tests on the unzipped copy")
    args = parser.parse_args(argv)

    dirty = uncommitted_changes()
    if dirty:
        print("Not built: commit or undo the changes to these files first, so the zip matches a commit:",
              *dirty, sep="\n  ", file=sys.stderr)
        return 1
    files = tracked_files()
    missing =[f for f in REQUIRED if f not in files]
    if missing:
        print(f"Not built: these files are missing or not committed: {', '.join(missing)}", file=sys.stderr)
        return 1
    study = [f for f in STUDY if f in files]
    if not study:
        print("Warning: no study report (study_report.html or STUDY.md) is committed yet; the zip has none.",
              file=sys.stderr)

    secrets = local_secret_values()
    leaks = []
    for f in files:
        data = (ROOT / f).read_bytes()
        if any(s in data for s in secrets):
            leaks.append(f"{f}: contains a value from your .env")
        elif KEY_PATTERNS.search(data):
            leaks.append(f"{f}: contains something that looks like an API key")
    if leaks:
        print("Not built, possible secrets (values not shown):", *leaks, sep="\n  ", file=sys.stderr)
        return 1

    name = f"gradebench-{version()}"
    out = ROOT / "dist" / f"{name}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(ROOT / f, f"{name}/{f}")
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        bad = [n for n in names if re.search(r"(^|/)\.env$|/var/|__pycache__|\.pyc$|/dist/", n)]
        if bad:
            print("Not built: files that must not ship got in:", *bad, sep="\n  ", file=sys.stderr)
            out.unlink()
            return 1

    for n in names:
        print(f"  {n}")
    print(f"{len(names)} files, {out.stat().st_size // 1024} KB: {out.relative_to(ROOT)}")
    print(f"API key check: no key patterns and none of the {len(secrets)} values in your .env found.")

    if not args.skip_tests:
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(out) as z:
                z.extractall(tmp)
            print("Running the tests on the unzipped copy...", flush=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("JUDGE_", "GEN_", "GRADEBENCH_"))}
            result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                                    cwd=Path(tmp) / name, env=env)
            if result.returncode != 0:
                print("The tests failed on the unzipped copy, so the zip is incomplete. It was removed.",
                      file=sys.stderr)
                out.unlink()
                return 1
        print("Tests pass on the unzipped copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
