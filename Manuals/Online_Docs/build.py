#!/usr/bin/env python3
"""Check, build and package the English online manuals."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    directory = Path(__file__).resolve().parent
    manuals = ("tech", "user", "validation", "config")
    os.environ["PYTHONUTF8"] = "1"
    for options in (["--check"], []):
        for manual in manuals:
            subprocess.run([sys.executable, "preview/build_preview.py", "--manual", manual, *options],
                           cwd=directory, check=True)
    root = directory / "build"
    destination = Path(os.getenv("CFAST_CI_STATE_DIR") or Path.home() / ".cfastbot") / "online-docs"
    destination.mkdir(parents=True, exist_ok=True)
    files = [root / name for name in ("index.html", "catalog.css", "manuals.json")]
    for manual in manuals:
        html = root / f"{manual}-guide/html"
        if not html.is_dir():
            sys.exit(f"Missing online guide: {html}")
        files.extend(path for path in html.rglob("*") if path.is_file())
    archive = destination.with_suffix(".zip")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
        for path in files:
            relative = path.relative_to(root)
            (destination / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination / relative)
            package.write(path, relative)
    print(f"Online manuals ready in {destination}\nOnline manuals packaged in {archive}")


if __name__ == "__main__":
    main()
