#!/usr/bin/env python3
"""Turn `virt-ls -lR --uids --time-t` into the listing a cadet reads: names, modes, UTC times.

    listing.py RAW PASSWD GROUP > listing.txt
"""
import datetime
import sys

KEEP = ('/etc/sudoers.d', '/etc/systemd/system', '/usr/local/bin', '/usr/local/sbin', '/opt/portal', '/srv/portal',
        '/root/.ssh', '/home', '/tmp', '/var/backups')
SKIP = ('.wants', '.requires', '/tmp/.', '/tmp/snap', '.bash_logout', '.bashrc', '.profile', '/etc/sudoers.d/README',
        '/var/backups/apt', '/var/backups/dpkg', '/var/backups/alternatives', '/snap')


def names(path):
    return {int(p[2]): p[0] for p in (line.split(':') for line in open(path).read().splitlines()) if len(p) > 2}


def when(value):
    return datetime.datetime.utcfromtimestamp(int(value)).strftime('%Y-%m-%d %H:%M:%S')


def mode(kind, octal):
    bits = int(octal, 8)
    text = ''.join(letter if bits & (1 << (8 - i)) else '-' for i, letter in enumerate('rwxrwxrwx'))
    if bits & 0o1000:
        text = text[:-1] + ('t' if text[-1] == 'x' else 'T')
    return kind + text


users, groups = names(sys.argv[2]), names(sys.argv[3])
rows = []
for line in open(sys.argv[1]).read().splitlines():
    parts = line.split(None, 8)
    if len(parts) != 9 or parts[0] == 'l':
        continue
    kind, octal, size, uid, gid, _, mtime, ctime, path = parts
    if not path.startswith(KEEP) or (any(skip in path for skip in SKIP) and path != '/tmp/.r'):
        continue
    rows.append((path, f"{mode(kind, octal)}  {users.get(int(uid), uid):<10} {groups.get(int(gid), gid):<10} "
                       f"{size:>7}  {when(mtime)}  {when(ctime)}  {path}"))
print('# portal01: owner, mode and times for the directories that matter, read from the disk after it')
print('# was powered off. Times are UTC. "modified" is when the contents last changed; "changed" is')
print('# when the contents, or the owner, the mode or the name, last changed.')
print('#')
print(f"# {'mode':<8}  {'owner':<10} {'group':<10} {'size':>7}  {'modified':<19}  {'changed':<19}  path")
for _, text in sorted(rows):
    print(text)
