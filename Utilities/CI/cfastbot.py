#!/usr/bin/env python3
"""CFAST build, verification, validation and publishing stages."""

from collections import Counter, deque
import csv
from decimal import Decimal, InvalidOperation
import difflib
import getpass
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

from guides2GH import GUIDES, release
from run_cfastbot import CI, REPO, parse_options
from setup_python import setup_cfast_python

SMV = REPO.parent / "smv"
REPOS = {"cfast": REPO, "fds": REPO.parent / "fds", "smv": SMV, "exp": REPO.parent / "exp"}
SUITES = ("Verification", "Validation")
MANUALS = REPO / "Manuals"
PLOTS = MANUALS / "CFAST_Validation_Guide/SCRIPT_FIGURES/Scatterplots"
MAC = sys.platform == "darwin"
LINUX = sys.platform == "linux"
WIN = (sys.platform == "win32" or sys.platform=="win")
EXE = ".exe" if WIN else ""
if MAC:
   COMPILER = "gnu"
   PLATFORM = "macos"
   SMV_PLATFORM = "osx"
   SMV_TARGET = "clang_osx"
   FORTRAN = "gfortran"
elif WIN:
   COMPILER = "intel"
   PLATFORM = "win"
   SMV_PLATFORM = "win"
   SMV_TARGET = "intel_win"
   FORTRAN = "ifx"
else:
   COMPILER = "intel"
   PLATFORM = "linux"
   SMV_PLATFORM = "linux"
   SMV_TARGET = "intel_linux"
   FORTRAN = "ifx"

BUILD = REPO / f"Build/CFAST/{COMPILER}_{PLATFORM}"
SMV_BUILD = SMV / "Build/smokeview" / SMV_TARGET


def build_command(script, *args):
    if WIN:
        return [os.environ.get("ComSpec") or "cmd.exe", "/d", "/c", script + ".bat", *args]
    return [f"./{script}.sh", *args]


def append(path, text):
    with path.open("a") as stream:
        print(text, file=stream)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def scheduler(command, *, optional_accounting=False):
    result = subprocess.run(command, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE if optional_accounting else None, text=True)
     if result.returncode:
        if optional_accounting and "slurm accounting storage is disabled" in result.stderr.lower():
            return None
        if optional_accounting and result.stderr:
            print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr)
        if not optional_accounting:
            raise RuntimeError(f"Slurm query failed: {command[0]}")
        print(f"Slurm query failed: {command[0]}", file=sys.stderr)
        return {}
    records = {}
    for line in result.stdout.splitlines():
        job, sep, value = line.partition("|")
        if sep and job.isdecimal():
            records[job] = value
    return records


def wait_case_manifest(manifest, label, report, check_time):
    pending = {}
    for line in manifest.read_text().splitlines():
        fields = line.split("\t")
        if len(fields) != 3 or fields[0] != "slurm" or not fields[1].isdecimal() or not fields[2]:
            raise ValueError(f"Invalid Slurm manifest: {manifest}")
        pending[fields[1]] = Path(fields[2])
    total = len(pending)
    if not total:
        raise RuntimeError(f"No jobs submitted for {label}")
    attempts = Counter()
    failed = 0
    previous = ""
    next_report = 0
    accounting_available = bool(shutil.which("sacct"))
    while pending:
        queue = scheduler(["squeue", "-h", "-u", getpass.getuser(), "-o", "%i|%T"])
        accounting = {}
        missing = [job for job, status in pending.items() if job not in queue and not status.is_file()]
        if accounting_available and missing:
            accounting = scheduler(["sacct", "-n", "-P", "-j", ",".join(missing),
                                    "--format=JobID,State,ExitCode"], optional_accounting=True)
            if accounting is None:
                print("Slurm accounting is disabled; using job exit files to confirm completion.")
                accounting_available = False
                accounting = {}
        counts = Counter()
        for job, status in list(pending.items()):
            error = ""
            if status.is_file():
                code = status.read_text().strip()
                if code != "0":
                    error = f"exit code {code or 'missing'}"
            elif job in queue:
                attempts[job] = 0
                counts["pending" if queue[job] in ("PENDING", "CONFIGURING") else "running"] += 1
                continue
            else:
                record = accounting.get(job, "")
                if record.partition("|")[0] in ("", "RUNNING", "COMPLETING", "CONFIGURING", "PENDING"):
                    attempts[job] += 1
                    if attempts[job] < 6:
                        counts["confirming"] += 1
                        continue
                    error = "completion could not be confirmed"
                elif record != "COMPLETED|0:0":
                    error = record
            del pending[job]
            if error:
                failed += 1
                report(f"FAIL: {status.with_suffix('')} (Slurm job {job}): {error}")
                for ext in (".log", ".err"):
                    log = status.with_suffix(ext)
                    if log.is_file() and log.stat().st_size:
                        with log.open(errors="replace") as stream:
                            report(f"Case log: {log}\n" + "".join(deque(stream, 60)))
        summary = (f"{label}: {total - len(pending) - failed}/{total} completed, "
                   f"{counts['running']} running, {counts['pending']} pending, "
                   f"{counts['confirming']} confirming, {failed} failed")
        if previous != summary or time.monotonic() >= next_report:
            report(summary)
            previous = summary
            next_report = time.monotonic() + 30
        if pending:
            check_time()
            time.sleep(float(os.getenv("CFAST_CI_POLL_SECONDS") or 5))
    if failed:
        raise RuntimeError(f"{failed} failed jobs for {label}")


def read_statistics(path):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"Quantity", "Sigma_Model", "Bias"}.issubset(reader.fieldnames or []):
            raise ValueError(f"missing statistics columns in {path}")
        rows = {}
        for row in reader:
            key = row["Quantity"]
            if not key or key in rows:
                raise ValueError(f"missing or duplicate quantity in {path}: {key}")
            rows[key] = row
        if not rows:
            raise ValueError(f"no statistics in {path}")
        return reader.fieldnames, rows


def compare_statistics(baseline, current):
    _, references = read_statistics(baseline)
    fields, rows = read_statistics(current)
    messages = []
    for metric in ("Sigma_Model", "Bias"):
        column = metric + "_Relative_Difference"
        if column not in fields:
            fields.append(column)
        for row in rows.values():
            row[column] = ""
    for key in sorted(references.keys() | rows.keys()):
        if key not in references or key not in rows:
            messages.append(f"Error: {key}: missing from validation output or baseline.")
            continue
        for metric in ("Sigma_Model", "Bias"):
            try:
                value = Decimal(rows[key][metric])
                reference = Decimal(references[key][metric])
                if not value.is_finite() or not reference.is_finite():
                    raise ValueError("non-finite statistic")
            except (TypeError, ValueError, InvalidOperation):
                messages.append(f"Error: {key}: invalid {metric} in validation output or baseline.")
                continue
            if reference:
                difference = (value - reference) / abs(reference)
            else:
                difference = Decimal("Infinity").copy_sign(value) if value else Decimal(0)
            rows[key][metric + "_Relative_Difference"] = f"{difference:.6f}"
            # A change of exactly 1% is allowed. Bias is better closer to one.
            if abs(difference) > Decimal("0.01"):
                worse = value > reference if metric == "Sigma_Model" else abs(value - 1) > abs(reference - 1)
                level = "Error" if worse else "Warning"
                messages.append(f"{level}: {key}: {metric} relative difference {difference:.2%} "
                                f"exceeds 1% in magnitude (current={value}, baseline={reference}).")
    with current.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows.values())
    return messages


class Pipeline:
    def __init__(self, args):
        self.args = args
        self.output = Path(os.environ["CFAST_CI_OUTPUT_DIR"])
        self.state = Path(os.environ["CFAST_CI_STATE_DIR"])
        self.history = self.state / "history"
        self.history.mkdir(parents=True, exist_ok=True)
        self.errors = self.output / "errors"
        self.warnings = self.output / "warnings"
        self.started = time.time()
        self.warned = False
        self.revision = git(REPO, "rev-parse", "--short", "HEAD")
        self.versions = {}
        self.url = ""
        self.total_time = ""

    def run(self, log, command, cwd=REPO):
        print(f"Running {log}: {shlex.join(map(str, command))}")
        with (self.output / log).open("a") as stream, subprocess.Popen(
                command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace") as process:
            for line in process.stdout:
                print(line, end="", flush=True)
                stream.write(line)
                stream.flush()
            rc = process.wait()
        if rc:
            raise RuntimeError(f"Command failed (exit {rc}): {shlex.join(map(str, command))}\n"
                               + (self.output / log).read_text())

    def check_time(self, stage):
        if not self.warned and time.time() - self.started > 14400:
            append(self.warnings, f"Warning: CFASTbot exceeded its 14400-second time limit in Stage {stage}; "
                                  "the run continued.")
            self.warned = True

    def prepare(self):
        os.environ.update(platform=SMV_PLATFORM, cfast_platform=PLATFORM, JOBPREFIX="cb_")
        for repo in REPOS.values():
            if not repo.is_dir():
                raise FileNotFoundError(f"Missing repository: {repo}")
        with (self.output / "revisions.tsv").open("w") as stream:
            for name, repo in REPOS.items():
                print(name, git(repo, "rev-parse", "HEAD"), sep="\t", file=stream)
                stream.flush()
                subprocess.run(["git", "-C", repo, "submodule", "status", "--recursive"], stdout=stream, check=True)
                self.versions[name] = git(repo, "describe", "--tags", "--always", "--abbrev=7", "--dirty", "--long")
            tooling = os.getenv("CFAST_CI_TOOLING_REVISION") or git(REPO, "rev-parse", "HEAD")
            print("ci_tooling", tooling, sep="\t", file=stream)
        required = [FORTRAN, "make", "pdflatex", "biber"]
        if WIN:
            required.append("icx")
            os.environ.update(QT_QPA_PLATFORM="offscreen", MPLBACKEND="Agg")
        else:
            required.append("python3")
        if LINUX:
            required.extend(["make4ht", "dvisvgm", "kpsewhich", "pdftocairo", "pdftops"])
        if self.args.q:
            required.extend(["sbatch", "squeue", "scancel"])
        missing = [tool for tool in required if not shutil.which(tool)]
        if missing:
            raise RuntimeError("\n".join(f"Missing CI prerequisite: {tool}" for tool in missing))
        if LINUX:
            import resource

            _, maximum = resource.getrlimit(resource.RLIMIT_STACK)
            resource.setrlimit(resource.RLIMIT_STACK, (maximum, maximum))
        self.python = setup_cfast_python(REPO, lambda command: self.run("stage0_python_setup", command))

    def build(self):
        for program in ("cfast", "smv"):
            if program == "smv":
                self.run("stage2_build_smv_util", build_command("make_LIBS"), SMV / "Build/LIBS" / SMV_TARGET)
            for mode, suffix in (("debug", "_db"), ("release", "")):
                log = f"stage2_build_{program}_{mode}"
                if program == "cfast":
                    directory = BUILD.with_name(BUILD.name + suffix)
                    self.run(log, build_command("make_cfast", "--clean-cfast"), directory)
                    binary = directory / f"cfast8_{PLATFORM}{suffix}{EXE}"
                else:
                    options = ("-bot",) if WIN else ()
                    self.run(log, build_command(f"make_smokeview{suffix}", *options), SMV_BUILD)
                    binary = SMV_BUILD / f"smokeview_{SMV_PLATFORM}{suffix}{EXE}"
                if not binary.is_file():
                    raise FileNotFoundError(f"Build did not produce {binary}")
                lines = (self.output / log).read_text().splitlines()
                for index, line in enumerate(lines):
                    if not re.search(r"(?:^|\s)(warning|remark)(?:\s+[^:]*)?:", line, re.I):
                        continue
                    if program == "smv" and ("feupdateenv is not implemented" in line or "lcilkrts linked" in line):
                        continue
                    append(self.warnings, f"{log} warnings:\n" + "\n".join(lines[index:index + 6]))

    def suite(self, suite, mode, options):
        group = f"stage3_run_{mode}"
        log = f"{group}_{suite.lower()}"
        manifest = self.output / f"{log}.jobs"
        manifest.write_text("")
        os.environ["CFAST_JOB_MANIFEST"] = str(manifest)
        command = [sys.executable, CI / "Run_CFAST_Cases.py", "--repo-root", REPO,
                   "--suite", suite, "-I", COMPILER, "-S", SMV, "-j", "cb_", *options]
        if self.args.q:
            command.extend(["-q", self.args.q])

        def report(message):
            print(message)
            append(self.output / log, message)

        def check_time():
            self.check_time(f"3 {suite} cases")

        try:
            self.run(log, command)
        except RuntimeError as exc:
            if not self.args.q or not manifest.stat().st_size:
                raise
            # A partial submission still needs all submitted jobs accounted for.
            append(self.errors, str(exc))
        if self.args.q:
            try:
                wait_case_manifest(manifest, f"{suite} {mode}", report, check_time)
            except RuntimeError as exc:
                raise RuntimeError(f"{exc}\n" + (self.output / log).read_text()) from exc
        append(self.output / group, (self.output / log).read_text())
        check_time()
        if self.errors.exists():
            raise RuntimeError(f"{suite} submission failed")

    def cases(self):
        for mode, options in (("debug", ["-m", "2", "-d"]), ("release", []),
                              ("release_ceditqt", ["--test-UI"])):
            ui = mode == "release_ceditqt"
            if ui:
                append(self.output / "stage3_ceditqt_python_setup", "Python environment already active.")
            for name in SUITES:
                self.suite(name, mode, options)
            pattern = (r"Run aborted|FAIL|Traceback|SyntaxError|ImportError|ModuleNotFoundError|RuntimeError"
                       if ui else r"Run aborted|\*\*\*(?:Error|Fatal error)|forrtl")
            errors = self.output / f"stage3_run_{mode}_errors"
            for name in SUITES:
                for ext in ("log", "err"):
                    for path in (REPO / name).rglob(f"*.{ext}"):
                        if path.name.endswith(f".ui.{ext}") != ui:
                            continue
                        with path.open(errors="replace") as stream:
                            for line in stream:
                                if re.search(pattern, line, re.I):
                                    append(errors, f"{path}: {line.rstrip()}")
            if errors.exists():
                raise RuntimeError(f"Errors from Stage 3 ({mode}):\n" + errors.read_text())

    def pictures(self):
        directory = REPO / "Validation/scripts"
        log = "stage4_make_pictures"
        self.run(log, [sys.executable, "Make_CFAST_Pictures.py", "-I", "clang" if MAC else "intel"], directory)
        text = (self.output / log).read_text()
        if "Segmentation" in text or "*** Error" in text:
            (self.output / f"{log}_errors").write_text(text)
            raise RuntimeError(f"Errors from Stage 4:\n{text}")

    def statistics(self):
        baseline = PLOTS / "validation_scatterplot_output_baseline.csv"
        current = PLOTS / "validation_scatterplot_output.csv"
        log = self.output / "statistics"
        try:
            messages = compare_statistics(baseline, current)
        except (ValueError, csv.Error, OSError) as exc:
            messages = [f"Error: Cannot compare validation statistics: {exc}"]
        log.write_text("".join(message + "\n" for message in messages))
        if messages and baseline.is_file() and current.is_file():
            diff = difflib.unified_diff(baseline.read_text().replace('"', "").splitlines(True),
                                        current.read_text().replace('"', "").splitlines(True),
                                        "baseline", f"Revision {self.revision}")
            append(log, "".join(diff))
        if current.is_file():
            shutil.copy2(current, self.history / f"{current.stem}_{self.revision}.csv")
        times = subprocess.check_output([sys.executable, CI / "Run_CFAST_Cases.py", "--suite",
                                         "Validation", "--repo-root", REPO, "-t"], text=True)
        self.total_time = sum(float(row[1] or 0) for row in csv.reader(times.splitlines()))
        (self.history / f"{self.revision}_timing.csv").write_text(times + f"{self.total_time:g}\n")
        if any(message.startswith("Error:") for message in messages):
            raise RuntimeError("Errors from Stage 5 - Validation statistics:\n" + log.read_text())
        if messages:
            append(self.warnings, "Validation statistics changed from baseline:\n" + log.read_text())

    def plots(self):
        append(self.output / "stage5_python_setup", "Python environment already active.")
        for suite in ("verification", "validation"):
            log = f"stage5_run_python_{suite}"
            self.run(log, [self.python, f"CFAST_{suite}_script.py"], REPO / "Utilities/Python")
            text = (self.output / log).read_text()
            if "Error" in text:
                (self.output / f"{log}_errors").write_text(text)
                raise RuntimeError(f"Errors from Stage 5 ({suite}):\n{text}")
            self.check_time("5")
        self.statistics()
        table = PLOTS / "verification_scatterplot_output.csv"
        if table.exists():
            failures = [line for line in table.read_text().splitlines() if "Out of Tolerance" in line]
            if failures:
                raise RuntimeError("Verification cases outside tolerance:\n" + "\n".join(failures))

    def guides(self):
        for key, guide in GUIDES.items():
            directory = MANUALS / guide
            log = f"stage6_cfast_{key}_guide"
            self.run(log, [sys.executable, "make_guide.py"], directory)
            if "succeeded" not in (self.output / log).read_text() or not (directory / f"{guide}.pdf").is_file():
                append(self.warnings, f"Guide build failed: {guide}\n" + (self.output / log).read_text())
        if LINUX or WIN:
            if self.warnings.exists():
                raise RuntimeError("Cannot build online manuals with outstanding warnings.")
            self.run("stage6_online_docs", [self.python, MANUALS / "Online_Docs/build.py"])

    def publish(self):
        latest = self.state / "VERSION_LATEST"
        latest.mkdir(exist_ok=True)
        for name, repo in (("CFAST", REPO), ("SMV", SMV)):
            revision = re.sub(r"-g[0-9a-f]+$", "", git(repo, "describe", "--tags", "--always"))
            (latest / f"{name}_REVISION").write_text(revision + "\n")
            (latest / f"{name}_HASH").write_text(git(repo, "rev-parse", "--short", "HEAD") + "\n")
        if self.errors.exists() or self.warnings.exists():
            return
        if self.args.U:
            repo, tag = release()
            guides = [self.python, CI / "guides2GH.py", MANUALS, latest]
            if LINUX:
                log = "stage7_upload_linux_bundle"
                self.run(log, [REPO / "Build/CeditQt/build_linux_app.sh", "--python", self.python])
                self.run(log, [REPO / "Build/bundle/build_linux_bundle.sh",
                               "--no-update-repos", "--no-build-cfast", "--no-build-smokeview",
                               "--no-build-manuals", "--no-upload-manuals",
                               "--cfast-exe", BUILD / "cfast8_linux",
                               "--smokeview-exe", SMV_BUILD / "smokeview_linux",
                               "--output-dir", self.output / "bundles", "--stage-dir", self.output / "bundle_stage",
                               "--upload", "--upload-release-repo", repo, "--upload-release-tag", tag])
                guides.append(self.state / "online-docs.zip")
            self.run("stage7_upload", guides)
            self.url = f"https://github.com/{repo}/releases/tag/{tag}"
        version = self.state / "VERSION"
        version.mkdir(exist_ok=True)
        for path in latest.iterdir():
            if path.is_file():
                shutil.copy2(path, version)
        for guide in GUIDES.values():
            shutil.copy2(MANUALS / guide / f"{guide}.pdf", version)
        shutil.copy2(self.output / "revisions.tsv", self.state / "last_successful_revisions.tsv")
        print("cfastbot complete")

    def email(self):
        recipient = None if WIN else self.args.m or os.getenv("mailToCFAST")
        if not recipient and LINUX:
            config = subprocess.run(["git", "-C", REPO, "config", "user.email"], text=True, stdout=subprocess.PIPE)
            recipient = config.stdout.strip() or getpass.getuser()
        compiler = "unavailable"
        if shutil.which(FORTRAN):
            version_flag = "/QV" if WIN else "--version" if MAC else "-v"
            compiler = subprocess.run([FORTRAN, version_flag], text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.strip()
        tooling = os.getenv("CFAST_CI_TOOLING_REVISION") or git(REPO, "describe", "--tags", "--always", "--dirty")
        details = [f"Host: {socket.gethostname()}", f"repo: {REPO}", f"Logs: {self.output}",
                   f"Fortran: {compiler}", f"CI tooling: {tooling}"]
        details.extend(f"{name.upper()}: {version}" for name, version in self.versions.items())
        details.extend([f"Start Time: {time.ctime(self.started)}", f"Stop Time: {time.ctime()}"])
        if self.total_time != "":
            details.append(f"Run Time: {self.total_time:g}")
        if self.url:
            details.append(f"Linux bundle, Manuals: {self.url}")
        timings = self.output / "timings"
        timings.write_text("\n" + "\n".join(details) + "\n")
        body = self.output / "email_body.txt"
        body.write_text("".join(p.read_text() for p in (self.errors, self.warnings, timings) if p.exists()))
        if not recipient:
            print(f"Build report: {body}")
            return
        if self.errors.exists():
            label = "failure and warnings." if self.warnings.exists() else "failure."
        else:
            label = "success with warnings!" if self.warnings.exists() else "success!"
        branch = git(REPO, "rev-parse", "--abbrev-ref", "HEAD")
        subject = f"cfastbot {label} Version: {self.versions.get('cfast', self.revision)}, Branch: {branch}"
        with body.open() as stream, (self.output / "email.log").open("w") as log:
            subprocess.run(["mail", "-s", subject, *shlex.split(recipient)], stdin=stream,
                           stdout=log, stderr=subprocess.STDOUT, check=True)

    def finish(self, rc):
        if rc:
            append(self.errors, f"CFASTbot stopped with exit code {rc}. Logs: {self.output}")
        try:
            self.email()
        except (OSError, subprocess.CalledProcessError, ValueError) as exc:
            message = f"Status email delivery failed: {exc}; see {self.output}/email.log and email_body.txt"
            print(message)
            append(self.errors, message)
        failed = self.errors.exists()
        warned = self.warnings.exists()
        (self.state / "cfast_status").write_text(f"{int(failed)}\n")
        if failed:
            marker = "errors_and_warnings" if warned else "errors"
            summary = f"Build failure{' and warnings' if warned else ''} for Revision {self.revision}."
            if warned:
                append(self.errors, self.warnings.read_text())
            shutil.copy2(self.errors, self.history / f"{self.revision}_errors.txt")
        elif warned:
            marker = "warnings"
            summary = f"Revision {self.revision} has warnings."
            shutil.copy2(self.warnings, self.history / f"{self.revision}_warnings.txt")
        else:
            marker = "success"
            summary = f"Build success! Revision {self.revision} passed all build tests."
        (self.history / f"{self.revision}.txt").write_text(summary + "\n")
        (self.output / f"status_{marker}").touch()
        return rc or int(failed)


def main():
    args = parse_options()
    if not os.getenv("CFAST_CI_OUTPUT_DIR") or not os.getenv("CFAST_CI_STATE_DIR"):
        sys.exit("Run this script through run_cfastbot.py")
    sys.stdout = sys.stderr
    bot = Pipeline(args)

    def interrupt(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    rc = 1
    try:
        bot.prepare()
        bot.build()
        bot.cases()
        bot.pictures()
        bot.plots()
        bot.guides()
        bot.publish()
        rc = 0
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, csv.Error) as exc:
        print(exc)
        append(bot.errors, str(exc))
    except SystemExit as exc:
        rc = exc.code
    finally:
        rc = bot.finish(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
