#!/usr/bin/env python3
"""Root-owned sudo entrypoint: caller identity comes exclusively from sudo."""
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

from common import DATA, request, run


def main():
    import pwd
    if os.geteuid() != 0 or not os.environ.get('SUDO_USER'):
        raise SystemExit('Use c3t-shell from an authenticated account.')
    user = os.environ['SUDO_USER']
    records = json.loads((DATA / 'roster-state.json').read_text())
    record = next((r for r in records if r['uid'] == user and r['active']), None)
    if not record or pwd.getpwnam(user).pw_uid != record['unix_uid']:
        raise SystemExit('Account disabled or roster out of sync; contact the XO.')
    if len(sys.argv) > 1 and sys.argv[1:] != ['--token']:
        raise SystemExit('Unsupported login mode')
    if sys.argv[1:] == ['--token'] and not set(record['roles']) & {'xo', 'cic', 'platform_owner'}:
        raise SystemExit('Host CLI is restricted to platform administrators.')
    source = os.environ.get('SSH_CONNECTION', '').split()
    fingerprint = None
    authfile = os.environ.get('SSH_USER_AUTH')
    if authfile and Path(authfile).name.startswith('sshauth.') and Path(authfile).parent == Path('/tmp'):
        path = Path(authfile)
        if path.is_file() and not path.is_symlink() and path.stat().st_size < 16384:
            # sshd supplied public authentication evidence, never used for authorization.
            evidence = path.read_text()[:16384].strip().splitlines()
            public = next((line.removeprefix('publickey ') for line in evidence if line.startswith('publickey ')), None)
            if public:
                with tempfile.TemporaryDirectory(prefix='c3t-auth-') as tmp:
                    key = Path(tmp) / 'key.pub'
                    key.write_text(public + '\n')
                    fingerprint = run(['ssh-keygen', '-E', 'sha256', '-lf', key], capture_output=True).stdout.split()[1]
    response = request('/internal/login', dict(uid=user, source_ip=source[0] if source else None,
                       key_fp=fingerprint, session_id=str(uuid.uuid4())))
    token = response['token']
    if sys.argv[1:] == ['--token']:
        print(token)
        return
    workspace = request('/workspace', {**record, 'token': token}, runner=True)
    container = workspace.get('container') or workspace.get('name') or f'ws-{user}'
    term = os.environ.get('TERM', 'xterm-256color')
    if not term.replace('-', '').replace('_', '').isalnum():
        term = 'xterm-256color'
    # The token is deliberately NOT passed here. This process runs as root through the
    # NOPASSWD sudoers rule, and its argv is world-readable in /proc for the life of the
    # session, so every cadet logged in at the same time could read everyone else's live
    # bearer token. The runner has already written it to a 0400 cadet-owned file and bind
    # mounts it read-only at /run/c3t/token; the workspace image and cli.py both default
    # to that path, so nothing else has to change.
    # The banner is printed from here, on the host, rather than inside the workspace. It is
    # built from the roster state, which the container has no business holding, and printing
    # it before the exec keeps it off the docker argv and out of the container's environment.
    # A banner must never be the reason a login fails, so anything it raises is swallowed.
    try:
        import motd
        sys.stdout.write(motd.banner(user))
        sys.stdout.flush()
    except Exception:
        pass
    args = ['docker', 'exec', '-it', '--user', f'{record["unix_uid"]}:{record["unix_gid"]}',
            '-e', 'C3T_API_URL=http://172.21.0.10:8000',
            '-e', 'TERM=' + term, '-e', 'HOME=/home/cadet', '-w', '/home/cadet', container,
            # No `c3t status` here. The login card that profile.d prints already says what
            # tonight is and how much of it is done, and it ends with START HERE and the
            # three commands. Running status after it repeated all of that and pushed the
            # one actionable block off the bottom of the screen, so the last thing above a
            # cadet's cursor was a summary with nothing to type. Seven of fifteen cadets
            # typed nothing on 16 SEP; the card exists for them and should be what they see.
            '/bin/bash', '-lc', 'exec /bin/bash -i']
    os.execvp(args[0], args)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        print(f'Range unavailable: {exc}. Contact your Section Leader; use the offline bundle.', file=sys.stderr)
        sys.exit(1)
