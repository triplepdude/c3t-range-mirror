#!/usr/bin/env python3
"""Git credential helper restricted to the three private local authoring repositories."""
from pathlib import Path
import sys


def allowed(fields):
    return fields.get('protocol') == 'https' and fields.get('host') == '172.31.1.2' and fields.get('path') in (
        'git/c3t/c3t-roster.git', 'git/c3t/c3t-exercises.git', 'git/c3t/c3t-lessons.git')


def main(argv=None, stream=None):
    argv = sys.argv[1:] if argv is None else argv
    stream = sys.stdin if stream is None else stream
    if argv != ['get']:
        return 0  # Never persist credentials supplied by git's store/erase operations.
    fields = {}
    for line in stream:
        if not line.strip():
            break
        key, separator, value = line.rstrip('\n').partition('=')
        if separator:
            fields[key] = value
    if allowed(fields):
        token = Path('/etc/c3t/gitea-token').read_text().strip()
        print('username=c3t-platform')
        print('password=' + token)
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
