#!/usr/bin/env python3
"""Enable the design's ext4 root quotas without overwriting existing quota files."""
import os
from pathlib import Path
import shutil
import re
import subprocess


# The two service accounts that write to this filesystem on a cadet's behalf. A cadet's own
# quota (roster.py) does not follow their files once a service writes them: a hand-in is
# written by the API and a push by Gitea, so without these there was no ceiling on either and
# a loop of uploads could fill the disk the database lives on.
#   10001  c3t-api - every hand-in and every uploaded deck (USER in deploy/app/Dockerfile)
#   10002  Gitea   - every repository (USER_UID in deploy/compose.yml)
# KiB soft, KiB hard, inodes soft, inodes hard. Hard is the ceiling; at it the upload or push
# fails with a sentence, and nothing else on the host notices.
SERVICE_QUOTAS = {
    10001: (20 * 2 ** 20, 24 * 2 ** 20, 200000, 250000),
    10002: (8 * 2 ** 20, 10 * 2 ** 20, 400000, 500000),
}


def configure_fstab(text):
    lines = text.splitlines(keepends=True)
    found = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        body, marker, comment = line.partition('#')
        fields = body.split()
        if len(fields) >= 4 and fields[1] == '/':
            found += 1
            if len(fields) > 6 or any(not field.isdecimal() for field in fields[4:]):
                raise ValueError('malformed root fstab entry: expected device / ext4 options [dump] [pass]')
            if fields[2] != 'ext4':
                raise ValueError('root must be ext4; configure filesystem-specific quotas explicitly')
            options = fields[3].split(',')
            if 'noquota' in options or any(option.startswith(('usrjquota=', 'grpjquota=', 'jqfmt=')) for option in options):
                raise ValueError('root has a conflicting quota configuration; resolve it before enabling user quotas')
            for option in ('usrquota', 'grpquota'):
                if option not in options:
                    options.append(option)
            fields[3] = ','.join(options)
            lines[i] = '\t'.join(fields) + ('  #' + comment.rstrip('\n') if marker else '') + '\n'
    if found != 1:
        raise ValueError('expected one ext4 / entry in /etc/fstab')
    return ''.join(lines)


def main():
    fs = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '/'], text=True).strip()
    if fs != 'ext4':
        raise SystemExit('Expected ext4 on /; no fstab or quota changes made')
    data_mount = subprocess.check_output(['findmnt', '-n', '-o', 'TARGET', '-T', '/srv/c3t'], text=True).strip()
    if data_mount != '/':
        raise SystemExit('/srv/c3t is on another filesystem; configure its quota mount explicitly before installation')
    fstab = Path('/etc/fstab')
    original = fstab.read_text()
    revised = configure_fstab(original)
    if original != revised:
        if not Path('/etc/fstab.pre-c3t').exists():
            shutil.copy2(fstab, '/etc/fstab.pre-c3t')
        Path('/etc/fstab.c3t-new').write_text(revised)
        os.chmod('/etc/fstab.c3t-new', 0o644)
        os.replace('/etc/fstab.c3t-new', fstab)
        subprocess.run(['mount', '-o', 'remount', '/'], check=True)
    state = subprocess.run(['quotaon', '-p', '/'], capture_output=True, text=True)
    if not re.search(r'user quota on .+ is on', state.stdout):
        if not Path('/aquota.user').exists():
            subprocess.run(['quotacheck', '-cugm', '/'], check=True)
        subprocess.run(['quotaon', '-v', '/'], check=True)
    for uid, limits in SERVICE_QUOTAS.items():
        subprocess.run(['setquota', '-u', str(uid), *map(str, limits), '/'], check=True)


if __name__ == '__main__':
    main()
