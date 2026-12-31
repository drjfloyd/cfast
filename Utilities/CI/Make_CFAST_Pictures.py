#!/usr/bin/env python3
"""Render the configured Smokeview figures for this suite."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from Run_CFAST_Cases import read_cases


def main(suite):
    parser = argparse.ArgumentParser(description=__doc__)
    platform = {"darwin": "osx", "win32": "win", "linux": "linux"}.get(sys.platform)
    if not platform:
        parser.error("Unsupported platform.")
    extension = ".exe" if platform == "win" else ""
    parser.add_argument("-I", default="clang" if platform == "osx" else "intel", help="Smokeview compiler")
    parser.add_argument("-p", type=Path, help="Smokeview executable or build directory")
    parser.add_argument("-i", action="store_true", help="use installed Smokeview")
    parser.add_argument("-d", action="store_true", help="use debug Smokeview")
    parser.add_argument("-t", dest="test", action="store_true", help="use test Smokeview")
    parser.add_argument("-r", dest="test", action="store_false", help="use release Smokeview")
    parser.add_argument("-3", dest="small", action="store_true", help="use legacy 32-bit build")
    parser.add_argument("-X", action="store_true", help="use the current display")
    args = parser.parse_args()
    pictures = list(read_cases(suite, "CFAST_Pictures"))
    if not pictures:
        print(f"No CFAST {suite.name.lower()} Smokeview pictures are configured.")
        return

    smv = suite.parent.parent / "smv"
    directory = smv / f"Build/smokeview/{args.I}_{platform}"
    name = f"smokeview_{platform}" + ("_test" if args.test else "")
    suffix = "_db" if args.d else ""
    if args.p and not args.p.is_dir():
        binary = args.p
    else:
        directory = args.p or directory
        binary = directory / (name + suffix + extension)
        if args.small or not binary.exists():
            binary = directory / (name + ("_32" if args.small else "_64") + suffix + extension)
    exe = "smokeview" + extension if args.i else str(binary.absolute())
    bindir = smv / "for_bundle"
    if not bindir.is_dir():
        bindir = smv / "Build/for_bundle"
    output = suite.parent / "Manuals/CFAST_Validation_Guide/SCRIPT_FIGURES"
    output.mkdir(parents=True, exist_ok=True)
    command = [exe, "-bindir", bindir, "-scriptrenderdir", output, "-runscript"]
    if platform == "linux" and not args.X:
        if shutil.which("xvfb-run"):
            command = ["xvfb-run", "-a", *command]
        elif not os.getenv("DISPLAY"):
            sys.exit("Smokeview requires xvfb-run or an active DISPLAY.")
    for path in pictures:
        for ext in (".smv", ".ssf"):
            if not path.with_suffix(ext).is_file():
                sys.exit(f"Missing Smokeview input: {path.with_suffix(ext)}")
        log = path.with_suffix(".serr")
        with log.open("w") as stream:
            result = subprocess.run([*command, path.stem], cwd=path.parent,
                                    stdout=stream, stderr=subprocess.STDOUT)
        print(log.read_text(errors="replace"), end="")
        if result.returncode:
            sys.exit(f"Rendering failed for {path}; see {log}")
