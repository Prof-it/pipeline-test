#!/usr/bin/env python3
"""A minimal delivery pipeline: the same stages run on a laptop and in GitHub Actions.

  python3 pipeline.py unit             unit tests, JUnit report
  python3 pipeline.py build            build the container image once
  python3 pipeline.py container-test   test the running container
  python3 pipeline.py deploy dev       deploy the tested image to DEV and test the deployment
  python3 pipeline.py approve --by X   a person approves this image for STAGING
  python3 pipeline.py deploy staging   deploy the same image to STAGING and test it
  python3 pipeline.py report           results and metrics as Markdown
  python3 pipeline.py ci               unit, build, container-test and deploy dev; stops at the first failure
  python3 pipeline.py clean            remove containers and pipeline state
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT / ".pipeline"
STATE, RUNS, JUNIT = WORK / "state.json", WORK / "runs.jsonl", WORK / "junit.xml"
PROJECT = os.environ.get("PROJECT", "library-service")
PORTS = {"dev": os.environ.get("PORT_DEV", "8081"), "staging": os.environ.get("PORT_STAGING", "8082")}


class Stop(Exception):
    """A gate failed. The pipeline ends here with exit code 1."""


# --- helpers -----------------------------------------------------------------------------------

def run(*command):
    """Run a command, show its output, return its exit code."""
    return subprocess.run(command, cwd=ROOT).returncode


def docker(*args):
    """Run docker and return its output. Any docker error stops the pipeline."""
    try:
        result = subprocess.run(["docker", *args], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        raise Stop("docker is not installed")
    if result.returncode:
        raise Stop(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def exists(name):
    return name in docker("ps", "-a", "--format", "{{.Names}}").splitlines()


def remove(name):
    if exists(name):
        docker("rm", "-f", name)


def git(*args):
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def release_name():
    if os.environ.get("RELEASE"):
        return os.environ["RELEASE"]
    commit = git("rev-parse", "HEAD")[:12]
    if not commit:
        return "local"
    return commit + ("-dirty" if git("status", "--porcelain", "--", ".") else "")  # uncommitted changes


def source_hash():
    """Fingerprint of everything that goes into the image."""
    digest = hashlib.sha256()
    files = [p for p in (ROOT / "app").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    for path in sorted(files) + [ROOT / "Dockerfile"]:
        digest.update(str(path.relative_to(ROOT)).encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(state):
    WORK.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start(name, image, env, port):
    docker("run", "-d", "--name", name, "--env-file", f"environments/{env}.env",
           "-p", f"127.0.0.1:{port}:8080", image)


def smoke(name, release):
    """Test the running container over HTTP. Show its log if the test fails."""
    try:
        address = docker("port", name, "8080/tcp").splitlines()[0]
    except (Stop, IndexError):
        address = ""  # the container has already exited
    ok = bool(address) and run(sys.executable, "tests/smoke.py", f"http://{address}", release) == 0
    if not ok:
        print("--- container log", flush=True)
        run("docker", "logs", "--tail", "15", name)
    return ok


# --- stages ------------------------------------------------------------------------------------

def unit(args):
    save({"release": release_name()})  # a new run: results of earlier runs no longer count
    code = run(sys.executable, "tests/run_unit.py", str(JUNIT))
    if code != 0:
        raise Stop("unit tests failed")
    save({**load(), "unit_tested_source": source_hash()})


def build(args):
    state = load()
    if state.get("unit_tested_source") != source_hash():
        raise Stop("this source has not passed the unit tests")
    tag = f"{PROJECT}:{state['release']}"
    if run("docker", "build", "-q", "-t", tag, "--build-arg", f"RELEASE={state['release']}", "."):
        raise Stop("image build failed")
    # A tag can be moved to another image. The ID is derived from the content and cannot.
    image = docker("image", "inspect", "-f", "{{.Id}}", tag)
    # Docker may delete an image without any tag, so keep one that belongs to this ID only.
    docker("tag", image, f"{PROJECT}:id-{image.split(':')[-1][:12]}")
    save({"release": state["release"], "unit_tested_source": state["unit_tested_source"],
          "tag": tag, "image": image})


def container_test(args):
    state = load()
    if "image" not in state:
        raise Stop("no image: run 'build' first")
    name = f"{PROJECT}-test"
    remove(name)
    start(name, state["image"], "test", "0")  # port 0: docker picks a free port
    ok = smoke(name, state["release"])
    remove(name)
    if not ok:
        raise Stop("the container does not work, although the unit tests passed")
    save({**state, "tested_image": state["image"]})


def deploy(args):
    env, state = args.environment, load()
    if args.image:
        # GitHub Actions only: each job has a fresh runner, so the state file is not available.
        # There, 'needs:' and the protected environment replace the checks below.
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise Stop("--image is for GitHub Actions; locally, only the tested image is deployed")
        docker("pull", args.image)
        image, release = docker("image", "inspect", "-f", "{{.Id}}", args.image), release_name()
    else:
        image, release = state.get("tested_image"), state.get("release")
        if not image:
            raise Stop("no tested image: run 'container-test' first")
        if env == "staging":
            if state.get("dev_image") != image:
                raise Stop("this image has not been deployed successfully to DEV")
            if state.get("approval", {}).get("image") != image:
                raise Stop("this image has not been approved for STAGING")

    name, previous = f"{PROJECT}-{env}", f"{PROJECT}-{env}-previous"
    remove(previous)
    if exists(name):  # keep the previous release for the case that the new one fails
        docker("stop", name)
        docker("rename", name, previous)
    try:
        start(name, image, env, PORTS[env])
        ok = smoke(name, release)
    except Stop as problem:
        print(problem)
        ok = False
    if not ok:
        remove(name)
        restored = ""
        if exists(previous):
            docker("rename", previous, name)
            docker("start", name)
            restored = ", previous release restored"
        raise Stop(f"deployment to {env.upper()} failed its smoke test{restored}")
    remove(previous)
    if not args.image:
        save({**state, f"{env}_image": image})
    print(f"{env.upper()} runs {release} ({image[:19]}) at http://127.0.0.1:{PORTS[env]}")


def approve(args):
    state = load()
    if "dev_image" not in state:
        raise Stop("nothing to approve: no image has been deployed to DEV")
    save({**state, "approval": {"image": state["dev_image"], "by": args.by, "at": now()}})
    print(f"{args.by} approved {state['release']} ({state['dev_image'][:19]}) for STAGING")


def report(args):
    runs = [json.loads(line) for line in RUNS.read_text().splitlines()] if RUNS.exists() else []
    lines = ["## Pipeline report", "", "| Time (UTC) | Release | Stage | Result | Seconds | Detail |",
             "|---|---|---|---|---|---|"]
    lines += [f"| {r['at'][:19]} | {r['release']} | {r['stage']} | {r['result']} | {r['seconds']} | {r['detail']} |"
              for r in runs]
    lines += ["", "| Metric | Value |", "|---|---|"]
    if JUNIT.exists():
        suite = ET.parse(JUNIT).getroot()
        lines.append(f"| Unit tests, last run | {suite.get('tests')} run, {suite.get('failures')} failed |")
    for env in PORTS:
        attempts = [r for r in runs if r["stage"] == f"deploy {env}"]
        if not attempts:
            continue
        good = [r for r in attempts if r["result"] == "passed"]
        lines.append(f"| Deployments to {env.upper()} | {len(good)} of {len(attempts)} attempts succeeded |")
        committed = git("show", "-s", "--format=%ct", good[-1]["release"]) if good else ""
        if committed.isdigit():
            minutes = (datetime.fromisoformat(good[-1]["at"]).timestamp() - int(committed)) / 60
            lines.append(f"| Lead time, commit to {env.upper()}, last deployment | {minutes:.1f} min |")
    print("\n".join(lines))


def ci(args):
    for stage in ("unit", "build", "container-test"):
        execute(stage, args)
    args.environment = "dev"
    execute("deploy", args)


def clean(args):
    try:
        for suffix in ("test", "dev", "dev-previous", "staging", "staging-previous"):
            remove(f"{PROJECT}-{suffix}")
    except Stop as problem:
        print(f"containers not checked: {problem}")
    for path in (STATE, RUNS, JUNIT):
        if path.exists():
            path.unlink()


STAGES = {"unit": unit, "build": build, "container-test": container_test, "deploy": deploy, "approve": approve}


def execute(command, args):
    """Run one stage and record its result, whether it passed or failed."""
    label = f"deploy {args.environment}" if command == "deploy" else command
    print(f"\n=== {label}", flush=True)
    started, result = time.time(), "failed"
    detail = "pipeline error"
    try:
        STAGES[command](args)
        result, detail = "passed", f"by {args.by}" if command == "approve" else ""
    except Stop as problem:
        detail = str(problem)
        raise
    finally:
        WORK.mkdir(exist_ok=True)
        entry = {"at": now(), "release": load().get("release") or release_name(), "stage": label,
                 "result": result, "seconds": round(time.time() - started, 1),
                 "detail": " ".join(detail.split()).replace("|", "/")}
        with RUNS.open("a") as log:
            log.write(json.dumps(entry) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("unit", "build", "container-test", "report", "ci", "clean"):
        commands.add_parser(name)
    deploy_parser = commands.add_parser("deploy")
    deploy_parser.add_argument("environment", choices=sorted(PORTS))
    deploy_parser.add_argument("--image", help="image by digest (GitHub Actions only)")
    commands.add_parser("approve").add_argument("--by", required=True, metavar="NAME")
    args = parser.parse_args()
    args.image = getattr(args, "image", None)
    try:
        if args.command in STAGES:
            execute(args.command, args)
        else:
            {"report": report, "ci": ci, "clean": clean}[args.command](args)
    except Stop as problem:
        print(f"\nPIPELINE STOPPED: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
