#!/usr/bin/env python3
"""Make files/ for the range check, the same bytes every time.

    python3 labs/range-check/build.py

Needs gcc for the one binary. Everything else is the standard library and labkit. The
answers these files hold are in lab.yml; if you change a word here, change it there, and
`sudo c3tctl lab prove range-check` will tell you if the two disagree.
"""
import base64
import codecs
import hashlib
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from labkit import pcap                                           # noqa: E402

FILES = HERE / 'files'
CHECK_WORD = 'quillback'
ASKED = 'checkin.pc8-prep.example'
PLAIN = 'the range is ready when you are'
PHRASE = 'greenlight-427'


def readme():
    (FILES / 'README.txt').write_text(f'''C3T range check - evidence directory - check word: {CHECK_WORD}

This is what a lab's evidence looks like. Every cadet gets the same files, read-only, at
this path. Work on copies in your home directory; anything you write there is yours and
survives every rebuild of your workspace.

  README.txt     this file
  sample.bin     4096 bytes to hash
  hello.pcap     a very short packet capture
  encoded.txt    one line, encoded three times over
  toolcheck      a small program that says something when it runs
  toolcheck.c    is not here: you do not need the source to run a program
''')


def sample():
    rng = random.Random(2027)
    (FILES / 'sample.bin').write_bytes(bytes(rng.randrange(256) for _ in range(4096)))


def capture():
    """One name looked up, then one page fetched from the answer. Nine seconds, 20 frames."""
    cap = pcap.Capture(start=1799166600.0)             # Tue 05 JAN 2027, 1630 UTC
    lan = pcap.Lan('10.20.30.0/24', gateway='10.20.30.1')
    laptop, resolver = pcap.Host('10.20.30.57'), pcap.Host('10.20.30.2')
    site = pcap.Host('198.51.100.27')
    rng = pcap.seeded(505)
    lan.who_has(cap, laptop, resolver)
    lan.dns(cap, laptop, resolver, ASKED, [site.ip], rng, gap=0.4)
    lan.who_has(cap, laptop, lan.gateway, gap=0.002)
    talk = lan.tcp(cap, laptop, site, 51834, 80, rng, rtt=0.0131)
    talk.open(gap=0.003)
    talk.client(pcap.http_request('GET', '/status', ASKED), gap=0.001)
    talk.server(pcap.http_response(200, b'{"range":"up","practice":"spring kickoff"}\n',
                                   kind='application/json'), gap=0.021)
    talk.close(gap=8.2)
    cap.write(FILES / 'hello.pcap')


def encoded():
    """ROT13, then hex, then base64. Undo them in the other order."""
    rotated = codecs.encode(PLAIN, 'rot13')
    (FILES / 'encoded.txt').write_text(base64.b64encode(rotated.encode().hex().encode()).decode() + '\n')


def binary():
    """A program whose only output is not in it as text: `strings` finds nothing to hand in."""
    hidden = ', '.join(str(ord(c) ^ 0x5A) for c in PHRASE)
    source = f'''#include <stdio.h>
static const unsigned char said[] = {{ {hidden} }};
int main(void) {{
    for (unsigned i = 0; i < sizeof said; i++) putchar(said[i] ^ 0x5A);
    putchar('\\n');
    return 0;
}}
'''
    with tempfile.TemporaryDirectory() as scratch:
        code = Path(scratch) / 'toolcheck.c'
        code.write_text(source)
        # Static, so it runs on whatever the workspace image becomes, and stripped. The
        # build id is left out because it is a hash of the link and would change the file.
        subprocess.run(['gcc', '-O1', '-static', '-s', '-Wl,--build-id=none', '-o',
                        str(FILES / 'toolcheck'), str(code)], check=True)
    (FILES / 'toolcheck').chmod(0o644)                 # not executable as shipped: task 8 is the chmod


if __name__ == '__main__':
    FILES.mkdir(exist_ok=True)
    readme(), sample(), capture(), encoded(), binary()
    for path in sorted(FILES.iterdir()):
        print(f'{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}  {path.stat().st_size:>8}  {path.name}')
