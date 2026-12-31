#!/usr/bin/env python3
"""Write the platform's .md5 checksum file for a built executable."""

import argparse
import hashlib
from pathlib import Path
import sys


def write_checksum(path):
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    value = digest.hexdigest()
    line = f"MD5 ({path}) = {value}" if sys.platform == "darwin" else f"{value}  {path}"
    Path(f"{path}.md5").write_text(line + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    write_checksum(parser.parse_args().file)
