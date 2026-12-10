"""Authenticated host-network range runner; exercise definitions are trusted git content.

Container runtime access stays here. Cadet-controlled work and uploaded artifacts are
only read inside disposable, resource-limited checker containers, never executed here.
"""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from functools import wraps
import hashlib
import hmac
import http.server
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import threading
import time
from xml.sax.saxutils import escape

import yaml

LOG = logging.getLogger("c3t.runner")
UTC = dt.timezone.utc
NAME = re.compile(r"[a-z][a-z0-9_.-]{0,63}\Z")
EXERCISE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}\Z")
OUTPUT_LIMIT = 16384


# Root inside the workspace, on purpose, and nowhere near root on the host.
#
# A cyber team that cannot run tcpdump in its own lab works around the platform instead of
# with it, so a cadet gets passwordless sudo in their own container and on their own /24.
# What that costs is stated here rather than discovered later.
#
# Everything is dropped and this list added back. It is Docker's own default set, plus
# NET_ADMIN, SYS_PTRACE, SYS_NICE and IPC_LOCK. NET_ADMIN is there so a cadet can put an
# interface in promiscuous mode and configure their own network, which is the exercise;
# SYS_PTRACE so gdb and strace work, which a team doing binary exploitation needs; the
# other two because tools that set a priority or lock memory fail without them.
# Deliberately absent: SYS_ADMIN, SYS_MODULE, SYS_TIME. Those are not root in a container,
# they are root on this host.
#
# SETUID, SETGID and AUDIT_WRITE are not optional extras. sudo cannot change to root's gid
# without them and fails with "Operation not permitted" before it reaches the command.
#
# What still holds the line: the default seccomp and AppArmor profiles, the device cgroup,
# no Docker socket, and the host firewall, which decides where any of those packets may
# actually go. The root filesystem is writable, so a cadet can install a package; what
# keeps that from accumulating is that the container is rebuilt from the image every night
# and on `c3t reset`, and only the home directory survives. What no longer holds: no-new-privileges is off, because it is
# exactly what stops the setuid sudo in the image working, and that re-arms the other
# setuid binaries in the Kali image. The remaining gap is that this is root on a shared
# kernel with no user namespace; userns-remap is the fix and it is a daemon-wide change.
WORKSPACE_CAPS = tuple(
    arg for capability in (
        "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID",
        "SETPCAP", "NET_BIND_SERVICE", "NET_RAW", "NET_ADMIN", "SYS_CHROOT", "AUDIT_WRITE",
        "MKNOD", "SYS_PTRACE", "SETFCAP", "SYS_NICE", "IPC_LOCK",
    ) for arg in ("--cap-add", capability))


# The TUN device, so a cadet can bring up the Hack The Box VPN in their own workspace.
#
# HTB is half the asynchronous programme - every section has a box per window - and the
# firewall already lets a workspace reach the internet precisely so a cadet can get there.
# OpenVPN authenticated and then died on "Cannot open TUN/TAP dev /dev/net/tun", because the
# device node was never passed in. NET_ADMIN was already in WORKSPACE_CAPS; this was the only
# piece missing, and it adds no capability a workspace did not already hold. Approved by the
# platform owner on 22 OCT.
#
# What it does make easier is a full-tunnel VPN to anywhere, which routes a cadet's DNS
# around dnswatch. That was already possible over ssh -D or DNS-over-HTTPS, so the AI-platform
# record during an assessment has always been evidence rather than enforcement; it is a
# little more so now.
TUN_DEVICE = ("--device", "/dev/net/tun")


# ttyd inside each workspace, published on the control gateway as CONSOLE_BASE + index.
# deploy/host/firewall.py and deploy/app/web.py restate these by hand; the three processes
# share no import path.
CONSOLE_PORT = 7681
CONSOLE_BASE = 17000

# The desktop: websockify inside each workspace, published the same way as DESKTOP_BASE +
# index and restated by hand in the same two files, for the same reason.
DESKTOP_PORT = 6080
DESKTOP_BASE = 18000

# What one workspace may take. These were 768 MB, one CPU and 256 processes, which is a
# shell. A workspace is a desktop as well now, and the tools it exists for are a browser
# and two JVMs: Firefox with Burp beside it is past 1 GB before either does any work, and
# both count threads against the process limit. An empty desktop with one Firefox window
# measured 407 of them, so the limit is 2048: room for Burp and Ghidra beside it, and
# still a ceiling on a fork bomb. 512 MB of /dev/shm because a browser's processes talk
# through it and Docker's 64 MB default is where tabs go to crash.
#
# These are ceilings and not reservations. Twenty idle desktops measured 2.1 GB between
# them on this host, against 125 GB. If every account on the roster filled its ceiling at
# once the host would be short, and what would happen is that the largest process in the
# greediest workspace would be killed, inside that workspace.
WORKSPACE_LIMITS = ("--memory", "3g", "--cpus", "2", "--pids-limit", "2048", "--shm-size", "512m")


class RunnerError(Exception):
    """An actionable infrastructure error, never a cadet task failure."""


def state_locked(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return locked


def instance_locked(method):
    @wraps(method)
    def locked(self, key, *args, **kwargs):
        with self.operation("account:" + key.split(":", 1)[0]):
            with self.lock:
                instance = dict(self.state["instances"].get(key, {}))
            if not instance:
                return
            with self.operation(self.resource_key(instance)):
                return method(self, key, *args, **kwargs)
    return locked


def now():
    return dt.datetime.now(UTC)


# Postgres writes a two-digit offset ("...+00") and Python 3.10's fromisoformat only
# accepts +HH:MM. The runner image is 3.12, where this is moot, but these values arrive
# from the API having been through the database, and a parser that depends on which
# interpreter happens to host it is a trap for whoever runs the tests elsewhere.
OFFSET = re.compile(r"([+-])(\d{2})(:?)(\d{2})?$")


def timestamp(value):
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    match = OFFSET.search(text)
    if match and not match.group(3):
        sign, hours, _, minutes = match.groups()
        text = text[: match.start()] + f"{sign}{hours}:{minutes or '00'}"
    # It also drops trailing zeros from the seconds, and 3.10 takes three digits or six.
    text = re.sub(r"\.(\d+)", lambda found: "." + (found.group(1) + "000000")[:6], text, count=1)
    result = dt.datetime.fromisoformat(text)
    if result.tzinfo is None:
        raise RunnerError("Timestamp must include a UTC offset")
    return result.astimezone(UTC)


def safe_path(root, relative, *, exists=True):
    """Reject absolute paths, traversal and symlink escapes in trusted manifests."""
    relative = str(relative)
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or ".." in path.parts or "\\" in relative:
        raise RunnerError("Expected a relative path without traversal")
    root = Path(root).resolve()
    result = (root / relative).resolve()
    if not result.is_relative_to(root) or result == root:
        raise RunnerError("Path escapes its allowed directory")
    if exists and not result.is_file():
        raise RunnerError(f"Required file missing: {relative}")
    return result


def flag_for(secret, user, exercise, task):
    digest = hmac.new(secret, f"{user}:{exercise}:{task}".encode(), hashlib.sha256).hexdigest()
    return f"flag{{c3t_{digest[:16]}}}"


def file_sha256(path):
    """Streaming digest compatible with Ubuntu 22.04's Python 3.10."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def memory_mib(value):
    match = re.fullmatch(r"([0-9]+)([kKmMgG]?)", str(value))
    if not match:
        raise RunnerError("Memory limit must be an integer byte count or k/m/g value")
    amount = int(match[1]) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[match[2].lower()] / 1024 ** 2
    if not 64 <= amount <= 4096:
        raise RunnerError("Target memory must be between 64 MiB and 4 GiB per service")
    return amount


def run(args, *, timeout=60, input_data=None, check=True):
    """Bound both wall time and retained output, draining noisy children continuously."""
    proc = subprocess.Popen([str(a) for a in args], stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    result = bytearray()
    truncated = [False]

    def drain():
        try:
            while chunk := proc.stdout.read(4096):
                remaining = OUTPUT_LIMIT - len(result)
                result.extend(chunk[:max(remaining, 0)])
                if len(chunk) > remaining:
                    truncated[0] = True
        finally:
            proc.stdout.close()

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        if input_data is not None:
            try:
                proc.stdin.write(input_data if isinstance(input_data, bytes) else input_data.encode())
                proc.stdin.close()
            except BrokenPipeError:
                pass
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.wait()
        raise RunnerError(f"Command exceeded {timeout} seconds") from exc
    finally:
        reader.join(timeout=2)
    output = result.decode("utf-8", errors="replace")
    if truncated[0]:
        output += "\n[output truncated at 16384 bytes]"
    if check and proc.returncode:
        raise RunnerError(f"{args[0]} failed ({proc.returncode}): {output.strip()}")
    return proc.returncode, output


def atomic_json(path, value):
    tmp = path.with_suffix(".new")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(tmp, 0o600)
    # Windows file indexers can briefly hold the destination during local concurrency
    # tests. Linux errors still fail immediately; do not hide real persistence failures.
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if os.name != 'nt' or attempt == 5:
                raise
            time.sleep(0.02 * (2 ** attempt))


def validate_exercise(path):
    """Read-only preflight shared by deployment and the isolated CI worker."""
    path = Path(path)
    if path.is_dir():
        path = path / "exercise.yml"
    exercise = yaml.safe_load(path.read_text())
    if not isinstance(exercise, dict) or not EXERCISE.fullmatch(str(exercise.get("id", ""))):
        raise RunnerError("Exercise needs a valid id")
    for field in ("title", "lesson", "date", "opens", "closes", "tasks", "target"):
        if not exercise.get(field):
            raise RunnerError(f"Exercise is missing {field}")
    if timestamp(exercise["opens"]) >= timestamp(exercise["closes"]):
        raise RunnerError("Exercise must open before it closes")
    profile = exercise["target"].get("profile")
    if profile not in ("none", "shared", "personal", "vm"):
        raise RunnerError("Invalid target profile")
    ids = set()
    for task in exercise["tasks"]:
        if not isinstance(task.get("id"), int) or task["id"] < 1 or task["id"] in ids:
            raise RunnerError("Task IDs must be unique positive integers")
        ids.add(task["id"])
        if task.get("tier") not in ("all", "gold+", "grey+", "black", "stretch") or not task.get("text"):
            raise RunnerError("Every task needs text and a valid tier")
        if task.get("verify") not in ("flag", "answer", "script", "artifact", "manual"):
            raise RunnerError("Unknown verification type")
        if task.get("verify") == "answer" and not task.get("answers"):
            raise RunnerError("An answered task has to say what it accepts")
        if task.get("verify") == "script" and not task.get("check"):
            raise RunnerError("Script tasks require a checker")
        if task.get("check"):
            safe_path(path.parent, task["check"])
        if task.get("verify") == "flag":
            if profile in ("shared", "vm"):
                raise RunnerError("Shared and VM targets require script/artifact/manual verification; per-cadet flags need personal/none")
            location = task.get("flag_location", "")
            if not location.startswith("/") or ".." in PurePosixPath(location).parts:
                raise RunnerError("Flag task needs an absolute flag_location")
            if profile == "none" and not location.startswith("/home/cadet/"):
                raise RunnerError("Workspace flag_location must be under /home/cadet")
    if profile in ("personal", "shared"):
        Runner.services(None, exercise, path.parent)
    if exercise['target'].get('lab') not in (None, 'ad'):
        raise RunnerError('Only the explicitly provisioned AD lab is a supported existing target')
    if profile == "vm" and not exercise["target"].get("golden") and exercise['target'].get('lab') != 'ad':
        raise RunnerError("VM target must name an operator-supplied golden image")
    if exercise.get("network", {}).get("attack_from") not in (None, "black", "gold", "grey", "red"):
        raise RunnerError("network.attack_from must name one section")
    return exercise


class Runner:
    def __init__(self, root=None, command=run):
        self.root = Path(root or os.environ.get("C3T_DATA", "/srv/c3t"))
        self.command = command
        self.lock = threading.RLock()
        self.operation_locks = {}
        self.state_dir = self.root / "runner"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "state.json"
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {
            "accounts": {}, "instances": {}, "shared": {}}
        self.workspace_image = os.environ.get("C3T_WORKSPACE_IMAGE", "c3t-workspace:local")
        self._image_identity = None
        self.verifier_image = os.environ.get("C3T_VERIFIER_IMAGE", self.workspace_image)
        self.secret_file = Path(os.environ.get("C3T_SECRET_FILE", "/etc/c3t/secret"))
        self.max_instances = int(os.environ.get("C3T_MAX_INSTANCES", "50"))

    @state_locked
    def save(self):
        atomic_json(self.state_file, self.state)

    def operation(self, key):
        with self.lock:
            return self.operation_locks.setdefault(key, threading.RLock())

    def account_key(self, request):
        return "account:" + str(request.get("user", request.get("uid", "")))

    @staticmethod
    def resource_key(instance):
        if instance["profile"] == "shared":
            return "shared-targets"  # Protect shared address allocation and reference counts.
        if instance["profile"] == "vm":
            owner = instance["section"] if instance.get("scope") == "section" else instance["index"]
            return f"vm:{owner}"  # One in-flight domain per stable personal/section slot.
        return f"personal:{instance.get('user', instance.get('index'))}"

    @contextmanager
    def lifecycle(self, request):
        with self.operation(self.account_key(request)):
            exercise, _ = self.manifest(request.get("exercise", request.get("exercise_id")))
            with self.lock:
                prior = self.state["accounts"].get(request.get("user", request.get("uid")), {})
            info = {"profile": exercise["target"]["profile"], "scope": exercise["target"].get("scope"),
                    "section": request.get("section", prior.get("section")), "index": request.get("index", prior.get("index")),
                    "user": request.get("user", request.get("uid"))}
            with self.operation(self.resource_key(info)):
                yield

    @state_locked
    def snapshot(self):
        return [(key, dict(value)) for key, value in self.state["instances"].items()]

    @state_locked
    def record(self, instance, **changes):
        instance.update(changes)
        self.save()

    def call(self, *args, **kwargs):
        return self.command(list(args), **kwargs)

    def docker(self, *args, **kwargs):
        return self.call("docker", *args, **kwargs)

    def image_identity(self):
        """The workspace image's own passwd, group and shadow, read once and kept.

        One throwaway container the first time a workspace is created after the runner
        starts, then cached. Reading them out of the image is the only way to get them:
        nothing on the host can see inside it without running it.
        """
        if self._image_identity is None:
            identity = {}
            for name in ("passwd", "group", "shadow"):
                code, text = self.docker("run", "--rm", "--network", "none", "--entrypoint",
                                         "cat", self.workspace_image, f"/etc/{name}", check=False)
                identity[name] = text if code == 0 and text else ""
                if identity[name] and not identity[name].endswith("\n"):
                    identity[name] += "\n"
            self._image_identity = identity
        return self._image_identity

    def container_ready(self, name, *, wait=False):
        deadline = time.monotonic() + (30 if wait else 0)
        while True:
            code, output = self.docker("inspect", "--format", "{{json .State}}", name, check=False)
            if code:
                return False
            state = json.loads(output)
            if not state.get("Running"):
                return False
            health = state.get("Health", {}).get("Status")
            if health in (None, "healthy"):
                return True
            if not wait or health == "unhealthy" or time.monotonic() >= deadline:
                return False
            time.sleep(0.5)

    def remove_container(self, name, *, volumes=False):
        # A failed inspect could mean the daemon is unavailable, not that the
        # container disappeared. Require a successful daemon query before dropping
        # ownership state, so a transient outage cannot create untracked orphans.
        _, names = self.docker("ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}")
        if name in names.splitlines():
            self.docker("rm", "-f", *( ["-v"] if volumes else []), name)

    @state_locked
    def identity(self, request):
        user = request.get("user") or request.get("uid")
        unix_uid = request.get("unix_uid", request.get("uid") if request.get("user") else None)
        unix_gid = request.get("unix_gid", request.get("gid", unix_uid))
        index = request.get("index")
        if not isinstance(user, str) or not NAME.fullmatch(user):
            raise RunnerError("Invalid account name")
        if not isinstance(unix_uid, int) or not 1000 <= unix_uid <= 60000:
            raise RunnerError("A non-root host unix_uid is required")
        if not isinstance(unix_gid, int) or not 1000 <= unix_gid <= 60000:
            raise RunnerError("A non-root host unix_gid is required")
        demo_index = int(os.environ.get("C3T_DEMO_INDEX", "26"))
        max_index = int(os.environ.get("C3T_MAX_INDEX", "46"))
        if not isinstance(index, int) or not 1 <= index <= max_index:
            raise RunnerError("Account needs a permanent roster index")
        if 21 <= index <= 25 and not user.startswith("visitor"):
            raise RunnerError("Indices 21-25 are the reserved visitor slots")
        if (index == demo_index) != (user == "demo"):
            raise RunnerError("Only demo may use the configured demo index")
        for account, prior in self.state["accounts"].items():
            if account != user and (prior["index"] == index or prior["unix_uid"] == unix_uid):
                raise RunnerError("Roster indices and host UIDs cannot be reassigned")
        prior = self.state["accounts"].get(user)
        if prior and (prior["index"], prior["unix_uid"]) != (index, unix_uid):
            raise RunnerError("Existing account index and host UID are permanent")
        if prior and not prior.get("active", True) and request.get("active") is not True:
            raise RunnerError("Account is disabled; sync the roster before restoring access")
        info = {"user": user, "index": index, "unix_uid": unix_uid, "unix_gid": unix_gid,
                "section": request.get("section", prior.get("section") if prior else "red"), "active": True}
        if info["section"] not in ("black", "gold", "grey", "red", "staff"):
            raise RunnerError("Unknown section")
        self.state["accounts"][user] = info
        self.save()
        return info

    def manifest(self, value):
        exercise_id = value.get("id") if isinstance(value, dict) else value
        if not isinstance(exercise_id, str) or not EXERCISE.fullmatch(exercise_id):
            raise RunnerError("Invalid exercise ID")
        roots = [self.root / "exercises" / "exercises", self.root / "exercises"]
        for root in roots:
            candidate = root / exercise_id / "exercise.yml"
            if candidate.is_file():
                path = safe_path(root, f"{exercise_id}/exercise.yml")
                definition = validate_exercise(path)
                if not isinstance(definition, dict) or definition.get("id") != exercise_id:
                    raise RunnerError("Exercise manifest ID does not match directory")
                if definition.get("target", {}).get("profile") not in ("none", "personal", "shared", "vm"):
                    raise RunnerError("Unknown target profile")
                return definition, path.parent
        raise RunnerError(f"Exercise {exercise_id} is not deployed")

    @state_locked
    def capacity(self, *, instances=True):
        """Refuse work the host cannot carry.

        `instances` is off for workspace creation. The ceiling counts running exercise
        targets, and a workspace is not one: applying it there meant a range full of targets
        stopped cadets logging in at all, since sshd force-shells them through here. They
        could not even read the message telling them to ask for a reap, because reading it
        needs the shell it was denying. The disk floor still applies to both, because a new
        container's writable layer is allocated either way.
        """
        usage = shutil.disk_usage(self.root)
        if usage.free / usage.total < 0.15:
            owner = os.environ.get("C3T_OWNER", "the platform owner")
            raise RunnerError(f"Range storage below 15% free; contact {owner}. No instance started.")
        if instances and len(self.state["instances"]) >= self.max_instances:
            raise RunnerError("Range instance capacity reached; ask the platform owner to reap expired instances")

    @state_locked
    def reserve_resources(self, instance, memory, cpus):
        memory_total, cpu_total = memory, cpus
        counted = set()
        for other in self.state["instances"].values():
            if other is instance:
                continue
            resource_id = other.get("domain") or other.get("primary_container") or other["instance_id"]
            if resource_id in counted:
                continue
            counted.add(resource_id)
            memory_total += other.get("memory_mib", 0)
            cpu_total += other.get("cpus", 0)
        if memory_total > int(os.environ.get("C3T_MAX_TARGET_MEMORY_MIB", "32768")) or cpu_total > float(os.environ.get("C3T_MAX_TARGET_CPUS", "32")):
            raise RunnerError("Target RAM/CPU capacity reached; ask the platform owner to free expired instances")
        instance.update(memory_mib=memory, cpus=cpus)
        self.save()

    def network(self, name, subnet, bridge):
        code, output = self.docker("network", "inspect", name, check=False)
        if code:
            self.docker("network", "create", "--driver", "bridge", "--subnet", subnet,
                        "--opt", f"com.docker.network.bridge.name={bridge}",
                        "--opt", "com.docker.network.bridge.enable_ip_masquerade=false",
                        "--ipv6=false", "--label", "c3t.managed=true", name)
        else:
            network = json.loads(output)[0]
            actual = [item.get("Subnet") for item in network.get("IPAM", {}).get("Config", [])]
            if subnet not in actual or network.get("Options", {}).get("com.docker.network.bridge.name") != bridge:
                raise RunnerError(f"Existing network {name} has unexpected allocation; operator intervention required")

    def workspace(self, request):
        with self.operation(self.account_key(request)):
            info = self.identity(request)
            user, index = info["user"], info["index"]
            home = self.root / "workspaces" / user
            if home.is_symlink():
                raise RunnerError("Workspace home must not be a symlink")
            home.mkdir(parents=True, exist_ok=True)
            os.chown(home, info["unix_uid"], info["unix_gid"])
            os.chmod(home, 0o700)
            credential_dir = self.state_dir / "accounts" / user
            credential_dir.mkdir(parents=True, exist_ok=True)
            token_path = credential_dir / "token"
            if request.get("token") is not None:
                token_path.write_text(str(request["token"]), encoding="utf-8")
                os.chmod(token_path, 0o400)
                os.chown(token_path, info["unix_uid"], info["unix_gid"])
            elif not token_path.exists():
                token_path.touch(mode=0o400)
                os.chown(token_path, info["unix_uid"], info["unix_gid"])
            # The image's own account files with the cadet appended, not a two-line file
            # replacing them. Substituting root and the cadet alone deleted every system
            # account the image relies on, and tools that drop privileges then fail on a
            # name that no longer resolves: tcpdump refuses to start at all with "Couldn't
            # find user 'tcpdump'". Those accounts are nologin system users and are not
            # sensitive; what the mount is for is making the cadet resolve, not hiding them.
            base = self.image_identity()

            def account_file(name, body, mode):
                # Rewritten on every workspace creation, and the runner is not root, so the
                # read-only mode it leaves behind has to come off first. Without this the
                # second creation for an account - every `c3t reset`, every roster change -
                # failed with EPERM on its own file.
                path = credential_dir / name
                if path.exists():
                    os.chmod(path, 0o600)
                path.write_text(body)
                os.chmod(path, mode)
                return path

            passwd = account_file(
                "passwd", base["passwd"] +
                f"{user}:x:{info['unix_uid']}:{info['unix_gid']}:{user}:/home/cadet:/bin/bash\n", 0o444)
            group = account_file("group", base["group"] + f"{user}:x:{info['unix_gid']}:\n", 0o444)
            # sudo runs PAM account management, and pam_unix refuses an account with no
            # shadow entry: "account validation failure, is your account locked?". A single
            # asterisk is a password that can never match, which is what we want - the cadet
            # authenticates with their SSH key and never types a password anywhere.
            shadow = account_file("shadow", base["shadow"] + f"{user}:*:20000:0:99999:7:::\n", 0o400)
            network = f"c3t-u{index}"
            name = f"c3t-ws-{user}"
            (self.root / "materials").mkdir(parents=True, exist_ok=True)
            self.network(network, f"172.24.{index}.0/24", network)
            code, _ = self.docker("inspect", name, check=False)
            if code:
                self.capacity(instances=False)
                arguments = ("run", "-d", "--name", name, "--hostname", f"ws-{user}",
                    "--label", "c3t.managed=true", "--label", "c3t.kind=workspace",
                    "--label", f"c3t.user={user}", "--network", network, "--ip", f"172.24.{index}.10",
                    # A public resolver, because the gateway this used to point at is the
                    # host and the host firewall drops everything a cadet network sends it.
                    # Nothing resolved, so nothing worked by name. Exercise targets keep
                    # pointing at the gateway: they have no egress and must not gain one.
                    "--dns", os.environ.get("C3T_WORKSPACE_DNS", "1.1.1.1"),
                    "--user", f"{info['unix_uid']}:{info['unix_gid']}",
                    "--cap-drop", "ALL", *WORKSPACE_CAPS, *TUN_DEVICE,
                    # The browser console, reachable only from the control bridge.
                    #
                    # c3t-control is an internal network and c3t-publish is ingress-only, so
                    # the edge has no route into a workspace and deliberately never will.
                    # Publishing ttyd on the control gateway instead gives the edge one
                    # address it can already reach, and the packet still lands on this
                    # container's port 7681 and still passes the C3T-FORWARD rule that says
                    # only the edge may open it. It is bound to 172.21.0.1 and not 0.0.0.0:
                    # nothing on the cadet networks and nothing off this host can see it.
                    "--publish", f"172.21.0.1:{CONSOLE_BASE + index}:{CONSOLE_PORT}",
                    # The desktop, by the same route and under the same rule.
                    "--publish", f"172.21.0.1:{DESKTOP_BASE + index}:{DESKTOP_PORT}",
                    *WORKSPACE_LIMITS,
                    # Writable, because a machine you have root on and cannot install a
                    # package on is not a machine anybody recognises. The container is the
                    # ephemeral half of this pair: it is rebuilt by `c3t reset` and by any
                    # roster change, and everything a cadet means to keep lives in the home
                    # directory, which is a bind mount and survives all of it.
                    #
                    # The cost is that a container's writable layer lives in /var/lib/docker
                    # as root and is therefore outside the cadet's disk quota, which only
                    # covers their home. One cadet can fill this host from inside their own
                    # workspace. overlay2 on ext4 cannot take a per-container size limit, so
                    # what stands between here and that is the 15% free floor that refuses
                    # new instances, the monitor timer, and reset.
                    # exec, said out loud. Docker mounts a --tmpfs noexec unless told not to,
                    # so for a semester `gcc exploit.c -o /tmp/x && /tmp/x` answered
                    # "Permission denied" on a machine whose whole purpose is that line. It
                    # was never a boundary: the cadet is root here and can run a file from
                    # their home or anywhere else. 512 MB because a desktop's tools unpack
                    # themselves into /tmp; it counts against the workspace's memory.
                    "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m",
                    "--env", "HOME=/home/cadet", "--env", f"USER={user}",
                    # The range's clock, not UTC. Every time a cadet is given is local -
                    # 1630, 1715, "closes at 1820" - and the desktop's clock and `date` in
                    # their shell said five hours later than the wall did.
                    "--env", f"TZ={os.environ.get('C3T_TIMEZONE', 'America/New_York')}",
                    "--env", f"C3T_API_URL={os.environ.get('C3T_API_URL', 'http://172.21.0.10:8000')}",
                    "--env", "C3T_TOKEN_FILE=/run/c3t/token",
                    "--volume", f"{home}:/home/cadet:rw", "--volume", f"{token_path}:/run/c3t/token:ro",
                    "--volume", f"{self.root / 'materials'}:/range:ro",
                    "--volume", f"{passwd}:/etc/passwd:ro", "--volume", f"{group}:/etc/group:ro",
                    "--volume", f"{shadow}:/etc/shadow:ro",
                    "--log-opt", "max-size=5m", "--log-opt", "max-file=2", self.workspace_image)
                # The daemon resolves --device on the host, and this container cannot see the
                # host's /dev, so whether the node exists is only learned by asking. A host
                # without it - a kernel built without CONFIG_TUN, or a rebuild onto a box that
                # never loaded the module - would otherwise refuse every login on the range
                # to protect a VPN. Retry without the device, and say so.
                code, output = self.docker(*arguments, check=False)
                if code and TUN_DEVICE[1] in (output or ""):
                    LOG.warning("%s: host has no %s; workspace created without VPN support",
                                name, TUN_DEVICE[1])
                    self.docker("rm", "-f", name, check=False)
                    self.docker(*[part for part in arguments if part not in TUN_DEVICE])
                elif code:
                    raise RunnerError(f"docker failed ({code}): {(output or '').strip()}")
            else:
                self.docker("start", name)
            self.console(name, info, index)
            self.desktop(name, info, index)
            return {"workspace": name, "container": name, "user": user, "ip": f"172.24.{index}.10"}

    def console(self, name, info, index):
        """Serve this cadet's own shell over a websocket, for the browser console.

        ttyd runs inside the workspace as the cadet, not as root, so the console is exactly
        the shell they already get over SSH and grants nothing extra. It binds the
        workspace's own address: the only thing allowed to reach port 7681 is the edge, by
        one firewall rule per index, and the exercise target on the same /24 is explicitly
        dropped - a target a cadet is attacking must never be able to reach back into their
        shell. Idempotent, because a restarted workspace comes back through this path.
        """
        running, _ = self.docker("exec", name, "pgrep", "-x", "ttyd", check=False)
        if running == 0:
            return
        code, output = self.docker(
            "exec", "-d", "--user", f"{info['unix_uid']}:{info['unix_gid']}",
            "--env", "HOME=/home/cadet", "--workdir", "/home/cadet", name,
            "ttyd", "--port", str(CONSOLE_PORT), "--interface", f"172.24.{index}.10",
            "--writable", "--max-clients", "4",
            # A websocket from any page other than the range's own is refused. The session
            # cookie is SameSite=Strict, which already keeps it off such a request; this is
            # the same door locked from the inside.
            "--check-origin",
            # The page it is framed in, not ttyd's own grey: one surface, not a box in a box.
            # No "leave site?" prompt either. The shell is a view of a workspace that keeps
            # running, so closing the tab loses nothing and should not ask.
            "-t", "fontSize=14", "-t", "disableLeaveAlert=true",
            "-t", 'theme={"background":"#0d0e0f","foreground":"#e8e6e1","cursor":"#BF9A6A",'
                  '"selectionBackground":"#3a4046"}',
            "bash", "--login",
            check=False)
        if code:
            # A workspace without a console is still a workspace: SSH is unaffected, so this
            # must never be the reason a login fails.
            LOG.warning("%s: browser console unavailable: %s", name, (output or "").strip()[:200])

    def desktop(self, name, info, index):
        """Start this cadet's desktop and the websocket the browser reaches it through.

        As the cadet and never as root, like the console, so the desktop is a second view
        of the account they already have. The image's c3t-desktop keeps the X server, the
        session and the bridge running and holds a lock while it does, so calling this on
        every login starts one desktop and then does nothing.

        A workspace built from an image that predates the desktop has no c3t-desktop. That
        workspace still has its shell, so it is logged and is never the reason a login
        fails.
        """
        code, output = self.docker(
            "exec", "-d", "--user", f"{info['unix_uid']}:{info['unix_gid']}",
            "--env", "HOME=/home/cadet", "--env", f"USER={info['user']}",
            "--workdir", "/home/cadet", name,
            "c3t-desktop", f"172.24.{index}.10", str(DESKTOP_PORT),
            check=False)
        if code:
            LOG.warning("%s: desktop unavailable: %s", name, (output or "").strip()[:200])

    def services(self, exercise, folder):
        target = exercise["target"]
        if target.get("image"):
            services = {"target": {"image": target["image"]}}
        else:
            path = safe_path(folder, target.get("compose", "targets/docker-compose.yml"))
            compose = yaml.safe_load(path.read_text())
            if not isinstance(compose, dict) or set(compose) - {"services", "name", "version"}:
                raise RunnerError("Target compose permits services only; runner owns volumes and networks")
            services = compose.get("services")
        if not isinstance(services, dict) or not 1 <= len(services) <= 8:
            raise RunnerError("Define between one and eight target services")
        allowed = {"image", "command", "entrypoint", "environment", "hostname", "working_dir", "user",
                   "read_only", "mem_limit", "cpus", "depends_on", "build", "expose", "volumes"}
        for name, service in services.items():
            if not NAME.fullmatch(name) or not isinstance(service, dict) or set(service) - allowed:
                raise RunnerError(f"Unsupported target compose service or option: {name}")
            if not service.get("image") or "${" in str(service):
                raise RunnerError("Every target service requires a staged image and no variable substitution")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@-]{0,255}", str(service["image"])):
                raise RunnerError("Invalid image reference")
            if not service["image"].startswith("c3t-exercise/") and not re.fullmatch(r".+@sha256:[0-9a-f]{64}", service["image"]):
                raise RunnerError("Target images must use c3t-exercise/ names or immutable digest references")
            if service.get("build") and not service["image"].startswith("c3t-exercise/"):
                raise RunnerError("Built target images must use c3t-exercise/ names")
            memory_mib(service.get("mem_limit", "512m"))
            if not 0.1 <= float(service.get("cpus", 1)) <= 4:
                raise RunnerError("Target CPU limit must be between 0.1 and 4")
            for field in ("command", "entrypoint"):
                if field in service and (not isinstance(service[field], list) or not all(isinstance(v, str) for v in service[field])):
                    raise RunnerError(f"{field} must be a YAML argument list")
            if service.get("entrypoint") and len(service["entrypoint"]) != 1:
                raise RunnerError("entrypoint must contain one executable; place arguments in command")
        return services

    def expires(self, exercise):
        minutes = int(exercise["target"].get("ttl_minutes", 130))
        if not 1 <= minutes <= 1440:
            raise RunnerError("ttl_minutes must be between 1 and 1440")
        close = timestamp(exercise["closes"])
        if close <= now():
            raise RunnerError("Exercise is closed")
        return min(now() + dt.timedelta(minutes=minutes), close).isoformat()

    def start(self, request):
        with self.lifecycle(request):
            info = self.identity(request)
            exercise, folder = self.manifest(request.get("exercise", request.get("exercise_id")))
            user, eid = info["user"], exercise["id"]
            key = f"{user}:{eid}"
            prior = self.state["instances"].get(key)
            if prior and timestamp(prior["expires_at"]) > now():
                if all(self.container_ready(name) for name in prior.get("containers", [])):
                    return prior
            if prior:
                self.destroy(key)
            self.capacity()
            expires_at = self.expires(exercise)
            workspace = self.workspace(request)["workspace"]
            profile = exercise["target"]["profile"]
            if profile == "personal" and any(i["user"] == user and i["profile"] == "personal" for _, i in self.snapshot()):
                raise RunnerError("One personal target per account can run at a time; stop the other exercise first")
            short = hashlib.sha256(eid.encode()).hexdigest()[:12]
            instance = {"instance_id": f"{user}-{short}", "user": user, "exercise_id": eid,
                        "profile": profile, "expires_at": expires_at, "workspace": workspace,
                        "scope": exercise["target"].get("scope"),
                        "index": info["index"], "section": info["section"], "containers": [], "target_ip": None,
                        "attack_from": exercise.get("network", {}).get("attack_from")}
            with self.lock:
                self.capacity()  # Recheck after parallel workspace starts before reserving an instance slot.
                self.state["instances"][key] = instance
                self.save()  # Journal ownership before creating resources; reaper can recover partial starts.
            try:
                if profile in ("personal", "shared"):
                    self.start_containers(instance, exercise, folder)
                elif profile == "vm":
                    self.start_vm(instance, exercise, folder)
                self.mount_files(instance, exercise, folder)
                self.plant_flags(instance, exercise)
                self.record(instance, target=instance["target_ip"])
                self.firewall()
                return dict(instance)
            except Exception:
                LOG.exception("Start failed for %s; removing partial instance", key)
                self.destroy(key)
                raise

    def start_containers(self, instance, exercise, folder):
        shared = instance["profile"] == "shared"
        eid = exercise["id"]
        if shared and eid in self.state["shared"]:
            if not all(self.container_ready(name) for name in self.state["shared"][eid]["containers"]):
                raise RunnerError("Shared target is unavailable; ask an administrator to teardown and redeploy it")
            self.record(instance, **self.state["shared"][eid])
            return
        services = self.services(exercise, folder)
        self.reserve_resources(instance, sum(memory_mib(s.get("mem_limit", "512m")) for s in services.values()),
                               sum(float(s.get("cpus", 1)) for s in services.values()))
        if shared:
            self.network("c3t-shared", "172.23.0.0/24", "c3t-shared")
            occupied = {int(ip.split(".")[-1]) for value in self.state["shared"].values() for ip in value["target_ips"]}
            choices = [n for n in range(20, 240, 8) if not any(n + j in occupied for j in range(len(services)))]
            if not choices:
                raise RunnerError("Shared target address capacity reached")
            subnet, offset, network = "172.23.0", choices[0], "c3t-shared"
        else:
            subnet, offset, network = f"172.24.{instance['index']}", 20, f"c3t-u{instance['index']}"
        ips = {name: f"{subnet}.{offset + n}" for n, name in enumerate(services)}
        names = []
        for service_name, service in services.items():
            name = f"c3t-target-{hashlib.sha256(eid.encode()).hexdigest()[:12]}-{('shared' if shared else instance['index'])}-{service_name}"
            names.append(name)
            self.record(instance, containers=list(names))
            args = ["run", "-d", "--name", name, "--hostname", service.get("hostname", service_name),
                    "--label", "c3t.managed=true", "--label", "c3t.kind=target", "--label", f"c3t.exercise={eid}",
                    "--network", network, "--ip", ips[service_name], "--dns", f"{subnet}.1",
                    "--cap-drop", "NET_RAW",
                    "--memory", str(service.get("mem_limit", "512m")), "--cpus", str(service.get("cpus", "1")),
                    "--pids-limit", "256", "--log-opt", "max-size=5m", "--log-opt", "max-file=2"]
            for peer, ip in ips.items():
                args += ["--add-host", f"{peer}:{ip}"]
            for field, switch in (("user", "--user"), ("working_dir", "--workdir")):
                if service.get(field):
                    args += [switch, str(service[field])]
            if service.get("read_only"):
                args += ["--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m"]
            env = service.get("environment", {})
            if isinstance(env, list):
                env = dict(v.split("=", 1) for v in env if "=" in v)
            for k, v in env.items():
                args += ["--env", f"{k}={v}"]
            for volume in service.get("volumes", []):
                if not isinstance(volume, str) or len(volume.split(":")) != 3:
                    raise RunnerError("Target mounts must be exercise-relative source:/absolute/destination:ro")
                source, destination, mode = volume.split(":")
                if mode != "ro" or not destination.startswith("/") or "," in destination:
                    raise RunnerError("Only read-only exercise files may be target mounts")
                source_path = safe_path(folder, source)
                args += ["--volume", f"{source_path}:{destination}:ro"]
            if service.get("entrypoint"):
                args += ["--entrypoint", service["entrypoint"][0]]
            args += [service["image"], *service.get("command", [])]
            self.docker(*args)
            if not self.container_ready(name, wait=True):
                raise RunnerError(f"Target {service_name} exited or failed its image healthcheck")
        hostname = exercise["target"].get("hostname", next(iter(services)))
        if hostname not in ips:
            raise RunnerError("target.hostname must name a compose service")
        self.record(instance, target_ip=ips[hostname], target_ips=list(ips.values()), containers=names,
                    primary_container=names[list(services).index(hostname)])
        if shared:
            with self.lock:
                self.state["shared"][eid] = {k: instance[k] for k in ("target_ip", "target_ips", "containers", "primary_container", "memory_mib", "cpus")}
                self.save()

    def mount_files(self, instance, exercise, folder):
        # Only staged teaching inputs are mounted: checker/solution sources stay private.
        if (folder / "files").exists() or exercise.get("files"):
            link = f"/home/cadet/exercises/{exercise['id']}"
            self.docker("exec", "--user", str(self.state['accounts'][instance['user']]['unix_uid']),
                        instance["workspace"], "sh", "-c", 'mkdir -p /home/cadet/exercises; ln -sfn -- "$1" "$2"',
                        "sh", f"/range/{exercise['id']}/files", link)

    def stage(self, request):
        with self.operation("stage:" + str(request.get("exercise", request.get("exercise_id")))):
            exercise, folder = self.manifest(request.get("exercise", request.get("exercise_id")))
            source = folder / "files"
            destination = self.root / "materials" / exercise["id"] / "files"
            if source.exists():
                for file in source.rglob("*"):
                    if file.is_symlink():
                        raise RunnerError("Exercise files cannot contain symlinks; declare shared artifact inputs explicitly")
                destination.mkdir(parents=True, exist_ok=True)
                # One copy per exercise, zero per-cadet copies. No hardlinks to mutable git
                # files: a later git checkout must not silently change already staged inputs.
                shutil.copytree(source, destination, dirs_exist_ok=True)
            for item in exercise.get("files", []):
                if not isinstance(item, dict) or not {"path", "sha256", "name"} <= set(item):
                    raise RunnerError("Shared file inputs need path, sha256 and name")
                shared = safe_path(self.root / "artifacts", item["path"])
                if file_sha256(shared) != item["sha256"]:
                    raise RunnerError("Shared input digest mismatch")
                destination.mkdir(parents=True, exist_ok=True)
                output = safe_path(destination, item["name"], exists=False)
                output.parent.mkdir(parents=True, exist_ok=True)
                if output.exists():
                    output.unlink()
                os.link(shared, output)  # Immutable artifact store and materials use same filesystem.
            self.open_to_cadets(destination)
            return {"staged": exercise["id"], "materials": str(destination)}

    def open_to_cadets(self, destination):
        """Make staged inputs readable by the account they are staged for.

        A workspace runs as the cadet and mounts the materials tree at /range. The tree was
        created 0750 root by the installer, so the first lab that ever shipped a file found
        that no cadet could list the directory it was in: `ls ~/exercises/<lab>/` answered
        "Permission denied" for everybody. Nothing had staged a file before, so nothing had
        noticed. Whatever is under here is evidence written for cadets to read, so it is
        opened to them here, where it is staged, rather than left to whoever made the
        directory to have guessed right.

        Read and traverse only. A file keeps its execute bit if it had one and never gains
        a write bit, and the mount is read-only on top of that.
        """
        materials = self.root / "materials"
        for folder in (materials, destination.parent, destination):
            if folder.is_dir() and not folder.is_symlink():
                os.chmod(folder, 0o755)
        if not destination.is_dir():
            return
        for path in destination.rglob("*"):
            if path.is_symlink():
                continue
            if path.is_dir():
                os.chmod(path, 0o755)
            elif path.is_file():
                os.chmod(path, 0o755 if path.stat().st_mode & 0o100 else 0o644)

    def plant_flags(self, instance, exercise):
        flags = [t for t in exercise.get("tasks", []) if t.get("verify") == "flag"]
        if not flags:
            return
        if instance["profile"] in ("shared", "vm"):
            raise RunnerError("Per-cadet flag planting needs profile personal or none; use scripts/artifacts for shared/VM targets")
        secret = self.secret_file.read_bytes().strip()
        if len(secret) < 32:
            raise RunnerError("Server HMAC secret must contain at least 32 bytes")
        for task in flags:
            location = task.get("flag_location", "")
            if not location.startswith("/") or ".." in PurePosixPath(location).parts or "\n" in location:
                raise RunnerError("flag_location must be an absolute target path without traversal")
            container = instance.get("primary_container", instance["workspace"])
            user = "0" if instance["profile"] == "personal" else str(self.state["accounts"][instance["user"]]["unix_uid"])
            if instance["profile"] == "none" and not location.startswith("/home/cadet/"):
                raise RunnerError("Workspace flags must be planted under /home/cadet/")
            self.docker("exec", "-i", "--user", user, container, "sh", "-c",
                        'mkdir -p -- "$(dirname -- "$1")" && umask 022 && cat > "$1"', "sh", location,
                        input_data=flag_for(secret, instance["user"], exercise["id"], task["id"]) + "\n")

    def start_vm(self, instance, exercise, folder):
        if exercise['target'].get('lab') == 'ad':
            state_path = self.root / 'ad/deployment.json'
            if not state_path.is_file() or json.loads(state_path.read_text()).get('status') != 'ready':
                raise RunnerError('Provision and validate the persistent AD lab before starting this exercise')
            for name in ('c3t-ad-dc', 'c3t-ad-member1', 'c3t-ad-member2'):
                self.call('virsh', '-c', 'qemu:///system', 'qemu-agent-command', name, '{"execute":"guest-ping"}', timeout=10)
            # The exercise owns temporary access, never the persistent lab domains/disks.
            self.record(instance, target_ip='172.22.0.10', target_ips=['172.22.0.10','172.22.0.11','172.22.0.12'], lab='ad')
            return
        target = exercise["target"]
        golden = safe_path(self.root / "golden", target.get("golden", ""))
        expected = target.get("golden_sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RunnerError("VM target requires golden_sha256 for its operator-supplied golden image")
        scope = target.get("scope", "personal")
        if scope not in ("personal", "section"):
            raise RunnerError("VM scope must be personal or section")
        owner = instance["section"] if scope == "section" else str(instance["index"])
        slot = 200 + ("black", "gold", "grey", "red").index(owner) if scope == "section" else 20 + instance["index"]
        address = f"172.22.0.{slot}"
        existing = [v for _, v in self.snapshot() if v.get("profile") == "vm" and v.get("target_ip") == address]
        for other in existing:
            if other["exercise_id"] != exercise["id"]:
                raise RunnerError("VM address already used by another exercise; teardown it before starting this VM")
            self.record(instance, **{k: other[k] for k in ("target_ip", "domain", "overlay", "domain_xml", "memory_mib", "cpus")})
            return
        if file_sha256(golden) != expected:
            raise RunnerError("Golden image digest mismatch")
        name = f"c3t-vm-{hashlib.sha256(exercise['id'].encode()).hexdigest()[:12]}-{owner}"
        overlays = self.root / "overlays"
        overlays.mkdir(parents=True, exist_ok=True)
        overlay = overlays / f"{name}.qcow2"
        xml_path = overlays / f"{name}.xml"
        self.record(instance, target_ip=address, domain=name, overlay=str(overlay), domain_xml=str(xml_path))
        self.call("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", golden, overlay)
        # The host's isolated libvirt c3t-range network uses a stable DHCP reservation.
        mac = f"52:54:00:c3:00:{slot:02x}"
        self.call("virsh", "-c", "qemu:///system", "net-update", "c3t-range", "add-last", "ip-dhcp-host",
                  f"<host mac='{mac}' name='{name}' ip='{address}'/>", "--live", "--config")
        memory = int(target.get("memory_mib", 2048))
        cpus = int(target.get("vcpus", 2))
        if not 512 <= memory <= 8192 or not 1 <= cpus <= 4:
            raise RunnerError("VM resources exceed supported per-instance bounds")
        self.reserve_resources(instance, memory, cpus)
        xml = f"""<domain type='kvm'><name>{name}</name><memory unit='MiB'>{memory}</memory>
<vcpu>{cpus}</vcpu><os><type arch='x86_64' machine='q35'>hvm</type><boot dev='hd'/></os>
<features><acpi/><apic/></features><cpu mode='host-passthrough'/>
<devices><disk type='file' device='disk'><driver name='qemu' type='qcow2'/><source file='{escape(str(overlay))}'/><target dev='vda' bus='virtio'/></disk>
<interface type='network'><mac address='{mac}'/><source network='c3t-range'/><model type='virtio'/><filterref filter='clean-traffic'><parameter name='IP' value='{address}'/></filterref></interface>
<serial type='pty'/><console type='pty'/><channel type='unix'><target type='virtio' name='org.qemu.guest_agent.0'/></channel>
</devices></domain>"""
        xml_path.write_text(xml)
        self.call("virsh", "-c", "qemu:///system", "define", xml_path)
        self.call("virsh", "-c", "qemu:///system", "start", name)
        # A booted domain is not necessarily ready. Golden images must enable DHCP and
        # qemu-guest-agent; readiness failures are infrastructure errors, never success.
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            code, _ = self.call("virsh", "-c", "qemu:///system", "qemu-agent-command", name,
                                '{"execute":"guest-ping"}', check=False, timeout=5)
            if not code:
                return
            time.sleep(1)
        raise RunnerError("VM guest agent did not become ready in 90 seconds; check golden image DHCP/guest agent")

    @staticmethod
    def checker_mounts(folder, checker):
        """What a checker is shown of its exercise: the directory it lives in, and the evidence.

        It used to be shown the whole staged tree, and that tree holds exercise.yml - every
        accepted answer - and the lead's key. A checker runs as the cadet, on files the cadet
        wrote, and a link in the cadet's home to /exercise/exercise.yml is a file like any
        other to a checker that prints a line of what it was given. No checker has been found
        doing that. The answers are kept out of the room all the same.
        """
        relative = checker.relative_to(folder)
        shown = [(checker, relative.name)] if len(relative.parts) == 1 else \
                [(folder / relative.parts[0], relative.parts[0])]
        if (folder / "files").is_dir() and relative.parts[0] != "files":
            shown.append((folder / "files", "files"))
        return [arg for source, name in shown for arg in ("--volume", f"{source}:/exercise/{name}:ro")]

    def verify(self, request):
        with self.operation("verify:" + str(request.get("user", request.get("uid")))):
            return self._verify(request)

    def _verify(self, request):
        user = request.get("user", request.get("uid"))
        exercise, folder = self.manifest(request.get("exercise", request.get("exercise_id")))
        task_id = request.get("task_id", request.get("task"))
        if isinstance(task_id, dict):
            task_id = task_id.get("id")
        task = next((t for t in exercise["tasks"] if str(t["id"]) == str(task_id)), None)
        if not task or task.get("verify") not in ("script", "artifact") or not task.get("check"):
            raise RunnerError("Task has no automated script verifier")
        checker = safe_path(folder, task["check"])
        with self.lock:
            instance = self.state["instances"].get(f"{user}:{exercise['id']}")
            if not instance or timestamp(instance["expires_at"]) <= now():
                raise RunnerError("Start an active instance before checking")
            info = self.state["accounts"][user]
            artifact = request.get("artifact_path", request.get("artifact"))
            if artifact:
                path = Path(artifact).resolve()
                if not path.is_relative_to((self.root / "artifacts").resolve()) or not path.is_file():
                    raise RunnerError("Artifact must be a stored file in the artifact directory")
            else:
                path = None
        name = "c3t-check-" + os.urandom(8).hex()
        # --init matters here, and not for tidiness. The entrypoint below is GNU timeout,
        # and timeout as PID 1 cannot put itself in its own process group: it exits 125
        # without writing a word to stderr, before the checker ever runs. Every script
        # verifier then reported "Verifier infrastructure error (exit 125)" and every
        # exercise failed CI on its own known-good fixture. tini takes PID 1, timeout runs
        # as an ordinary child, and the deadline below behaves as written.
        args = ["run", "--rm", "--init", "--name", name, "--label", "c3t.managed=true", "--label", "c3t.kind=checker",
                "--network", f"c3t-u{info['index']}", "--ip", f"172.24.{info['index']}.30",
                "--dns", f"172.24.{info['index']}.1", "--user", f"{info['unix_uid']}:{info['unix_gid']}",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--read-only",
                "--memory", "512m", "--cpus", "1", "--pids-limit", "64",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m", "--workdir", "/work",
                *self.checker_mounts(folder, checker), "--volume", f"{self.root / 'workspaces' / user}:/work:ro",
                "--env", f"C3T_CADET={user}", "--env", f"C3T_TASK={task['id']}",
                "--env", f"C3T_TARGET={instance['target_ip'] or ''}", "--env", "C3T_WORKDIR=/work"]
        if path:
            args += ["--volume", f"{path}:/artifact:ro", "--env", "C3T_ARTIFACT=/artifact"]
        # The in-container deadline survives a runner crash or lost Docker client.
        args += ["--entrypoint", "/usr/bin/timeout", self.verifier_image, "--signal=KILL", "30",
                 "/bin/bash", f"/exercise/{checker.relative_to(folder).as_posix()}"]
        try:
            code, output = self.docker(*args, timeout=30, check=False)
            error = code not in (0, 1)
            if error:
                output = f"Verifier infrastructure error (exit {code}); ask your Section Leader for manual review.\n" + output
            return {"accepted": code == 0, "passed": code == 0, "evidence": output, "output": output, "error": error}
        except RunnerError as exc:
            output = f"Verifier error: {exc}; ask your Section Leader for manual review."
            return {"accepted": False, "passed": False, "evidence": output, "output": output, "error": True}
        finally:
            self.docker("rm", "-f", name, check=False)

    @state_locked
    def firewall(self):
        """Reconcile the child chain atomically; every permission is tied to a live TTL."""
        lines = ["*filter", ":C3T-ACCESS - [0:0]", "-F C3T-ACCESS"]
        seen = set()
        active = [i for i in self.state["instances"].values() if timestamp(i["expires_at"]) > now()]
        for instance in active:
            if instance["profile"] not in ("shared", "vm"):
                continue
            sources = {instance["index"]}
            if instance.get("attack_from"):
                sources.update(a["index"] for a in self.state["accounts"].values()
                               if a["section"] == instance["attack_from"] and a.get("active", True))
            targets = instance.get("target_ips", [instance["target_ip"]])
            for index in sources:
                for host in (10, 30):
                    source = f"172.24.{index}.{host}"
                    for target in targets:
                        if not target or (source, target) in seen:
                            continue
                        seen.add((source, target))
                        lines.extend([f"-A C3T-ACCESS -s {source}/32 -d {target}/32 -j ACCEPT",
                                      f"-A C3T-ACCESS -s {target}/32 -d {source}/32 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT"])
        lines += ["COMMIT", ""]
        self.call("iptables-restore", "--wait", "10", "--noflush", input_data="\n".join(lines))

    @instance_locked
    def destroy(self, key, *, expired_only=False):
        instance = self.state["instances"].get(key)
        if not instance:
            return
        # An extension may have completed while the reaper waited for this account.
        if expired_only and timestamp(instance["expires_at"]) > now():
            return False
        peers = [v for k, v in self.snapshot() if k != key]
        shared_reference = instance["profile"] == "shared" and any(p["exercise_id"] == instance["exercise_id"] for p in peers)
        vm_reference = instance.get("domain") and any(p.get("domain") == instance["domain"] for p in peers)
        if not shared_reference:
            for name in instance.get("containers", []):
                self.remove_container(name, volumes=True)
            if instance["profile"] == "shared":
                with self.lock:
                    self.state["shared"].pop(instance["exercise_id"], None)
        if instance.get("domain") and not vm_reference:
            name = instance["domain"]
            _, domains = self.call("virsh", "-c", "qemu:///system", "list", "--all", "--name")
            if name in domains.splitlines():
                _, state = self.call("virsh", "-c", "qemu:///system", "domstate", name)
                if state.strip() != "shut off":
                    self.call("virsh", "-c", "qemu:///system", "destroy", name)
                self.call("virsh", "-c", "qemu:///system", "undefine", name)
            slot = int(instance["target_ip"].split(".")[-1])
            self.call("virsh", "-c", "qemu:///system", "net-update", "c3t-range", "delete", "ip-dhcp-host",
                      f"<host mac='52:54:00:c3:00:{slot:02x}' name='{name}' ip='{instance['target_ip']}'/>",
                      "--live", "--config", check=False)
            for field in ("overlay", "domain_xml"):
                path = Path(instance[field]).resolve()
                if not path.is_relative_to((self.root / "overlays").resolve()):
                    raise RunnerError("Refusing to remove overlay outside managed overlay directory")
                path.unlink(missing_ok=True)
        with self.lock:
            del self.state["instances"][key]
            self.save()
        self.firewall()
        return True

    def reset(self, request):
        with self.lifecycle(request):
            user = request.get("user", request.get("uid"))
            exercise, _ = self.manifest(request.get("exercise", request.get("exercise_id")))
            instance = self.state["instances"].get(f"{user}:{exercise['id']}")
            if instance and (instance["profile"] == "shared" or exercise["target"].get("scope") == "section"):
                raise RunnerError("Shared and section targets must be reset by an administrator using teardown")
            self.destroy(f"{user}:{exercise['id']}")
            name = f"c3t-ws-{user}"
            self.remove_container(name)
            return self.start(request)

    def rebuild(self, request):
        """Rebuild one cadet's workspace container, with no exercise involved.

        reset() below needs a manifest, because it resets an instance and the workspace
        together. This is the other half on its own, for the nights that are not practice
        nights: destroy the container, build a new one from the current image. The home
        directory is a bind mount and is not touched, which is the entire contract.
        """
        # The account lock, not lifecycle(): lifecycle resolves an exercise manifest first,
        # and the whole point of this call is that there is no exercise. workspace() takes
        # the same lock again, which is why it is an RLock.
        with self.operation(self.account_key(request)):
            user = self.identity(request)["user"]
            self.remove_container(f"c3t-ws-{user}")
            return self.workspace(request)

    def extend(self, request):
        with self.lifecycle(request):
            user = request.get("user", request.get("uid"))
            exercise, _ = self.manifest(request.get("exercise", request.get("exercise_id")))
            instance = self.state["instances"].get(f"{user}:{exercise['id']}")
            if not instance or timestamp(instance["expires_at"]) <= now():
                raise RunnerError("No active instance to extend")
            maximum = min(timestamp(exercise["closes"]), timestamp(instance["expires_at"]) + dt.timedelta(minutes=60))
            requested = timestamp(request.get("expires_at", maximum.isoformat()))
            if requested < timestamp(instance["expires_at"]) or requested > maximum:
                raise RunnerError("Extension is limited to 60 minutes and the exercise close time")
            self.record(instance, expires_at=requested.isoformat())
            self.firewall()
            return instance

    def reap(self, request):
        with self.operation("reap"):
            removed = []
            for key, instance in self.snapshot():
                if timestamp(instance["expires_at"]) <= now():
                    if self.destroy(key, expired_only=True):
                        removed.append(key)
            self.firewall()
            if request.get("wipe_demo"):
                self.delete_workspace("demo")
            # The writable layer has a ceiling, and it has to be enforced here because
            # nothing below can do it. `--storage-opt size=` is accepted by this driver and
            # silently ignored: a container given a 64 MB limit wrote 200 MB without
            # complaint. Real enforcement wants project quotas on the filesystem holding
            # /var/lib/docker, which is the root filesystem on this host and not something
            # to remount between practices. So the cap is checked on a schedule instead:
            # every ten minutes, and a workspace past it goes back to the image. The home
            # is a bind mount and is not touched, so nothing a cadet wrote is lost; what
            # goes is what they installed, which is the thing that grew.
            oversize = []
            limit = int(request.get("workspace_bytes") or 0)
            if limit:
                for name, size in self.workspace_sizes():
                    if size > limit:
                        self.remove_container(name)
                        oversize.append({"workspace": name, "bytes": size})
            recycled = []
            if request.get("recycle_workspaces"):
                # The container is the ephemeral half; the home is not. A workspace now has
                # a writable root filesystem so a cadet can install what they need, and
                # without this that layer grows for the rest of the year and every cadet
                # starts each practice on a machine they modified in March. Containers only:
                # the home is a bind mount and is not touched, so nothing anybody meant to
                # keep is lost. Each is rebuilt from the image on their next login.
                code, listing = self.docker("ps", "-a", "--filter", "label=c3t.kind=workspace",
                                            "--format", "{{.Names}}", check=False)
                for name in (listing or "").split():
                    if name == "c3t-ws-demo":
                        continue
                    self.remove_container(name)
                    recycled.append(name)
            return {"reaped": removed, "recycled": recycled, "oversize": oversize,
                    "remaining": len(self.state["instances"])}

    def workspace_sizes(self):
        """Each workspace container and the bytes its writable layer is using."""
        code, listing = self.docker("ps", "-a", "--filter", "label=c3t.kind=workspace",
                                    "--format", "{{.Names}}", check=False)
        sizes = []
        for name in (listing or "").split():
            code, raw = self.docker("inspect", "--size", "--format", "{{.SizeRw}}", name,
                                    check=False)
            if code == 0 and (raw or "").strip().isdigit():
                sizes.append((name, int(raw.strip())))
        return sizes

    def delete_workspace(self, user):
        with self.operation("account:" + str(user)):
            return self._delete_workspace(user)

    def _delete_workspace(self, user):
        if not isinstance(user, str) or not NAME.fullmatch(user):
            raise RunnerError("Invalid account")
        for key, instance in self.snapshot():
            if instance["user"] == user:
                self.destroy(key)
        self.remove_container(f"c3t-ws-{user}")
        home = self.root / "workspaces" / user
        if home.is_symlink() or not home.resolve().is_relative_to((self.root / "workspaces").resolve()):
            raise RunnerError("Refusing to wipe unsafe workspace path")
        if home.exists():
            shutil.rmtree(home)
        # Keep permanent index reservation even when deleting visitor/demo data.
        return {"wiped": user}

    def teardown(self, request):
        with self.operation("teardown"):
            value = request.get("exercise", request.get("exercise_id"))
            eid = value.get("id") if isinstance(value, dict) else value
            user = request.get("user", request.get("uid"))
            if user and request.get("wipe_workspace"):
                return self.delete_workspace(user)
            removed = []
            for key, instance in self.snapshot():
                if (eid is None or instance["exercise_id"] == eid) and (not user or instance["user"] == user):
                    self.destroy(key)
                    removed.append(key)
            return {"destroyed": removed}

    def disable(self, request):
        user = request.get("user", request.get("uid"))
        if not isinstance(user, str) or not NAME.fullmatch(user):
            raise RunnerError("Invalid account")
        with self.operation("account:" + user):
            for key, instance in self.snapshot():
                if instance["user"] == user:
                    self.destroy(key)
            self.remove_container(f"c3t-ws-{user}")
            if request.get("wipe_home"):
                self._delete_workspace(user)
            with self.lock:
                if user in self.state["accounts"]:
                    self.state["accounts"][user]["active"] = False
                self.save()
            self.firewall()
            return {"disabled": user, "home_preserved": not request.get("wipe_home", False)}

    def health(self):
        usage = shutil.disk_usage(self.root)
        code, _ = self.docker("info", "--format", "{{.ServerVersion}}", check=False, timeout=5)
        return {"ok": code == 0, "disk_free_percent": round(100 * usage.free / usage.total, 1),
                "instances": len(self.state["instances"]), "owner": os.environ.get("C3T_OWNER", "platform owner")}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "C3TRunner/1"

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        key = Path(os.environ.get("C3T_RUNNER_KEY_FILE", "/etc/c3t/runner-token")).read_text().strip()
        provided = self.headers.get("Authorization", "")
        if not key or not hmac.compare_digest(provided, f"Bearer {key}"):
            return self.respond(401, {"error": "Runner authentication required"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 1024 * 1024:
                raise RunnerError("Request body exceeds 1 MiB")
            request = json.loads(self.rfile.read(length)) if length else {}
            if not isinstance(request, dict):
                raise RunnerError("Expected JSON object")
            actions = {"/disable": "disable", "/stage": "stage", "/workspace": "workspace", "/start": "start", "/reset": "reset", "/rebuild": "rebuild", "/verify": "verify",
                       "/check": "verify", "/extend": "extend", "/reap": "reap", "/teardown": "teardown"}
            if self.command == "GET" and self.path == "/health":
                return self.respond(200, self.server.runner.health())
            if self.command != "POST" or self.path not in actions:
                return self.respond(404, {"error": "Unknown runner endpoint"})
            result = getattr(self.server.runner, actions[self.path])(request)
            self.respond(200, result)
        except (RunnerError, ValueError, KeyError, TypeError) as exc:
            self.respond(422, {"error": str(exc)})
        except Exception:
            LOG.exception("Unhandled runner error")
            self.respond(500, {"error": "Runner infrastructure failure; consult runner logs"})

    def respond(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    runner = Runner()
    runner.reap({})
    server = http.server.ThreadingHTTPServer((os.environ.get("C3T_RUNNER_BIND", "172.21.0.1"),
                                             int(os.environ.get("C3T_RUNNER_PORT", "8090"))), Handler)
    server.runner = runner
    # Revoke stale network permissions even if the host timer has been interrupted.
    def sweep():
        while True:
            time.sleep(30)
            try:
                runner.reap({})
            except Exception:
                LOG.exception("Periodic reap failed")
    threading.Thread(target=sweep, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
