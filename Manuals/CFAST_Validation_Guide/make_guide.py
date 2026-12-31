#!/usr/bin/env python3
from pathlib import Path
import sys

directory = Path(__file__).resolve().parent
sys.path.insert(0, str(directory.parent))
from build_guide import build

if __name__ == "__main__":
    build(directory)
