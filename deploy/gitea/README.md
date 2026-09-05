# Private authoring and CI

After the platform starts, run:

```sh
sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/bootstrap.py
```

This initializes a private c3t organization, c3t-roster and c3t-exercises, installs a
10 MB admission hook, and protects main with one approved review and a successful
c3t/exercise status. Initial repositories contain instructions and an empty roster with
five disabled visitors. They contain no invented cadets, keys or deployable challenges.

The initial administrator is c3t-platform. Its generated login details are root-readable
in /etc/c3t/gitea-initial-admin.txt and the API token is in /etc/c3t/gitea-token. These
credentials never enter git, a workflow or the CI worker. Create the named XO/CIC accounts
in the private Gitea admin UI, then rerun bootstrap with --approver <username> for each
authorized approver. Section Leaders need write access to their authoring repositories.
The bootstrap does not silently create accounts for people whose names are unknown.

Bootstrap clones approved main into root-owned /srv/c3t/roster and /srv/c3t/exercise-source. Their
Git configuration verifies TLS using /etc/c3t/tls/server.crt. The root-only credential
helper /etc/c3t/git-credential releases the token only for HTTPS on 172.31.1.2 and those
two repository paths. URLs and .git/config contain no token. Existing clones with a
different origin, symlink destination or non-root owner are refused.
The runner reads only separately staged immutable definitions under /srv/c3t/exercises.
Fetching a new Git commit cannot change the files beneath an active exercise instance.

The root CI controller polls open PR heads and main through the authenticated Gitea API.
It validates roster data without executing it. Exercise tests run through the separately
installed deploy/ci/run-job.sh in a disposable KVM guest, using the platform's trusted
harness. The guest receives only the candidate archive and synthetic test secrets.
The controller requires both a successful exit and a passing result naming the exact SHA
before posting success. A merged main commit is tested independently before deployment.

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
