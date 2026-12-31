#!/usr/bin/env python3
"""Select the CI interpreter without modifying an existing FDS environment."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "Utilities/Python"))
from setup_python_env import IMPORTS, provision, select_fds, venv_python


def setup_cfast_python(repo, run=subprocess.check_call):
    select_fds(repo)
    selected = os.getenv("CFAST_CI_PYTHON")
    python = venv_python(repo.parent / "fds/.github/fds_python_env")
    if selected:
        path = shutil.which(selected)
        if not path:
            raise FileNotFoundError(f"CFAST_CI_PYTHON is not executable: {selected}")
        # Do not resolve the venv's python symlink to the base interpreter.
        python = Path(path).absolute()
    elif not python.is_file() or not os.access(python, os.X_OK):
        python = provision(repo, run)
    cache = repo / ".github/cfast_matplotlib"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.update(CFAST_PYTHON=str(python), MPLCONFIGDIR=str(cache),
                      PATH=os.pathsep.join(filter(None, (str(python.parent), os.getenv("PATH")))))
    run([python, "-c", f"print('CFAST Python:', {str(python)!r}); {IMPORTS}"])
    return python


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    setup_cfast_python(REPO)
