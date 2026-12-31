#!/usr/bin/env python3
"""Run CFASTbot on existing sibling cfast, fds, exp and smv checkouts."""

import argparse
from datetime import datetime
import os
from pathlib import Path
import signal
import subprocess
import sys

CI = Path(__file__).resolve().parent
REPO = CI.parents[1]
WIN = sys.platform == "win32"


def parse_options():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("-q", metavar="queue", help="Slurm partition (default: local)")
    parser.add_argument("-U", action="store_true", help="upload guides and Linux bundle")
    parser.add_argument("-m", metavar="address", help="notification email")
    args = parser.parse_args()
    for option in ("q", "m"):
        value = getattr(args, option)
        if value is not None and (not value.strip() or value.startswith("-")):
            parser.error(f"-{option} requires a value.")
    if args.q and any(char.isspace() for char in args.q):
        parser.error("Slurm partition must not contain whitespace.")
    if WIN and (args.q or args.U or args.m):
        parser.error("Windows runs locally; -q, -U, and -m are not supported.")
    return args


def prepare_run():
    state = Path(os.getenv("CFAST_CI_STATE_DIR") or Path.home() / ".cfastbot").resolve()
    for checkout in (REPO, REPO.parent / "cfast", REPO.parent / "fds", REPO.parent / "exp", REPO.parent / "smv"):
        if state.is_relative_to(checkout.resolve()):
            raise ValueError("CI state must be outside repository checkouts.")
    output = state / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
    output.mkdir(parents=True)
    (state / "latest_run").write_text(f"{output}\n", encoding="utf-8")
    os.environ.update(CFAST_CI_STATE_DIR=str(state), CFAST_CI_OUTPUT_DIR=str(output),
                      PYTHONUNBUFFERED="1")
    print(f"CFASTbot logs: {output}", file=sys.stderr)
    return output


def cancel_jobs(output):
    cancelled = set()
    for manifest in output.glob("*.jobs"):
        for line in manifest.read_text().splitlines():
            fields = line.split("\t")
            if len(fields) != 3:
                continue
            manager, job, status = fields
            if manager == "slurm" and job.isdecimal() and job not in cancelled and not Path(status).is_file():
                try:
                    subprocess.run(["scancel", job], check=True)
                except (OSError, subprocess.CalledProcessError) as exc:
                    print(f"Could not cancel job {job}: {exc}", file=sys.stderr)
                cancelled.add(job)


def main():
    parse_options()
    output = prepare_run()
    interrupted = 0

    def interrupt(signum, frame):
        nonlocal interrupted
        interrupted = 128 + signum
        if WIN:
            if child.poll() is None:
                result = subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"])
                if result.returncode and child.poll() is None:
                    print("Could not terminate the CFASTbot process tree.", file=sys.stderr)
                    child.terminate()
        else:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    rc = 1
    try:
        options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WIN else {"start_new_session": True}
        with subprocess.Popen([sys.executable, CI / "cfastbot.py", *sys.argv[1:]], **options) as child:
            signal.signal(signal.SIGINT, interrupt)
            signal.signal(signal.SIGTERM, interrupt)
            result = child.wait()
            rc = interrupted or (result if result >= 0 else 128 - result)
    finally:
        (output / "exit_code").write_text(f"{rc}\n")
        if rc:
            if not WIN:
                cancel_jobs(output)
            print(f"CFASTbot failed (exit {rc}); logs: {output}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
