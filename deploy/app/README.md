# C3T application

Two independent FastAPI processes use the same source image. `app.api:app` records
work; `app.web:app` renders Jinja pages using a SELECT-only PostgreSQL role. The
web process has neither the host administration credential nor the flag secret.
See `../compose.yml` for the executable deployment wiring.

The API and runner are private services. Only the host wrapper can mint a workspace
token after SSH authentication. A cadet cannot choose another account identity in
an API request. Tokens expire after 12 hours; roster key, section, role, or active
state changes invalidate all previous API and browser sessions for that account.

## Processes and configuration

The image build context is the repository root:

```bash
docker build -f deploy/app/Dockerfile -t c3t-platform:local .
```

Both processes need `DATABASE_URL` and `C3T_TIMEZONE=America/New_York`. The API uses
the writing role, the web process uses `c3t_web` (SELECT only). Secrets are mounted
as files, readable to container UID/GID 10001, under a root-only host directory.

| Environment | Default |
| --- | --- |
| `C3T_SECRET_FILE` | `/etc/c3t/secret` |
| `C3T_HOST_KEY_FILE` | `/etc/c3t/host-token` |
| `C3T_RUNNER_KEY_FILE` | `/etc/c3t/runner-token` |
| `C3T_WEB_KEY_FILE` | `/etc/c3t/web-token` |
| `C3T_WEB_SESSION_KEY_FILE` | `/etc/c3t/web-session-key` |
| `C3T_RUNNER_URL` | `http://c3t-runner:8090` (Compose uses host bridge address) |
| `C3T_API_URL` (web) | `http://c3t-api:8000` |
| `C3T_PUBLIC_URL` | `https://172.31.1.2` |
| `C3T_ARTIFACTS` | `/srv/c3t/artifacts` |

API and web share only the web exchange and session-signing secrets. The web
process receives artifacts as a read-only mount. Uploaded files are addressed by
SHA-256, limited to 10 MiB, never executed by the API, and downloaded only after
checking the requester's access to the owning record. The runner mounts one
artifact into its verifier sandbox. Large lab datasets are provisioned separately.

The TLS proxy is `172.21.0.50`; the web uvicorn command trusts forwarded protocol
headers only from that address. The `/` view is unauthenticated and contains only
section aggregates. All individual views and authentication exchanges require
HTTPS. Authentication links are single use and expire in five minutes; cookies
are Secure, HttpOnly, SameSite=Strict, expire after 12 hours, and contain a signed
account/version/expiry tuple. The dashboard process makes no changes: it has no POST
route and a SELECT-only database role. Two browser pages served by the API do write:
`/drop`, where a cadet hands in a file from a laptop, and `/decks/upload`, where a Section
Leader or above replaces a published deck.

Every detail page reads PostgreSQL directly when the API is down, with a stale
banner. If the database itself is down, detail views fail closed because account
revocation cannot be checked; the public view may show its last cached aggregate.

## Host integration

Use `Authorization: Bearer <host-token>` for `/internal/*`, except the web exchange,
which accepts only the separate web token. JSON shapes:

| Endpoint | Payload / purpose |
| --- | --- |
| `POST /internal/roster` | `{cadets:[{uid,full_name,section,roles,active,index,unix_uid,unix_gid,key_digest}]}`; complete roster, missing users disabled, permanent indices cannot be reassigned |
| `POST /internal/practices` | `{practices:[{id,date,lesson,lead,kind,window_start,window_end}]}`; schedule independent of approved exercises |
| `POST /internal/exercises` | `{definition:<approved exercise mapping>}`; trusted host must validate checker CI and stage files before this call |
| `POST /internal/login` | `{uid,source_ip,key_fp,session_id}`; returns `{token,expires_at,uid,section}` and records draft attendance only within scheduled practice windows |
| `POST /internal/async-load` | `{windows:[{id,opens,closes}],assignments:[{window_id,section,machine,category,difficulty,ai_allowed}],targets:[{window_id,section,path,percent}]}`; targets may be absent until known |
| `POST /internal/thm` | `{uid,percent,path?,note?,set_by?}`; admin attribution, with optional invoking cadet account |
| `POST /internal/health-state` | `{name:'range', 'deployment' or 'brief',data:{...}}`; the public page shows only `disk_free_percent` and `running_instances` from `range` and a count of platform problems from `brief` |
| `GET /internal/plans` | Section plans written with `c3t plan` and waiting to become pull requests |
| `POST /internal/plans/result` | `{state:'submitted' or 'failed',...}`; what the host did with one of those plans |
| `GET /internal/target-requests` | Boxes Section Leaders have asked for |
| `POST /internal/target-requests/decide` | `{state:'open','building','done' or 'declined',...}` for one request |
| `GET`, `POST /internal/thm-exemptions` | Sections excused from the TryHackMe target, and the reason |
| `POST /internal/retire-exercise` | Remove a deployed exercise the calendar no longer contains |
| `POST /internal/instances-destroyed` | `{exercise_id?,uid?,reason?}` after a successful runner teardown; requires at least one scope filter, and applies both if supplied |
| `GET /internal/report?week=true&date=YYYY-MM-DD` | Team AAR JSON and ready-to-copy `text` |
| `GET /internal/export?semester=fall26` | Full record export; semester is a label for this single academic-year database, not a filter |
| `POST /internal/web-exchange` | `{token}` using the **web token**; atomically consumes a single-use link and returns signed `session` |

Dates and timestamps must carry an explicit UTC offset where applicable. Used
exercises cannot be edited in place, and assessment definitions are immutable
from first deployment. Copy them to a new ID when changing the instrument.

The runner contract is `/start` and `/reset` with
`{uid:<account name>,index,unix_uid,unix_gid,section,exercise:<definition>}`,
`/verify` (also answered at `/check`) with `{uid,exercise_id,task_id,artifact_path?}`, and
`/extend` with `{uid,exercise_id,expires_at}`. Around those sit the calls that manage what a
target runs beside: `/workspace` and `/rebuild` for a cadet's own container, `/stage` for an
approved exercise, `/reap` and `/teardown` for instances, `/disable` for an account, and
`GET /health`. `deploy/runner/service.py` is the reference for their bodies. The runner
reloads trusted staged manifests and enforces isolation; the API owns authorization,
schedule, attestation, and records.

Per-cadet flags are planted in `personal` targets or a `none` profile's workspace.
Shared targets cannot safely hold personalized flags, and VM guest flag planting
is not implemented. Those profiles use script, artifact, or manual verification;
the deploy validator rejects unsupported flag configurations explicitly.

## Cadet and staff workflow

The `c3t` CLI is copied into the Kali workspace. It is stdlib-only apart from
`c3t plan --file`, which needs PyYAML. Host injection supplies
`C3T_API_URL=http://172.21.0.10:8000` and `C3T_TOKEN_FILE=/run/c3t/token`. No arguments
shows the menu. Global options precede commands:

```bash
c3t --exercise 2026-09-21-networking tasks
c3t --color never progress
c3t --json status
c3t help sl
```

Every command is listed by `c3t help`, and documented for the person who types it in the
role manuals (`c3t howto`). For a cadet they are `status`, `lab`, `tasks`, `start`, `submit`,
`check`, `upload`, `evidence`, `notes`, `hint`, `reset`, `extend`, `history`, `exercises`,
`boards`, `drills`, `decks`, `attest --agree`, `web`, `console`, `desktop`, `htb`, `thm`,
`async`, `profile`, `welcome`, `howto` and `help`. Assessment starts require the explicit attestation; hints are
disabled, the projector suppresses assessment standings, and task timing is kept.
Red → Grey → Gold → Black is the tier ladder. Cadets may attempt any task; required
minimums follow `all`, `grey+`, `gold+`, and `black`. A spring lab uses two tiers only:
`all`, the core everybody finishes, and `stretch`, which is required of nobody. Required
notes are reflected in the release readiness signal, independently of the task minimum.

Section Leaders use `roster`, `roster confirm`, `progress`, `review`, `report`,
`htb review`, and `thm set` within their own section. XO, CIC, and platform owner
have team scope. Guests always retain self-only access and are excluded from team
aggregates and timing; demo work is excluded from every personal report.

Attendance confirmation accepts `--present USER` for a person working on demo,
as well as `--late USER`, `--absent USER` and `--excused USER REASON`. Seen logins produce the
draft, never the confirmed record. HTB `root --notes` requires a writeup. Staff
confirmation and self-reports remain distinct, and THM retains every change.

Manual decisions name the exercise, because task numbers start at 1 on every one of them:
on a night with Drill Boards a sign-off with no `--exercise` is refused.

```bash
c3t --exercise 7 review a.cadet --task 4 --accept --reason 'Method and evidence reviewed'
c3t --exercise board review a.cadet --task 2 --accept --reason 'Explained the flags'
c3t review a.cadet --download SHA256 --output submitted-report.txt
c3t htb review a.cadet --confirm
c3t report --week
```

Flag rejections and broken verifiers remain attempts. A verifier error is labelled
as a platform failure and may be resolved by staff review. Staff decisions and
resets are audited. The CLI uses visible status words/markers in addition to colour;
NO_COLOR, TERM=dumb, non-TTY output, and `--color` behave consistently.

## Verification

```bash
python -m pip install -r deploy/app/requirements.txt pytest
python -m pytest deploy/tests/test_api_policy.py
C3T_TEST_DATABASE_URL=postgresql://... python -m pytest deploy/tests/test_api_integration.py
```

Integration tests create and drop isolated random schemas in a disposable test
database. They exercise actual SQL transactions, all five verifier paths,
attendance confirmation, authorization, key revocation, HTB/THM provenance,
single-use web tokens, API-down rendering, and assessment gates. Runner calls
are replaced at the HTTP boundary; actual container/VM isolation and campus egress
tests must be run on the Ubuntu host using the infrastructure acceptance workflow.
