"""The drop share on section-files-box, written into the image at build time.

The box is built with no network, so every artefact here is made out of the standard
library rather than fetched. Each one is the smallest file that can teach one thing:

  handover.pdf    a gzip stream under a PDF name, still carrying its real name in its header
  range-map.png   a PNG whose text chunks name the person and the tool that wrote it
  overlay.png     a PNG with a ZIP archive appended after IEND
  telemetry.bin   gzip around a tar around a gzip, so one pass at it is not enough
  dump.raw        padding with a gzip stream at offset 0x400, which only a carve reaches

The bytes are fixed rather than random, so every cadet's box is the same box and a drill
can be written against a known offset and a known checksum.

The prose inside the artefacts is the other half of the box. A cadet who unwraps them in
order is told that the frames have paperwork stitched on the end, and the archive stitched
on the end names the preview endpoint that serve.py answers without checking a path. That
chain is the drill: the file analysis is what finds the weakness.
"""
import gzip
import hashlib
import io
import struct
import tarfile
import zipfile
import zlib

SHARE = '/opt/drill/share'
# One fixed timestamp everywhere, 07 SEP 2026 1715Z. A build that stamped the wall clock
# would hand two cadets different checksums for the same artefact.
STAMP = 1788801302

HANDOVER = """C3T range imager - drop handover
07 SEP, M. Ross

The camera drop lands here and the listing serves whatever is in it. Names come off
the camera card and are wrong more often than they are right, so treat every extension
on this share as a claim and not a fact. Anything the imager could not classify at all
is left as .bin or .raw.

Frames from the north sector come back with the imager's own paperwork stitched onto
the end of the picture. That is how the camera has always written them; it is a quirk,
not damage, and the picture still opens.
"""

NOTE = """Imager handover, internal
-------------------------
The thumbnailer is gone. What is left of it on this host is the preview call the
imager used to make against the drop:

  GET /preview?name=<file in the drop>

It opens the name it is handed and returns the first 64k of it. M. Ross asked for it
to be shut off or pinned to the share before the drop went on the network. Neither has
been done, and nothing else on this box reads a file for you.
"""

READINGS = """imager telemetry, 07 SEP
frame,exposure_ms,gain,temp_c
0040,12,1.4,31.2
0041,12,1.4,31.4
0042,25,2.8,31.9
0043,12,1.4,32.0
note: frame 0042 re-shot at longer exposure, north sector, kept for the drop
"""

# The imager's own access log, the only place on the box where the preview call is shown
# being used - including the day somebody walked it out of the share and got a 404 for it.
# The byte counts are filled in from the artefacts themselves, so a cadet who checks them
# against the listing gets the same numbers and the one line that did not return a file
# stands out. 53 is the length of the 404 serve.py answers for a name that is not there.
ACCESS = """172.24.4.7 - - [07/Sep/2026:17:15:02 +0000] "GET /files/range-map.png HTTP/1.1" 200 %(range-map.png)d
172.24.4.7 - - [07/Sep/2026:17:15:03 +0000] "GET /preview?name=range-map.png HTTP/1.1" 200 %(range-map.png)d
172.24.4.7 - - [07/Sep/2026:17:15:04 +0000] "GET /preview?name=overlay.png HTTP/1.1" 200 %(overlay.png)d
172.24.4.7 - - [07/Sep/2026:17:15:40 +0000] "GET /preview?name=../imager.conf HTTP/1.1" 404 53
172.24.4.7 - - [07/Sep/2026:17:15:58 +0000] "GET /preview?name=telemetry.bin HTTP/1.1" 200 %(telemetry.bin)d
"""


def gz(data, name):
    """A gzip member that still says what it used to be called.

    gzip keeps the original file name in its header, which is the first place a cadet
    learns to look when an extension has been changed under them.
    """
    buffer = io.BytesIO()
    with gzip.GzipFile(filename=name, mode='wb', fileobj=buffer, mtime=STAMP) as handle:
        handle.write(data.encode() if isinstance(data, str) else data)
    return buffer.getvalue()


def chunk(kind, payload):
    return (struct.pack('>I', len(payload)) + kind + payload
            + struct.pack('>I', zlib.crc32(kind + payload)))


def png(width, height, texts):
    """A real PNG, small enough to read by hand in xxd and real enough for file(1).

    The text chunks go in ahead of the image data because that is where a camera puts
    them, and because a cadet running strings on the head of the file should find them
    before they find anything else.
    """
    rows = []
    for y in range(height):
        row = bytearray(b'\x00')
        for x in range(width):
            if abs((x // 2) - y) < 2:
                row += b'\xd0\xc8\x90'
            elif x % 16 == 0 or y % 16 == 0:
                row += b'\x30\x50\x40'
            else:
                row += b'\x18\x28\x22'
        rows.append(bytes(row))
    out = [b'\x89PNG\r\n\x1a\n',
           chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))]
    for key, value in texts:
        out.append(chunk(b'tEXt', key.encode() + b'\x00' + value.encode()))
    out.append(chunk(b'IDAT', zlib.compress(b''.join(rows), 9)))
    out.append(chunk(b'IEND', b''))
    return b''.join(out)


def archive(name, text):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as bundle:
        entry = zipfile.ZipInfo(name, date_time=(2026, 9, 7, 17, 15, 2))
        entry.external_attr = 0o644 << 16
        # Deflated, not stored. Stored, the note falls out of `strings` on the picture and
        # the archive never has to be opened; deflated, strings gives up the member name
        # and nothing else, which is the lead and not the answer.
        entry.compress_type = zipfile.ZIP_DEFLATED
        bundle.writestr(entry, text)
    return buffer.getvalue()


def nested(text):
    """gzip around a tar around a gzip.

    Three unwraps, each with a different tool, and file(1) answers honestly at every
    step. A cadet stops when file(1) says ASCII text and not before.
    """
    inner = gz(text, 'readings.txt')
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as bundle:
        entry = tarfile.TarInfo('readings.gz')
        entry.size = len(inner)
        entry.mtime = STAMP
        entry.mode = 0o644
        entry.uname = 'imager'
        entry.gname = 'imager'
        bundle.addfile(entry, io.BytesIO(inner))
    return gz(buffer.getvalue(), 'telemetry.tar')


def padding(length, seed):
    """Filler with no structure in it, so the carve is the only thing that finds anything.

    Derived from a hash chain rather than a random number generator: the same build makes
    the same blob, and nothing in the padding can accidentally look like a file header.
    """
    out = bytearray()
    block = seed.encode()
    while len(out) < length:
        block = hashlib.sha256(block).digest()
        out += block
    return bytes(out[:length])


def carved(payload, offset, total):
    if offset + len(payload) > total:
        raise ValueError('payload does not fit in the blob')
    return (padding(offset, 'head') + payload
            + padding(total - offset - len(payload), 'tail'))


def main():
    files = {
        # An extension that is a lie, over a header that is not.
        'handover.pdf': gz(HANDOVER, 'handover.txt'),
        # Metadata that names a person and a tool, which is what a forensics drill asks for.
        'range-map.png': png(96, 64, [
            ('Author', 'M. Ross'),
            ('Software', 'C3T Range Imager 2.1'),
            ('Source', 'imager-node-02, west sector'),
            ('Comment', 'frame 0041, routine sweep'),
            ('Creation Time', '2026:09:07 17:15:02'),
        ]),
        # A picture that opens as a picture and unzips as an archive. Its text chunks say
        # which frame and which sector it is, because the handover says the north sector
        # frames are the ones with paperwork stitched on and the telemetry says which frame
        # came back from there. Reading the metadata is how a cadet knows to carve this one.
        'overlay.png': png(96, 64, [
            ('Software', 'C3T Range Imager 2.1'),
            ('Source', 'imager-node-02, north sector'),
            ('Comment', 'frame 0042, re-shot at longer exposure'),
        ]) + archive('handover-note.txt', NOTE),
        'telemetry.bin': nested(READINGS),
    }
    # The blob is written last because the log inside it quotes the sizes of the files
    # above. 4k of nothing with one gzip member at 0x400: file(1) says data, and only an
    # offset and dd, or binwalk, get at what is in it.
    sizes = {name: len(payload) for name, payload in files.items()}
    files['dump.raw'] = carved(gz(ACCESS % sizes, 'imager-access.log'), 0x400, 4096)
    for name, payload in sorted(files.items()):
        with open(f'{SHARE}/{name}', 'wb') as handle:
            handle.write(payload)
        print(f'{len(payload):8d}  {name}')


if __name__ == '__main__':
    main()
