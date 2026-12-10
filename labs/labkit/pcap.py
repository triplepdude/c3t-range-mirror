"""Write a packet capture by hand: real frames, real checksums, a clock that only moves forward.

WHY NOT A LIBRARY. Scapy would write these in a third of the lines. It is also not in the
image a lab's box is built from, and what it emits has changed between versions, so a
capture rebuilt next year would not be the capture the answers were taken from. This is the
standard library, it is deterministic, and tshark reads every frame it writes without a
complaint - which a test holds it to.

    capture = Capture(start=1767818400.0)             # the first packet's time, as epoch seconds
    lan = Lan('10.20.30.0/24', gateway='10.20.30.1')
    ws, web = Host('10.20.30.57'), Host('203.0.113.80')
    talk = lan.tcp(capture, ws, web, 49812, 80, random.Random(7))
    talk.open()
    talk.client(http_request('GET', '/', 'example.test'))
    talk.server(http_response(200, b'hello'))
    talk.close()
    capture.write('hello.pcap')

A frame is only ever appended, and each one moves the clock by the gap it was given, so a
capture reads in the order it was written and a timeline question has one answer.
"""
import ipaddress
import random
import struct

ETHERNET, IPV4, ARP_TYPE = 1, 0x0800, 0x0806
FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10


def checksum(data):
    """The Internet checksum: ones' complement of the ones' complement sum."""
    if len(data) % 2:
        data += b'\0'
    total = sum(struct.unpack('!%dH' % (len(data) // 2), data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def address(text):
    return ipaddress.IPv4Address(text).packed


def hardware(text):
    return bytes(int(part, 16) for part in text.split(':'))


class Host:
    """An address on the wire. The MAC is made from the address unless one is given."""

    def __init__(self, ip, mac=None, name=None):
        self.ip = str(ip)
        packed = address(self.ip)
        self.mac = mac or '02:c3:%02x:%02x:%02x:%02x' % tuple(packed)
        self.name = name or self.ip


class Capture:
    """Frames and the time each was seen, written out as a classic little-endian pcap."""

    def __init__(self, start=1767818400.0):
        self.clock = float(start)
        self.frames = []

    def add(self, frame, gap=0.0):
        """Append a frame `gap` seconds after the last one."""
        self.clock += max(0.0, gap)
        self.frames.append((self.clock, bytes(frame)))
        return len(self.frames)                       # the frame number tshark will show

    def wait(self, seconds):
        self.clock += max(0.0, seconds)

    def bytes(self):
        out = [struct.pack('<IHHiIII', 0xA1B2C3D4, 2, 4, 0, 0, 262144, ETHERNET)]
        for moment, frame in self.frames:
            seconds = int(moment)
            micros = int(round((moment - seconds) * 1_000_000))
            if micros >= 1_000_000:
                seconds, micros = seconds + 1, micros - 1_000_000
            out.append(struct.pack('<IIII', seconds, micros, len(frame), len(frame)) + frame)
        return b''.join(out)

    def write(self, path):
        with open(path, 'wb') as handle:
            handle.write(self.bytes())
        return len(self.frames)


def ethernet(source_mac, destination_mac, payload, kind=IPV4):
    frame = hardware(destination_mac) + hardware(source_mac) + struct.pack('!H', kind) + payload
    return frame


def ipv4(source, destination, protocol, payload, ident=0, ttl=64, flags=0x4000):
    header = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(payload), ident & 0xFFFF, flags, ttl,
                         protocol, 0, address(source), address(destination))
    header = header[:10] + struct.pack('!H', checksum(header)) + header[12:]
    return header + payload


def pseudo(source, destination, protocol, length):
    return address(source) + address(destination) + struct.pack('!BBH', 0, protocol, length)


def udp(source, destination, source_port, destination_port, payload):
    length = 8 + len(payload)
    header = struct.pack('!HHHH', source_port, destination_port, length, 0)
    total = checksum(pseudo(source, destination, 17, length) + header + payload) or 0xFFFF
    return struct.pack('!HHHH', source_port, destination_port, length, total) + payload


def tcp(source, destination, source_port, destination_port, sequence, acknowledgement, flags,
        payload=b'', window=64240, options=b''):
    while len(options) % 4:
        options += b'\x01'                             # NOP padding
    offset = (20 + len(options)) // 4
    header = struct.pack('!HHIIBBHHH', source_port, destination_port, sequence & 0xFFFFFFFF,
                         acknowledgement & 0xFFFFFFFF, offset << 4, flags, window, 0, 0) + options
    total = checksum(pseudo(source, destination, 6, len(header) + len(payload)) + header + payload)
    return header[:16] + struct.pack('!H', total) + header[18:] + payload


def icmp_echo(reply, ident, sequence, payload=b'abcdefghijklmnopqrstuvwabcdefghi'):
    header = struct.pack('!BBHHH', 0 if reply else 8, 0, 0, ident, sequence)
    total = checksum(header + payload)
    return struct.pack('!BBHHH', 0 if reply else 8, 0, total, ident, sequence) + payload


def arp(sender, target, reply=False):
    return struct.pack('!HHBBH', 1, IPV4, 6, 4, 2 if reply else 1) + hardware(sender.mac) + \
        address(sender.ip) + (hardware(target.mac) if reply else b'\0' * 6) + address(target.ip)


class Lan:
    """One broadcast domain. Anything outside it is reached through the gateway's MAC."""

    def __init__(self, network, gateway, gateway_mac='02:c3:00:00:00:01'):
        self.network = ipaddress.IPv4Network(network)
        self.gateway = Host(gateway, gateway_mac, 'gateway')
        self.idents = {}

    def on_link(self, host):
        return ipaddress.IPv4Address(host.ip) in self.network

    def frame(self, source, destination, protocol, payload, ttl=None):
        """An IP packet from one host to another as this LAN's capture point sees it."""
        source_mac = source.mac if self.on_link(source) else self.gateway.mac
        destination_mac = destination.mac if self.on_link(destination) else self.gateway.mac
        ident = self.idents.get(source.ip, (int(ipaddress.IPv4Address(source.ip)) * 7919) & 0xFFFF)
        self.idents[source.ip] = (ident + 1) & 0xFFFF
        if ttl is None:
            ttl = 64 if self.on_link(source) else 52     # an off-link sender has crossed routers
        return ethernet(source_mac, destination_mac,
                        ipv4(source.ip, destination.ip, protocol, payload, ident=ident, ttl=ttl))

    def udp(self, capture, source, destination, source_port, destination_port, payload, gap=0.001):
        return capture.add(self.frame(source, destination, 17,
                                      udp(source.ip, destination.ip, source_port, destination_port, payload)), gap)

    def ping(self, capture, source, destination, ident, sequence, gap=0.5, rtt=0.0009):
        capture.add(self.frame(source, destination, 1, icmp_echo(False, ident, sequence)), gap)
        return capture.add(self.frame(destination, source, 1, icmp_echo(True, ident, sequence)), rtt)

    def who_has(self, capture, sender, target, gap=0.01, answer=True):
        capture.add(ethernet(sender.mac, 'ff:ff:ff:ff:ff:ff', arp(sender, target), ARP_TYPE), gap)
        if answer:
            capture.add(ethernet(target.mac, sender.mac, arp(target, sender, reply=True), ARP_TYPE), 0.0003)

    def tcp(self, capture, client, server, client_port, server_port, rng, rtt=0.0006):
        return Stream(self, capture, client, server, client_port, server_port, rng, rtt)

    def dns(self, capture, client, resolver, name, answers, rng, kind='A', gap=0.002, rtt=0.0011,
            client_port=None, rcode=0):
        """One question and its answer. Returns the frame number of the answer."""
        txid = rng.randrange(1, 0xFFFF)
        port = client_port or rng.randrange(32768, 60999)
        self.udp(capture, client, resolver, port, 53, dns_message(txid, name, kind), gap)
        return self.udp(capture, resolver, client, 53, port,
                        dns_message(txid, name, kind, answers, response=True, rcode=rcode), rtt)


class Stream:
    """One TCP connection, kept honest: every byte is acknowledged and every number adds up."""

    MSS = 1460

    def __init__(self, lan, capture, client, server, client_port, server_port, rng, rtt):
        self.lan, self.capture, self.rtt = lan, capture, rtt
        self.ends = {'client': (client, client_port), 'server': (server, server_port)}
        self.next = {'client': rng.randrange(1, 0xFFFFFFF0), 'server': rng.randrange(1, 0xFFFFFFF0)}
        self.is_open = False

    def segment(self, who, flags, payload=b'', gap=None, options=b''):
        other = 'server' if who == 'client' else 'client'
        (source, source_port), (destination, destination_port) = self.ends[who], self.ends[other]
        acknowledgement = self.next[other] if flags & ACK else 0
        number = self.capture.add(self.lan.frame(source, destination, 6, tcp(
            source.ip, destination.ip, source_port, destination_port, self.next[who], acknowledgement,
            flags, payload, options=options)), self.rtt if gap is None else gap)
        self.next[who] += len(payload) + (1 if flags & (SYN | FIN) else 0)
        return number

    def open(self, gap=0.01):
        mss = struct.pack('!BBH', 2, 4, self.MSS)
        first = self.segment('client', SYN, gap=gap, options=mss)
        self.segment('server', SYN | ACK, options=mss)
        self.segment('client', ACK, gap=0.00008)
        self.is_open = True
        return first

    def refuse(self, gap=0.01):
        """A SYN answered by a reset: the port is closed."""
        first = self.segment('client', SYN, gap=gap, options=struct.pack('!BBH', 2, 4, self.MSS))
        self.next['server'] = 0
        (source, source_port), (destination, destination_port) = self.ends['server'], self.ends['client']
        self.capture.add(self.lan.frame(source, destination, 6, tcp(
            source.ip, destination.ip, source_port, destination_port, 0, self.next['client'], RST | ACK,
            window=0)), self.rtt)
        return first

    def unanswered(self, gap=0.01):
        """A SYN nothing replies to: filtered, or nobody home."""
        return self.segment('client', SYN, gap=gap, options=struct.pack('!BBH', 2, 4, self.MSS))

    def send(self, who, data, gap=0.004):
        """Send bytes one segment at a time; the far end acknowledges. Returns the first frame."""
        other = 'server' if who == 'client' else 'client'
        first = None
        for offset in range(0, len(data), self.MSS):
            piece = data[offset:offset + self.MSS]
            last = offset + self.MSS >= len(data)
            number = self.segment(who, ACK | (PSH if last else 0), piece,
                                  gap=gap if offset == 0 else 0.00005)
            first = first or number
            if last or (offset // self.MSS) % 2:
                self.segment(other, ACK)
        return first

    def client(self, data, gap=0.004):
        return self.send('client', data, gap)

    def server(self, data, gap=0.004):
        return self.send('server', data, gap)

    def close(self, who='client', gap=0.002):
        other = 'server' if who == 'client' else 'client'
        self.segment(who, FIN | ACK, gap=gap)
        self.segment(other, FIN | ACK)
        self.segment(who, ACK, gap=0.00008)
        self.is_open = False

    def reset(self, who='server', gap=0.002):
        self.segment(who, RST | ACK, gap=gap)
        self.is_open = False


QTYPES = {'A': 1, 'NS': 2, 'CNAME': 5, 'PTR': 12, 'MX': 15, 'TXT': 16, 'AAAA': 28}


def dns_name(name):
    out = b''
    for label in name.rstrip('.').split('.'):
        raw = label.encode('ascii')
        if not 0 < len(raw) < 64:
            raise ValueError(f'DNS label {label!r} is empty or longer than 63 bytes')
        out += bytes([len(raw)]) + raw
    return out + b'\0'


def dns_message(txid, name, kind='A', answers=(), response=False, rcode=0, ttl=300):
    """A DNS query, or its response carrying `answers` (strings; bytes for a TXT record)."""
    flags = (0x8180 | rcode) if response else 0x0100
    question = dns_name(name) + struct.pack('!HH', QTYPES[kind], 1)
    body = b''
    for answer in answers:
        if kind == 'A':
            data = address(answer)
        elif kind == 'AAAA':
            data = ipaddress.IPv6Address(answer).packed
        elif kind == 'TXT':
            raw = answer if isinstance(answer, bytes) else str(answer).encode()
            data = b''.join(bytes([len(raw[i:i + 255])]) + raw[i:i + 255] for i in range(0, len(raw), 255))
        elif kind == 'MX':
            data = struct.pack('!H', 10) + dns_name(answer)
        else:
            data = dns_name(answer)
        body += b'\xc0\x0c' + struct.pack('!HHIH', QTYPES[kind], 1, ttl, len(data)) + data
    return struct.pack('!HHHHHH', txid, flags, 1, len(answers) if response else 0, 0, 0) + question + body


def http_request(method, path, host, headers=(), body=b'', agent='curl/8.5.0'):
    lines = [f'{method} {path} HTTP/1.1', f'Host: {host}', f'User-Agent: {agent}', 'Accept: */*']
    lines += [f'{name}: {value}' for name, value in headers]
    if body:
        lines.append(f'Content-Length: {len(body)}')
    return ('\r\n'.join(lines) + '\r\n\r\n').encode() + body


REASONS = {200: 'OK', 204: 'No Content', 301: 'Moved Permanently', 302: 'Found', 304: 'Not Modified',
           400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden', 404: 'Not Found',
           500: 'Internal Server Error', 503: 'Service Unavailable'}


def http_response(status, body=b'', headers=(), server='nginx/1.24.0', kind='text/html'):
    lines = [f'HTTP/1.1 {status} {REASONS.get(status, "OK")}', f'Server: {server}',
             f'Content-Type: {kind}', f'Content-Length: {len(body)}']
    lines += [f'{name}: {value}' for name, value in headers]
    return ('\r\n'.join(lines) + '\r\n\r\n').encode() + body


def seeded(seed):
    """One random source per capture, so the same seed is the same bytes for ever."""
    return random.Random(seed)
