#!/usr/bin/env python3
"""What the capstone's report checker compares against, and a check that the evidence is whole.

The evidence in files/ is not made here. It is what one staged incident left behind:
image/make.sh says how, and why the same bytes do not come out twice. This does the two
things that depend on it:

    python3 labs/ir-capstone/build.py

1. Writes checks/report.digests. The checker has to know that a report names the address,
   the page, the script, the account, the service, the port and the file; it must not be
   holding those values where a mistake in a checker could print them. So it holds the
   SHA-256 of each, and hashes the words of the report.
2. Confirms the evidence still says what lab.yml, the guide and KEY.md say it says, so a
   rebuilt incident cannot quietly disagree with its own answer key.
"""
import hashlib
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = HERE / 'files'

# What a report's Indicators section has to name, and every spelling of it that counts.
INDICATORS = (
    ('the address the intruder came from', ('203.0.113.77',)),
    ('the page they got in through', ('tools/lookup',)),
    ('the script sudo ran for them', ('portal-backup',)),
    ('the account they made', ('svc-update',)),
    ('the service that calls home', ('portal-metrics',)),
    ('the port it calls', ('8443',)),
    ('the file they took', ('customers.tgz', 'customers.csv')),
)


def digest(word):
    return hashlib.sha256(word.lower().encode()).hexdigest()


def write_digests():
    lines = ['# sha256 of each indicator a report has to name. Written by build.py; the values',
             '# themselves are deliberately not in this directory.']
    lines += [f'{digest(word)}  {label}' for label, words in INDICATORS for word in words]
    (HERE / 'checks/report.digests').write_text('\n'.join(lines) + '\n')


def check_evidence():
    """Each fact the tasks rest on, read back out of the evidence the way a cadet would."""
    access = (FILES / 'logs/access.log').read_text().splitlines()
    auth = (FILES / 'logs/auth.log').read_text()
    intruder = '203.0.113.77'
    theirs = [line for line in access if line.startswith(intruder + ' ')]
    missing = [line for line in theirs if '" 404 ' in line]
    assert len(missing) > 200, 'the scan is the loudest thing in the log for pages that are not there'
    others = max(sum(1 for line in access if line.startswith(client + ' ') and '" 404 ' in line)
                 for client in {line.split()[0] for line in access} - {intruder})
    assert others < 10, 'nobody else comes close'
    found = {line.split()[6].split('?')[0] for line in theirs if '" 200 ' in line and 'host=' in line}
    assert found == {'/tools/lookup'}, found
    assert any('stage.sh' in line for line in theirs)
    assert 'COMMAND=/usr/local/sbin/portal-backup' in auth
    assert 'new user: name=svc-update' in auth and "add 'svc-update' to group 'sudo'" in auth
    assert 'Power key pressed' in auth.splitlines()[-3]

    def clock(text):
        hours, minutes, seconds = (int(part) for part in text.split(':'))
        return hours * 3600 + minutes * 60 + seconds
    first = clock(re.search(r':(\d\d:\d\d:\d\d) ', theirs[0]).group(1))
    root = clock(re.search(r'(\d\d:\d\d:\d\d) portal01 sudo:', auth).group(1))
    assert 59 <= root - first <= 61, f'first request to root is {root - first} s; lab.yml accepts 59 to 61'

    listing = (FILES / 'disk/listing.txt').read_text()
    assert re.search(r'^-rwxrwxr-x  root +portal .* /usr/local/sbin/portal-backup$', listing, re.M)
    assert 'harborlight' in (FILES / 'disk/root/.ssh/authorized_keys').read_text()
    assert (FILES / 'disk/tmp/.r').is_file()
    app = (FILES / 'disk/opt/portal/app.py').read_text().splitlines()
    assert 'shell=True' in app[60] and sum('shell=True' in line for line in app) == 1, 'task 15 says line 61'
    unit = (FILES / 'disk/etc/systemd/system/portal-metrics.service').read_text()
    assert 'ExecStart=/usr/local/bin/portal-metrics' in unit
    assert "('203.0.113.77', 8443)" in (FILES / 'disk/usr/local/bin/portal-metrics').read_text()

    capture = (FILES / 'portal01.pcap').read_bytes()
    assert b'POST /upload/customers.tgz' in capture and b'Harbor-Lights-9' in capture
    for name in ('logs/access.log', 'logs/auth.log', 'logs/syslog'):
        assert b'\x00' not in (FILES / name).read_bytes(), f'{name} has NUL bytes: the machine did not stop cleanly'
    return len(theirs), len(missing), root - first


if __name__ == '__main__':
    write_digests()
    requests, refused, seconds = check_evidence()
    print(f'checks/report.digests written: {sum(len(words) for _, words in INDICATORS)} digests for '
          f'{len(INDICATORS)} indicators')
    print(f'evidence agrees with the key: {requests} requests from the intruder, {refused} of them for '
          f'pages that are not there, root {seconds} s after the first')
