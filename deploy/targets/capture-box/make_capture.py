"""The saved capture section-capture-box serves at /captures/, written at image build time.

A cadet who would rather open a file in Wireshark than watch the wire gets the same story
either way: the collector's broadcast chatter, and one HTTP fetch that carries the service
account's credentials in an Authorization header.

Every byte is assembled here - a 24-byte pcap global header, a 16-byte record header per
packet, then Ethernet, IPv4 and UDP or TCP written field by field - because the range
builds with no network and cannot fetch a capture, and because a cadet who has seen a
header laid out reads one faster afterwards.

The checksums are computed for real. Bad checksums in a teaching capture train a cadet to
ignore the one column that tells them a packet arrived damaged.
"""
import struct
import sys

import chatter

# Deliberately not a 172.24 address. A cadet who confuses the network in the saved file
# with the network under their own workspace has learned the wrong thing about a capture.
COLLECTOR_IP = '10.71.4.20'
WORKSTATION_IP = '10.71.4.10'
SEGMENT_BROADCAST = '10.71.4.255'
COLLECTOR_MAC = bytes.fromhex('02420a470414')
WORKSTATION_MAC = bytes.fromhex('02420a47040a')
BROADCAST_MAC = b'\xff' * 6

PCAP_MAGIC = 0xa1b2c3d4
LINKTYPE_ETHERNET = 1
IPV4 = 0x0800
PROTO_TCP = 6
PROTO_UDP = 17
FIN, SYN, PSH, ACK = 0x01, 0x02, 0x08, 0x10

# 1715 on 22 OCT, a week before the block this box pairs with, so the file reads as
# something taken off a live segment and filed rather than as something made to order.
BASE_SECONDS = 1792689483


def packed_ip(address):
    return bytes(int(octet) for octet in address.split('.'))


def checksum(data):
    """The ones-complement sum every header below uses: IPv4, UDP and TCP all want it."""
    if len(data) % 2:
        data += b'\x00'
    total = 0
    for index in range(0, len(data), 2):
        total += (data[index] << 8) | data[index + 1]
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return (~total) & 0xffff


def ipv4(source, destination, protocol, payload, ident):
    header = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(payload), ident, 0x4000, 64,
                         protocol, 0, packed_ip(source), packed_ip(destination))
    # The checksum covers the header with its own field zeroed, which is why it is written
    # twice: once to have something to sum, once with the answer in place.
    header = header[:10] + struct.pack('!H', checksum(header)) + header[12:]
    return header + payload


def udp(source, destination, source_port, destination_port, payload):
    length = 8 + len(payload)
    header = struct.pack('!HHHH', source_port, destination_port, length, 0)
    pseudo = packed_ip(source) + packed_ip(destination) + struct.pack('!BBH', 0, PROTO_UDP, length)
    total = checksum(pseudo + header + payload) or 0xffff
    return struct.pack('!HHHH', source_port, destination_port, length, total) + payload


def tcp(source, destination, source_port, destination_port, sequence, acknowledgement,
        flags, payload=b'', window=64240):
    fields = (source_port, destination_port, sequence, acknowledgement, 5 << 4, flags, window)
    header = struct.pack('!HHIIBBHHH', *fields, 0, 0)
    pseudo = (packed_ip(source) + packed_ip(destination)
              + struct.pack('!BBH', 0, PROTO_TCP, len(header) + len(payload)))
    total = checksum(pseudo + header + payload)
    return struct.pack('!HHIIBBHHH', *fields, total, 0) + payload


def frame(destination_mac, source_mac, payload):
    return destination_mac + source_mac + struct.pack('!H', IPV4) + payload


def record(offset_us, bytes_on_the_wire):
    """One packet record: when it was seen, how much was saved, how long it really was."""
    seconds, micros = divmod(offset_us, 1000000)
    return struct.pack('<IIII', BASE_SECONDS + seconds, micros,
                       len(bytes_on_the_wire), len(bytes_on_the_wire)) + bytes_on_the_wire


def heartbeat(ident, seq):
    payload = udp(COLLECTOR_IP, SEGMENT_BROADCAST, chatter.PORT, chatter.PORT,
                  chatter.datagram(seq))
    return frame(BROADCAST_MAC, COLLECTOR_MAC,
                 ipv4(COLLECTOR_IP, SEGMENT_BROADCAST, PROTO_UDP, payload, ident))


def to_collector(ident, sequence, acknowledgement, flags, payload=b''):
    segment = tcp(WORKSTATION_IP, COLLECTOR_IP, 51544, 80, sequence, acknowledgement,
                  flags, payload)
    return frame(COLLECTOR_MAC, WORKSTATION_MAC,
                 ipv4(WORKSTATION_IP, COLLECTOR_IP, PROTO_TCP, segment, ident))


def to_workstation(ident, sequence, acknowledgement, flags, payload=b''):
    segment = tcp(COLLECTOR_IP, WORKSTATION_IP, 80, 51544, sequence, acknowledgement,
                  flags, payload)
    return frame(WORKSTATION_MAC, COLLECTOR_MAC,
                 ipv4(COLLECTOR_IP, WORKSTATION_IP, PROTO_TCP, segment, ident))


REQUEST = ('GET /logs/fetch?name=transfer.log HTTP/1.1\r\n'
           'Host: 10.71.4.20\r\n'
           'User-Agent: collector-agent/2.6\r\n'
           f'Authorization: Basic {chatter.CREDENTIAL}\r\n'
           'Accept: */*\r\n'
           'Connection: close\r\n\r\n').encode('ascii')

BODY = ('2026-10-22 17:17:41 push transfer.log 8214 ok\n'
        '2026-10-22 17:17:58 push collector.log 2291 ok\n').encode('ascii')

RESPONSE = ('HTTP/1.0 200 OK\r\n'
            'Server: collectord/2.6\r\n'
            'Content-Type: text/plain\r\n'
            f'Content-Length: {len(BODY)}\r\n\r\n').encode('ascii') + BODY


def packets():
    """The story in the file: four heartbeats, then one authenticated fetch, then more.

    The handshake and the closing exchange are here in full. A cadet following a stream in
    Wireshark should see a connection that opens and closes the way connections do, not a
    lone request floating in isolation.
    """
    out = [(0, heartbeat(0x4a01, 1)),
           (1002310, heartbeat(0x4a02, 2)),
           (2004870, heartbeat(0x4a03, 3)),
           (3007140, heartbeat(0x4a04, 4))]
    client, server = 1000, 2000
    out.append((3411002, to_collector(0x7101, client, 0, SYN)))
    out.append((3411840, to_workstation(0x0001, server, client + 1, SYN | ACK)))
    client += 1
    server += 1
    out.append((3412290, to_collector(0x7102, client, server, ACK)))
    out.append((3412610, to_collector(0x7103, client, server, PSH | ACK, REQUEST)))
    client += len(REQUEST)
    out.append((3413050, to_workstation(0x0002, server, client, ACK)))
    out.append((3448770, to_workstation(0x0003, server, client, PSH | ACK, RESPONSE)))
    server += len(RESPONSE)
    out.append((3449310, to_collector(0x7104, client, server, ACK)))
    out.append((3449880, to_workstation(0x0004, server, client, FIN | ACK)))
    server += 1
    out.append((3450420, to_collector(0x7105, client, server, FIN | ACK)))
    client += 1
    out.append((3450960, to_workstation(0x0005, server, client, ACK)))
    out.append((4009620, heartbeat(0x4a05, 5)))
    out.append((5011930, heartbeat(0x4a06, 6)))
    out.append((6014480, heartbeat(0x4a07, 7)))
    return out


def build():
    header = struct.pack('<IHHiIII', PCAP_MAGIC, 2, 4, 0, 0, 65535, LINKTYPE_ETHERNET)
    return header + b''.join(record(offset, bytes_) for offset, bytes_ in packets())


def main():
    destination = sys.argv[1]
    with open(destination, 'wb') as handle:
        handle.write(build())


if __name__ == '__main__':
    main()
