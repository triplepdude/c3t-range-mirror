#!/usr/bin/env python3
"""Trusted CI harness installed in a disposable, isolated Ubuntu/KVM worker.

Never execute this on BFE-Server's Docker daemon. The broker outside this VM owns
the Gitea token and verifies the tested commit. Exercise code receives no token.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner.service import Runner, RunnerError, file_sha256, flag_for, now, run, safe_path, validate_exercise


def fixture(runner, instance, folder, name):
    source = safe_path(folder, f"ci/{name}.sh")
    if source.stat().st_size > 1024 * 1024:
        raise RunnerError("CI fixture exceeds 1 MiB")
    code, output = runner.docker("exec", "-i", "--user", "2001:2001",
        "--env", "C3T_CADET=ci.cadet", "--env", "C3T_WORKDIR=/home/cadet",
        "--env", f"C3T_TARGET={instance['target_ip'] or ''}", instance["workspace"],
        "/bin/bash", "-se", timeout=60, input_data=source.read_bytes(), check=False)
    if code:
        raise RunnerError(f"CI {name} fixture failed: {output}")


def artifact(runner, task):
    source = safe_path(runner.root / "workspaces" / "ci.cadet", task.get("upload", ""))
    if source.stat().st_size > 10 * 1024 * 1024:
        raise RunnerError("CI artifact fixture exceeds 10 MiB")
    data = source.read_bytes()
    path = runner.root / "artifacts" / hashlib.sha256(data).hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o644)
    return str(path)


def build_images(runner, definition, folder):
    if definition["target"]["profile"] not in ("personal", "shared"):
        return
    services = runner.services(definition, folder)
    compose_dir = (folder / definition["target"].get("compose", "targets/docker-compose.yml")).parent
    for service in services.values():
        build = service.get("build")
        if build:
            if isinstance(build, str):
                context_name, dockerfile = build, "Dockerfile"
            elif isinstance(build, dict) and not set(build) - {"context", "dockerfile"}:
                context_name, dockerfile = build.get("context", "."), build.get("dockerfile", "Dockerfile")
            else:
                raise RunnerError("CI build permits local context/dockerfile only")
            context = (compose_dir / context_name).resolve()
            if not context.is_relative_to(folder.resolve()) or not context.is_dir():
                raise RunnerError("Build context must stay inside its exercise directory")
            dockerfile_path = safe_path(context, dockerfile)
            runner.docker("build", "--network=none", "--pull=false", "--file", dockerfile_path,
                          "--tag", service["image"], context, timeout=600)
        runner.docker("image", "inspect", service["image"])


def locked_images(repo, runner):
    """Only exact operator-preloaded images can supply an offline exercise build."""
    lock = safe_path(repo, "ci/images.lock")
    images = []
    for raw in lock.read_text().splitlines():
        ref = raw.strip()
        if not ref or ref.startswith("#"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]*@sha256:[0-9a-f]{64}", ref):
            raise RunnerError("ci/images.lock must contain immutable image@sha256 references, one per line")
        runner.docker("image", "inspect", ref)
        images.append(ref)
    return images


def check_exercise(runner, definition, folder):
    # An exercise that starts nothing and grades nothing has nothing to prove here.
    #
    # What this function exists to establish is that the intended solve path really works and
    # that the verifier really rejects a wrong answer. Both need something to run against. An
    # exercise whose target profile is "none" and whose every task is a human sign-off starts
    # no container and no virtual machine, ships no checker, and makes no automated claim
    # about anybody's work, so demanding ci/solve.sh of it asks the author to write a script
    # that can only lie: it would exit zero against nothing and the result would record a
    # solve path as proven when none was tested. That is worse than not checking.
    #
    # The manifest is still validated in full before this, exactly as a section plan is in
    # c3t-lessons, and the moment a task carries a check or a target appears the full
    # solve-and-break run below applies again.
    automated = [t for t in definition["tasks"] if t.get("check")]
    executable = (definition["target"].get("profile") != "none"
                  or automated
                  or any(t.get("verify") != "manual" for t in definition["tasks"]))
    if not executable:
        return [{"task": t["id"], "check": "human review required; no automated claim",
                 "passed": None} for t in definition["tasks"]]
    safe_path(folder, "ci/solve.sh")
    if automated:
        safe_path(folder, "ci/break.sh")
    # CI tests the definition independently of its real practice calendar. Only this
    # disposable copy changes dates; the result retains the broker-supplied source SHA.
    definition = dict(definition)
    definition["opens"] = (now() - dt.timedelta(minutes=1)).isoformat()
    definition["closes"] = (now() + dt.timedelta(hours=2)).isoformat()
    (folder / "exercise.yml").write_text(yaml.safe_dump(definition))
    request = {"uid": "ci.cadet", "index": 1, "unix_uid": 2001, "unix_gid": 2001,
               "section": "black", "exercise": definition["id"]}
    build_images(runner, definition, folder)
    runner.stage(request)
    instance = runner.start(request)
    results = []
    try:
        fixture(runner, instance, folder, "solve")
        for task in definition["tasks"]:
            if task.get("verify") == "flag":
                container = instance.get("primary_container", instance["workspace"])
                _, planted = runner.docker("exec", container, "cat", task["flag_location"])
                expected = flag_for(runner.secret_file.read_bytes().strip(), "ci.cadet", definition["id"], task["id"])
                other = flag_for(runner.secret_file.read_bytes().strip(), "ci.other", definition["id"], task["id"])
                if planted.strip() != expected or planted.strip() == other:
                    raise RunnerError(f"Task {task['id']} flag planting/account binding failed")
                results.append({"task": task["id"], "check": "flag planting and identity binding", "passed": True})
            elif task.get("check"):
                request_check = {"uid": "ci.cadet", "exercise_id": definition["id"], "task_id": task["id"]}
                if task["verify"] == "artifact":
                    request_check["artifact_path"] = artifact(runner, task)
                result = runner.verify(request_check)
                if not result["accepted"] or result["error"]:
                    raise RunnerError(f"Task {task['id']} rejected known-good fixture: {result['evidence']}")
                results.append({"task": task["id"], "check": "known-good accepted", "passed": True})
            else:
                results.append({"task": task["id"], "check": "human review required; no automated claim", "passed": None})
        if automated:
            fixture(runner, instance, folder, "break")
            for task in automated:
                request_check = {"uid": "ci.cadet", "exercise_id": definition["id"], "task_id": task["id"]}
                if task["verify"] == "artifact":
                    request_check["artifact_path"] = artifact(runner, task)
                result = runner.verify(request_check)
                if result["accepted"] or result["error"]:
                    raise RunnerError(f"Task {task['id']} did not reject the known-bad fixture cleanly: {result['evidence']}")
                results.append({"task": task["id"], "check": "known-bad rejected", "passed": True})
        return results
    finally:
        runner.delete_workspace("ci.cadet")
        runner.teardown({"exercise_id": definition["id"]})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--commit", required=True, help="Exact source commit SHA established by the trusted broker")
    parser.add_argument("--exercise")
    args = parser.parse_args(argv)
    result = {"commit": args.commit, "status": "failure", "exercises": []}
    try:
        if os.name != "posix" or os.geteuid() != 0:
            raise RunnerError("Run only as root inside the dedicated disposable Linux CI VM")
        if os.environ.get("C3T_CI_DISPOSABLE") != "1":
            raise RunnerError("CI worker must set C3T_CI_DISPOSABLE=1; never use the production Docker daemon")
        if not (len(args.commit) in (40, 64) and all(c in "0123456789abcdef" for c in args.commit)):
            raise RunnerError("Commit must be an exact lowercase git object SHA")
        root = Path("/srv/c3t")
        if (root / "runner" / "state.json").exists():
            raise RunnerError("Worker is not clean: existing runner state; provision a fresh disposable VM")
        source = args.repo.resolve()
        if source == root / "exercises":
            raise RunnerError("Source checkout must be separate from disposable /srv/c3t/exercises")
        destination = root / "exercises"
        if destination.exists():
            raise RunnerError("Worker exercise directory already exists; use a fresh VM")
        # The worker receives only the requested exercise source tree, never broker credentials.
        shutil.copytree(source, destination, symlinks=True)
        secret = Path("/etc/c3t/secret")
        secret.parent.mkdir(parents=True, exist_ok=True)
        secret.write_bytes(os.urandom(64).hex().encode())
        secret.chmod(0o600)
        runner = Runner(root)
        locked_images(destination, runner)
        definitions = sorted(destination.glob("exercises/*/exercise.yml")) or sorted(destination.glob("*/exercise.yml"))
        if args.exercise:
            definitions = [p for p in definitions if p.parent.name == args.exercise]
        if not definitions:
            raise RunnerError("No exercise manifests selected; refusing a vacuous CI success")
        references = set()
        for path in definitions:
            definition = validate_exercise(path)
            checks = check_exercise(runner, definition, path.parent)
            result["exercises"].append({"id": definition["id"], "status": "success", "checks": checks})
            if definition["target"]["profile"] in ("shared", "personal"):
                references.update(service["image"] for service in runner.services(definition, path.parent).values())
        result["images"] = []
        for reference in sorted(references):
            _, image_id = runner.docker("image", "inspect", "--format", "{{.Id}}", reference)
            image_id = image_id.strip()
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
                raise RunnerError("Docker returned an invalid image ID")
            result["images"].append({"reference": reference, "id": image_id})
        if references:
            archive = Path("/tmp/validated-images.tar")
            runner.docker("image", "save", "--output", archive, *sorted(references), timeout=600)
            result["image_archive_sha256"] = file_sha256(archive)
        result["status"] = "success"
    except Exception as exc:
        result["error"] = str(exc)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
