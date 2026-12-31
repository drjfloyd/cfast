#!/usr/bin/env python3
"""Provision or reuse the CFAST fallback environment for the sibling FDS checkout."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
IMPORTS = "import fdsplotlib, numpy, pandas, scipy, matplotlib, PySide6"


def venv_python(env):
    return env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def select_fds(repo):
    utilities = repo.parent / "fds/Utilities/Python"
    inherited = os.environ.get("PYTHONPATH", "").split(os.pathsep)
    paths = [entry for entry in inherited if entry and not Path(entry).match("fds/Utilities/Python")]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(utilities), *paths])
    return utilities


def provision(repo, run):
    utilities = select_fds(repo)
    requirements = repo / ".github/requirements.txt"
    for path in (requirements, utilities / "setup.py"):
        if not path.is_file():
            raise FileNotFoundError(f"Missing Python setup file: {path}")
    env = repo / ".github/cfast_python_env"
    python = venv_python(env)
    snapshot = env / "cfast_requirements.txt"
    if not python.is_file() or not os.access(python, os.X_OK):
        if not (3, 9) <= sys.version_info[:2] < (3, 15):
            raise RuntimeError("Python 3.9 through 3.14 is required.")
        run([sys.executable, "-m", "venv", env])
        install = True
    else:
        install = not snapshot.is_file() or snapshot.read_bytes() != requirements.read_bytes()
    if install:
        run([python, "-m", "pip", "install", "--upgrade", "pip"])
        run([python, "-m", "pip", "install", "-r", requirements, "-e", utilities])
        shutil.copyfile(requirements, snapshot)
    os.environ["VIRTUAL_ENV"] = str(env)
    return python


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batchmode", action="store_true")
    parser.parse_args()
    interpreter = provision(REPO, subprocess.check_call)
    subprocess.check_call([interpreter, "-c", IMPORTS])
    print(f"CFAST Python environment ready: {interpreter.parent.parent}")
