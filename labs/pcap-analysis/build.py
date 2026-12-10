#!/usr/bin/env python3
"""Make files/ for the packet analysis lab, the same bytes every time.

    python3 labs/pcap-analysis/build.py

One invented office, one bad day, two captures taken at its switch:

  morning.pcap     0902 to 0927 office time. A lure arrives by mail, the office manager signs
                   in to a copy of the intranet on somebody else's server and is handed a
                   program, and the program starts calling home.
  afternoon.pcap   1410 to 1440. The program is still calling home on its timer. It sweeps
                   the backup server, logs in to it and takes an archive, copies itself to the
                   file server over SMB, sends what it harvested out through DNS, and uploads
                   the archive over TLS.

Around that is an ordinary day, so that a filter is needed to find any of it: nine people
browsing, opening documents and filling in timesheets, mail arriving, a monitor pinging,
clocks being set.

HOW IT IS PUT TOGETHER. labkit.pcap writes one conversation at a time on a clock that only
moves forward. An office has forty conversations at once, so each one here is written on a
clock of its own (Day.at) and Day.write merges them all by time. Nothing in labkit is
changed to do that.

EVERYTHING IS INVENTED AND INERT. The office, its people and every name are made up; the
addresses are private or from the documentation ranges. The "program" is a file a triage
tool calls a Windows executable: its only instruction is to return, and the rest of it is
random bytes.

The answers in lab.yml are taken from what this writes, and the last thing it does is say
whether the two still agree. It also writes checks/exfil.lines, which is what the checker
for the last task compares a cadet's file against.
"""
import base64
import datetime
from email.utils import format_datetime, formatdate
import hashlib
import hmac
from pathlib import Path
import random
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from labkit import pcap                                           # noqa: E402

FILES, CHECKS = HERE / 'files', HERE / 'checks'

# ---------------------------------------------------------------------------------------
# The cast
# ---------------------------------------------------------------------------------------

NETWORK, ROUTER, DOMAIN, REALM = '10.77.4.0/24', '10.77.4.1', 'orrinvale.example', 'ORRINVALE'
WATCH, FS01, INTRANET, MAIL, NAS = (pcap.Host(ip) for ip in (
    '10.77.4.5', '10.77.4.10', '10.77.4.20', '10.77.4.25', '10.77.4.30'))
EVERYONE = pcap.Host('10.77.4.255', mac='ff:ff:ff:ff:ff:ff')
UPSTREAM_CLOCK = pcap.Host('192.0.2.123')

# (user, person, browser). Workstation n is 10.77.4.(100+n) and is called OLS-WSnn.
STAFF = (('j.merrow', 'Jun Merrow', 'firefox'), ('a.pellin', 'Asha Pellin', 'chromium'),
         ('d.kessow', 'Dario Kessow', 'firefox'), ('r.quade', 'Rhea Quade', 'chromium'),
         ('m.tolliver', 'Mina Tolliver', 'chromium'), ('p.arlen', 'Petra Arlen', 'firefox'),
         ('s.brannick', 'Sol Brannick', 'firefox'), ('k.ostrow', 'Kit Ostrow', 'chromium'),
         ('n.farrow', 'Nell Farrow', 'chromium'))
VICTIM = 5                                             # Petra Arlen, the office manager, on OLS-WS06
AGENTS = {'firefox': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:146.0) Gecko/20100101 Firefox/146.0',
          'chromium': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0'}

# The intruder's. Every one of these is an answer, or leads to one: see lab.yml.
LURE_NAME, LURE = 'intranet.orrinva1e.example', pcap.Host('203.0.113.80')
LURE_MAIL = 'mx.orrinva1e.example'
PHISHED = 'Plumb-Bob-1987'                             # what Petra typed into the copy
PROGRAM = 'TimesheetHelper.exe'                        # what the copy handed her
C2 = pcap.Host('198.51.100.47')
AGENT, PERIOD, IMPLANT = 'syncsvc/3.1', 47, '7f3a91c2'
NAS_PORT, NAS_USER, NAS_PASSWORD = 2121, 'backup', 'Tr1pod-Level-88'
ARCHIVE = 'ops-backup-0105.zip'
DROPPED = 'syncsvc.exe'                                # the program again, on the file server
TUNNEL = 'tiles-geocache.example'
FRONT = 'cdn.fieldnotes-sync.example'                  # the name on the TLS upload; never looked up


def moment(hour, minute, second=0):
    """A time on the day it happened, Wednesday 6 January 2027, as UTC epoch seconds."""
    day = datetime.datetime(2027, 1, 6, tzinfo=datetime.timezone.utc)
    return day.timestamp() + hour * 3600 + minute * 60 + second


MORNING, MORNING_LENGTH = moment(14, 2, 11), 1500.0     # 0902 at the office, twenty-five minutes
AFTERNOON, AFTERNOON_LENGTH = moment(19, 10, 5), 1800.0  # 1410, thirty minutes
FIRST_BEACON = MORNING + 512.4                          # the program was run a moment before this

# Sites people visit. name: (address, round trip seconds, what it is about)
WEB = {'www.tidewire.example': ('198.51.100.61', 0.019, 'news'),
       'weather.harbourcast.example': ('192.0.2.40', 0.027, 'weather'),
       'www.surveysupply.example': ('203.0.113.14', 0.022, 'shop'),
       'forum.levelling.example': ('192.0.2.77', 0.034, 'forum'),
       'www.gridline-maps.example': ('198.51.100.90', 0.016, 'maps')}
COLLECTOR = 'stats.tidewire.example'
SECURE = {'webmail.postcairn.example': '192.0.2.31', 'docs.sheetspace.example': '198.51.100.130',
          'login.sheetspace.example': '198.51.100.131', 'calendar.sheetspace.example': '198.51.100.132',
          'www.brackenbank.example': '203.0.113.200', 'cdn.fontloft.example': '192.0.2.150',
          'api.gridline-maps.example': '198.51.100.91', 'updates.plotwell.example': '203.0.113.120',
          'licence.plotwell.example': '203.0.113.121', 'search.askabout.example': '192.0.2.200',
          'video.clipharbor.example': '198.51.100.201', 'telemetry.browser-metrics.example': '192.0.2.88',
          'www.tidewire.example': '198.51.100.61', 'www.parcelrecord-portal.example': '203.0.113.166'}
ADDRESSES = {name: address for name, (address, _, _) in WEB.items()}
ADDRESSES.update(SECURE)
ADDRESSES.update({COLLECTOR: '198.51.100.63', LURE_NAME: LURE.ip, f'intranet.{DOMAIN}': INTRANET.ip,
                  f'fs01.{DOMAIN}': FS01.ip, f'mail.{DOMAIN}': MAIL.ip, f'nas01.{DOMAIN}': NAS.ip})

WORDS = ('the of and to in for on at with from by after before over under near along into this that '
         'harbour council ferry tide quay market season storm repair budget vote bridge school road '
         'survey level datum station traverse boundary parcel contour benchmark bearing chain offset '
         'tripod prism staff reading closure error plan sheet scale north grid field office client '
         'report morning evening weekend forecast wind rain cloud pressure front coast inland river '
         'order stock price delivery review thread reply question answer update notice new old open').split()


# ---------------------------------------------------------------------------------------
# Bytes: random ones, pictures, a program that does nothing, an archive, text
# ---------------------------------------------------------------------------------------

def blob(rng, size):
    """`size` bytes from a seeded source, the same on every version of Python."""
    return rng.getrandbits(size * 8).to_bytes(size, 'big') if size else b''


def seeded(*what):
    """A random source of its own for one named thing, so changing the traffic never changes it."""
    return random.Random(zlib.crc32(repr(what).encode()))


def prose(rng, sentences):
    out = []
    for _ in range(sentences):
        words = [rng.choice(WORDS) for _ in range(rng.randrange(7, 17))]
        out.append(' '.join(words).capitalize() + '.')
    return ' '.join(out)


def picture(rng, width, height):
    """A real PNG. Its pixels go in stored blocks, so no compressor's version decides its bytes."""
    red, green, blue = (rng.randrange(256) for _ in range(3))
    step, band = rng.randrange(1, 6), rng.randrange(5, 19)
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            shade = (x * step + (y // band) * 37) & 0xFF
            raw += bytes(((red + shade) & 0xFF, (green + shade // 2) & 0xFF, blue ^ shade))
    raw = bytes(raw)
    stored = b''
    for at in range(0, len(raw), 65535):
        piece = raw[at:at + 65535]
        stored += bytes([at + 65535 >= len(raw)]) + struct.pack('<HH', len(piece), len(piece) ^ 0xFFFF) + piece
    data = b'\x78\x01' + stored + struct.pack('!I', zlib.adler32(raw))

    def chunk(kind, body):
        return struct.pack('!I', len(body)) + kind + body + struct.pack('!I', zlib.crc32(kind + body))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', data) + chunk(b'IEND', b''))


def program():
    """What the copy of the intranet hands over, and what later turns up on the file server.

    `file` calls it a 64-bit Windows program, because the headers are in order. The code
    section is three bytes - clear a register and return - and the rest is random, which is
    also what a packed sample looks like to a triage tool. It does nothing anywhere.
    """
    rng = seeded('program')
    size = 0x30000
    packed = bytearray(blob(rng, size))
    at = 0x60
    # A few strings for `strings` to find: what it calls itself, and what it asks its server for.
    for line in ('Orrinvale Timesheet Helper', '3.1.0.2219', AGENT.split('/')[0], 'Global\\ols-helper-' + IMPLANT,
                 '/v1/poll?id=%s&n=%u'):
        raw = line.encode() + b'\0'
        packed[at:at + len(raw)] = raw
        at += len(raw) + 21
    dos = b'MZ\x90\0\x03\0\0\0\x04\0\0\0\xff\xff\0\0\xb8\0\0\0\0\0\0\0\x40\0' + b'\0' * 34 + struct.pack('<I', 0x80) \
        + b'\x0e\x1f\xba\x0e\x00\xb4\x09\xcd\x21\xb8\x01\x4c\xcd\x21This program cannot be run in DOS mode.\r\r\n$'
    sections = ((b'.text\0\0\0', 0x200, 0x1000, 0x200, 0x400, 0x60000020),
                (b'.pack\0\0\0', size, 0x2000, size, 0x600, 0xC0000040))
    image = 0x2000 + (size + 0xFFF) // 0x1000 * 0x1000
    coff = struct.pack('<HHIIIHH', 0x8664, len(sections), int(MORNING) - 190000, 0, 0, 240, 0x0022)
    optional = struct.pack('<HBBIIIII', 0x20B, 14, 29, 0x200, size, 0, 0x1000, 0x1000) \
        + struct.pack('<QIIHHHHHHIIIIHH', 0x140000000, 0x1000, 0x200, 6, 0, 0, 0, 6, 0, 0, image, 0x400, 0, 2, 0x8160) \
        + struct.pack('<QQQQII', 0x100000, 0x1000, 0x100000, 0x1000, 0, 16) + b'\0' * 128
    table = b''.join(name + struct.pack('<IIIIIIHHI', virtual, address, raw, pointer, 0, 0, 0, 0, flags)
                     for name, virtual, address, raw, pointer, flags in sections)
    head = (dos.ljust(0x80, b'\0') + b'PE\0\0' + coff + optional + table).ljust(0x400, b'\0')
    return head + b'\x31\xc0\xc3'.ljust(0x200, b'\xcc') + bytes(packed)


def invented(rng, parts=2):
    """A name put together from syllables, so that no record in the evidence is about anybody."""
    starts = ('Bra', 'Cor', 'Del', 'Fen', 'Gal', 'Hol', 'Jes', 'Kel', 'Lor', 'Mar', 'Nev', 'Ost', 'Pel',
              'Quil', 'Ros', 'Sel', 'Tam', 'Ul', 'Ven', 'Wes', 'Yar', 'Zel')
    ends = ('dow', 'rick', 'sby', 'ton', 'ley', 'mar', 'nock', 'vane', 'wick', 'low', 'der', 'gate', 'ham')
    return rng.choice(starts) + ''.join(rng.choice(ends) for _ in range(parts - 1))


def archive():
    """The backup the intruder takes from the NAS: a zip, stored and not deflated.

    Stored, and written here by hand, for the same reason the pictures are: the bytes must
    not depend on which zlib or which zipfile this machine has. `unzip -l` reads it.
    """
    rng = seeded('archive')
    kinds = ('Estates', 'Farm', 'Quarry', 'Holdings', 'Mill', 'Wharf', 'Parish Council', 'Homes')
    rows = ['client_id,client,contact,email,phone,site,last_job,value']
    for number in range(1, 391):
        company = f'{invented(rng, 3)} {rng.choice(kinds)}'
        person = f'{invented(rng)} {invented(rng, 3)}'
        mail = f"{person.split()[0][0].lower()}.{person.split()[1].lower()}@{company.split()[0].lower()}.example"
        rows.append(f'C{number:04d},{company},{person},{mail},555-01{rng.randrange(100):02d},'
                    f'{rng.randrange(1, 240)} {invented(rng, 2)} {rng.choice(("Road", "Lane", "Row", "Quay"))},'
                    f'2026-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d},{rng.randrange(4, 190) * 50}')
    marks = ['mark,easting,northing,height_m,set']
    for number in range(1, 301):
        marks.append(f'BM{number:03d},{rng.randrange(410000, 419999)}.{rng.randrange(1000):03d},'
                     f'{rng.randrange(120000, 129999)}.{rng.randrange(1000):03d},'
                     f'{rng.randrange(2, 140)}.{rng.randrange(1000):03d},{rng.randrange(1988, 2027)}')
    members = (('README.txt', 'Nightly copy of the office share, taken by the backup job on NAS01.\r\n'
                              'Kept for fourteen nights. Ask Petra before restoring anything.\r\n'),
               ('clients.csv', '\r\n'.join(rows) + '\r\n'),
               ('sites/benchmarks.csv', '\r\n'.join(marks) + '\r\n'))
    stamp = struct.pack('<HH', 23 << 11 | 30 << 5, (2027 - 1980) << 9 | 1 << 5 | 5)   # 2330 on 5 January
    body, directory = b'', b''
    for name, text in members:
        raw, label = text.encode(), name.encode()
        common = struct.pack('<HHH', 20, 0, 0) + stamp + struct.pack('<III', zlib.crc32(raw), len(raw), len(raw)) \
            + struct.pack('<HH', len(label), 0)
        directory += b'PK\x01\x02' + struct.pack('<H', 0x0314) + common \
            + struct.pack('<HHHII', 0, 0, 0, 0o100644 << 16, len(body)) + label
        body += b'PK\x03\x04' + common + label + raw
    return body + directory + b'PK\x05\x06' + struct.pack('<HHHHIIH', 0, 0, len(members), len(members),
                                                         len(directory), len(body), 0)


def harvest():
    """What the program collected on Petra's machine and sent out through DNS, as text.

    Nothing else in either capture carries it, so the only way to read it is to put the
    tunnel back together. Its length is a multiple of five bytes, so that base32 never needs
    padding and a label decodes on its own.
    """
    rng = seeded('harvest')
    lines = [f'# harvest {IMPLANT} OLS-WS06 {REALM}\\p.arlen 2027-01-06T19:27:31Z',
             'kind,where,login,secret',
             f'browser,http://intranet.{DOMAIN}/login,p.arlen,{PHISHED}',
             f'browser,https://webmail.postcairn.example/,petra.arlen@{DOMAIN},Chain-and-Offset-12',
             'browser,https://www.brackenbank.example/business,orrinvale-ops,Ledger-Tide-6620',
             f'browser,https://login.sheetspace.example/,petra.arlen@{DOMAIN},Trig-Point-3051',
             'browser,https://licence.plotwell.example/portal,OLS-ADMIN,Seat-Nine-Renewal-27',
             f'browser,http://www.surveysupply.example/account,accounts@{DOMAIN},Prism-Pole-448',
             'browser,https://www.parcelrecord-portal.example/agent,OLS-0417,Parcel-Index-9093']
    for _ in range(22):
        site = f'{invented(rng, 2).lower()}-{rng.choice(("portal", "online", "direct", "hub"))}.example'
        lines.append(f'browser,https://www.{site}/,{rng.choice(("petra.arlen", "p.arlen", "orrinvale", "office"))}'
                     f'@{DOMAIN},{invented(rng, 2)}-{invented(rng, 2)}-{rng.randrange(10, 9999)}')
    lines += ['wifi,OLS-Staff,,theodolite-and-chain-1911',
              'wifi,OLS-Guest,,welcome-to-orrinvale',
              'note,alarm panel,office,4471',
              'note,key safe,,31-07-22',
              f'note,nas01 backup job,{NAS_USER},{NAS_PASSWORD}',
              'note,router admin page,admin,Closure-Error-0.003',
              f'vault,FS01 administrator,{REALM}\\p.arlen,{PHISHED}',
              'vault,payroll export passphrase,,stadia rod and a steady hand',
              'mail,petra.arlen inbox,2114 messages,not sent',
              'files,Documents,418 files,not sent',
              'files,Desktop\\nas-backup.cmd,1 file,read']
    text = '\n'.join(lines) + '\n# end of harvest '
    text += '-' * ((4 - len(text)) % 5) + '\n'
    assert len(text) % 5 == 0 and text.isascii()
    return text.encode()


# ---------------------------------------------------------------------------------------
# The wire: one capture, many conversations at once
# ---------------------------------------------------------------------------------------

SYN_OPTIONS = struct.pack('!BBH', 2, 4, 1460) + b'\x01\x01\x04\x02'       # MSS, and SACK permitted


class Stream(pcap.Stream):
    """labkit's connection, opening the way a current stack does: its SYN permits SACK."""

    def open(self, gap=0.01):
        first = self.segment('client', pcap.SYN, gap=gap, options=SYN_OPTIONS)
        self.segment('server', pcap.SYN | pcap.ACK, options=SYN_OPTIONS)
        self.segment('client', pcap.ACK, gap=0.00008)
        self.is_open = True
        return first

    def refuse(self, gap=0.01):
        first = self.segment('client', pcap.SYN, gap=gap, options=SYN_OPTIONS)
        (source, source_port), (destination, destination_port) = self.ends['server'], self.ends['client']
        self.capture.add(self.lan.frame(source, destination, 6, pcap.tcp(
            source.ip, destination.ip, source_port, destination_port, 0, self.next['client'],
            pcap.RST | pcap.ACK, window=0)), self.rtt)
        return first

    def say(self, who, text, gap=0.004):
        """A line of a text protocol: SMTP, FTP."""
        return self.send(who, text.encode('ascii') + b'\r\n', gap)


class Station:
    """A workstation, and what it remembers between one conversation and the next."""

    def __init__(self, number, user, person, browser, rng):
        self.number, self.user, self.person, self.browser = number, user, person, browser
        self.host = pcap.Host(f'10.77.4.{100 + number}')
        self.name = f'OLS-WS{number:02d}'
        self.agent = AGENTS[browser]
        # Everybody's password is their own and invented. Petra's is the one she gives away.
        self.password = (PHISHED if number == VICTIM + 1 else
                         f'{invented(seeded(user), 2)}-{zlib.crc32(user.encode()) % 9000 + 1000}')
        self.last_port = rng.randrange(49400, 60000)
        self.names, self.neighbours, self.kept, self.cookie = {}, {}, set(), None

    def port(self):
        self.last_port = self.last_port + 1 if self.last_port < 65500 else 49152
        return self.last_port


class Day:
    """One capture: a start, a length, a random source, and every conversation in it."""

    def __init__(self, start, length, seed):
        self.start, self.length = start, length
        self.rng = pcap.seeded(seed)
        self.lan = pcap.Lan(NETWORK, gateway=ROUTER)
        self.parts, self.resolved = [], {}
        self.stations = [Station(number, user, person, browser, self.rng)
                         for number, (user, person, browser) in enumerate(STAFF, 1)]

    def at(self, offset):
        """A clock of its own for one conversation, starting `offset` seconds into the capture."""
        capture = pcap.Capture(start=self.start + offset)
        self.parts.append(capture)
        return capture

    def tcp(self, capture, station, server, port, rtt=None):
        if rtt is None:
            rtt = self.rng.uniform(0.0003, 0.0006) if self.lan.on_link(server) else self.rng.uniform(0.014, 0.038)
        self.neighbour(capture, station, server)
        return Stream(self.lan, capture, station.host, server, station.port(), port, self.rng, rtt)

    def neighbour(self, capture, station, peer):
        """ARP for the next hop, if this machine has forgotten it."""
        hop = peer if self.lan.on_link(peer) else self.lan.gateway
        if station.neighbours.get(hop.ip, 0) <= capture.clock:
            self.lan.who_has(capture, station.host, hop, gap=0.0005)
            station.neighbours[hop.ip] = capture.clock + self.rng.uniform(150, 520)

    def lookup(self, capture, station, name, gap=0.0012):
        """Ask the office resolver for a name, unless this machine still remembers the answer."""
        if station.names.get(name, 0) > capture.clock:
            return
        self.neighbour(capture, station, FS01)
        address = ADDRESSES.get(name)
        for kind in ('A', 'AAAA') if address and self.rng.random() < 0.5 else ('A',):
            first = self.resolved.get((name, kind), 0) <= capture.clock
            rtt = self.rng.uniform(0.012, 0.049) if first else self.rng.uniform(0.0004, 0.0009)
            self.lan.dns(capture, station.host, FS01, name, [address] if address and kind == 'A' else [], self.rng,
                         kind=kind, gap=gap, rtt=rtt, client_port=self.rng.randrange(49152, 65535),
                         rcode=0 if address else 3)
            self.resolved[(name, kind)] = capture.clock + 300
        station.names[name] = capture.clock + (300 if address else 45)

    def write(self, path):
        """Merge every conversation by time, stop at the end of the capture, and write it."""
        end = self.start + self.length
        frames = sorted((frame for part in self.parts for frame in part.frames if frame[0] <= end),
                        key=lambda frame: frame[0])
        merged = pcap.Capture()
        merged.frames = dress(frames)
        return merged.write(path)


def dress(frames):
    """Give each sender one IP identification counter and the TTL its kind of machine has.

    labkit numbers packets in the order they were written, which here is one conversation
    after another and not the order they crossed the wire. A machine's counter runs in time.
    Workstations and the file server are Windows and start at 128; everything else on the
    LAN starts at 64; whatever came in through the router has lost some on the way.
    """
    counters, out = {}, []
    for when, frame in frames:
        if frame[12:14] == b'\x08\x00':
            source, target = frame[26:30], frame[30:34]
            number = int.from_bytes(source, 'big')
            ident = counters.get(source, (number * 40503 + 0x3A7) & 0xFFFF)
            counters[source] = (ident + 1) & 0xFFFF
            if target[0] >= 224:
                ttl = frame[22]                                    # multicast: as it was sent
            elif source[:3] == bytes((10, 77, 4)):
                ttl = 128 if source[3] >= 100 or source[3] == 10 else 64
            else:
                ttl = (64 if number % 3 else 128) - 7 - number % 9
            header = bytearray(frame[14:34])
            header[4:6], header[8], header[10:12] = ident.to_bytes(2, 'big'), ttl, b'\0\0'
            header[10:12] = pcap.checksum(bytes(header)).to_bytes(2, 'big')
            frame = frame[:14] + bytes(header) + frame[34:]
        out.append((when, frame))
    return out


# ---------------------------------------------------------------------------------------
# HTTP: sites, and a browser that keeps what it has already fetched
# ---------------------------------------------------------------------------------------

def stylesheet(rng, rules):
    return ''.join(f'.{rng.choice("abcdefghkmnprstw")}{rng.randrange(1000):03d} '
                   f'{{ color: #{rng.randrange(1 << 24):06x}; margin: {rng.randrange(33)}px {rng.randrange(33)}px; '
                   f'font-size: {rng.randrange(11, 23)}px; }}\n' for _ in range(rules)).encode()


def script(rng, functions):
    return ''.join(f'function step{index}(value) {{ return (value * {rng.randrange(3, 97)} + {rng.randrange(1000)}) % '
                   f'{rng.randrange(101, 9973)}; }}\n' for index in range(functions)).encode() \
        + b'document.addEventListener("DOMContentLoaded", function () { document.body.className += " ready"; });\n'


class Site:
    """A web site: a stylesheet, a script, a logo, and a handful of pages each with a picture or two."""

    def __init__(self, name, address, rtt, about, server='nginx/1.24.0'):
        rng = seeded('site', name)
        self.name, self.host, self.rtt, self.about, self.server = name, pcap.Host(address), rtt, about, server
        self.title = name.split('.')[1].capitalize()
        self.shared = [('/static/site.css', 'text/css', stylesheet(rng, rng.randrange(28, 70))),
                       ('/static/app.js', 'application/javascript', script(rng, rng.randrange(30, 110))),
                       ('/static/logo.png', 'image/png', picture(rng, 48, 48))]
        self.pages = []
        for _ in range(5):
            slug = '-'.join(rng.choice(WORDS[22:]) for _ in range(3))
            sizes = [rng.choice(((48, 36), (64, 48), (64, 48), (96, 64))) for _ in range(rng.randrange(1, 3))]
            pictures = [(f'/media/{slug}-{index}.png', 'image/png', picture(rng, *size))
                        for index, size in enumerate(sizes, 1)]
            heading = prose(rng, 1).rstrip('.')
            body = ''.join(f'<p>{prose(rng, rng.randrange(3, 8))}</p>\n' for _ in range(rng.randrange(4, 12)))
            images = ''.join(f'<img src="{path}" alt="">\n' for path, _, _ in pictures)
            html = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
                    f'<title>{heading} - {self.title}</title>\n<link rel="stylesheet" href="/static/site.css">'
                    '<script src="/static/app.js" defer></script></head>\n'
                    f'<body><header><img src="/static/logo.png" alt="{self.title}" width="48" height="48"></header>\n'
                    f'<main><h1>{heading}</h1>\n{images}{body}</main>\n<footer>{name}</footer></body></html>\n')
            self.pages.append((f'/{about}/{slug}', html.encode(), pictures))


def ask(talk, station, host, method, path, gap, headers=(), body=b''):
    extra = [('Accept-Language', 'en-US,en;q=0.9')] + list(headers) + [('Connection', 'keep-alive')]
    return talk.client(pcap.http_request(method, path, host, headers=extra, body=body, agent=station.agent), gap=gap)


def respond(talk, status, body, kind, server, gap, headers=()):
    stamp = formatdate(talk.capture.clock + gap, usegmt=True)
    return talk.server(pcap.http_response(status, body, headers=[('Date', stamp)] + list(headers), server=server,
                                          kind=kind), gap=gap)


def fetch(day, talk, station, site, path, kind, body, gap, referer=None):
    """GET one thing the way a browser does: in full the first time, and by its tag after that."""
    tag = '"' + hashlib.sha1(body).hexdigest()[:16] + '"'
    headers = [('Referer', referer)] if referer else []
    think = site.rtt + day.rng.uniform(0.001, 0.02)
    if site.name + path in station.kept:
        ask(talk, station, site.name, 'GET', path, gap, headers + [('If-None-Match', tag)])
        respond(talk, 304, b'', kind, site.server, think, [('ETag', tag)])
    else:
        station.kept.add(site.name + path)
        ask(talk, station, site.name, 'GET', path, gap, headers)
        respond(talk, 200, body, kind, site.server, think, [('ETag', tag), ('Cache-Control', 'max-age=3600')])


def browse(day, when, station, site, page=None):
    """One page and everything on it, over one connection, closed by the server when it goes idle."""
    rng, capture = day.rng, day.at(when)
    day.lookup(capture, station, site.name)
    talk = day.tcp(capture, station, site.host, 80, site.rtt)
    talk.open(gap=0.0009)
    path, html, pictures = page or rng.choice(site.pages)
    here = f'http://{site.name}{path}'
    ask(talk, station, site.name, 'GET', path, 0.0006)
    respond(talk, 200, html, 'text/html; charset=utf-8', site.server, site.rtt + rng.uniform(0.01, 0.09))
    for item_path, kind, body in site.shared + pictures:
        fetch(day, talk, station, site, item_path, kind, body, rng.uniform(0.004, 0.06), referer=here)
    if site.about == 'news' and rng.random() < 0.6:
        collect(day, capture.clock - day.start + rng.uniform(0.2, 0.9), station, path)
    talk.close(who='server', gap=rng.uniform(5, 15))


def collect(day, when, station, path):
    """The news site's page counter: a small POST of JSON that nobody typed."""
    rng, capture = day.rng, day.at(when)
    day.lookup(capture, station, COLLECTOR)
    talk = day.tcp(capture, station, pcap.Host(ADDRESSES[COLLECTOR]), 80)
    talk.open(gap=0.0009)
    body = f'{{"page":"{path}","ms":{rng.randrange(180, 2400)},"w":{rng.choice((1280, 1366, 1920))}}}'.encode()
    ask(talk, station, COLLECTOR, 'POST', '/collect', 0.0006, [('Content-Type', 'application/json'),
                                                              ('Origin', 'http://www.tidewire.example')], body)
    respond(talk, 204, b'', 'text/plain', 'nginx/1.24.0', talk.rtt + 0.004)
    talk.close(gap=rng.uniform(0.5, 3))


def search(day, when, station, site):
    """Somebody looks for a part on the supplier's site: a POST with a form in it and no password."""
    rng, capture = day.rng, day.at(when)
    day.lookup(capture, station, site.name)
    talk = day.tcp(capture, station, site.host, 80, site.rtt)
    talk.open(gap=0.0009)
    wanted = rng.choice(('prism+pole+2m', 'tribrach+adapter', 'survey+nails+50mm', 'levelling+staff+5m',
                         'tripod+bag', 'marker+paint+orange'))
    ask(talk, station, site.name, 'POST', '/search', 0.0006,
        [('Content-Type', 'application/x-www-form-urlencoded'), ('Referer', f'http://{site.name}/')],
        f'q={wanted}&cat=all&sort=price'.encode())
    results = f'<!doctype html>\n<html><head><title>Search - {site.title}</title></head><body><h1>Results</h1>\n' \
        + ''.join(f'<p>{prose(rng, 2)}</p>\n' for _ in range(rng.randrange(4, 9))) + '</body></html>\n'
    respond(talk, 200, results.encode(), 'text/html; charset=utf-8', site.server, site.rtt + rng.uniform(0.03, 0.2))
    talk.close(who='server', gap=rng.uniform(5, 15))


# The intranet, and the page the intruder copied from it.
SIGN_IN = (b'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Sign in - Orrinvale Intranet</title>\n'
           b'<link rel="stylesheet" href="/static/site.css"></head>\n'
           b'<body class="signin"><img src="/static/logo.png" alt="Orrinvale Land Survey" width="48" height="48">\n'
           b'<h1>Orrinvale Intranet</h1>\n<form method="post" action="/login">\n'
           b'<label>User name <input name="user" autocomplete="username"></label>\n'
           b'<label>Password <input name="pass" type="password" autocomplete="current-password"></label>\n'
           b'<input type="hidden" name="next" value="timesheet">\n<button type="submit">Sign in</button>\n</form>\n'
           b'<p class="small">Timesheets close Friday at noon. Trouble signing in? Ask Petra.</p>\n</body></html>\n')
UPDATE = (b'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
          b'<title>Timesheet Helper - update needed</title>\n'
          b'<link rel="stylesheet" href="/static/site.css"></head>\n<body class="signin"><h1>One more step</h1>\n'
          b'<p>The timesheet system has moved. To keep sending in your hours you need version 3.1 of the '
          b'Timesheet Helper.</p>\n<p><a class="button" href="/files/' + PROGRAM.encode() + b'">Download Timesheet '
          b'Helper 3.1</a></p>\n<p class="small">Run the download, then sign in again.</p>\n</body></html>\n')
FORM = ('Content-Type', 'application/x-www-form-urlencoded')


class Intranet(Site):
    def __init__(self):
        super().__init__(f'intranet.{DOMAIN}', INTRANET.ip, 0.0005, 'notice', server='nginx/1.22.1')
        rng = seeded('intranet')
        self.title = 'Orrinvale Intranet'
        self.shared = [self.shared[0], self.shared[2]]             # a stylesheet and a logo; no script
        rows = ''.join(f'<tr><td>{person}</td><td>{user}@{DOMAIN}</td><td>{200 + index}</td></tr>\n'
                       for index, (user, person, _) in enumerate(STAFF, 1))
        self.pages = [('/', self.wrap('Notices', ''.join(f'<p>{prose(rng, 3)}</p>\n' for _ in range(5))), []),
                      ('/staff', self.wrap('Staff', f'<table>\n{rows}</table>\n'), []),
                      ('/holidays', self.wrap('Holidays', ''.join(f'<p>{prose(rng, 2)}</p>\n' for _ in range(4))), [])]
        self.sheet = self.wrap('Timesheet', '<form method="post" action="/timesheet">\n'
                               + ''.join(f'<label>{weekday} <input name="{weekday.lower()}"></label>\n'
                                         for weekday in ('Mon', 'Tue', 'Wed', 'Thu', 'Fri'))
                               + '<label>Job <input name="job"></label>\n<button type="submit">Save</button>\n'
                               '</form>\n')
        self.saved = self.wrap('Timesheet', '<p>Saved. Timesheets close Friday at noon.</p>\n')

    def wrap(self, heading, inner):
        return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{heading} - Orrinvale Intranet'
                '</title>\n<link rel="stylesheet" href="/static/site.css"></head>\n<body><header>'
                '<img src="/static/logo.png" alt="Orrinvale Land Survey" width="48" height="48"></header>\n'
                f'<main><h1>{heading}</h1>\n{inner}</main></body></html>\n').encode()


def sign_in(day, when, station, intranet):
    """Somebody signs in to the real intranet. It is on the LAN, and it is also plain HTTP."""
    rng, capture = day.rng, day.at(when)
    day.lookup(capture, station, intranet.name)
    talk = day.tcp(capture, station, intranet.host, 80, intranet.rtt)
    talk.open(gap=0.0009)
    here = f'http://{intranet.name}/login'
    ask(talk, station, intranet.name, 'GET', '/login', 0.0006)
    respond(talk, 200, SIGN_IN, 'text/html; charset=utf-8', intranet.server, 0.002)
    for path, kind, body in intranet.shared:
        fetch(day, talk, station, intranet, path, kind, body, rng.uniform(0.004, 0.03), referer=here)
    ask(talk, station, intranet.name, 'POST', '/login', rng.uniform(6, 14), [FORM, ('Referer', here)],
        f'user={station.user}&pass={station.password}&next=timesheet'.encode())
    station.cookie = 'session=' + blob(rng, 12).hex()
    respond(talk, 302, b'', 'text/html; charset=utf-8', intranet.server, 0.004,
            [('Location', '/timesheet'), ('Set-Cookie', station.cookie + '; HttpOnly; Path=/')])
    ask(talk, station, intranet.name, 'GET', '/timesheet', 0.003, [('Referer', here), ('Cookie', station.cookie)])
    respond(talk, 200, intranet.sheet, 'text/html; charset=utf-8', intranet.server, 0.003)
    hours(talk, station, intranet, rng.uniform(15, 40))
    talk.close(who='server', gap=rng.uniform(5, 15))


def hours(talk, station, intranet, gap):
    rng = seeded('hours', station.user, round(talk.capture.clock))
    body = '&'.join(f'{weekday}={rng.choice((0, 4, 7.5, 8, 8, 8, 9))}'
                    for weekday in ('mon', 'tue', 'wed', 'thu', 'fri')) + f'&job=OLS-{rng.randrange(2100, 2299)}'
    ask(talk, station, intranet.name, 'POST', '/timesheet', gap,
        [FORM, ('Referer', f'http://{intranet.name}/timesheet'), ('Cookie', station.cookie)], body.encode())
    respond(talk, 200, intranet.saved, 'text/html; charset=utf-8', intranet.server, 0.006)


def timesheet(day, when, station, intranet):
    """Somebody already signed in goes back and changes their hours."""
    capture = day.at(when)
    day.lookup(capture, station, intranet.name)
    talk = day.tcp(capture, station, intranet.host, 80, intranet.rtt)
    talk.open(gap=0.0009)
    ask(talk, station, intranet.name, 'GET', '/timesheet', 0.0006, [('Cookie', station.cookie)])
    respond(talk, 200, intranet.sheet, 'text/html; charset=utf-8', intranet.server, 0.003)
    hours(talk, station, intranet, day.rng.uniform(12, 30))
    talk.close(who='server', gap=day.rng.uniform(5, 15))


# ---------------------------------------------------------------------------------------
# TLS: a handshake tshark reads, and then what everything looks like after it
# ---------------------------------------------------------------------------------------

def record(kind, payload, version=0x0303):
    return struct.pack('!BHH', kind, version, len(payload)) + payload


def extension(kind, body):
    return struct.pack('!HH', kind, len(body)) + body


def numbers(*values):
    return struct.pack(f'!{len(values)}H', *values)


SUITES = {'firefox': (0x1301, 0x1303, 0x1302, 0xC02B, 0xC02F, 0xCCA9, 0xCCA8, 0xC02C, 0xC030, 0xC013, 0xC014,
                      0x009C, 0x009D, 0x002F, 0x0035),
          'chromium': (0x1301, 0x1302, 0x1303, 0xC02B, 0xC02F, 0xC02C, 0xC030, 0xCCA9, 0xCCA8, 0xC013, 0xC014,
                       0x009C, 0x009D, 0x002F, 0x0035),
          'program': (0x1302, 0x1301, 0xC02C, 0xC030, 0x009D, 0x0035)}


def client_hello(name, rng, shape):
    """A ClientHello that names the server it wants. Three shapes: two browsers and the program."""
    host = name.encode()
    groups = (0x001D, 0x0017) if shape == 'program' else (0x001D, 0x0017, 0x0018, 0x0019)
    algorithms = (0x0403, 0x0503, 0x0603, 0x0804, 0x0805, 0x0806, 0x0401, 0x0501, 0x0601)
    parts = [extension(0, struct.pack('!HBH', len(host) + 3, 0, len(host)) + host), extension(23, b''),
             extension(0xFF01, b'\0'), extension(10, struct.pack('!H', 2 * len(groups)) + numbers(*groups)),
             extension(11, b'\x01\x00')]
    if shape != 'program':
        parts += [extension(35, b''), extension(16, struct.pack('!H', 12) + b'\x02h2' + b'\x08http/1.1'),
                  extension(5, b'\x01\0\0\0\0')]
    parts += [extension(13, struct.pack('!H', 2 * len(algorithms)) + numbers(*algorithms)),
              extension(51, struct.pack('!HHH', 36, 0x001D, 32) + blob(rng, 32)),
              extension(45, b'\x01\x01'), extension(43, b'\x04' + numbers(0x0304, 0x0303))]
    if shape == 'chromium':
        parts = parts[:1] + parts[:0:-1]
    extensions, session, suites = b''.join(parts), blob(rng, 32), SUITES[shape]
    body = numbers(0x0303) + blob(rng, 32) + bytes([32]) + session + struct.pack('!H', 2 * len(suites)) \
        + numbers(*suites) + b'\x01\x00' + struct.pack('!H', len(extensions)) + extensions
    return record(22, b'\x01' + len(body).to_bytes(3, 'big') + body, version=0x0301), session


def server_hello(session, rng):
    extensions = extension(43, numbers(0x0304)) + extension(51, struct.pack('!HH', 0x001D, 32) + blob(rng, 32))
    body = numbers(0x0303) + blob(rng, 32) + bytes([32]) + session + struct.pack('!HB', 0x1301, 0) \
        + struct.pack('!H', len(extensions)) + extensions
    return record(22, b'\x02' + len(body).to_bytes(3, 'big') + body)


def sealed(rng, size):
    """Application data: `size` bytes of something, in records, with each record's tag on the end."""
    out = b''
    while size > 0:
        piece = min(size, 16384)
        out += record(23, blob(rng, piece + 17))
        size -= piece
    return out


def secure(day, when, station, name, exchanges, shape=None, server=None, port=443, lookup=True):
    """A TLS 1.3 session: the two hellos in the clear, and after that only sizes and times."""
    rng, capture = day.rng, day.at(when)
    if lookup:
        day.lookup(capture, station, name)
    talk = day.tcp(capture, station, server or pcap.Host(ADDRESSES[name]), port)
    talk.open(gap=0.0009)
    hello, session = client_hello(name, rng, shape or station.browser)
    talk.client(hello, gap=0.0006)
    talk.server(server_hello(session, rng) + record(20, b'\x01') + sealed(rng, rng.randrange(2300, 4300)),
                gap=talk.rtt + 0.0019)
    talk.client(record(20, b'\x01') + sealed(rng, 53), gap=0.0031)
    for up, down, pause in exchanges:
        talk.client(sealed(rng, up), gap=pause)
        talk.server(sealed(rng, down), gap=talk.rtt + rng.uniform(0.004, 0.06))
    talk.close(gap=rng.uniform(0.4, 9))
    return talk


# ---------------------------------------------------------------------------------------
# SMB2, by hand: negotiate, an NTLM logon whose numbers are real, a share, a file
# ---------------------------------------------------------------------------------------

def utf16(text):
    return text.encode('utf-16-le')


def filetime(unix):
    return int(round((unix + 11644473600) * 10_000_000))


def md4(data):
    """MD4. An NT hash is MD4 of the password, and current OpenSSL builds no longer offer it."""
    def turn(value, count):
        return ((value << count) | (value >> (32 - count))) & 0xFFFFFFFF
    state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
    padded = data + b'\x80' + b'\0' * ((55 - len(data)) % 64) + struct.pack('<Q', len(data) * 8)
    for at in range(0, len(padded), 64):
        x = struct.unpack('<16I', padded[at:at + 64])
        a, b, c, d = state
        for i in range(16):
            a, b, c, d = d, turn((a + ((b & c) | (~b & d)) + x[i]) & 0xFFFFFFFF, (3, 7, 11, 19)[i % 4]), b, c
        for i in range(16):
            a, b, c, d = d, turn((a + ((b & c) | (b & d) | (c & d)) + x[(i % 4) * 4 + i // 4] + 0x5A827999)
                                 & 0xFFFFFFFF, (3, 5, 9, 13)[i % 4]), b, c
        for i, k in enumerate((0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)):
            a, b, c, d = d, turn((a + (b ^ c ^ d) + x[k] + 0x6ED9EBA1) & 0xFFFFFFFF, (3, 9, 11, 15)[i % 4]), b, c
        state = [(old + new) & 0xFFFFFFFF for old, new in zip(state, (a, b, c, d))]
    return struct.pack('<4I', *state)


assert md4(b'abc').hex() == 'a448017aaf21d8525fc10ae87aa6729d'


def der(tag, content):
    size = len(content)
    if size < 0x80:
        length = bytes([size])
    else:
        length = b'\x81' + bytes([size]) if size < 0x100 else b'\x82' + struct.pack('!H', size)
    return bytes([tag]) + length + content


SPNEGO, NTLMSSP = bytes.fromhex('06062b0601050502'), bytes.fromhex('060a2b06010401823702020a')
WINDOWS = bytes([10, 0]) + struct.pack('<H', 19045) + b'\0\0\0\x0f'


def offer(token=None):
    inner = der(0xA0, der(0x30, NTLMSSP)) + (der(0xA2, der(0x04, token)) if token is not None else b'')
    return der(0x60, SPNEGO + der(0xA0, der(0x30, inner)))


def counter(result=None, mechanism=False, token=None):
    inner = (der(0xA0, der(0x0A, bytes([result]))) if result is not None else b'') \
        + (der(0xA1, NTLMSSP) if mechanism else b'') + (der(0xA2, der(0x04, token)) if token is not None else b'')
    return der(0xA1, der(0x30, inner))


def ntlm_challenge(challenge, when):
    target = utf16(REALM)
    pairs = ((2, utf16(REALM)), (1, utf16('FS01')), (4, utf16(DOMAIN)), (3, utf16(f'fs01.{DOMAIN}')),
             (7, struct.pack('<Q', filetime(when))))
    info = b''.join(struct.pack('<HH', kind, len(value)) + value for kind, value in pairs) + b'\0\0\0\0'
    return (b'NTLMSSP\0' + struct.pack('<I', 2) + struct.pack('<HHI', len(target), len(target), 56)
            + struct.pack('<I', 0xE28A8215) + challenge + b'\0' * 8
            + struct.pack('<HHI', len(info), len(info), 56 + len(target)) + WINDOWS + target + info), info


def ntlm_authenticate(user, workstation, password, challenge, info, rng, when, service):
    """An NTLMv2 answer worked out from the password, as a client does. Check it with a cracker if you like."""
    key = hmac.new(md4(utf16(password)), utf16(user.upper() + REALM), hashlib.md5).digest()
    pairs = info[:-4] + struct.pack('<HHI', 6, 4, 2) + struct.pack('<HH', 9, len(utf16(service))) + utf16(service) \
        + b'\0\0\0\0'
    client = b'\x01\x01' + b'\0' * 6 + struct.pack('<Q', filetime(when)) + blob(rng, 8) + b'\0' * 4 + pairs + b'\0' * 4
    proof = hmac.new(key, challenge + client, hashlib.md5).digest()
    parts = {'domain': utf16(REALM), 'user': utf16(user), 'host': utf16(workstation), 'lm': b'\0' * 24,
             'nt': proof + client, 'key': blob(rng, 16)}
    where, payload = {}, b''
    for name in ('domain', 'user', 'host', 'lm', 'nt', 'key'):
        where[name] = 88 + len(payload)
        payload += parts[name]
    fields = b''.join(struct.pack('<HHI', len(parts[name]), len(parts[name]), where[name])
                      for name in ('lm', 'nt', 'domain', 'user', 'host', 'key'))
    return (b'NTLMSSP\0' + struct.pack('<I', 3) + fields + struct.pack('<I', 0xE2888215) + WINDOWS + blob(rng, 16)
            + payload)


SERVER_GUID = blob(seeded('fs01'), 16)


class Share:
    """One SMB2 session on a connection to the file server, message by message."""

    def __init__(self, day, when, station, target=None):
        self.day, self.rng, self.station = day, day.rng, station
        self.capture = day.at(when)
        self.target = target or 'FS01'
        if target is None:
            day.lookup(self.capture, station, f'fs01.{DOMAIN}')
        self.talk = day.tcp(self.capture, station, FS01, 445)
        self.talk.open(gap=0.0009)
        self.message, self.session, self.tree, self.trees = 0, 0, 0, 0

    def packet(self, command, body, response, status=0, tree=None):
        """One SMB2 message: the four bytes that say how long it is, the 64-byte header, the body."""
        header = b'\xfeSMB' + struct.pack('<HHIHHIIQIIQ', 64, 1, status, command, 1, int(response), 0, self.message,
                                          0xFEFF, self.tree if tree is None else tree, self.session) + b'\0' * 16
        return b'\0' + (len(header) + len(body)).to_bytes(3, 'big') + header + body

    def exchange(self, command, request, reply, status=0, gap=0.002, think=0.0009, granted=None):
        """A request and its reply. `granted` is the tree id a tree connect is answered with."""
        self.talk.client(self.packet(command, request, False), gap=gap)
        self.talk.server(self.packet(command, reply, True, status, granted), gap=think)
        self.message += 1

    def logon(self, user, password):
        now = self.capture.clock
        token = offer()
        asked = struct.pack('<HHHHI', 36, 2, 1, 0, 0) + blob(self.rng, 16) + b'\0' * 8 \
            + struct.pack('<HH', 0x0202, 0x0210)
        agreed = struct.pack('<HHHH', 65, 1, 0x0210, 0) + SERVER_GUID \
            + struct.pack('<IIII', 7, 0x100000, 0x100000, 0x100000) \
            + struct.pack('<QQ', filetime(now), filetime(MORNING - 19 * 86400 - 4011)) \
            + struct.pack('<HHI', 128, len(token), 0) + token
        self.exchange(0, asked, agreed, gap=0.0006)

        def setup(blob_):
            return struct.pack('<HBBIIHHQ', 25, 0, 1, 1, 0, 88, len(blob_), 0) + blob_

        def granted(blob_):
            return struct.pack('<HHHH', 9, 0, 72, len(blob_)) + blob_
        challenge = blob(self.rng, 8)
        message, info = ntlm_challenge(challenge, now)
        first = offer(b'NTLMSSP\0' + struct.pack('<II', 1, 0xE2088297) + b'\0' * 16 + WINDOWS)
        self.session = 0x0000040000000001 + 4 * self.rng.randrange(1, 4000)
        self.exchange(1, setup(first), granted(counter(1, True, message)), status=0xC0000016, gap=0.003, think=0.0012)
        final = ntlm_authenticate(user, self.station.name, password, challenge, info, self.rng, now,
                                  f'cifs/{self.target}')
        self.exchange(1, setup(counter(token=final)), granted(counter(0)), gap=0.004, think=0.0041)

    def connect(self, share, pipe=False):
        path = utf16(f'\\\\{self.target}\\{share}')
        self.trees += 1
        self.tree = 0
        reply = struct.pack('<HBBIII', 16, 2 if pipe else 1, 0, 0x30 if pipe else 0, 0,
                            0x001F00A9 if pipe else 0x001F01FF)
        self.exchange(3, struct.pack('<HHHH', 9, 0, 72, len(path)) + path, reply, gap=0.003, granted=self.trees)
        self.tree = self.trees

    def open(self, name, size, writing=False, gap=0.002):
        raw, now = utf16(name), self.capture.clock
        access, disposition, action = (0x0012019F, 5, 2) if writing else (0x00120089, 1, 1)
        request = struct.pack('<HBBIQQIIIIIHHII', 57, 0, 0, 2, 0, 0, access, 0x80 if writing else 0, 7, disposition,
                              0x40, 120, len(raw), 0, 0) + raw
        handle = blob(self.rng, 16)
        times = (now,) * 4 if writing else (now - 86400 * 41.3, now - 3111, now - 86400 * 6.2, now - 86400 * 6.2)
        reply = struct.pack('<HBBI', 89, 0, 0, action) + b''.join(struct.pack('<Q', filetime(each)) for each in times) \
            + struct.pack('<QQII', (size + 4095) // 4096 * 4096, size, 0x20, 0) + handle + struct.pack('<II', 0, 0)
        self.exchange(5, request, reply, gap=gap)
        return handle

    def read(self, handle, data):
        for at in range(0, len(data), 65536):
            piece = data[at:at + 65536]
            asked = struct.pack('<HBBIQ', 49, 0x50, 0, 65536, at) + handle + b'\0' * 17
            self.exchange(8, asked, struct.pack('<HBBIII', 17, 0x50, 0, len(piece), 0, 0) + piece,
                          gap=0.0015, think=0.0011)

    def write(self, handle, data):
        for at in range(0, len(data), 65536):
            piece = data[at:at + 65536]
            sent = struct.pack('<HHIQ', 49, 0x70, len(piece), at) + handle + b'\0' * 16 + piece
            self.exchange(9, sent, struct.pack('<HHIIHH', 17, 0, len(piece), 0, 0, 0), gap=0.0015, think=0.0013)

    def close(self, handle):
        self.exchange(6, struct.pack('<HHI', 24, 0, 0) + handle, struct.pack('<HHI', 60, 0, 0) + b'\0' * 52, gap=0.001)

    def leave(self, gap=0.5):
        self.exchange(4, struct.pack('<HH', 4, 0), struct.pack('<HH', 4, 0), gap=gap)
        self.tree = 0
        self.exchange(2, struct.pack('<HH', 4, 0), struct.pack('<HH', 4, 0), gap=0.001)
        self.talk.close(gap=0.002)


DOCUMENTS = ('2026\\Harbour Road\\levels-rev3.csv', '2026\\Mill Race\\traverse-closure.csv',
             '2027\\Quarry Lane\\boundary-notes.txt', '2027\\Quarry Lane\\site-visit.txt',
             'Templates\\site-report.txt', '2026\\Ferry Quay\\control-points.csv', 'Admin\\vehicle-log.csv')


def document(name):
    rng = seeded('document', name)
    if name.endswith('.csv'):
        rows = ['point,easting,northing,height,code'] + [
            f'{index},{rng.randrange(410000, 419999)}.{rng.randrange(1000):03d},{rng.randrange(120000, 129999)}.'
            f'{rng.randrange(1000):03d},{rng.randrange(2, 90)}.{rng.randrange(1000):03d},'
            f'{rng.choice(("BM", "TP", "FL", "CL"))}'
            for index in range(1, rng.randrange(150, 500))]
        return ('\r\n'.join(rows) + '\r\n').encode()
    return '\r\n\r\n'.join(prose(rng, rng.randrange(3, 9)) for _ in range(rng.randrange(8, 30))).encode() + b'\r\n'


def open_documents(day, when, station):
    """Somebody opens a document or two on the office share. This is what SMB is for."""
    share = Share(day, when, station)
    share.logon(station.user, station.password)
    share.connect('IPC$', pipe=True)
    share.connect('Projects')
    for name in day.rng.sample(DOCUMENTS, day.rng.randrange(1, 3)):
        data = document(name)
        handle = share.open(name, len(data), gap=day.rng.uniform(0.02, 3))
        share.read(handle, data)
        share.close(handle)
    share.leave(gap=day.rng.uniform(2, 9))


# ---------------------------------------------------------------------------------------
# The small protocols an office hums with
# ---------------------------------------------------------------------------------------

def ntp_stamp(unix):
    return struct.pack('!II', int(unix) + 2208988800, int((unix % 1) * 2 ** 32))


def set_clock(day, when, client, server, wide=False):
    """One NTP question and its answer. Workstations ask the file server; it asks outside."""
    capture = day.at(when)
    port = 123 if wide else day.rng.randrange(49152, 65535)
    question = struct.pack('!BBbb', 0x23, 0, 6, -23) + struct.pack('!II', 0, 0x00010290) + b'\0' * 28 \
        + ntp_stamp(capture.clock)
    day.lan.udp(capture, client, server, port, 123, question, gap=0.0)
    rtt = day.rng.uniform(0.019, 0.031) if wide else day.rng.uniform(0.0004, 0.0009)
    now = capture.clock + rtt
    reply = struct.pack('!BBbb', 0x24, 2 if wide else 3, 6, -23) + struct.pack('!II', 0x00000A3C, 0x000004F1) \
        + pcap.address('192.0.2.1' if wide else UPSTREAM_CLOCK.ip) + ntp_stamp(now - 211.4) + question[40:48] \
        + ntp_stamp(now - 0.00021) + ntp_stamp(now - 0.00006)
    day.lan.udp(capture, server, client, 123, port, reply, gap=rtt)


def discover(day, when, station):
    """SSDP: a workstation asking the LAN whether anything on it speaks UPnP. Nothing answers."""
    capture = day.at(when)
    text = ('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 3\r\n'
            'ST: upnp:rootdevice\r\n\r\n').encode()
    port = day.rng.randrange(49152, 65535)
    for _ in range(3):
        packet = pcap.ipv4(station.host.ip, '239.255.255.250', 17,
                           pcap.udp(station.host.ip, '239.255.255.250', port, 1900, text), ttl=1)
        capture.add(pcap.ethernet(station.host.mac, '01:00:5e:7f:ff:fa', packet), 1.0)


def shout(day, when, station, name):
    """NetBIOS name service: the same question asked of everybody, three times."""
    capture = day.at(when)
    padded = name.upper().ljust(15)[:15].encode() + b'\0'
    encoded = b''.join(bytes([0x41 + (byte >> 4), 0x41 + (byte & 15)]) for byte in padded)
    question = struct.pack('!HHHHHH', day.rng.randrange(1, 0xFFFF), 0x0110, 1, 0, 0, 0) + b'\x20' + encoded + b'\0' \
        + struct.pack('!HH', 0x20, 1)
    for _ in range(3):
        day.lan.udp(capture, station.host, EVERYONE, 137, 137, question, gap=0.75)


def watch(day):
    """The monitor pings the router and the four servers once a minute, all day."""
    targets = (day.lan.gateway, FS01, INTRANET, MAIL, NAS)
    capture, sequence = day.at(day.rng.uniform(0.1, 0.9)), day.rng.randrange(200, 900)
    while capture.clock < day.start + day.length:
        for index, target in enumerate(targets):
            day.lan.ping(capture, WATCH, target, 0x4A00 + index, sequence, gap=0.2, rtt=day.rng.uniform(0.0003, 0.0009))
        sequence += 1
        capture.wait(60 - 0.2 * len(targets) - day.rng.uniform(0, 0.004))
    for index, target in enumerate(targets):
        day.lan.who_has(day.at(day.rng.uniform(20, day.length - 20)), WATCH, target)


def post(day, when, sender, helo, origin, to, subject, lines, port):
    """A message arriving at the office mail server from outside, in the clear, as SMTP is."""
    capture = day.at(when)
    talk = Stream(day.lan, capture, sender, MAIL, port, 25, day.rng, day.rng.uniform(0.018, 0.04))
    local = datetime.datetime.fromtimestamp(capture.clock - 2, datetime.timezone(datetime.timedelta(hours=-5)))
    identity = blob(day.rng, 5).hex().upper()
    message = [f'From: {origin}', f'To: {to}', f'Subject: {subject}', f'Date: {format_datetime(local)}',
               f'Message-ID: <{local.strftime("%Y%m%d%H%M%S")}.{identity}@{helo}>', 'MIME-Version: 1.0',
               'Content-Type: text/plain; charset=us-ascii', ''] + list(lines)
    address = origin[origin.index('<') + 1:origin.index('>')]
    talk.open(gap=0.0)
    talk.say('server', f'220 mail.{DOMAIN} ESMTP ready', 0.03)
    talk.say('client', f'EHLO {helo}', 0.02)
    talk.say('server', f'250-mail.{DOMAIN}\r\n250-SIZE 20480000\r\n250-8BITMIME\r\n250 PIPELINING', 0.001)
    talk.say('client', f'MAIL FROM:<{address}>', 0.02)
    talk.say('server', '250 2.1.0 Ok', 0.001)
    talk.say('client', f'RCPT TO:<{to}>', 0.02)
    talk.say('server', '250 2.1.5 Ok', 0.001)
    talk.say('client', 'DATA', 0.02)
    talk.say('server', '354 End data with <CR><LF>.<CR><LF>', 0.001)
    talk.say('client', '\r\n'.join(message) + '\r\n.', 0.02)
    talk.say('server', f'250 2.0.0 Ok: queued as {identity}', 0.09)
    talk.say('client', 'QUIT', 0.02)
    talk.say('server', '221 2.0.0 Bye', 0.001)
    talk.close(who='server')


def ordinary_mail(day, when, index):
    senders = (('198.51.100.65', 'mta3.tidewire.example', '"Tidewire Morning" <news@tidewire.example>',
                'This morning on the harbour'),
               ('203.0.113.15', 'out.surveysupply.example', '"Survey Supply" <orders@surveysupply.example>',
                'Your order has shipped'),
               ('192.0.2.60', 'mail.stonegarth-estates.example', '"Hale Varrow" <h.varrow@stonegarth-estates.example>',
                'Re: Quarry Lane boundary - site visit'),
               ('198.51.100.133', 'smtp.sheetspace.example', '"Sheetspace" <no-reply@sheetspace.example>',
                'Asha Pellin shared a sheet with you'))
    address, helo, origin, subject = senders[index % len(senders)]
    rng = seeded('mail', index, round(when))
    user = STAFF[rng.randrange(len(STAFF))][0]
    post(day, when, pcap.Host(address), helo, origin, f'{user}@{DOMAIN}', subject,
         [prose(rng, 3), '', prose(rng, 2), '', origin.split('"')[1]], rng.randrange(33000, 60000))


# ---------------------------------------------------------------------------------------
# An ordinary day
# ---------------------------------------------------------------------------------------

def ordinary(day, sites, intranet, quiet=()):
    """What nine people do when nothing is wrong. `quiet` is (station, from, to): leave them alone then."""
    rng, plans = day.rng, []
    # What somebody does next, by how often: mostly the encrypted web, then the plain one, then everything else.
    kinds = ['secure'] * 9 + ['page'] * 5 + ['notice'] * 3 + ['name'] * 2 + ['share', 'search', 'clock', 'shout',
                                                                              'discover']
    for station in day.stations:
        when = rng.uniform(2, 60)
        while when < day.length - 4:
            if not any(station is who and start <= when <= stop for who, start, stop in quiet):
                plans.append((when, station, rng.choice(kinds)))
            when += rng.uniform(70, 210)
    plans.sort(key=lambda plan: plan[0])
    for when, station, kind in plans:
        if kind == 'page':
            browse(day, when, station, rng.choice(sites))
        elif kind == 'secure':
            name = rng.choice(sorted(SECURE))
            heavy = name.startswith(('video', 'docs', 'www'))
            exchanges = [(rng.randrange(180, 900), rng.randrange(6000, 30000) if heavy and index == 0
                          else rng.randrange(300, 4200), rng.uniform(0.004, 0.3) if index == 0 else rng.uniform(0.4, 6))
                         for index in range(rng.randrange(1, 5))]
            secure(day, when, station, name, exchanges)
        elif kind == 'notice':
            browse(day, when, station, intranet)
        elif kind == 'name':
            capture = day.at(when)
            day.lookup(capture, station, rng.choice((f'wpad.{DOMAIN}', f'fs01.{DOMAIN}', f'mail.{DOMAIN}',
                                                     'www.tidewire.example', 'search.askabout.example')))
        elif kind == 'share':
            open_documents(day, when, station)
        elif kind == 'search':
            search(day, when, station, sites[2])
        elif kind == 'clock':
            set_clock(day, when, station.host, FS01)
        elif kind == 'shout':
            shout(day, when, station, rng.choice(('WPAD', 'FS01', 'OLS-PRINT')))
        elif kind == 'discover':
            discover(day, when, station)
    when = rng.uniform(5, 50)
    while when < day.length:
        set_clock(day, when, FS01, UPSTREAM_CLOCK, wide=True)
        when += rng.uniform(63.9, 64.2)
    watch(day)


# ---------------------------------------------------------------------------------------
# The bad day
# ---------------------------------------------------------------------------------------

def phish(day, when, station, intranet):
    """Petra follows the link. The page is the intranet's own, on a server that is not the office's."""
    rng, capture = day.rng, day.at(when)
    fake = Site(LURE_NAME, LURE.ip, 0.031, 'login', server='nginx/1.18.0')
    here = f'http://{LURE_NAME}/login?next=timesheet'
    day.lookup(capture, station, LURE_NAME)
    talk = day.tcp(capture, station, LURE, 80, fake.rtt)
    talk.open(gap=0.0009)
    ask(talk, station, LURE_NAME, 'GET', '/login?next=timesheet', 0.0006)
    respond(talk, 200, SIGN_IN, 'text/html; charset=utf-8', fake.server, 0.046)
    for path, kind, body in intranet.shared:                       # the same stylesheet, the same logo
        fetch(day, talk, station, fake, path, kind, body, rng.uniform(0.01, 0.05), referer=here)
    ask(talk, station, LURE_NAME, 'POST', '/login', 31.7, [FORM, ('Referer', here)],
        f'user={station.user}&pass={PHISHED}&next=timesheet'.encode())
    cookie = 'session=' + blob(rng, 12).hex()
    respond(talk, 302, b'', 'text/html; charset=utf-8', fake.server, 0.052,
            [('Location', '/update'), ('Set-Cookie', cookie + '; Path=/')])
    ask(talk, station, LURE_NAME, 'GET', '/update', 0.004, [('Referer', here), ('Cookie', cookie)])
    respond(talk, 200, UPDATE, 'text/html; charset=utf-8', fake.server, 0.041)
    ask(talk, station, LURE_NAME, 'GET', f'/files/{PROGRAM}', 8.3,
        [('Referer', f'http://{LURE_NAME}/update'), ('Cookie', cookie)])
    respond(talk, 200, program(), 'application/octet-stream', fake.server, 0.058,
           [('Content-Disposition', f'attachment; filename="{PROGRAM}"')])
    talk.close(who='server', gap=10.0)


def beacons(day, station, jobs=None):
    """The program calling home: one GET every PERIOD seconds and a little, for as long as it runs.

    Its count and its clock agree across both captures: request n leaves at about
    FIRST_BEACON + (n - 1) * (PERIOD + 0.05). Returns when each one left, by number.
    """
    rng, jobs, sent = day.rng, dict(jobs or {}), {}
    number = max(1, int((day.start - FIRST_BEACON) / (PERIOD + 0.05)) + 2)
    when = FIRST_BEACON + (number - 1) * (PERIOD + 0.05) - day.start
    while when < day.length:
        capture = day.at(when)
        talk = day.tcp(capture, station, C2, 80, rng.uniform(0.041, 0.047))
        talk.open(gap=0.0)
        work = next((job for after, job in sorted(jobs.items()) if after <= when), None)
        if work:
            jobs = {after: job for after, job in jobs.items() if job is not work}
        body = ('{"job":"none"}' if not work else work).encode()
        talk.client(pcap.http_request('GET', f'/v1/poll?id={IMPLANT}&n={number}', C2.ip, agent=AGENT,
                                      headers=[('Cache-Control', 'no-cache')]), gap=0.0007)
        talk.server(pcap.http_response(200, body, kind='application/json', server='nginx',
                                       headers=[('Date', formatdate(capture.clock + 0.05, usegmt=True))]), gap=0.051)
        talk.close(gap=0.003)
        sent[number] = when
        if work:
            sent[work] = capture.clock - day.start
        number, when = number + 1, when + PERIOD + rng.uniform(0.01, 0.09)
    return sent


def sweep(day, when, station):
    """A connect to each of several hundred ports on the NAS. One is open, and it hangs up on that too."""
    rng, capture = day.rng, day.at(when)
    ports = list(range(1, 601)) + [1433, 1521, 2049, NAS_PORT, 3306, 3389, 5432, 5900, 5985, 6379, 8000, 8080,
                                   8443, 9090, 9200, 27017]
    rng.shuffle(ports)
    day.neighbour(capture, station, NAS)
    for port in ports:
        talk = Stream(day.lan, capture, station.host, NAS, station.port(), port, rng, rng.uniform(0.0002, 0.0005))
        if port == NAS_PORT:
            talk.open(gap=rng.uniform(0.003, 0.011))
            talk.reset('client', gap=0.0004)
        else:
            talk.refuse(gap=rng.uniform(0.003, 0.011))
    return len(ports)


def take(day, when, station, data):
    """FTP on a port of its own: log in, list, and take the newest backup over a passive data connection."""
    rng, capture = day.rng, day.at(when)
    control = day.tcp(capture, station, NAS, NAS_PORT, 0.0004)
    control.open(gap=0.0)
    listing = (f'-rw-r--r--   1 backup   backup   {len(data):>8} Jan 05 23:30 {ARCHIVE}\r\n'
               f'-rw-r--r--   1 backup   backup   {len(data) - 1264:>8} Jan 04 23:30 ops-backup-0104.zip\r\n'
               f'-rw-r--r--   1 backup   backup   {len(data) - 1907:>8} Jan 03 23:30 ops-backup-0103.zip\r\n'
               '-rw-r--r--   1 backup   backup        212 Nov 02 10:11 README.txt\r\n').encode()

    def passive(port, command, opening, payload):
        control.say('client', 'PASV', rng.uniform(0.05, 0.3))
        control.say('server', f'227 Entering Passive Mode (10,77,4,30,{port >> 8},{port & 255}).', 0.001)
        control.say('client', command, 0.004)
        channel = Stream(day.lan, capture, station.host, NAS, station.port(), port, rng, 0.0004)
        channel.open(gap=0.0009)
        control.say('server', opening, 0.001)
        channel.server(payload, gap=0.002)
        channel.close(who='server', gap=0.0003)
        control.say('server', '226 Transfer complete', 0.001)

    for who, line, gap in (('server', '220 nas01 FTP server ready', 0.004), ('client', f'USER {NAS_USER}', 0.21),
                           ('server', f'331 Password required for {NAS_USER}', 0.001),
                           ('client', f'PASS {NAS_PASSWORD}', 0.13), ('server', f'230 User {NAS_USER} logged in', 0.03),
                           ('client', 'SYST', 0.09), ('server', '215 UNIX Type: L8', 0.001),
                           ('client', 'PWD', 0.07), ('server', '257 "/" is the current directory', 0.001),
                           ('client', 'TYPE I', 0.06), ('server', '200 Type set to I', 0.001)):
        control.say(who, line, gap)
    passive(50112, 'LIST', '150 Opening BINARY mode data connection for file list', listing)
    passive(50113, f'RETR {ARCHIVE}',
            f'150 Opening BINARY mode data connection for {ARCHIVE} ({len(data)} bytes)', data)
    control.say('client', 'QUIT', 0.4)
    control.say('server', '221 Goodbye', 0.001)
    control.close(who='server')


def spread(day, when, station):
    """The program copies itself to the file server's administrative share, as Petra, by address."""
    share = Share(day, when, station, target=FS01.ip)
    share.logon('p.arlen', PHISHED)
    share.connect('IPC$', pipe=True)
    share.connect('ADMIN$')
    handle = share.open(DROPPED, 0, writing=True, gap=0.02)
    share.write(handle, program())
    share.close(handle)
    share.leave(gap=0.6)


def tunnel(day, when, station, data):
    """What it harvested, out through the office's own resolver: one TXT question per 35 bytes.

    The first label is the piece's number and the second is the piece in base32. Five pieces
    are asked twice, as a client does when an answer is slow, and two arrive late.
    """
    rng, capture = day.rng, day.at(when)
    pieces = [data[at:at + 35] for at in range(0, len(data), 35)]
    order = list(range(len(pieces)))
    for late in (31, 58):                                          # these two overtake nobody: they are overtaken
        order.remove(late)
        order.insert(order.index(late + 3) + 1, late)
    again = {12: 14, 27: 29, 44: 47, 63: 64, 70: 73}               # piece: the piece it is asked again after
    day.neighbour(capture, station, FS01)
    for number in order:
        for repeat in [number] + [first for first, after in again.items() if after == number]:
            label = base64.b32encode(pieces[repeat]).decode().lower().rstrip('=')
            day.lan.dns(capture, station.host, FS01, f'{repeat:04d}.{label}.{TUNNEL}', [f'ok {repeat:04d}'.encode()],
                        rng, kind='TXT', gap=rng.uniform(0.21, 0.74), rtt=rng.uniform(0.024, 0.061),
                        client_port=rng.randrange(49152, 65535))
    return len(pieces)


def upload(day, when, station, size):
    """The archive leaves over TLS, to the address the program calls home to, under a name nobody looked up."""
    secure(day, when, station, FRONT, [(size + 412, 310, 0.004)], shape='program', server=C2, lookup=False)


LURE_LINES = ('Petra,', '',
              'The timesheet system moved to the new server over the holiday. Everyone',
              'needs to sign in once at the new address before Friday noon, or this',
              "week's hours will not be paid on time:", '',
              f'    http://{LURE_NAME}/login?next=timesheet', '',
              'Please pass this on to the rest of the office once you have checked it',
              'works for you.', '', 'IT Helpdesk')


def morning():
    day = Day(MORNING, MORNING_LENGTH, 20270106)
    intranet = Intranet()
    sites = [Site(name, address, rtt, about) for name, (address, rtt, about) in WEB.items()]
    victim = day.stations[VICTIM]
    ordinary(day, sites, intranet, quiet=[(victim, 395, 520)])
    for index, when in enumerate((41.0, 318.6, 702.3, 1011.9, 1290.4)):
        ordinary_mail(day, when, index)
    post(day, 87.2, LURE, LURE_MAIL, f'"Orrinvale IT Helpdesk" <helpdesk@{LURE_MAIL.split(".", 1)[1]}>',
         f'p.arlen@{DOMAIN}', 'Timesheet system has moved - sign in again before Friday', LURE_LINES, 46118)
    for number, when in ((0, 66.4), (3, 243.8), (7, 655.1)):       # three people sign in to the real thing
        sign_in(day, when, day.stations[number], intranet)
    timesheet(day, 934.0, day.stations[0], intranet)
    phish(day, 421.3, victim, intranet)
    beacons(day, victim)
    return day.write(FILES / 'morning.pcap')


def afternoon():
    day = Day(AFTERNOON, AFTERNOON_LENGTH, 20270107)
    intranet = Intranet()
    sites = [Site(name, address, rtt, about) for name, (address, rtt, about) in WEB.items()]
    victim = day.stations[VICTIM]
    stolen, harvested = archive(), harvest()
    ordinary(day, sites, intranet)
    for index, when in enumerate((133.0, 610.7, 1204.2, 1571.5), 5):
        ordinary_mail(day, when, index)
    sign_in(day, 188.2, day.stations[1], intranet)
    sign_in(day, 1466.9, day.stations[8], intranet)
    timesheet(day, 977.5, day.stations[1], intranet)
    sweep_job = f'{{"job":"sweep","host":"{NAS.ip}","ports":"1-600,+16"}}'
    take_job = f'{{"job":"fetch","from":"ftp://{NAS.ip}:{NAS_PORT}/","as":"{NAS_USER}","newest":1}}'
    spread_job = f'{{"job":"copy","to":"{FS01.ip}","as":"p.arlen"}}'
    tunnel_job = '{"job":"send","what":"harvest","by":"names"}'
    upload_job = '{"job":"send","what":"archive","by":"https"}'
    sent = beacons(day, victim, {230: sweep_job, 450: take_job, 730: spread_job, 1010: tunnel_job, 1390: upload_job})
    sweep(day, sent[sweep_job] + 1.9, victim)
    take(day, sent[take_job] + 2.6, victim, stolen)
    spread(day, sent[spread_job] + 3.1, victim)
    tunnel(day, sent[tunnel_job] + 2.2, victim, harvested)
    upload(day, sent[upload_job] + 4.0, victim, len(stolen))
    return day.write(FILES / 'afternoon.pcap')


README = '''ORRINVALE LAND SURVEY - what the office gave us

Two captures from the office switch, which keeps a copy of every frame that crosses it.
Both are from Wednesday 6 January 2027.

  morning.pcap     25 minutes from 0902
  afternoon.pcap   30 minutes from 1410

Times in this note are office time. The office keeps Eastern time, as your workspace
does, so tshark -t ad prints office time too. In UTC the captures start at 1402 and 1910.

THE NETWORK    10.77.4.0/24, and one way out

  10.77.4.1      the router. Everything for the internet goes through it
  10.77.4.5      WATCH01   pings the router and the servers once a minute
  10.77.4.10     FS01      the file server. Also the office's DNS resolver and its clock
  10.77.4.20     the intranet: notices, the staff list, timesheets
                 (intranet.orrinvale.example)
  10.77.4.25     the mail server (mail.orrinvale.example)
  10.77.4.30     NAS01     holds the nightly backups. Only the backup job talks to it
{staff}

Anything that is not 10.77.4.x is outside the office.

WHAT THEY TOLD US

  "A bit after nine somebody was asked to sign in to the timesheets again and said the
  page looked right but felt wrong. Nobody thought more of it."

  "After lunch NAS01 logged a sign-in that was not the backup job. Nobody here says it
  was them."

  "We have not switched anything off. Tell us what happened before we do."

Everything in these files is invented for training: the office, its people, every name
and every address.
'''


def expected(data):
    """checks/exfil.lines: what the checker for the last task holds a cadet's file to."""
    lines = data.decode().splitlines()
    (CHECKS / 'exfil.lines').write_text(
        f'bytes {len(data)}\nlines {len(lines)}\nwhole {hashlib.sha256(data).hexdigest()}\n'
        + ''.join(hashlib.sha256(line.encode()).hexdigest() + '\n' for line in lines))


def answers(frames):
    """What lab.yml has to accept, read back from what was just written."""
    return {1: str(frames['morning.pcap']), 2: PHISHED, 3: LURE.ip, 4: hashlib.sha256(program()).hexdigest()[:12],
            5: AGENT, 6: str(PERIOD), 7: TUNNEL, 8: str(NAS_PORT), 9: DROPPED, 10: FRONT,
            11: hashlib.sha256(archive()).hexdigest()[:12]}


def agreement(wanted):
    """Say whether lab.yml still accepts what this build wrote. It needs PyYAML, and only to look."""
    try:
        import yaml
        tasks = yaml.safe_load((HERE / 'lab.yml').read_text())['tasks']
    except Exception as exc:                                       # noqa: BLE001
        return [f'lab.yml was not compared: {exc}']
    accepted = {task['id']: [' '.join(str(each).split()).casefold() for each in task.get('answers', [])]
                for task in tasks}
    return [f'task {number}: lab.yml does not accept {value!r}' for number, value in wanted.items()
            if value.casefold() not in accepted.get(number, [])]


if __name__ == '__main__':
    FILES.mkdir(exist_ok=True)
    CHECKS.mkdir(exist_ok=True)
    staff = '\n'.join(f'  10.77.4.{100 + number}    OLS-WS{number:02d}  {person}'
                      + (', office manager' if number == VICTIM + 1 else '')
                      for number, (_, person, _) in enumerate(STAFF, 1))
    (FILES / 'README.txt').write_text(README.format(staff=staff))
    counts = {'morning.pcap': morning(), 'afternoon.pcap': afternoon()}
    expected(harvest())
    for path in sorted(FILES.iterdir()):
        frames = f'{counts[path.name]:>6} frames' if path.name in counts else ''
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        print(f'{digest}  {path.stat().st_size:>8}  {path.name:<16}{frames}')
    wanted = answers(counts)
    for number, value in wanted.items():
        print(f'  task {number:>2}: {value}')
    print('\n'.join(agreement(wanted)) or 'lab.yml accepts every one of them.')
