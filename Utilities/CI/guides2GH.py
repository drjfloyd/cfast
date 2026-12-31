#!/usr/bin/env python3
"""Upload the four guides, revision metadata and optional online manuals."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

GUIDES = {"tech": "CFAST_Tech_Ref", "user": "CFAST_Users_Guide",
          "vv": "CFAST_Validation_Guide", "config": "CFAST_Configuration_Guide"}
KEYS = ("CFAST_HASH", "SMV_HASH", "CFAST_REVISION", "SMV_REVISION")


def release():
    for key in ("GH_OWNER", "GH_REPO", "GH_CFAST_TAG"):
        if not os.getenv(key):
            raise ValueError(f"Set {key} before uploading")
    return f"{os.environ['GH_OWNER']}/{os.environ['GH_REPO']}", os.environ["GH_CFAST_TAG"]


def upload_asset(path, repo, tag):
    for attempt in range(1, 4):
        result = subprocess.run(["gh", "release", "upload", tag, path, "-R", repo, "--clobber"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.stdout:
            print(result.stdout, end="")
        if not result.returncode:
            return
        print(f"Upload failed for {path} (attempt {attempt}/3)", file=sys.stderr)
        if attempt == 3 or not re.search(r"HTTP\s5\d\d", result.stdout):
            result.check_returncode()
        time.sleep(10 * attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manuals", type=Path)
    state = Path(os.getenv("CFAST_CI_STATE_DIR") or Path.home() / ".cfastbot")
    parser.add_argument("versions", nargs="?", type=Path, default=state / "VERSION_LATEST")
    parser.add_argument("online", nargs="?")
    args = parser.parse_args()
    repo, tag = release()
    guides = [args.manuals / name / f"{name}.pdf" for name in GUIDES.values()]
    metadata = [args.versions / key for key in KEYS]
    extra = [Path(args.online)] if args.online else []
    for path in guides + metadata + extra:
        if not path.is_file() or not path.stat().st_size:
            sys.exit(f"Missing or empty release asset: {path}")
    info = args.versions / "CFAST_INFO.txt"
    info.write_text("".join(f"{p.name} {p.read_text().splitlines()[0]}\n" for p in metadata))
    for path in guides + [info] + extra:
        upload_asset(path, repo, tag)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Upload failed: {exc}")
