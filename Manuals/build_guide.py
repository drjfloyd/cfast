"""Common LaTeX build for the four CFAST guides."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


def references(directory):
    files = sorted(directory.glob("*.aux"))
    files.extend(directory / f"{directory.name}.{ext}" for ext in ("toc", "lof", "lot"))
    return {path.name: path.read_bytes() for path in files}


def build(directory):
    doc = directory.name
    argparse.ArgumentParser(description=f"Build {doc}").parse_args()
    texinputs = os.pathsep.join((".", "../LaTeX_Style_Files", ""))
    env = dict(os.environ, TEXINPUTS=texinputs, texmf_casefold_search="0")
    pdf = directory / f"{doc}.pdf"
    log = directory / f"{doc}.err"
    revision = directory.parent / "Bibliography/gitrevision.tex"
    latex = ["pdflatex", "-interaction", "nonstopmode", doc]

    def run(command):
        with log.open("w") as stream:
            subprocess.run(command, cwd=directory, env=env, check=True,
                           stdout=stream, stderr=subprocess.STDOUT)

    version = subprocess.check_output(["git", "describe", "--long", "--dirty", "--always"],
                                      cwd=directory, text=True).strip()
    original = revision.read_bytes() if revision.exists() else None
    try:
        revision.write_text(f"\\newcommand{{\\gitrevision}}{{{version}}}\n")
        pdf.unlink(missing_ok=True)
        run(latex)
        run(["biber", doc])
        if doc == "CFAST_Validation_Guide":
            for number in range(1, 7):
                before = references(directory)
                print(f"Building {doc}: reference pass {number}", flush=True)
                run(latex)
                if before == references(directory):
                    break
            else:
                sys.exit(f"{doc} references did not stabilize after six passes")
        else:
            run(latex)
            run(latex)
        pattern = re.compile(r"Error:|Fatal error|Paragraph ended before|Missing \$ inserted|"
                             r"Misplaced|undefined|multiply[ -]defined")
        problems = [line for line in log.read_text(errors="replace").splitlines()
                    if pattern.search(line) and "xpdf supports version 1.5" not in line]
        if problems or not pdf.is_file():
            print(*problems, sep="\n", file=sys.stderr)
            sys.exit(f"{doc} build failed; see {log}")
        print(f"{doc} build succeeded")
    except (subprocess.CalledProcessError, OSError) as exc:
        sys.exit(f"{doc} build failed: {exc}; see {log}")
    finally:
        if original is None:
            revision.unlink(missing_ok=True)
        else:
            revision.write_bytes(original)
