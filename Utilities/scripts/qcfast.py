#!/usr/bin/env python3
"""Run or submit a single CFAST simulation or CEditQt rewrite."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def nonempty(value):
    if not value or any(char.isspace() for char in value):
        raise argparse.ArgumentTypeError("expected a nonempty Slurm partition without whitespace")
    return value


def executable(name):
    path = shutil.which(str(name))
    if not path:
        raise FileNotFoundError(f"executable not found: {name}. Use -e /path/to/cfast.")
    return str(Path(path).absolute())


def job_script(command, directory, name, queue, prefix, ui):
    base = directory / name
    lines = ["#!/usr/bin/env python3"]
    if queue:
        options = {
            "job-name": re.sub(r"[^a-zA-Z0-9_.-]", "_", prefix + name),
            "output": f'"{base}.console.log"', "error": f'"{base}.err"',
            "partition": queue, "ntasks": "1", "cpus-per-task": "1",
            "mem": os.getenv("SLURM_MEM"), "mem-per-cpu": os.getenv("SLURM_MEMPERCPU"),
        }
        for key, value in options.items():
            if value:
                if "\n" in value or "\r" in value:
                    raise ValueError(f"Invalid Slurm {key}")
                lines.append(f"#SBATCH --{key}={value}")
    # Slurm copies the script to its spool; it must work without local imports.
    lines.extend([
        "import os, socket, subprocess, time",
        f"status = {str(base) + '.exit'!r}",
        "rc = 1",
        "try:",
        f"    os.chdir({str(directory)!r})",
        "    print('Running on', socket.gethostname(), flush=True)",
        "    print('Start time:', time.ctime(), flush=True)",
    ])
    if ui:
       lines.append("    os.environ.update(QT_QPA_PLATFORM='offscreen', MPLBACKEND='Agg', PYTHONIOENCODING='utf-8')")
    lines.extend([
        f"    rc = subprocess.call({command!r})",
        "    if rc < 0:",
        "        rc = 128 - rc",
        "finally:",
        "    tmp = status + '.tmp.' + str(os.getpid())",
        "    with open(tmp, 'w') as stream:",
        "        print(rc, file=stream)",
        "    os.replace(tmp, status)",
        "raise SystemExit(rc)",
    ])
    return "\n".join(lines) + "\n"


def run_case(path, *, exe=None, queue=None, prefix="", strip=False, stop=False,
             iterations=None, preview=False, ui=False, skip_editor_checks=False):
    directory = path.parent.resolve()
    path = directory / path.name
    if not path.is_file():
        raise FileNotFoundError(f"input not found: {path}")
    stop_file = path.with_suffix(".stop")
    if stop:
        if not preview:
            stop_file.touch()
        return 0

    if ui:
        repo = os.environ.get("CFAST_REPO")
        if not repo:
            raise ValueError("CFAST_REPO is required for UI tests")
        repo = str(Path(repo).resolve())
        command = [os.getenv("CFAST_PYTHON") or sys.executable,
                   f"{repo}/Source/CeditQt/run_verification_ui_tests.py",
                   "--mode", "rewrite", "--repo-root", repo, "--input", str(path), "--skip-helpers"]
        if skip_editor_checks:
            command.append("--skip-editor-checks")
    else:
        if not exe:
            raise ValueError("specify -e executable")
        command = [executable(exe), path.stem if strip else path.name]

    name = path.stem + (".ui" if ui else "")
    script = job_script(command, directory, name, queue, prefix, ui)
    if preview:
        print(script, end="")
        return 0
    if queue and not shutil.which("sbatch"):
        raise FileNotFoundError("sbatch not found")
    log, err, status, slog = (directory / f"{name}.{ext}" for ext in ("console.log", "err", "exit", "slog"))
    for old in (status, log, err):
        old.unlink(missing_ok=True)
    if not ui:
        if iterations is not None and iterations != "":
            stop_file.write_text(f"{iterations}\n")
        else:
            stop_file.unlink(missing_ok=True)
    slog.write_text(script, encoding="utf-8")

    if not queue:
        print(f"Running locally: {path}", flush=True)
        with log.open("w") as out, err.open("w") as errors:
            rc = subprocess.call([sys.executable, slog], stdout=out, stderr=errors)
        if rc:
            print(f"Run failed (exit {rc}): {path}; see {log} and {err}", file=sys.stderr)
        return rc if rc >= 0 else 128 - rc

    result = subprocess.check_output(["sbatch", slog], text=True)
    print(result, end="", flush=True)
    match = re.search(r"^Submitted batch job ([0-9]+)\s*$", result, re.MULTILINE)
    if not match:
        raise ValueError("missing Slurm job ID")
    manifest = os.getenv("CFAST_JOB_MANIFEST")
    if manifest:
        with open(manifest, "a") as stream:
            print("slurm", match[1], status, sep="\t", file=stream)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("-d", type=Path, default=Path.cwd(), help="input directory")
    parser.add_argument("-e", default=os.getenv("CFAST"), help="CFAST executable")
    parser.add_argument("-q", type=nonempty, help="Slurm partition (default: local)")
    parser.add_argument("-j", default="", help="job name prefix")
    parser.add_argument("-c", action="store_true", help="strip input extension")
    parser.add_argument("-s", action="store_true", help="request stop")
    parser.add_argument("-v", action="store_true", help="preview only")
    parser.add_argument("-E", "-b", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--test-UI", dest="ui", action="store_true")
    parser.add_argument("--skip-editor-checks", action="store_true")
    parser.add_argument("input")
    args = parser.parse_args()
    if Path(args.input).name != args.input:
        parser.error("Use -d for the input directory.")
    try:
        return run_case(args.d / args.input, exe=args.e, queue=args.q, prefix=args.j, strip=args.c,
                        stop=args.s or os.getenv("STOPFDS"), iterations=os.getenv("STOPFDSMAXITER"),
                        preview=args.v, ui=args.ui, skip_editor_checks=args.skip_editor_checks)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Run aborted: {exc}")


if __name__ == "__main__":
    sys.exit(main())
