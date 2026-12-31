#!/usr/bin/env python3
"""Run a Verification or Validation suite locally or submit it to Slurm."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "Utilities/scripts"))
from qcfast import executable, nonempty, run_case


def read_cases(suite, name="CFAST_Cases"):
    manifest = suite / "scripts" / f"{name}.txt"
    for number, line in enumerate(manifest.read_text().splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        path = suite / line
        if Path(line).is_absolute() or path.suffix != ".in" or not path.resolve().is_relative_to(suite.parent.resolve()):
            raise ValueError(f"Invalid case in {manifest}:{number}: {line}")
        yield path


def timing(path):
    elapsed = steps = ""
    with path.with_suffix(".log").open(errors="replace") as stream:
        for line in stream:
            fields = line.split()
            if "execution time" in line and len(fields) >= 5:
                elapsed = fields[4]
            if "time steps" in line and len(fields) >= 5:
                steps = fields[4]
    return f"{path.name},{elapsed},{steps}"


def main(suite=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--suite", type=str.capitalize, choices=("Verification", "Validation"),
                        required=not suite, default=suite)
    parser.add_argument("--repo-root", type=Path, default=os.getenv("CFAST_REPO") or REPO)
    parser.add_argument("--case", help="select by input filename or stem")
    parser.add_argument("-I", choices=("intel", "gnu"), default="intel", help="compiler")
    parser.add_argument("-d", action="store_true", help="debug executable")
    parser.add_argument("-e", help="override executable")
    parser.add_argument("-q", type=nonempty, help="Slurm partition (default: local)")
    parser.add_argument("-j", default="", help="job name prefix")
    parser.add_argument("-m", type=int, help="stop after this many iterations")
    parser.add_argument("-s", action="store_true", help="request stops")
    parser.add_argument("-t", action="store_true", help="print recorded timings")
    parser.add_argument("-v", action="store_true", help="preview job scripts only")
    parser.add_argument("-S", help=argparse.SUPPRESS)
    parser.add_argument("--test-UI", dest="ui", action="store_true", help="rewrite inputs without simulation")
    args = parser.parse_args()
    repo = args.repo_root.resolve()
    directory = repo / args.suite
    os.environ.update(CFAST_REPO=str(repo), BASEDIR=str(directory), SVNROOT=str(repo))
    for key in ("STOPFDS", "STOPFDSMAXITER"):
        os.environ.pop(key, None)
    platform = {"linux": "linux", "darwin": "macos", "win32": "win"}.get(sys.platform)
    if not platform:
        parser.error("Unsupported platform.")
    if platform == "win" and args.q:
        parser.error("Slurm is not supported on Windows.")
    target = platform + ("_db" if args.d else "")
    extension = ".exe" if platform == "win" else ""
    try:
        exe = None
        if not (args.t or args.s or args.ui):
            exe = executable(args.e or repo / f"Build/CFAST/{args.I}_{target}/cfast8_{target}{extension}")
            os.environ["CFAST"] = exe
            print(f"CFAST executable: {exe}", flush=True)
        first = True
        for path in read_cases(directory):
            if args.case and args.case not in (path.name, path.stem):
                continue
            if args.t:
                print(timing(path))
            else:
                rc = run_case(path, exe=exe, prefix=args.j, queue=args.q, stop=args.s, iterations=args.m,
                              preview=args.v, ui=args.ui, skip_editor_checks=not first)
                if rc:
                    return rc
            first = False
        if first:
            sys.exit(f"No matching cases in {args.suite}: {args.case or ''}")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Run aborted: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
