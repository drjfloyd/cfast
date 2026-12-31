#!/usr/bin/env python3
"""Render the configured Smokeview figures for this suite."""

from pathlib import Path
import sys

suite = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(suite.parent / "Utilities/CI"))
from Make_CFAST_Pictures import main

if __name__ == "__main__":
    main(suite)
