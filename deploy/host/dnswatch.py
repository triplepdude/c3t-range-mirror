#!/usr/bin/env python3
"""Notice a cadet workspace asking for an AI assistant, and tell the CIC at their next login.

WHY THIS EXISTS. The practical exercises are graded on what a cadet can do at a shell. A
workspace that resolves chatgpt.com in the middle of a timed recon task is worth knowing
about, and worth knowing about the same night rather than at the end of the season.

WHERE IT WATCHES, and why not somewhere more obvious. Not in a resolver. A cadet has root
inside their own container and can point resolv.conf wherever they like, or skip the stub
resolver entirely with `dig @8.8.8.8`, so a logging resolver records only the cadets who
were not trying. The one place that sees every query whatever resolver it was aimed at is
this host's forwarding path, which every packet out of 172.24.0.0/16 has to cross. So the
match is an iptables string match against the question inside the DNS packet, and the
record it produces is an ordinary kernel log line.

Note that a DNS question on the wire is not a dotted name: `claude.ai` travels as
\\x06claude\\x02ai\\x00, with the dots replaced by label lengths. Every needle below is
therefore a single label, which is contiguous in the packet and also contiguous inside the
dotted name in a TLS ClientHello, so one list serves both chains.

WHAT IT CANNOT SEE, said plainly, because a control whose edges nobody knows is worse than
no control at all:

  DNS over HTTPS. A query wrapped in TLS to a resolver on 443 is not a DNS packet, and no
  string match will find a name inside it. Two things narrow that. A TLS ClientHello
  carries the server name in the clear, so the same needles on port 443 catch the cadet
  connecting to the platform itself - which is the thing actually worth knowing, and which
  has to happen whatever resolved it. And a connection to a well known DoH or DoT resolver
  is recorded on its own account: it proves nothing by itself, but on this range it is
  unusual enough to deserve a line.

  A cadet's own phone or laptop. This watches the range. Somebody sitting next to their
  own machine is outside its reach and no amount of packet inspection changes that. What
  it reports is evidence about a workspace, not a verdict about a person, and it should be
  read that way.

  A platform reached by address, or through a proxy whose far end this host never sees.

WHAT IT DELIBERATELY DOES NOT DO. It does not block, and it does not tell the cadet. The
rules only log; nothing here drops a packet or delays a lookup. A block teaches whoever
hits it to route around the block, and the first thing lost is the visibility.

    sudo c3tctl aiwatch                 what has been seen in the last week
    sudo c3tctl aiwatch --days 1 --uid a.cadet
    systemctl status c3t-dnswatch       the collector that turns log lines into records
"""
import argparse
import datetime as dt
import grp
import json
import os
from pathlib import Path
import re
import subprocess
import sys

DATA = Path(os.environ.get('C3T_DATA_DIR', '/srv/c3t'))
LEDGER = DATA / 'ai-watch'
EVENTS = LEDGER / 'events.jsonl'
ROLLED = LEDGER / 'events.jsonl.1'
CURSOR = LEDGER / 'cursor'
ADMIN_GROUP = 'c3t-admin'
UPLINK = os.environ.get('C3T_UPLINK', 'ens33')
RANGE = '172.24.0.0/16'
MAX_BYTES = 4 * 1024 * 1024
# One record per cadet per platform per two minutes. The kernel side is already rate
# limited below; this stops a page of identical lines when a browser retries a lookup.
SUPPRESS = 120

# (label, needle). The label is what the report prints and what goes in the log prefix,
# which iptables caps at 29 characters including "C3T-AI tls " and the colon, so labels
# stay short. The needle is a single DNS label, for the reason in the docstring.
PLATFORMS = (
    ('openai', 'openai'),
    ('chatgpt', 'chatgpt'),
    ('openai-cdn', 'oaistatic'),
    ('openai-files', 'oaiusercontent'),
    ('anthropic', 'anthropic'),
    ('claude', 'claude'),
    ('gemini', 'gemini'),
    ('google-ai', 'generativelanguage'),
    ('ai-studio', 'aistudio'),
    ('copilot', 'copilot'),
    ('perplexity', 'perplexity'),
    ('huggingface', 'huggingface'),
    ('deepseek', 'deepseek'),
    ('mistral', 'mistral'),
    ('cohere', 'cohere'),
    ('groq', 'groq'),
    ('grok', 'grok'),
    ('replicate', 'replicate'),
    ('codeium', 'codeium'),
    ('tabnine', 'tabnine'),
    ('phind', 'phind'),
    ('qwen', 'qwen'),
    ('moonshot', 'moonshot'),
)

# Resolvers whose whole purpose is that this host cannot read the question. Matched only in
# the TLS chain, where the name is dotted and a dotted needle is legal.
EVASION = (
    ('doh-cloudflare', 'cloudflare-dns'),
    ('doh-google', 'dns.google'),
    ('doh-quad9', 'quad9'),
    ('doh-nextdns', 'nextdns'),
)

CHAINS = ('C3T-AI-DNS', 'C3T-AI-TLS')


def _log(kind, label):
    return f'-j LOG --log-prefix "C3T-AI {kind} {label}: " --log-level 4'


def _watch(chain, kind, slot, label, needle):
    """One needle, rate limited per source so one noisy workspace cannot hide another.

    The hashlimit name is a slot number rather than the label because the kernel caps that
    name at fifteen characters and several labels are longer; each rule still gets its own
    table, so a cadet's budget for `claude` is not spent by their lookups of `chatgpt`.
    """
    return (f'-A {chain} -m string --icase --algo bm --string "{needle}"'
            f' -m hashlimit --hashlimit-mode srcip --hashlimit-upto 2/minute'
            f' --hashlimit-burst 3 --hashlimit-name c3tai{kind[0]}{slot:02d}'
            f' --hashlimit-htable-expire 600000 ' + _log(kind, label))


def dispatch():
    """The rules that belong at the head of C3T-FORWARD, before anything can accept.

    Port 443 is inspected only over the first four kilobytes of each connection, which is
    where the ClientHello is. Without that bound every byte a cadet uploads would be run
    through twenty-seven Boyer-Moore searches for no possible gain.
    """
    first = ('-m connbytes --connbytes 0:4096 --connbytes-dir original '
             '--connbytes-mode bytes')
    return [
        f'-A C3T-FORWARD -s {RANGE} -o {UPLINK} -p udp --dport 53 -j C3T-AI-DNS',
        f'-A C3T-FORWARD -s {RANGE} -o {UPLINK} -p tcp --dport 53 -j C3T-AI-DNS',
        f'-A C3T-FORWARD -s {RANGE} -o {UPLINK} -p tcp --dport 443 {first} -j C3T-AI-TLS',
        # The first packet of each connection, at the same per-source rate as every other
        # rule here. It used to log every packet of every session, unlimited, and kern.log
        # rotates weekly with no size cap: one workspace with a DNS-over-TLS resolver set
        # wrote a line per packet for as long as it ran.
        f'-A C3T-FORWARD -s {RANGE} -o {UPLINK} -p tcp --dport 853 --syn'
        f' -m hashlimit --hashlimit-mode srcip --hashlimit-upto 2/minute --hashlimit-burst 3'
        f' --hashlimit-name c3taidot --hashlimit-htable-expire 600000 '
        + _log('dot', 'dns-over-tls'),
    ]


def chain_rules():
    lines = []
    for slot, (label, needle) in enumerate(PLATFORMS):
        lines.append(_watch('C3T-AI-DNS', 'dns', slot, label, needle))
    lines.append('-A C3T-AI-DNS -j RETURN')
    for slot, (label, needle) in enumerate(PLATFORMS + EVASION):
        lines.append(_watch('C3T-AI-TLS', 'tls', slot, label, needle))
    lines.append('-A C3T-AI-TLS -j RETURN')
    return lines


def _group():
    try:
        return grp.getgrnam(ADMIN_GROUP).gr_gid
    except KeyError:
        return -1


def prepare():
    """The ledger, readable by the admins who are allowed to read it and nobody else."""
    gid = _group()
    LEDGER.mkdir(parents=True, exist_ok=True)
    os.chmod(LEDGER, 0o750)
    if not EVENTS.exists():
        EVENTS.touch()
    os.chmod(EVENTS, 0o640)
    if gid != -1:
        for path in (LEDGER, EVENTS):
            os.chown(path, 0, gid)


def _append(record):
    if EVENTS.exists() and EVENTS.stat().st_size > MAX_BYTES:
        EVENTS.replace(ROLLED)
        prepare()
    with open(EVENTS, 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(record, separators=(',', ':')) + '\n')


class Roster:
    """index -> record, reread only when the roster actually changes."""

    def __init__(self):
        self.path = DATA / 'roster-state.json'
        self.stamp = None
        self.by_index = {}

    def at(self, index):
        try:
            stamp = self.path.stat().st_mtime
        except OSError:
            return None
        if stamp != self.stamp:
            try:
                records = json.loads(self.path.read_text())
            except (OSError, ValueError):
                return None
            self.by_index = {r['index']: r for r in records if r.get('index')}
            self.stamp = stamp
        return self.by_index.get(index)


LINE = re.compile(r'C3T-AI (?P<kind>dns|tls|dot) (?P<platform>[a-z0-9.-]+): (?P<rest>.*)')


def _fields(rest):
    out = {}
    for token in rest.split():
        key, sep, value = token.partition('=')
        if sep:
            out.setdefault(key, value)
    return out


def collect():
    """Follow the kernel log and turn every match into a record.

    Run as a service rather than read at login, so the evidence outlives journald's
    retention and so the banner stays a few file reads. The cursor file means a restart
    resumes where the last one stopped instead of replaying or skipping a night.
    """
    prepare()
    args = ['journalctl', '-k', '--follow', '--no-pager', '-o', 'json',
            '--cursor-file', str(CURSOR)]
    if not CURSOR.exists():
        args.append('--since=now')
    roster, recent = Roster(), {}
    process = subprocess.Popen(args, stdout=subprocess.PIPE, text=True, bufsize=1)
    for line in process.stdout:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get('MESSAGE')
        if not isinstance(message, str):
            continue
        found = LINE.search(message)
        if not found:
            continue
        fields = _fields(found.group('rest'))
        source = fields.get('SRC', '')
        octets = source.split('.')
        index = (int(octets[2]) if len(octets) == 4 and octets[:2] == ['10', '99']
                 and octets[2].isdigit() else None)
        who = roster.at(index) if index else None
        micros = int(entry.get('__REALTIME_TIMESTAMP') or 0)
        when = (dt.datetime.fromtimestamp(micros / 1e6) if micros
                else dt.datetime.now()).astimezone()
        uid = who['uid'] if who else source
        key = (uid, found.group('kind'), found.group('platform'))
        if when.timestamp() - recent.get(key, 0) < SUPPRESS:
            continue
        recent[key] = when.timestamp()
        _append({'at': when.isoformat(timespec='seconds'),
                 'uid': who['uid'] if who else None,
                 'name': who.get('full_name') if who else None,
                 'section': who.get('section') if who else None,
                 'index': index, 'ip': source,
                 'kind': found.group('kind'), 'platform': found.group('platform'),
                 'dst': fields.get('DST'), 'dport': fields.get('DPT')})
    return process.wait()


def events(since=None, days=None, uid=None):
    """Every record we still hold, oldest first. Never raises; this feeds a login banner."""
    floor = since
    if days is not None:
        cut = (dt.datetime.now().astimezone() - dt.timedelta(days=days)).isoformat()
        floor = max(floor, cut) if floor else cut
    rows = []
    for path in (ROLLED, EVENTS):
        try:
            text = path.read_text()
        except OSError:
            continue
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if floor and row.get('at', '') <= floor:
                continue
            if uid and row.get('uid') != uid:
                continue
            rows.append(row)
    rows.sort(key=lambda row: row.get('at', ''))
    return rows


def summarise(rows):
    """One line per cadet per platform: how many, when it started, when it stopped."""
    groups = {}
    for row in rows:
        key = (row.get('uid') or row.get('ip'), row.get('platform'))
        seen = groups.setdefault(key, {'name': row.get('name'), 'section': row.get('section'),
                                       'kinds': set(), 'count': 0,
                                       'first': row.get('at'), 'last': row.get('at')})
        seen['count'] += 1
        seen['kinds'].add(row.get('kind'))
        seen['last'] = row.get('at')
    return groups


def report(args):
    rows = events(days=args.days, uid=args.uid)
    if not rows:
        print(f'Nothing in the last {args.days} day(s).')
        return
    groups = summarise(rows)
    width = max(len(str(key[0])) for key in groups)
    print(f'{"WHO":<{width}}  {"PLATFORM":<14} {"HITS":>4}  {"HOW":<8} FIRST             LAST')
    for (who, platform), seen in sorted(groups.items(), key=lambda item: -item[1]['count']):
        how = ','.join(sorted(seen['kinds']))
        print(f'{who:<{width}}  {platform:<14} {seen["count"]:>4}  {how:<8} '
              f'{seen["first"][:16]}  {seen["last"][:16]}')
    print(f'\n{len(rows)} record(s). dns = a name was looked up, tls = a connection was made '
          'to it,\ndot = encrypted DNS, which hides the question but not that it was asked.')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='mode')
    sub.add_parser('collect', help='follow the kernel log (run by c3t-dnswatch.service)')
    shown = sub.add_parser('report', help='print what has been seen')
    shown.add_argument('--days', type=int, default=7)
    shown.add_argument('--uid')
    sub.add_parser('rules', help='print the iptables rules this installs')
    args = parser.parse_args()
    if args.mode == 'collect':
        return collect()
    if args.mode == 'rules':
        print('\n'.join(dispatch() + chain_rules()))
        return 0
    if args.mode != 'report':
        args = parser.parse_args(['report'])
    report(args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
