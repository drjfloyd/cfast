#!/usr/bin/env python3
"""Print the input name, execution time and number of time steps."""

import argparse
import os
from pathlib import Path
import sys

suite = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(suite.parent / "Utilities/CI"))
from Run_CFAST_Cases import timing

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-d", default=".", help="directory relative to the suite")
    parser.add_argument("input")
    args = parser.parse_args()
    try:
        print(timing(Path(os.getenv("BASEDIR") or suite) / args.d / args.input))
    except OSError as exc:
        sys.exit(f"Run aborted: {exc}")
