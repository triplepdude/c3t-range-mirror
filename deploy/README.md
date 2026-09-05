# BFE-Server deployment

Scripts and compose files that stand up BFE-Server (`172.31.1.2`). Build them against
[`../docs/BFE-Server.md`](../docs/BFE-Server.md), which is authoritative for the design.

Expected contents as the build proceeds:

| Path | Purpose |
|---|---|
| `compose.yml` | `c3t-db`, `c3t-api`, `c3t-web`, `c3t-runner`, `c3t-gitea` |
| `workspace/Dockerfile` | The Kali workspace image every cadet gets a shell in |
| `host/` | sshd config, `c3t-shell`, systemd units and timers, quota setup |
| `schema.sql` | The PostgreSQL schema from section 14 of the spec |
| `c3tctl` | Admin CLI: deploy, teardown, roster sync, reports, backup, doctor |

Nothing in here is written yet. The build order is section 21 of the spec; the minimum
viable set for 21 SEP is accounts, `c3t-shell`, the Kali workspace, and
`c3t start/tasks/submit/status` with attendance.
