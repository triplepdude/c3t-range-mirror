#!/usr/bin/env python3
"""Enable the design's ext4 root quotas without overwriting existing quota files."""
import os
from pathlib import Path
import shutil
import re
import subprocess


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


if __name__ == '__main__':
    main()
