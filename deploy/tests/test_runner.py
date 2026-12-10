"""Runner boundary tests. Docker/KVM acceptance is a separate Ubuntu host check."""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner.service import Runner, RunnerError, OUTPUT_LIMIT, flag_for, now, run, safe_path, validate_exercise


class FakeRuntime:
    def __init__(self):
        self.calls = []
        self.containers = set()
        self.networks = {}
        self.check_result = (0, "known-good passed")

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if args[:3] == ["docker", "network", "inspect"]:
            value = self.networks.get(args[3])
            return (0, json.dumps([value])) if value else (1, "missing")
        if args[:3] == ["docker", "network", "create"]:
            self.networks[args[-1]] = {"IPAM": {"Config": [{"Subnet": args[args.index("--subnet") + 1]}]},
                                     "Options": {"com.docker.network.bridge.name": args[-1]}}
        if args[:2] == ["docker", "inspect"]:
            if "--format" in args:
                return (0, '{"Running":true}') if args[-1] in self.containers else (1, "missing")
            return (0, "[]") if args[2] in self.containers else (1, "missing")
        if args[:2] == ["docker", "run"]:
            if "--name" not in args:
                # The runner reads the image's own account files before creating a
                # workspace, with an unnamed throwaway container. Answer it the way the
                # image would, including the system accounts tools drop privileges to.
                wanted = args[-1]
                return (0, {"/etc/passwd": "root:x:0:0:root:/root:/bin/bash\n"
                                           "tcpdump:x:990:990:tcpdump:/nonexistent:/usr/sbin/nologin\n",
                            "/etc/group": "root:x:0:\ntcpdump:x:990:\n",
                            "/etc/shadow": "root:*:20000:0:99999:7:::\n"}.get(wanted, ""))
            name = args[args.index("--name") + 1]
            if name.startswith("c3t-check-"):
                return self.check_result
            self.containers.add(name)
        if args[:2] == ["docker", "rm"]:
            self.containers.discard(args[-1])
        if args[:2] == ["docker", "ps"]:
            name_filter = args[args.index("--filter") + 1].removeprefix("name=")
            return 0, "\n".join(name for name in self.containers if name_filter in name)
        return 0, "ok"


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = FakeRuntime()
        self.runner = Runner(self.root, self.runtime)
        self.chown = patch("runner.service.os.chown", create=True)
        self.chown.start()
        self.runner.secret_file = self.root / "secret"
        self.runner.secret_file.write_bytes(b"a" * 64)
        self.request = {"uid": "a.cadet", "index": 1, "unix_uid": 2001, "unix_gid": 2001, "section": "red", "exercise": "2099-test"}
        self.definition = {"id": "2099-test", "title": "Boundary fixture", "lesson": "Fixture", "date": "2099-01-01",
            "opens": "2020-01-01T00:00:00Z", "closes": "2099-12-31T00:00:00Z",
            "target": {"profile": "personal", "image": "c3t-exercise/fixture:local", "ttl_minutes": 130},
            "tasks": [{"id": 1, "tier": "all", "text": "find your flag", "verify": "flag", "flag_location": "/tmp/flag"},
                      {"id": 2, "tier": "all", "text": "write evidence", "verify": "script", "check": "tasks/check.sh"}]}
        self.folder = self.root / "exercises" / "exercises" / "2099-test"
        (self.folder / "tasks").mkdir(parents=True)
        (self.folder / "tasks" / "check.sh").write_text("exit 0\n")
        self.write_manifest()

    def tearDown(self):
        self.chown.stop()
        self.temp.cleanup()

    def write_manifest(self):
        (self.folder / "exercise.yml").write_text(yaml.safe_dump(self.definition))

    def test_hmac_is_bound_to_account_and_task(self):
        value = flag_for(b"secret", "a.cadet", "2099-test", 1)
        self.assertRegex(value, r"^flag\{c3t_[0-9a-f]{16}\}$")
        self.assertNotEqual(value, flag_for(b"secret", "b.cadet", "2099-test", 1))
        self.assertNotEqual(value, flag_for(b"secret", "a.cadet", "2099-test", 2))

    def test_ad_exercise_owns_access_but_never_destroys_persistent_lab(self):
        self.definition['target'] = {'profile': 'vm', 'lab': 'ad'}
        self.definition['tasks'] = self.definition['tasks'][1:]
        self.write_manifest()
        with self.assertRaisesRegex(RunnerError, 'persistent AD lab'):
            self.runner.start(self.request)
        (self.root / 'ad').mkdir()
        (self.root / 'ad/deployment.json').write_text(json.dumps({'status': 'ready'}))
        result = self.runner.start(self.request)
        self.assertEqual(result['target_ips'], ['172.22.0.10', '172.22.0.11', '172.22.0.12'])
        self.runner.teardown({'exercise': self.definition['id']})
        self.assertFalse(any(args[:3] == ['virsh', '-c', 'qemu:///system'] and 'destroy' in args for args, _ in self.runtime.calls))
        self.assertTrue((self.root / 'ad/deployment.json').exists())

    def test_what_is_staged_for_cadets_can_be_read_by_a_cadet(self):
        # The installer makes the materials tree 0750 root, and a deploy runs under a 0077
        # umask. A workspace mounts it and runs as the cadet. Before this was checked, the
        # first lab to ship a file was a directory nobody could list.
        self.definition['target'] = {'profile': 'none'}
        self.definition['tasks'] = [{'id': 1, 'tier': 'all', 'text': 'read it', 'verify': 'manual'}]
        self.write_manifest()
        (self.root / 'materials').mkdir(mode=0o750)
        files = self.folder / 'files'
        (files / 'inner').mkdir(parents=True)
        for name, mode in (('capture.pcap', 0o600), ('inner/notes.txt', 0o640), ('tool', 0o700)):
            (files / name).write_bytes(b'evidence')
            (files / name).chmod(mode)
        (files / 'inner').chmod(0o700)
        self.runner.stage({'exercise': '2099-test'})
        staged = self.root / 'materials/2099-test/files'
        mode = lambda path: path.stat().st_mode & 0o777
        self.assertEqual([mode(self.root / 'materials'), mode(staged.parent), mode(staged), mode(staged / 'inner')],
                         [0o755] * 4)
        self.assertEqual(mode(staged / 'capture.pcap'), 0o644)
        self.assertEqual(mode(staged / 'inner/notes.txt'), 0o644)
        self.assertEqual(mode(staged / 'tool'), 0o755, 'a program stays runnable')
        self.assertEqual((staged / 'capture.pcap').read_bytes(), b'evidence')

    def test_paths_reject_absolute_traversal_and_symlink_escape(self):
        for path in ("../secret", "/etc/passwd", "tasks/../../secret", r"..\secret"):
            with self.assertRaises(RunnerError):
                safe_path(self.folder, path)
        link = self.folder / "escape"
        try:
            link.symlink_to(self.runner.secret_file)
        except OSError:
            return  # Windows symlink capability depends on developer mode.
        with self.assertRaises(RunnerError):
            safe_path(self.folder, "escape")

    def test_indices_and_unix_uids_are_not_reused(self):
        self.runner.identity(self.request)
        for update in ({"uid": "b.cadet"}, {"index": 2}, {"unix_uid": 3000}):
            with self.assertRaises(RunnerError):
                self.runner.identity({**self.request, **update})
        with self.assertRaises(RunnerError):
            self.runner.identity({**self.request, "unix_uid": 0})

    def test_low_space_prevents_spawn(self):
        usage = shutil._ntuple_diskusage(1000, 851, 149)
        with patch("runner.service.shutil.disk_usage", return_value=usage):
            with self.assertRaisesRegex(RunnerError, "below 15%"):
                self.runner.start(self.request)
        self.assertFalse(any(args[:2] == ["docker", "run"] for args, _ in self.runtime.calls))

    def test_workspace_uid_and_mount_boundaries(self):
        self.runner.workspace({**self.request, "token": "short-lived-secret"})
        # The first `docker run` is now the unnamed throwaway that reads the image's own
        # account files; the workspace is the one that names a container.
        args = next(args for args, _ in self.runtime.calls
                    if args[:2] == ["docker", "run"] and "--name" in args)
        self.assertIn("2001:2001", args)              # runs as the cadet, never as root
        self.assertIn("172.24.1.10", args)             # and only on their own network
        self.assertFalse(any("docker.sock" in arg for arg in args))
        self.assertFalse(any("/exercises:" in arg for arg in args))
        self.assertIn("/run/c3t/token:ro", " ".join(args))

        # A cadet has root inside this container on purpose: no-new-privileges is off and
        # the root filesystem is writable, so sudo works and apt installs. What must never
        # follow is a capability that reaches past the container into this host's kernel.
        self.assertIn("--cap-drop", args)
        self.assertEqual(args[args.index("--cap-drop") + 1], "ALL")
        added = {args[i + 1] for i, a in enumerate(args) if a == "--cap-add"}
        self.assertFalse(added & {"SYS_ADMIN", "SYS_MODULE", "SYS_TIME", "SYS_RAWIO",
                                  "SYS_BOOT", "MAC_ADMIN", "MAC_OVERRIDE", "ALL"})
        self.assertNotIn("--privileged", args)
        self.assertIn("NET_RAW", added)               # tcpdump, and the point of the range
        self.assertIn("SETUID", added)                # or sudo cannot become root at all

    def test_personal_start_is_idempotent_and_flags_not_env(self):
        result = self.runner.start(self.request)
        self.assertEqual(result["target_ip"], "172.24.1.20")
        self.assertEqual(result, self.runner.start(self.request))
        targets = [args for args, _ in self.runtime.calls if args[:2] == ["docker", "run"] and "c3t.kind=target" in args]
        self.assertEqual(len(targets), 1)
        flag_calls = [(args, kwargs) for args, kwargs in self.runtime.calls if "input_data" in kwargs and "flag{c3t_" in str(kwargs["input_data"])]
        self.assertEqual(len(flag_calls), 1)
        self.assertNotIn("flag{c3t_", " ".join(flag_calls[0][0]))

    def test_manifest_payload_cannot_override_deployed_checker(self):
        self.runner.start(self.request)
        incoming = copy.deepcopy(self.definition)
        incoming["tasks"][1]["check"] = "../../secret"
        result = self.runner.verify({"uid": "a.cadet", "exercise": incoming, "task_id": 2})
        self.assertTrue(result["accepted"])
        args, options = next((args, options) for args, options in self.runtime.calls if any(str(a).startswith("c3t-check-") for a in args) and args[1] == "run")
        self.assertEqual(options["timeout"], 30)
        self.assertEqual(args[-1], "/exercise/tasks/check.sh")
        self.assertIn("--cap-drop", args)
        self.assertIn("/work:ro", " ".join(args))
        self.assertNotIn("docker.sock", " ".join(args))

    def test_a_checker_is_shown_its_own_directory_and_the_evidence_and_not_the_answers(self):
        # The staged tree holds exercise.yml, with every accepted answer, and the lead's key.
        # A checker runs as the cadet on files the cadet wrote; a link in their home to
        # /exercise/exercise.yml must point at nothing.
        self.runner.start(self.request)
        self.runner.verify({"uid": "a.cadet", "exercise": self.definition, "task_id": 2})
        args = next(args for args, _ in self.runtime.calls
                    if any(str(a).startswith("c3t-check-") for a in args) and args[1] == "run")
        shown = [args[i + 1] for i, value in enumerate(args) if value == "--volume"]
        inside = sorted(mount.split(":")[1] for mount in shown)
        self.assertIn("/exercise/tasks", inside)
        self.assertNotIn("/exercise", inside, "the whole tree is the answers as well")
        self.assertFalse(any("exercise.yml" in mount or "offline" in mount for mount in shown), shown)

        folder = Path(self.temp.name) / "one-lab"
        (folder / "checks").mkdir(parents=True)
        (folder / "files").mkdir()
        mounts = Runner.checker_mounts(folder, folder / "checks" / "timeline.sh")
        self.assertEqual(mounts, ["--volume", f"{folder}/checks:/exercise/checks:ro",
                                  "--volume", f"{folder}/files:/exercise/files:ro"])
        alone = Runner.checker_mounts(folder, folder / "check.sh")
        self.assertEqual(alone[:2], ["--volume", f"{folder}/check.sh:/exercise/check.sh:ro"],
                         "a checker beside the manifest is shown by itself, not with its directory")

    def test_verifier_infrastructure_error_is_not_cadet_failure(self):
        self.runner.start(self.request)
        self.runtime.check_result = (125, "daemon unavailable")
        result = self.runner.verify({"uid": "a.cadet", "exercise_id": "2099-test", "task_id": 2})
        self.assertTrue(result["error"])
        self.assertFalse(result["accepted"])
        self.assertIn("manual review", result["evidence"])
        self.runtime.check_result = (1, "missing evidence")
        self.assertFalse(self.runner.verify({"uid": "a.cadet", "exercise_id": "2099-test", "task_id": 2})["error"])

    def test_artifact_cannot_read_host_secrets(self):
        self.runner.start(self.request)
        with self.assertRaisesRegex(RunnerError, "artifact directory"):
            self.runner.verify({"uid": "a.cadet", "exercise_id": "2099-test", "task_id": 2,
                                "artifact_path": str(self.runner.secret_file)})

    def test_shared_reference_count_and_access_expire(self):
        self.definition["target"]["profile"] = "shared"
        self.definition["tasks"] = self.definition["tasks"][1:]
        self.write_manifest()
        a = self.runner.start(self.request)
        b = self.runner.start({**self.request, "uid": "b.cadet", "index": 2, "unix_uid": 2002, "unix_gid": 2002})
        self.assertEqual(a["containers"], b["containers"])
        self.runner.destroy("a.cadet:2099-test")
        self.assertIn(b["containers"][0], self.runtime.containers)
        self.runner.state["instances"]["b.cadet:2099-test"]["expires_at"] = (now() - dt.timedelta(seconds=1)).isoformat()
        self.runner.reap({})
        self.assertNotIn(b["containers"][0], self.runtime.containers)
        rule_sets = [kwargs["input_data"] for args, kwargs in self.runtime.calls if args[0] == "iptables-restore"]
        self.assertNotIn("-j ACCEPT", rule_sets[-1])

    def test_reset_preserves_home(self):
        self.runner.start(self.request)
        notes = self.root / "workspaces" / "a.cadet" / "notes.txt"
        notes.write_text("preserve my report")
        self.runner.reset(self.request)
        self.assertEqual(notes.read_text(), "preserve my report")

    def test_extensions_are_limited(self):
        instance = self.runner.start(self.request)
        with self.assertRaisesRegex(RunnerError, "60 minutes"):
            self.runner.extend({"uid": "a.cadet", "exercise_id": "2099-test", "expires_at": "2099-12-30T00:00:00Z"})
        self.assertEqual(instance["target_ip"], "172.24.1.20")

    def test_privileged_compose_and_fixed_flags_on_shared_are_rejected(self):
        del self.definition["target"]["image"]
        self.definition["target"]["compose"] = "targets.yml"
        (self.folder / "targets.yml").write_text("services:\n  target:\n    image: fixture:local\n    privileged: true\n")
        self.write_manifest()
        with self.assertRaisesRegex(RunnerError, "Unsupported"):
            validate_exercise(self.folder)
        self.definition["target"]["profile"] = "shared"
        self.write_manifest()
        with self.assertRaisesRegex(RunnerError, "per-cadet flags"):
            validate_exercise(self.folder)

    def test_distinct_cadets_start_concurrently_without_losing_state(self):
        runtime = self.runtime
        barrier = threading.Barrier(4)

        def slow_runtime(args, **kwargs):
            if args[:2] == ["docker", "run"] and "c3t.kind=workspace" in args:
                # A globally serialized runner times out here. Four independent cadets
                # must all reach the Docker boundary before any launch completes.
                barrier.wait(timeout=5)
            return runtime(args, **kwargs)

        self.runner.command = slow_runtime
        requests = [{**self.request, "uid": f"cadet{n}", "index": n, "unix_uid": 2000 + n, "unix_gid": 2000 + n}
                    for n in range(1, 5)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.runner.start, requests))
        persisted = json.loads(self.runner.state_file.read_text())
        self.assertEqual(len(persisted["instances"]), 4)
        self.assertEqual({i["target_ip"] for i in results}, {f"172.24.{n}.20" for n in range(1, 5)})
        self.assertEqual(sum(i["memory_mib"] for i in persisted["instances"].values()), 2048)

    def test_parallel_shared_starts_create_exactly_one_target(self):
        self.definition["target"]["profile"] = "shared"
        self.definition["tasks"] = self.definition["tasks"][1:]
        self.write_manifest()
        requests = [{**self.request, "uid": f"cadet{n}", "index": n, "unix_uid": 2000 + n, "unix_gid": 2000 + n}
                    for n in range(1, 5)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.runner.start, requests))
        self.assertEqual(len({i["target_ip"] for i in results}), 1)
        targets = [args for args, _ in self.runtime.calls if args[:2] == ["docker", "run"] and "c3t.kind=target" in args]
        self.assertEqual(len(targets), 1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(self.runner.destroy, [f"cadet{n}:2099-test" for n in range(1, 5)]))
        self.assertFalse(self.runner.state["instances"])
        self.assertFalse(self.runner.state["shared"])
        self.assertFalse(any(name.startswith("c3t-target-") for name in self.runtime.containers))

    def test_disable_stops_live_resources_and_preserves_home_and_index(self):
        self.runner.start(self.request)
        notes = self.root / "workspaces" / "a.cadet" / "notes.txt"
        notes.write_text("preserve historical work")
        self.runner.disable({"uid": "a.cadet", "wipe_home": False})
        self.assertEqual(notes.read_text(), "preserve historical work")
        self.assertFalse(self.runner.state["accounts"]["a.cadet"]["active"])
        self.assertFalse(self.runtime.containers)
        with self.assertRaisesRegex(RunnerError, "disabled"):
            self.runner.start(self.request)
        with self.assertRaisesRegex(RunnerError, "reassigned"):
            self.runner.identity({**self.request, "uid": "different"})


class RefusesTunDevice(FakeRuntime):
    """A host whose kernel has no TUN device: the daemon refuses --device /dev/net/tun."""

    def __init__(self, message='error gathering device information while adding custom '
                               'device "/dev/net/tun": no such file or directory'):
        super().__init__()
        self.message = message

    def __call__(self, args, **kwargs):
        if args[:2] == ["docker", "run"] and "--name" in args and "/dev/net/tun" in args:
            self.calls.append((args, kwargs))
            return 125, self.message
        return super().__call__(args, **kwargs)


def workspace_runner(test, runtime):
    """A Runner on a scratch directory, with a secret, for a test that starts a workspace."""
    temp = tempfile.TemporaryDirectory()
    test.addCleanup(temp.cleanup)
    chown = patch("runner.service.os.chown", create=True)
    chown.start()
    test.addCleanup(chown.stop)
    runner = Runner(Path(temp.name), runtime)
    runner.secret_file = Path(temp.name) / "secret"
    runner.secret_file.write_bytes(b"a" * 64)
    return runner


def created(runtime):
    """Every `docker run` that named a container: workspaces, not the throwaway probes."""
    return [args for args, _ in runtime.calls
            if args[:2] == ["docker", "run"] and "--name" in args]


CADET = {"uid": "a.cadet", "index": 7, "unix_uid": 2007, "unix_gid": 2007,
         "section": "red", "token": "t"}


class WorkspacesCanRunTheHtbVpn(unittest.TestCase):
    """OpenVPN needs /dev/net/tun. NET_ADMIN was already granted; the device was not.

    A cadet's HTB VPN authenticated and then died on "Cannot open TUN/TAP dev /dev/net/tun".
    """

    request = {**CADET, "index": 1, "unix_uid": 2001, "unix_gid": 2001}

    def test_a_workspace_is_given_the_tun_device(self):
        runtime = FakeRuntime()
        workspace_runner(self, runtime).workspace(dict(self.request))
        args = created(runtime)[0]
        self.assertIn("/dev/net/tun", args)
        self.assertEqual(args[args.index("/dev/net/tun") - 1], "--device")

    def test_a_host_without_tun_still_lets_everybody_log_in(self):
        # Without the fallback, one kernel built without CONFIG_TUN refuses every login.
        runtime = RefusesTunDevice()
        result = workspace_runner(self, runtime).workspace(dict(self.request))
        self.assertEqual(result["workspace"], "c3t-ws-a.cadet")
        attempts = created(runtime)
        self.assertEqual(len(attempts), 2, "should try with the device, then without")
        self.assertIn("/dev/net/tun", attempts[0])
        self.assertNotIn("/dev/net/tun", attempts[1])
        self.assertNotIn("--device", attempts[1])

    def test_any_other_failure_still_fails_loudly(self):
        # The fallback is for the device and nothing else; a quietly retried bad create
        # would hide a real fault behind a second attempt.
        class RefusesEverything(FakeRuntime):
            def __call__(self, args, **kwargs):
                if args[:2] == ["docker", "run"] and "--name" in args:
                    self.calls.append((args, kwargs))
                    return 125, "Conflict. The container name is already in use"
                return super().__call__(args, **kwargs)

        runtime = RefusesEverything()
        with self.assertRaises(RunnerError) as caught:
            workspace_runner(self, runtime).workspace(dict(self.request))
        self.assertIn("already in use", str(caught.exception))
        self.assertEqual(len(created(runtime)), 1, "an unrelated failure was retried")


class CommandTests(unittest.TestCase):
    def test_a_timestamp_out_of_the_database_is_read_whatever_its_precision(self):
        # Postgres prints a fraction without its trailing zeros and with a two-digit offset.
        from runner.service import timestamp
        want = timestamp("2026-09-21T21:56:59.500000+00:00")
        for text in ("2026-09-21 21:56:59.5+00", "2026-09-21T21:56:59.5Z", "2026-09-21T17:56:59.50000-04:00"):
            self.assertEqual(timestamp(text), want, text)
        with self.assertRaises(RunnerError):
            timestamp("2026-09-21T21:56:59")

    def test_output_is_bounded_without_pipe_deadlock(self):
        code, output = run([sys.executable, "-c", "import sys; sys.stdout.write('x'*2000000)"], timeout=5)
        self.assertEqual(code, 0)
        self.assertLess(len(output), OUTPUT_LIMIT + 100)
        self.assertIn("truncated", output)

    def test_timeout_is_bounded(self):
        with self.assertRaisesRegex(RunnerError, "exceeded"):
            run([sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.1)


class WorkspacesServeADesktop(unittest.TestCase):
    """A desktop per cadet, reached from a browser, by the same route as the console."""

    request = CADET

    def started(self, runtime):
        return [args for args, _ in runtime.calls
                if args[:2] == ["docker", "exec"] and "c3t-desktop" in args]

    def test_it_is_published_on_the_control_gateway_and_nowhere_else(self):
        runtime = FakeRuntime()
        workspace_runner(self, runtime).workspace(dict(self.request))
        args = created(runtime)[0]
        published = [args[i + 1] for i, word in enumerate(args) if word == "--publish"]
        self.assertIn("172.21.0.1:18007:6080", published)
        self.assertIn("172.21.0.1:17007:7681", published, "the console keeps its own port")
        for mapping in published:
            self.assertTrue(mapping.startswith("172.21.0.1:"), "never on 0.0.0.0 or a cadet network")

    def test_it_runs_as_the_cadet_on_the_workspaces_own_address(self):
        runtime = FakeRuntime()
        workspace_runner(self, runtime).workspace(dict(self.request))
        (args,) = self.started(runtime)
        self.assertEqual(args[args.index("--user") + 1], "2007:2007")
        self.assertEqual(args[args.index("c3t-desktop") + 1:], ["172.24.7.10", "6080"])
        self.assertIn("-d", args, "detached: a login must not wait for a desktop")

    def test_a_workspace_has_room_for_a_browser_and_a_jvm(self):
        runtime = FakeRuntime()
        workspace_runner(self, runtime).workspace(dict(self.request))
        args = created(runtime)[0]
        self.assertEqual(args[args.index("--memory") + 1], "3g")
        self.assertEqual(args[args.index("--pids-limit") + 1], "2048")
        self.assertEqual(args[args.index("--shm-size") + 1], "512m")

    def test_an_image_without_a_desktop_still_gives_a_shell(self):
        class NoDesktop(FakeRuntime):
            def __call__(self, args, **kwargs):
                if args[:2] == ["docker", "exec"] and "c3t-desktop" in args:
                    self.calls.append((args, kwargs))
                    return 126, 'OCI runtime exec failed: exec: "c3t-desktop": executable file not found'
                return super().__call__(args, **kwargs)
        runtime = NoDesktop()
        result = workspace_runner(self, runtime).workspace(dict(self.request))
        self.assertEqual(result["ip"], "172.24.7.10")

    def test_every_login_asks_and_the_image_decides_there_is_only_one(self):
        # The lock that makes this safe lives in the script the runner calls.
        runtime = FakeRuntime()
        runner = workspace_runner(self, runtime)
        runner.workspace(dict(self.request))
        # A later login carries no new token; the first one is already in place.
        runner.workspace({key: value for key, value in self.request.items() if key != "token"})
        self.assertEqual(len(self.started(runtime)), 2)
        script = (Path(__file__).resolve().parents[1] / "workspace/desktop.sh").read_text()
        self.assertIn("flock -n 9 || exit 0", script)

    def test_the_x_server_is_never_reachable_except_through_the_bridge(self):
        script = (Path(__file__).resolve().parents[1] / "workspace/desktop.sh").read_text()
        launch = script.split("Xtigervnc", 1)[1].split("&", 1)[0]
        self.assertIn("-localhost", launch)
        self.assertIn("-nolisten tcp", launch)
        self.assertIn('websockify --web /usr/share/novnc "$ADDRESS:$PORT" "127.0.0.1:$RFB_PORT"', script)

    def test_no_screen_locker_can_be_built_into_the_image(self):
        # These accounts have no password. A locked screen cannot be unlocked.
        dockerfile = (Path(__file__).resolve().parents[1] / "workspace/Dockerfile").read_text()
        self.assertIn("xfce4-screensaver|light-locker|xscreensaver", dockerfile)
        installs = dockerfile.split("xfce4-session", 1)[1].split("rm -rf /var/lib/apt/lists", 1)[0]
        for locker in ("screensaver", "light-locker", "kali-desktop-xfce"):
            self.assertNotIn(locker, installs)

    def test_firefox_cannot_route_dns_around_the_watch(self):
        policy = json.loads((Path(__file__).resolve().parents[1] / "workspace/firefox-policies.json").read_text())
        self.assertEqual(policy["policies"]["DNSOverHTTPS"], {"Enabled": False, "Locked": True})


class TheBrowserShellIsStartedTheWayItsPageNeeds(unittest.TestCase):
    def started(self):
        class NotYetRunning(FakeRuntime):
            def __call__(self, args, **kwargs):
                if args[:2] == ["docker", "exec"] and "pgrep" in args:
                    self.calls.append((args, kwargs))
                    return 1, ""
                return super().__call__(args, **kwargs)
        runtime = NotYetRunning()
        workspace_runner(self, runtime).workspace(dict(CADET))
        return next(args for args, _ in runtime.calls
                    if args[:2] == ["docker", "exec"] and "ttyd" in args and "--port" in args)

    def test_it_is_the_cadets_own_shell_on_their_own_address_and_nobody_elses_page(self):
        args = self.started()
        self.assertEqual(args[args.index("--user") + 1], "2007:2007")
        self.assertEqual(args[args.index("--interface") + 1], "172.24.7.10")
        self.assertEqual(args[args.index("--port") + 1], "7681")
        self.assertIn("--check-origin", args, "a websocket from another origin is refused")
        # Client options have to be ones ttyd can read, or it starts with none of them.
        options = dict(args[i + 1].split("=", 1) for i, word in enumerate(args) if word == "-t")
        self.assertEqual(options["disableLeaveAlert"], "true")
        self.assertIn("background", json.loads(options["theme"]))
        self.assertEqual(args[-2:], ["bash", "--login"], "the shell is the last thing on the line")


class WorkspacesKeepTheRangesClock(unittest.TestCase):
    """Every time a cadet is given is local, and their workspace said five hours later."""

    def env(self, **environment):
        runtime = FakeRuntime()
        with patch.dict(os.environ, environment):
            if "C3T_TIMEZONE" not in environment:
                os.environ.pop("C3T_TIMEZONE", None)
            workspace_runner(self, runtime).workspace(dict(CADET))
        args = created(runtime)[0]
        return [args[i + 1] for i, word in enumerate(args) if word == "--env"]

    def test_it_is_the_academys_zone_unless_the_range_is_somewhere_else(self):
        self.assertIn("TZ=America/New_York", self.env())
        self.assertIn("TZ=Europe/Berlin", self.env(C3T_TIMEZONE="Europe/Berlin"))


class ACadetCanRunWhatTheyBuildInTmp(unittest.TestCase):
    """`gcc x.c -o /tmp/x && /tmp/x` is the first line of half the privilege escalation deck.

    Docker mounts a --tmpfs noexec unless told otherwise, and nobody told it.
    """

    def test_tmp_is_mounted_exec(self):
        runtime = FakeRuntime()
        workspace_runner(self, runtime).workspace(dict(CADET))
        args = created(runtime)[0]
        options = args[args.index("--tmpfs") + 1]
        self.assertTrue(options.startswith("/tmp:"))
        flags = options.split(":", 1)[1].split(",")
        self.assertIn("exec", flags)
        self.assertNotIn("noexec", flags)
        self.assertIn("nosuid", flags, "still no setuid binaries from a scratch directory")


if __name__ == "__main__":
    unittest.main()
