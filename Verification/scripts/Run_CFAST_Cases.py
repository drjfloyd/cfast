#!/usr/bin/env python3
from pathlib import Path
import sys

suite = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(suite.parent / "Utilities/CI"))
from Run_CFAST_Cases import main

if __name__ == "__main__":
    sys.exit(main(suite.name))
