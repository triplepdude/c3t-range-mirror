# Private authoring and CI

After the platform starts, run:

```sh
sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/bootstrap.py
```

This initializes a private c3t organization and three repositories, installs a 10 MB
admission hook, and protects main with one approved review and a successful c3t/exercise
status. Initial repositories contain instructions and an empty roster with five disabled
visitors. They contain no invented cadets, keys or deployable challenges.

| Repository | Holds | Written by | CI |
|---|---|---|---|
| `c3t-roster` | `roster.yml` and public keys | XO, and the host for visitor PRs | parse + `ssh-keygen`, host-side |
| `c3t-exercises` | runnable exercise trees | exercise authors | sealed KVM worker |
| `c3t-lessons` | `sections/<date>/<section>.yml` | Section Leaders | YAML parse, host-side |

All three post the same `c3t/exercise` status context. That is deliberate: the branch
protection rule is identical for all three, so there is no way to create a repository
whose required status nobody ever produces, which would block every merge into it forever.

`c3t-lessons` is the Section Leaders' repository and is data only. Its CI reads named
blobs with `git show` and hands them to `sectionplans.validate_blob`; it never runs
`git archive`, `ci/images.lock` or the worker VM, so a push to it can cause a YAML parse
and nothing else. Its failures are reported to the pull request with the actual message,
because a section plan is text meant to be read off a projector and leaks nothing - unlike
an exercise worker log, which can contain the intended solve path. Nothing in the clone is
ever imported or executed by the host: `c3tctl sections` reads only `sections/*.yml` from
it and the platform's own code comes from /opt/c3t.

The initial administrator is c3t-platform. Its generated login details are root-readable
in /etc/c3t/gitea-initial-admin.txt and the API token is in /etc/c3t/gitea-token. These
credentials never enter git, a workflow or the CI worker. Create the named XO/CIC accounts
in the private Gitea admin UI, then rerun bootstrap with --approver <username> for each
authorized approver. Section Leaders need write access to their authoring repositories.
The bootstrap does not silently create accounts for people whose names are unknown.

Bootstrap clones approved main into root-owned /srv/c3t/roster, /srv/c3t/exercise-source
and /srv/c3t/lesson-source. Their Git configuration verifies TLS using
/etc/c3t/tls/server.crt. The root-only credential helper /etc/c3t/git-credential releases
the token only for HTTPS on 172.31.1.2 and those three repository paths. URLs and
.git/config contain no token. Existing clones with a different origin, symlink
destination or non-root owner are refused.
The runner reads only separately staged immutable definitions under /srv/c3t/exercises.
Fetching a new Git commit cannot change the files beneath an active exercise instance.

The root CI controller polls open PR heads and main through the authenticated Gitea API.
It validates roster data and section plans without executing them. Exercise tests run
through the separately installed deploy/ci/run-job.sh in a disposable KVM guest, using
the platform's trusted harness. The guest receives only the candidate archive and
synthetic test secrets. The controller requires both a successful exit and a passing
result naming the exact SHA before posting success. A merged main commit is tested
independently before deployment.

The candidate's root ci/images.lock must be a subset of the operator's root-owned
/etc/c3t/ci-images.lock. Both contain exact image@sha256:digest references, one per line.
The operator loads approved images deliberately; the broker only inspects them. It writes
approved-images.txt beside source.tar for the worker transfer. No candidate can make the
host pull arbitrary registry content. The trusted workspace image is transferred separately.

There is no Actions worker on the range host. A PR cannot replace the installed harness
or obtain the status token. Status consumers must verify the creator is c3t-platform as
well as context c3t/exercise and success; the context name alone is forgeable by a writer.
After repairing worker infrastructure or the harness, run the controller with --force to
retest failed commits. Job logs live in /srv/c3t/ci/jobs/c3t-exercises/<sha>/worker.log.

The pre-receive hook is root-installed in hooks/pre-receive.d/c3t-blob-limit beside Gitea's
own hook. Gitea's web-based custom hook editor remains disabled. Existing initial files
are preserved on subsequent bootstrap runs, and branch protections are reapplied.

Implementation references: [Gitea CLI administration](https://docs.gitea.com/administration/command-line/),
[branch protection API](https://docs.gitea.com/api/operations/repo-create-branch-protection/),
and [commit status API](https://docs.gitea.com/api/operations/repo-create-status/).
