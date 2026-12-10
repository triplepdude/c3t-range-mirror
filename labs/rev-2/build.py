#!/usr/bin/env python3
"""Make files/ for Rev II, the same bytes every time.

    python3 labs/rev-2/build.py

Needs gcc for the six programs and mksquashfs for the firmware's root filesystem. Both are
on the range host; the files in git were made there with gcc 11.4.0 (Ubuntu 22.04) and
mksquashfs 4.5. Another compiler writes other bytes and other addresses, and then the
addresses that are written down have to follow it: the answer to task 9, the addresses in
the solution lines of tasks 9 to 12, and the ones the guide, KEY.md and the top of solve.sh
give for `demo`. This script prints the first when it finishes. The proof fails on the
first and on the guide's, because solve.sh types the guide's commands as written. The rest
are for whoever rebuilt it to read through.

WHY ONLY crackme1 CARRIES THE C LIBRARY. A program linked `-static` against glibc is
800 KB and a thousand functions. Ghidra's analysis of one took 100 to 113 seconds in a
workspace (two CPUs), every time it was imported, and gdb's `break strcmp` either stops
inside the library's own start-up or, set after main has begun, never stops at all: glibc
picks its strcmp at run time and a static binary reaches it through a stub with no name.
So crackme1, which is only ever read with `strings`, is the real thing, and the rest are
linked against RUNTIME below: the few functions they call and the entry code glibc would
have given them, in a file of a few kilobytes that Ghidra analyses in two seconds and gdb
can name every function of. They are still static, and they still run anywhere.

Everything else is the standard library. Every name, host and password in here is made
up. The programs print one line and exit: none opens a socket, starts another program or
writes a file, and that includes the firmware's `httpd`, which is a route table and
nothing behind it.
"""
import gzip
import hashlib
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
FILES = HERE / 'files'

# ---- what the programs hold -------------------------------------------------------------
DEMO_WORD = 'practice-run'                  # printed in the guide; the worked example
PASSWORD_1 = 'copper-heron-52'              # task 1: in crackme1 in the clear
PASSWORD_2 = 'slow-river-bends-3'           # task 10: crackme2 holds it transformed
XOR_BASE, ADDED = 0x35, 0x11                # crackme2: want[i] = ((c ^ (i + XOR_BASE)) + ADDED) & 0xff
LICENSE = 'DM2K-R7QX-94TB-HWPL'             # task 12: the one key crackme3 takes
LICENSE_SEED, LICENSE_STEP = 0x4D44, 0x3A7  # crackme3: a 16-bit state carried from one character to the next
KEY_SEED = 0x1F2E3D4C                       # gdbme: xorshift32, and the key is what falls out
KEY_ALPHABET = 'bcdfghjkmnpqrstvwxz2456789'
KEY_LENGTH = 16

# ---- what the firmware holds ------------------------------------------------------------
BUILT = 1802959964                          # Thu 18 FEB 2027, 1412 UTC: every time stamp in the image
MODEL, VERSION = 'DM-200', '2.4.17-b0218'   # task 2 is VERSION
BUILDER = 'build07.dunmere.example'
KERNEL_VERSION = '4.14.221'                 # task 7
KERNEL_BYTES, KERNEL_SEED = 300000, 2027
KERNEL_AT, ROOTFS_AT = 0x80, 0x50000        # task 3 is ROOTFS_AT: the next 64 KiB boundary after the kernel
ADMIN_PASSWORD = 'factory-dm200-77'         # task 4
BACKDOOR_PORT = 47806                       # task 5
HIDDEN_URL = '/cgi-bin/mfgtest'             # task 8
# md5crypt of a password a thousand lines into rockyou.txt, so that whoever is curious has
# it in a second and nobody leaves a cracker running on the range. No task asks for it.
#   openssl passwd -1 -salt dm200 trustno1
ROOT_HASH = '$1$dm200$kyo7mrueBQrK5EwvRKCQ6.'

# Static, so the programs run on whatever the workspace image becomes. No build id, because
# it is a hash of the link and would change the file. No stack protector, so that main is
# the dozen instructions the lesson is about and not those plus a canary check.
GCC = ['gcc', '-O1', '-static', '-fno-stack-protector', '-Wl,--build-id=none']
# Without the C library. -fno-builtin and the loop flag stop gcc turning the loops in
# RUNTIME back into calls to the functions they are the bodies of.
BARE = ['-nostdlib', '-ffreestanding', '-fno-builtin', '-fno-inline', '-fno-tree-loop-distribute-patterns']

# The entry point glibc gives a static program, instruction for instruction: it hands main
# to __libc_start_main in rdi. "Find main from the entry point" is the same search here as
# in a binary that carries the real library.
START_S = r"""
    .text
    .globl _start
    .type _start, @function
_start:
    endbr64
    xor %ebp, %ebp
    mov %rdx, %r9
    pop %rsi
    mov %rsp, %rdx
    and $-16, %rsp
    push %rax
    push %rsp
    xor %r8d, %r8d
    xor %ecx, %ecx
    mov $main, %rdi
    call __libc_start_main
    hlt
    .size _start, .-_start
    .section .note.GNU-stack,"",@progbits
"""

# What the programs call, under the names the C library gives them. Two system calls:
# write and exit_group.
RUNTIME_C = r"""typedef unsigned long size_t;

long write(int fd, const void *data, size_t count)
{
    long done;

    __asm__ volatile ("syscall" : "=a" (done) : "a" (1L), "D" ((long)fd), "S" (data), "d" (count)
                      : "rcx", "r11", "memory");
    return done;
}

void _exit(int status)
{
    __asm__ volatile ("syscall" : : "a" (231L), "D" ((long)status) : "rcx", "r11");
    for (;;)
        ;
}

size_t strlen(const char *text)
{
    size_t count = 0;

    while (text[count])
        count++;
    return count;
}

int strcmp(const char *left, const char *right)
{
    while (*left && *left == *right) {
        left++;
        right++;
    }
    return (unsigned char)*left - (unsigned char)*right;
}

int puts(const char *text)
{
    write(1, text, strlen(text));
    write(1, "\n", 1);
    return 0;
}

void __libc_start_main(int (*main)(int, char **, char **), int argc, char **argv)
{
    _exit(main(argc, argv, argv + argc + 1));
}
"""

# In place of <stdio.h> and <string.h>, for a program linked against RUNTIME.
DECLARED = """typedef unsigned long size_t;
size_t strlen(const char *);
int strcmp(const char *, const char *);
int puts(const char *);
long write(int, const void *, size_t);
"""


def c_bytes(values):
    return ', '.join(f'0x{value:02x}' for value in values)


def rotl16(value, count):
    return ((value << count) | (value >> (16 - count))) & 0xFFFF


def license_table(key):
    """What crackme3 compares with: the state after each character of the right key."""
    state, table = LICENSE_SEED, []
    for index, char in enumerate(key.encode()):
        state = (rotl16(state, 5) ^ char) + LICENSE_STEP * (index + 1) & 0xFFFF
        table.append(state)
    return table


def runtime_key():
    """The key gdbme builds, worked out here the slow way a cadet could: by hand, in Python."""
    state, key = KEY_SEED, ''

    def step():
        nonlocal state
        state ^= state << 13 & 0xFFFFFFFF
        state ^= state >> 17
        state ^= state << 5 & 0xFFFFFFFF
        return state

    for index in range(KEY_LENGTH):
        for _ in range(37 + index * 11):
            step()
        key += KEY_ALPHABET[step() % len(KEY_ALPHABET)]
    return key


DEMO_C = DECLARED + '''
static const unsigned char folded[] = { %(folded)s };

__attribute__((noinline)) static void make_word(char *out)
{
    unsigned i;

    for (i = 0; i < sizeof folded; i++)
        out[i] = (char)(folded[i] ^ 0x37);
    out[i] = '\\0';
}

int main(int argc, char **argv)
{
    char word[32];

    if (argc != 2) {
        puts("usage: demo WORD");
        return 2;
    }
    make_word(word);
    if (strcmp(argv[1], word) == 0) {
        puts("demo: that is the word.");
        return 0;
    }
    puts("demo: that is not the word.");
    return 1;
}
'''

CRACKME1_C = '''#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc != 2) {
        fputs("usage: crackme1 PASSWORD\\n", stderr);
        return 2;
    }
    if (strcmp(argv[1], "%(password)s") == 0) {
        puts("Access granted.");
        return 0;
    }
    puts("Access denied.");
    return 1;
}
'''

CRACKME2_C = DECLARED + '''
static const unsigned char want[%(length)d] = { %(want)s };

__attribute__((noinline)) static int refuse(void)
{
    puts("Access denied.");
    return 1;
}

int main(int argc, char **argv)
{
    const char *given;
    size_t i;

    if (argc != 2) {
        puts("usage: crackme2 PASSWORD");
        return 2;
    }
    given = argv[1];
    if (strlen(given) != sizeof want)
        return refuse();
    for (i = 0; i < sizeof want; i++) {
        if ((unsigned char)((given[i] ^ (i + 0x%(xor_base)x)) + 0x%(added)x) != want[i])
            return refuse();
    }
    puts("Access granted.");
    return 0;
}
'''

# The table is volatile so that the compiler reads it where the source does. Without that
# gcc works the first character out at compile time and the loop a cadet decompiles is not
# the loop that was written.
CRACKME3_C = DECLARED + '''
static const volatile unsigned short want[%(length)d] = { %(want)s };

__attribute__((noinline)) int check_license(const char *key)
{
    unsigned short state = 0x%(seed)x;
    size_t i;

    if (strlen(key) != %(length)d)
        return 1;
    for (i = 0; i < %(length)d; i++) {
        state = (unsigned short)((state << 5) | (state >> 11));
        state ^= (unsigned char)key[i];
        state = (unsigned short)(state + 0x%(step)x * (i + 1));
        if (state != want[i])
            return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        puts("usage: crackme3 LICENSE-KEY");
        return 2;
    }
    if (check_license(argv[1]) != 0) {
        puts("License key rejected. Running in demo mode.");
        return 1;
    }
    puts("License key accepted. Full version unlocked.");
    return 0;
}
'''

GDBME_C = DECLARED + '''
static unsigned int state = 0x%(seed)xu;
static const char alphabet[] = "%(alphabet)s";

static unsigned int step(void)
{
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return state;
}

__attribute__((noinline)) static void build_key(char *out)
{
    int i, spin;

    for (i = 0; i < %(length)d; i++) {
        for (spin = 0; spin < 37 + i * 11; spin++)
            step();
        out[i] = alphabet[step() %% (sizeof alphabet - 1)];
    }
    out[%(length)d] = '\\0';
}

int main(int argc, char **argv)
{
    char key[32];

    if (argc != 2) {
        puts("usage: gdbme KEY");
        return 2;
    }
    build_key(key);
    if (strcmp(argv[1], key) == 0) {
        puts("Key accepted.");
        return 0;
    }
    puts("Wrong key.");
    return 1;
}
'''

# The firmware's web server, cut down to the one thing the lab reads out of it: the table
# of paths it answers. `httpd -t PATH` says which handler would answer PATH, and that is
# all it does.
HTTPD_C = DECLARED + '''
struct route {
    const char *path;
    const char *handler;
    int login;
};

static const struct route routes[] = {
    { "/",                 "page:index.html",  0 },
    { "/index.html",       "page:index.html",  0 },
    { "/login.html",       "page:login.html",  0 },
    { "/status.html",      "page:status.html", 1 },
    { "/admin.html",       "page:admin.html",  1 },
    { "/style.css",        "page:style.css",   0 },
    { "/cgi-bin/login",    "cgi:login",        0 },
    { "/cgi-bin/status",   "cgi:status",       1 },
    { "/cgi-bin/reboot",   "cgi:reboot",       1 },
    { "/cgi-bin/fwupdate", "cgi:fwupdate",     1 },
    { "%(hidden)s",  "cgi:shell",        0 },
};

static void say(const char *text)
{
    write(1, text, strlen(text));
}

int main(int argc, char **argv)
{
    size_t i;

    if (argc == 3 && strcmp(argv[1], "-t") == 0) {
        for (i = 0; i < sizeof routes / sizeof routes[0]; i++) {
            if (strcmp(argv[2], routes[i].path) != 0)
                continue;
            say(routes[i].login ? "401 " : "200 ");
            say(routes[i].path);
            say(" -> ");
            say(routes[i].handler);
            puts(routes[i].login ? " (login required)" : " (no login)");
            return 0;
        }
        say("404 ");
        puts(argv[2]);
        return 1;
    }
    if (argc == 3 && strcmp(argv[1], "-c") == 0) {
        puts("httpd: no interface br0. This binary serves pages on a %(model)s and nowhere else.");
        return 1;
    }
    puts("%(model)s httpd %(version)s");
    puts("usage: httpd -c /etc/config/httpd   serve the pages under /www");
    puts("       httpd -t PATH                say which handler answers PATH");
    return 2;
}
'''


def compile_c(name, source, scratch, *, strip, bare=True, out=None):
    """One program from one source file. The file names are the same every time because an
    unstripped binary carries them. The start code is linked first, as crt1.o is, so that
    the program's own functions sit straight after the entry point."""
    scratch = Path(scratch)
    code = scratch / f'{name}.c'
    code.write_text(source)
    sources = [code]
    if bare:
        (scratch / 'start.S').write_text(START_S)
        (scratch / 'runtime.c').write_text(RUNTIME_C)
        sources = [scratch / 'start.S', code, scratch / 'runtime.c']
    target = Path(out or FILES / name)
    subprocess.run([*GCC, *(BARE if bare else []), *(['-s'] if strip else []), '-o', str(target),
                    *[str(path) for path in sources]], check=True)
    target.chmod(0o755)
    return target


def programs(scratch):
    compile_c('demo', DEMO_C % {'folded': c_bytes(ord(c) ^ 0x37 for c in DEMO_WORD)}, scratch, strip=False)
    compile_c('crackme1', CRACKME1_C % {'password': PASSWORD_1}, scratch, strip=True, bare=False)
    want = [((ord(c) ^ (i + XOR_BASE)) + ADDED) & 0xFF for i, c in enumerate(PASSWORD_2)]
    compile_c('crackme2', CRACKME2_C % {'length': len(want), 'want': c_bytes(want), 'xor_base': XOR_BASE,
                                        'added': ADDED}, scratch, strip=True)
    table = license_table(LICENSE)
    compile_c('crackme3', CRACKME3_C % {'length': len(table), 'want': ', '.join(f'0x{v:04x}' for v in table),
                                        'seed': LICENSE_SEED, 'step': LICENSE_STEP}, scratch, strip=False)
    compile_c('gdbme', GDBME_C % {'seed': KEY_SEED, 'alphabet': KEY_ALPHABET, 'length': KEY_LENGTH},
              scratch, strip=False)


def kernel():
    """Something the size and shape of a compressed kernel: bytes nothing can read, with
    the handful of strings a real one carries where `strings` will find them."""
    rng = random.Random(KERNEL_SEED)
    body = bytearray(rng.randbytes(KERNEL_BYTES))
    planted = {
        0x00200: f'{MODEL} board rev C\0',
        0x1c400: f'Linux version {KERNEL_VERSION} (builder@{BUILDER}) (gcc version 8.4.0 (Dunmere SDK r12)) '
                 f'#1 SMP PREEMPT Thu Feb 18 13:51:07 UTC 2027\n\0',
        0x1c600: 'console=ttyS0,115200 root=/dev/mtdblock3 rootfstype=squashfs init=/sbin/init\0',
        0x2f100: 'squashfs: version 4.0 (2009/01/31)\n\0',
        0x2f180: 'Creating 4 MTD partitions on "spi0.0":\n\0',
        0x2f200: '"u-boot"\0"kernel"\0"rootfs"\0"config"\0',
    }
    for at, text in planted.items():
        body[at - 1:at + len(text)] = b'\0' + text.encode()
    # A gzip member written by hand, so that it says what `gzip -9` on a build host says:
    # a file name, a time, "from Unix". Python's own writer says the system is unknown.
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = packer.compress(bytes(body)) + packer.flush()
    return (b'\x1f\x8b\x08\x08' + struct.pack('<I', BUILT - 1297) + b'\x02\x03' + b'vmlinux.bin\0'
            + packed + struct.pack('<II', zlib.crc32(bytes(body)), len(body)))


ROOTFS = {
    'etc/banner': '''
  Dunmere Networks %(model)s            firmware %(version)s
  -----------------------------------------------------
  Authorised administrators only.
''',
    'etc/hostname': 'dm200\n',
    'etc/passwd': '''root:x:0:0:root:/root:/bin/sh
admin:x:1000:1000:Web administrator:/tmp:/bin/false
mfg:x:0:0:Line test:/:/bin/sh
nobody:x:65534:65534:nobody:/nonexistent:/bin/false
''',
    'etc/shadow': '''root:%(root_hash)s:20867:0:99999:7:::
admin:*:20867:0:99999:7:::
mfg::20867:0:99999:7:::
nobody:*:20867:0:99999:7:::
''',
    'etc/group': 'root:x:0:\nadmin:x:1000:\nnogroup:x:65534:\n',
    'etc/inittab': '''# %(model)s
::sysinit:/etc/init.d/rcS
ttyS0::respawn:/bin/login
::ctrlaltdel:/sbin/reboot
::shutdown:/bin/umount -a -r
''',
    'etc/fstab': '''proc   /proc  proc   defaults  0 0
sysfs  /sys   sysfs  defaults  0 0
tmpfs  /tmp   tmpfs  size=8m   0 0
''',
    'etc/init.d/rcS': '''#!/bin/sh
# %(model)s start-up. Runs once, as root, before anything else.

mount -a
hostname -F /etc/hostname
ifconfig lo 127.0.0.1 up

/sbin/dm-netup
/usr/sbin/httpd -c /etc/config/httpd &

# MFG: needed on the line for the burn-in test. Take out before the release build.
/usr/sbin/telnetd -p %(port)d -l /bin/sh &

/sbin/dm-watchdog &
''',
    'etc/config/system': '''config system
	option hostname 'dm200'
	option timezone 'UTC'
	option model '%(model)s'
	option firmware '%(version)s'

config ntp
	option server 'time.dunmere.example'
	option interval '3600'

config update
	option url 'http://fw.dunmere.example/dm200/latest.bin'
	option check 'weekly'
''',
    'etc/config/network': '''config interface 'lan'
	option ifname 'eth0.1'
	option bridge 'br0'
	option ipaddr '192.168.50.1'
	option netmask '255.255.255.0'

config interface 'wan'
	option ifname 'eth0.2'
	option proto 'dhcp'

config dhcp 'lan'
	option start '100'
	option limit '100'
	option leasetime '12h'
''',
    'etc/config/httpd': '''config httpd 'main'
	option listen '0.0.0.0:80'
	option docroot '/www'
	option realm '%(model)s'
	option session_timeout '600'

config account
	option admin_user 'admin'
	option admin_pass '%(admin)s'
''',
    'sbin/dm-netup': '''#!/bin/sh
# Bring the switch and the bridge up from /etc/config/network.
brctl addbr br0
brctl addif br0 eth0.1
ifconfig br0 192.168.50.1 netmask 255.255.255.0 up
udhcpc -i eth0.2 -b -q
''',
    'sbin/dm-watchdog': '''#!/bin/sh
# Pet the hardware watchdog. If this stops, the board resets after 30 seconds.
while :; do
    echo 1 > /dev/watchdog
    sleep 10
done
''',
    'www/index.html': '''<!doctype html>
<title>%(model)s</title>
<link rel="stylesheet" href="/style.css">
<h1>Dunmere %(model)s</h1>
<p>Firmware %(version)s</p>
<ul>
  <li><a href="/status.html">Status</a></li>
  <li><a href="/admin.html">Administration</a></li>
  <li><a href="/login.html">Log in</a></li>
</ul>
''',
    'www/login.html': '''<!doctype html>
<title>%(model)s - log in</title>
<link rel="stylesheet" href="/style.css">
<h1>Log in</h1>
<form method="post" action="/cgi-bin/login">
  <label>User <input name="user" value="admin"></label>
  <label>Password <input name="pass" type="password"></label>
  <button>Log in</button>
</form>
<p><a href="/index.html">Back</a></p>
''',
    'www/status.html': '''<!doctype html>
<title>%(model)s - status</title>
<link rel="stylesheet" href="/style.css">
<h1>Status</h1>
<pre id="status">loading</pre>
<script>
fetch('/cgi-bin/status').then(function (r) { return r.text(); })
    .then(function (t) { document.getElementById('status').textContent = t; });
</script>
<p><a href="/index.html">Back</a></p>
''',
    'www/admin.html': '''<!doctype html>
<title>%(model)s - administration</title>
<link rel="stylesheet" href="/style.css">
<h1>Administration</h1>
<form method="post" action="/cgi-bin/reboot"><button>Reboot</button></form>
<form method="post" action="/cgi-bin/fwupdate" enctype="multipart/form-data">
  <input type="file" name="image"> <button>Update firmware</button>
</form>
<p><a href="/index.html">Back</a></p>
''',
    'www/style.css': 'body { font: 15px sans-serif; margin: 2em; } h1 { font-size: 1.3em; }\n',
}
MODES = {'etc/shadow': 0o600, 'etc/init.d/rcS': 0o755, 'sbin/dm-netup': 0o755, 'sbin/dm-watchdog': 0o755,
         'usr/sbin/httpd': 0o755}
EMPTY = ('bin', 'dev', 'lib', 'proc', 'root', 'sys', 'tmp', 'var')


def rootfs(scratch):
    """The router's root filesystem as a SquashFS image: every file owned by root and
    stamped with the one build time, so the image is the same bytes on every run."""
    root = Path(scratch) / 'rootfs'
    words = {'model': MODEL, 'version': VERSION, 'root_hash': ROOT_HASH, 'port': BACKDOOR_PORT,
             'admin': ADMIN_PASSWORD}
    for name, text in ROOTFS.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text % words)
    for name in EMPTY:
        (root / name).mkdir()
    (root / 'usr/sbin').mkdir(parents=True)
    compile_c('httpd', HTTPD_C % {'hidden': HIDDEN_URL, 'model': MODEL, 'version': VERSION}, scratch,
              strip=True, out=root / 'usr/sbin/httpd')
    for path in root.rglob('*'):
        path.chmod(0o755 if path.is_dir() else MODES.get(path.relative_to(root).as_posix(), 0o644))
    root.chmod(0o755)
    image = Path(scratch) / 'rootfs.squashfs'
    subprocess.run(['mksquashfs', str(root), str(image), '-noappend', '-comp', 'xz', '-b', '131072',
                    '-all-root', '-no-xattrs', '-mkfs-time', str(BUILT), '-all-time', str(BUILT),
                    '-processors', '1', '-no-progress', '-quiet'], check=True, stdout=subprocess.DEVNULL)
    return image.read_bytes()


def firmware(scratch):
    """A vendor header, a compressed kernel, padding to the next erase block, a root
    filesystem. binwalk has a signature for the second and the fourth and not for the first,
    which is the first thing the firmware half of the lesson is about.

        0x00  "DMFW"            0x10  kernel offset     0x20  model, 16 bytes
        0x04  header length     0x14  kernel length     0x30  version, 32 bytes
        0x08  image length      0x18  rootfs offset     0x50  build host, 32 bytes
        0x0c  CRC32 of the rest 0x1c  rootfs length     0x70  zeros
    """
    packed, filesystem = kernel(), rootfs(scratch)
    if KERNEL_AT + len(packed) > ROOTFS_AT:
        raise SystemExit('the kernel no longer fits in front of the root filesystem')
    body = packed + b'\xff' * (ROOTFS_AT - KERNEL_AT - len(packed)) + filesystem
    header = struct.pack('<4sIIIIIII', b'DMFW', KERNEL_AT, KERNEL_AT + len(body), zlib.crc32(body),
                         KERNEL_AT, len(packed), ROOTFS_AT, len(filesystem))
    header += MODEL.encode().ljust(16, b'\0') + VERSION.encode().ljust(32, b'\0')
    header += BUILDER.encode().ljust(32, b'\0')
    (FILES / 'firmware.bin').write_bytes(header.ljust(KERNEL_AT, b'\0') + body)
    (FILES / 'firmware.bin').chmod(0o644)


def readme():
    (FILES / 'README.txt').write_text(f'''Rev II - evidence directory

Five programs and one firmware image. None of them needs the network, and none of them
does anything to your workspace when it runs: each prints a line and exits.

  README.txt     this file
  demo           the worked example. The guide (c3t lab) uses it for every walkthrough
  crackme1       wants a password, and keeps it where strings can see it
  crackme2       wants a password, and checks it one character at a time
  crackme3       wants a license key, and has a branch worth patching
  gdbme          builds its key while it runs and never prints it
  firmware.bin   firmware for a Dunmere {MODEL} router, as the vendor ships it

This directory is read-only. Copy everything into your home directory and work there:

  mkdir -p ~/rev-2 && cp * ~/rev-2/ && cd ~/rev-2
''')
    (FILES / 'README.txt').chmod(0o644)


def address_of(program, symbol):
    listing = subprocess.run(['nm', str(FILES / program)], capture_output=True, text=True, check=True).stdout
    return int(re.search(rf'^([0-9a-f]+) . {re.escape(symbol)}$', listing, re.M).group(1), 16)


def main_of(program):
    """main in a stripped program, the way task 9 finds it: the address the entry point
    loads into rdi before it calls the C library."""
    header = subprocess.run(['readelf', '-h', str(FILES / program)], capture_output=True, text=True, check=True)
    entry = int(re.search(r'Entry point address:\s+0x([0-9a-f]+)', header.stdout).group(1), 16)
    listing = subprocess.run(['objdump', '-d', f'--start-address={entry}', f'--stop-address={entry + 48}',
                              str(FILES / program)], capture_output=True, text=True, check=True).stdout
    return int(re.search(r'mov\s+\$0x([0-9a-f]+),%rdi', listing).group(1), 16)


def said(program, word):
    done = subprocess.run([str(FILES / program), word], capture_output=True, text=True)
    return done.stdout.strip()


def answers():
    """What lab.yml has to say, taken from what was just written."""
    return {1: PASSWORD_1, 2: VERSION, 3: str(ROOTFS_AT), 4: ADMIN_PASSWORD, 5: str(BACKDOOR_PORT),
            6: runtime_key(), 7: KERNEL_VERSION, 8: HIDDEN_URL, 9: f'0x{main_of("crackme2"):x}',
            10: PASSWORD_2, 12: LICENSE}


def check():
    """Run what was built. A program that does not take its own answer is found here, on
    the host, and not at 1650 on the night."""
    wrong = 'not-the-answer'
    for program, word, yes in (('demo', DEMO_WORD, 'demo: that is the word.'),
                               ('crackme1', PASSWORD_1, 'Access granted.'),
                               ('crackme2', PASSWORD_2, 'Access granted.'),
                               ('crackme3', LICENSE, 'License key accepted. Full version unlocked.'),
                               ('gdbme', runtime_key(), 'Key accepted.')):
        if said(program, word) != yes:
            raise SystemExit(f'{program} does not take {word!r}')
        if said(program, wrong) == yes or said(program, word[:-1] + '!') == yes:
            raise SystemExit(f'{program} takes an answer that is wrong')
    image = (FILES / 'firmware.bin').read_bytes()
    if image[ROOTFS_AT:ROOTFS_AT + 4] != b'hsqs' or image[KERNEL_AT:KERNEL_AT + 3] != b'\x1f\x8b\x08':
        raise SystemExit('firmware.bin is not laid out the way its header says')
    unpacked = gzip.decompress(image[KERNEL_AT:KERNEL_AT + struct.unpack_from('<I', image, 0x14)[0]])
    if f'Linux version {KERNEL_VERSION} '.encode() not in unpacked:
        raise SystemExit('the kernel does not say its version')


def agrees():
    """lab.yml against the evidence, if PyYAML is here to read it with."""
    try:
        import yaml
        tasks = {task['id']: task for task in yaml.safe_load((HERE / 'lab.yml').read_text())['tasks']}
    except (ImportError, OSError, KeyError, TypeError):
        return None
    return [f'task {number}: lab.yml accepts {tasks.get(number, {}).get("answers")}, the evidence says {value}'
            for number, value in answers().items()
            if value.casefold() not in [str(a).casefold() for a in tasks.get(number, {}).get('answers') or []]]


if __name__ == '__main__':
    if FILES.exists():
        shutil.rmtree(FILES)
    FILES.mkdir()
    with tempfile.TemporaryDirectory() as scratch:
        programs(scratch)
        firmware(scratch)
    readme()
    check()
    for path in sorted(FILES.iterdir()):
        print(f'{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}  {path.stat().st_size:>8}  {path.name}')
    print()
    for number, value in answers().items():
        print(f'  task {number:>2}  {value}')
    print(f'  demo     main 0x{address_of("demo", "main"):x}, and the guide prints addresses inside it')
    differences = agrees()
    if differences:
        print('\nlab.yml does not agree with what was just built:\n  ' + '\n  '.join(differences))
        raise SystemExit(1)
    print('\nlab.yml agrees.' if differences == [] else '\nlab.yml was not read; check the answers by hand.')
