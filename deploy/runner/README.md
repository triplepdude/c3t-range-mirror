# Range runner and exercise runtime

The authenticated internal runner owns Docker and libvirt operations. It runs in the
host network namespace, binds `172.21.0.1:8090`, and accepts only the bearer key in
`C3T_RUNNER_KEY_FILE` (`/etc/c3t/runner-token`). The host firewall permits the API's
control address to reach this port; it must reject cadet, target and campus clients.
The runner is never a cadet-accessible execution API.

Mount `/srv/c3t` at the identical path inside the runner and on the Docker host,
`/etc/c3t` read-only, `/var/run/docker.sock`, and `/run/libvirt`. The runner needs
host network administration for its `C3T-ACCESS` iptables chain. The host owns the
parent deny rules. An API outage does not remove already recorded completions.

## Internal API

All routes require `Authorization: Bearer <runner key>`. Request bodies are JSON.

| Route | Request | Result |
|---|---|---|
| `GET /health` | none | Docker availability, free space, instance count |
| `POST /workspace` | `uid` (account name), `index`, `unix_uid`, `unix_gid`, `section`, optional `token` | Workspace container name and IP |
| `POST /stage` | `exercise` (ID or mapping containing ID) | Validate deployed manifest; stage shared teaching files |
| `POST /start` | Identity fields plus `exercise` | Instance ID, target IP, profile, expiry and workspace |
| `POST /reset` | Same as start | Fresh personal target/workspace; home preserved |
| `POST /verify` | `uid`, `exercise_id`, `task_id`, optional `artifact_path` | `accepted`, `evidence`, infrastructure `error` boolean |
| `POST /extend` | `uid`, `exercise_id`, `expires_at` | Expiry limited to 60 minutes and the exercise close time |
| `POST /reap` | optional `wipe_demo: true` | Remove expired targets and VM overlays; optionally wipe demo |
| `POST /teardown` | optional `exercise_id`, optional `uid`; `wipe_workspace: true` only with `uid` | Remove matching instances; explicit account wipe removes its home |
| `POST /disable` | `uid`, optional `wipe_home: true` | Stop all account resources, revoke range access; preserve home unless explicitly wiped |

Host compatibility aliases accept `user` plus numeric `uid`/`gid`, and `/check`
returns `passed`/`output` alongside the canonical verification fields. The runner
always reloads the deployed exercise from disk. Client-supplied checker commands,
paths, flags and altered exercise mappings cannot override deployed definitions.

The API enforces exercise opening times, assessment attestation, active accounts,
roles and allowed operations. Runner credentials are therefore as sensitive as
host root credentials. Do not place them in a workspace or verifier image.

## Workspace and target boundaries

Account indices and Unix UIDs are permanently recorded in
`/srv/c3t/runner/state.json`. Reusing either for another account is refused. Cadet
indices are 1–20 and 27–46; 21–25 are the visitor slots and the
operator-approved demo index is 26. Each bridge is named
`c3t-u<index>`, with subnet `172.24.<index>.0/24`, workspace `.10`, personal target
services `.20` through `.27`, and a temporary verifier `.30`. Only one personal
exercise target runs per account at a time; multiple shared or workspace exercises
can remain open.

Workspaces run as their host UID/GID, with a bind-mounted 0700 persistent home.
Host ext4 user quotas therefore charge cadet writes to the correct account. The
root filesystem is writable so a cadet can install packages; what they write there
as root is outside their quota, so `c3tctl reap` resets any workspace whose writable
layer passes `workspace_layer_kib`, and `c3tctl monitor` resets any past 1 GiB when
the disk falls below 15% free. Linux capabilities are dropped; the Docker socket,
host root and platform secrets are absent. The only credential
is that account's short-lived API token at `/run/c3t/token`. Reset preserves the
home. The demo nightly wipe and visitor expiry must call the corresponding wipe
operation, not merely remove a running container.

Kali must be built with an operator-chosen immutable digest:

```sh
docker build -f deploy/workspace/Dockerfile \
  --build-arg KALI_IMAGE=kalilinux/kali-rolling@sha256:YOUR_VERIFIED_DIGEST \
  -t c3t-workspace:local .
```

The runner consumes a deliberately constrained Compose subset. Each target
service needs a staged `image`. Accepted fields are `build` (used only during
staging), `image`, `command`, `entrypoint`, `environment`, `hostname`, `working_dir`,
`user`, `read_only`, `mem_limit`, `cpus`, `depends_on`, `expose`, and `volumes`.
Commands are argument lists. Entrypoint contains one executable; put its arguments
in `command`. `depends_on` is informational: define services in dependency order
and make each service retry dependencies. Compose interpolation is refused.
Built image names must start with `c3t-exercise/`. Prebuilt targets may instead use
an immutable `image@sha256:digest` reference. Exercise images cannot overwrite
platform/workspace/database image tags during promotion.

The runner owns all networks, addresses, names, runtime limits and publication.
Target `volumes` are only exercise-relative regular files mounted read-only, in
`source:/absolute/destination:ro` form. Privileged containers, Docker socket mounts,
host networking, devices, published ports, writable host binds and named volumes
are refused. Image-defined anonymous volumes are destroyed with their instance.
For Docker/kernel lessons requiring runtime administration, use a VM target;
never give a workspace the host Docker socket.

Targets default to 512 MiB, one CPU and 256 PIDs, with bounded Docker logs. An
individual service can request 64–4096 MiB and 0.1–4 CPUs. The runner enforces an
aggregate target ceiling of 32 GiB and 32 CPUs (configurable using
`C3T_MAX_TARGET_MEMORY_MIB` and `C3T_MAX_TARGET_CPUS`) and refuses new starts below
15% free storage. `C3T_OWNER` names the contact shown in the refusal.

Networking has no masquerade or internet DNS. Personal targets lose `NET_RAW` to
prevent source address spoofing across firewall permissions. `c3t-shared` uses
`172.23.0.0/24`; its permitted workspace and verifier source addresses are recorded
only while an instance has an active TTL. Shared targets are reference-counted.
Independent cadet starts use separate reentrant account locks; Docker/VM waits do
not hold the state lock. Shared allocation and per-VM slots have their own locks,
while state writes, aggregate reservations and firewall replacement are serialized.
The runner checks expiry every 30 seconds as well as via the host reap timer.
`network.attack_from` creates the documented section exception for the exercise
TTL. Shared and section targets require an administrator to reset them.

## Inputs, flags and verifiers

`POST /stage` copies an exercise's `files/` once into
`/srv/c3t/materials/<id>/files`; all workspaces mount this materials tree read-only.
`~/exercises/<id>` points to the staged input directory. The full exercise repo,
known-good solutions and checkers are never mounted in a cadet workspace.

Large, content-addressed inputs may be declared explicitly:

```yaml
files:
  - name: capture.pcap
    path: reference/capture.pcap   # relative to /srv/c3t/artifacts
    sha256: REPLACE_WITH_VERIFIED_SHA256
```

Staging verifies the digest and hardlinks the immutable artifact into materials
on the same filesystem. No per-cadet copies are made. Keep artifact inputs
immutable and exclude binary blobs over 10 MB from git. Ordinary `files/` entries
must not contain symlinks. Removing obsolete staged inputs is an operator task;
restaging overwrites current files without destroying unrelated cadet work.

Personal-container flags are planted as root inside the target. Workspace-only
flags must use `/home/cadet/...`. HMAC input is exactly
`account_name:exercise_id:task_id`, with the secret from `/etc/c3t/secret`. Flags
never enter image layers, Docker command arguments or container environment.
Shared and VM tasks currently use script, artifact or manual verification;
their manifests reject per-cadet flag planting explicitly.

Every checker runs in a separate disposable container, using the cadet's UID,
read-only root and mounts, no capabilities or privilege escalation, a 512 MiB
memory limit, one CPU, 64 PIDs and a 30-second wall-clock deadline. The runner
removes the checker even when the Docker client times out. It drains stdout and
stderr but retains at most 16 KiB of evidence. Environment:

```text
C3T_CADET=<account name>
C3T_TASK=<task ID>
C3T_TARGET=<target IPv4, or empty for profile none>
C3T_WORKDIR=/work
C3T_ARTIFACT=/artifact       # present only for an uploaded file
```

`/work` is the cadet's persistent home, `/exercise` contains trusted checker
sources, and `/artifact` is one API-stored file. All are mounted read-only.

`/exercise` is not the whole staged exercise. It holds the directory the checker
is in (`/exercise/checks/` for a lab) and the evidence (`/exercise/files/`), and
nothing else: `exercise.yml` carries every accepted answer and `offline/` is the
lead's key, and a checker runs as the cadet on files the cadet wrote. Keep a
checker's data beside it, and never print back what a cadet's file contains.
Stored artifacts need read access for the cadet UID (the API writes mode 0644
inside its non-cadet-accessible artifact directory). Paths outside the exercise
or artifact directory, including symlink escapes, are rejected.

Exit 0 passes. Exit 1 is a clean, expected task failure. Other exits and timeouts
are recorded as infrastructure errors with a prompt to seek manual SL review.
Use exit 1 for rejected solutions; do not use an unhandled shell/grep error as a
substitute for a clear rejection message.

## VM profile

Import operator-prepared Linux qcow2 images into `/srv/c3t/golden`. The platform
does not invent challenge images, Samba credentials or golden-image contents.
Each golden needs DHCP on its first virtio network interface and an enabled
`qemu-guest-agent`. Guest-agent responsiveness is required before a start returns.
Prestage and test these images before the practice window.

```yaml
target:
  profile: vm
  golden: ubuntu-24.04.qcow2
  golden_sha256: REPLACE_WITH_VERIFIED_SHA256
  scope: personal                 # personal or section
  memory_mib: 2048
  vcpus: 2
  ttl_minutes: 130
```

The host must provide isolated libvirt network `c3t-range`, bridge `c3t-range`,
subnet `172.22.0.0/24`, DHCP, and the `clean-traffic` nwfilter. The existing libvirt
default network is untouched. Personal addresses are `.21`–`.66` (index + 20);
section addresses are `.200`–`.203` in black/gold/grey/red order. MAC addresses are
`52:54:00:c3:00:<last IPv4 octet in hex>`. The runner creates DHCP reservations,
qcow2 overlays, persistent domains and per-VM anti-spoof filters. It destroys
domains, removes reservations and deletes overlays/XML on expiry or teardown.
Golden SHA-256 is verified before each new domain; prewarming is recommended for
large images. Section peers share one domain until the last participant expires.

## Exercise CI

The Gitea broker uses a disposable isolated KVM worker, with the harness and runner
installed from trusted platform code. An exercise PR can change its Dockerfile,
fixtures and verifiers, so neither the worker nor its Docker daemon may be the
production runner. Gitea status credentials stay with the external broker.

```sh
C3T_CI_DISPOSABLE=1 python3 /opt/c3t/deploy/ci/test_exercises.py \
  --repo /work/submitted-repo --commit EXACT_COMMIT_SHA \
  --output /work/result.json
```

The worker starts clean with Docker, iptables, Python/PyYAML, the prebuilt Kali
workspace and all required image bases cached. Builds run with no build network;
use approved prebuilt dependency images. VM exercises additionally require
nested KVM, libvirt and the specified golden image. Missing dependencies fail CI.
The exercise repository must include `ci/images.lock`, with one immutable
`registry/image@sha256:<64 lowercase hex digits>` reference per line (comments
start with `#`). The broker compares those references with an operator-approved
allowlist and transfers approved image archives into the guest. The harness
verifies every referenced image exists locally; it does not pull images.

Each exercise supplies `ci/solve.sh`; exercises with automated checkers also
supply `ci/break.sh`. Fixtures run as UID 2001 in the disposable workspace with
`C3T_WORKDIR=/home/cadet` and `C3T_TARGET` set. `solve.sh` creates known-good
evidence; `break.sh` replaces it with deliberately bad evidence. For artifact
tasks both fixtures must leave a file at the task's `upload` path. The harness
requires every checker to accept good evidence and cleanly reject bad evidence,
verifies flag planting/account binding, and reports manual tasks as human checks.
Missing exercises or fixtures fail; an empty test suite cannot produce success.
The broker must associate the result with the exact submitted SHA before posting
`c3t/exercise` status. A locally supplied result file is not an approval.
Successful CI also exports the tested target images to
`/tmp/validated-images.tar` and records each image ID plus the archive SHA-256 in
the result. Production loads that archive and checks those identities; rebuilding
or pulling a fresh target at deployment would invalidate the CI evidence.

Local unit checks use a fake Docker/libvirt boundary and real bounded subprocess
tests. They do not establish live campus isolation, image boot readiness, disk
quota enforcement or the 25-cadet latency objective. Run the design's acceptance
tests on the isolated Ubuntu host before practice; use `nmap -sT` from workspaces
because raw packet capabilities are intentionally absent there.
