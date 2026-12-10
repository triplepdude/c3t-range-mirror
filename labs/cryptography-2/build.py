#!/usr/bin/env python3
"""Make what Cryptography II is built from, the same bytes every time.

    python3 labs/cryptography-2/build.py

Two things come out, and it prints the two answers lab.yml holds:

  target/box/rsa_public.json   the RSA public keys the box encrypts flags under, each weak in
                               the way one task is about. Only the public halves are written.
                               The primes are made here from a fixed seed, used to check that
                               every attack works, and thrown away.
  files/                       the evidence: ten encrypted copies of one picture, one of them
                               in ECB, and the two starting scripts for the last two tasks

Standard library only, and target/box/aes.py for the cipher, so the files and the box agree
by construction. If the seed, the sites or the picture change, the answers to tasks 1 and 3
change with them: put what this prints into lab.yml, and
`sudo c3tctl lab prove cryptography-2` will say so if the two disagree.

The primes come from random.Random(SEED).getrandbits and nothing else, which is the part
of the random module that gives the same bits from one Python to the next: this file
writes the same bytes under 3.10 on the range's host and 3.14 in a workspace.
"""
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import sys

sys.dont_write_bytecode = True                         # no __pycache__ left beside the box's sources
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'target/box'))
import aes                                             # noqa: E402

FILES = HERE / 'files'
PUBLIC = HERE / 'target/box/rsa_public.json'
SEED = 20270311                                        # the night this lab is for
# What a flag looks like, to check each attack with. The real ones are planted by the range.
SAMPLE = b'flag{c3t_0123456789abcdef}'

# ---------------------------------------------------------------------------------------
# RSA
# ---------------------------------------------------------------------------------------

SMALL_PRIMES = [p for p in range(3, 4000, 2) if all(p % d for d in range(3, int(p ** 0.5) + 1, 2))]
WITNESSES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73, 79, 83, 89)
# Every exponent the box uses. A prime is kept only if p - 1 shares no factor with any of
# them, so each key is one a real key generator could have made.
EXPONENTS = (3, 17, 65537)


def is_prime(n):
    """Miller-Rabin to twenty-four bases. The candidates are random, not chosen to fool it."""
    if n < 2:
        return False
    for p in (2, *SMALL_PRIMES):
        if n % p == 0:
            return n == p
    d, twos = n - 1, 0
    while d % 2 == 0:
        d, twos = d // 2, twos + 1
    for base in WITNESSES:
        x = pow(base, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(twos - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def usable(p):
    return all((p - 1) % e for e in EXPONENTS) and is_prime(p)


def prime(rng, bits=512):
    """A prime of exactly `bits` bits with its top two bits set, so two of them make 2*bits."""
    while True:
        candidate = rng.getrandbits(bits) | (3 << (bits - 2)) | 1
        if usable(candidate):
            return candidate


def prime_after(start):
    candidate = start | 1
    while not usable(candidate):
        candidate += 2
    return candidate


def fermat(n, limit=3):
    """(p, q, steps) by Fermat's method, or None if it takes more than `limit` steps."""
    a = math.isqrt(n)
    if a * a < n:
        a += 1
    for step in range(1, limit + 1):
        b = math.isqrt(a * a - n)
        if b * b == a * a - n:
            return a - b, a + b, step
        a += 1
    return None


def cube_root(n):
    low, high = 0, 1 << (n.bit_length() // 3 + 1)
    while low < high:
        middle = (low + high) // 2
        if middle ** 3 < n:
            low = middle + 1
        else:
            high = middle
    return low


GATEWAYS = ('north-pier', 'fuel-dock', 'east-gate', 'crane-yard', 'pilot-house', 'south-pier')
SHARING, TO = ('fuel-dock', 'pilot-house'), 'pilot-house'


def keys():
    """The four public keys, and the last six digits of the smaller close prime (task 3)."""
    rng = random.Random(SEED)
    m = int.from_bytes(SAMPLE, 'big')

    # e = 3 and no padding: a 26-byte flag cubed is about 620 bits, the modulus is 1024,
    # and so the "mod n" never happens.
    n = prime(rng) * prime(rng)
    assert n.bit_length() == 1024 and m ** 3 < n and cube_root(pow(m, 3, n)) == m
    small = {'n': str(n), 'e': 3}

    # Two primes about 2^64 apart in 2^512. Fermat's method finds them on its first step
    # whenever the gap is under about 2^257, so these could be much further apart and fall
    # as fast; this close, the two print the same for 135 of their 155 digits.
    p = prime(rng)
    q = prime_after(p + (rng.getrandbits(64) | (1 << 63)))
    n = p * q
    found = fermat(n)
    assert found and found[:2] == (p, q) and found[2] == 1, 'the close primes do not fall to Fermat at once'
    d = pow(65537, -1, (p - 1) * (q - 1))
    assert pow(pow(m, 65537, n), d, n) == m
    digits = f'{p % 10 ** 6:06d}'
    assert digits[0] != '0', 'the answer to task 3 would start with a zero; change the seed'
    close = {'n': str(n), 'e': 65537}

    # One modulus, two exponents with no common factor, one message. e1 is 17 and not 3 so
    # that a root does not shortcut it: m^17 is far larger than n.
    n = prime(rng) * prime(rng)
    e1, e2 = 17, 65537
    assert math.gcd(e1, e2) == 1 and m ** e1 > n
    s = pow(e1, -1, e2)
    t = (1 - s * e1) // e2
    assert s * e1 + t * e2 == 1 and pow(pow(m, e1, n), s, n) * pow(pow(m, e2, n), t, n) % n == m
    common = {'n': str(n), 'e1': e1, 'e2': e2}

    # Six gateways, eleven primes: two of the gateways were given the same one.
    shared = prime(rng)
    moduli = {}
    for name in GATEWAYS:
        moduli[name] = prime(rng) * (shared if name in SHARING else prime(rng))
    pairs = [(a, b) for i, a in enumerate(GATEWAYS) for b in GATEWAYS[i + 1:]
             if math.gcd(moduli[a], moduli[b]) != 1]
    assert pairs == [SHARING] and TO in SHARING, f'the gateways that share a prime are {pairs}'
    assert all(n.bit_length() == 1024 for n in moduli.values())
    group = {'keys': [{'name': name, 'n': str(moduli[name]), 'e': 65537} for name in GATEWAYS], 'to': TO}

    public = {'small_e': small, 'close_primes': close, 'common_modulus': common, 'fleet': group}
    PUBLIC.write_text(json.dumps(public, indent=1) + '\n', encoding='ascii', newline='\n')
    return digits


# ---------------------------------------------------------------------------------------
# The evidence
# ---------------------------------------------------------------------------------------

# Ten sites, one picture. The picture is drawn one character to a pixel and stored sixteen
# bytes to a pixel, so a pixel is exactly one AES block and ECB turns the picture into two
# kinds of block: the one for paper and the one for ink.
SITES = ('alder', 'birch', 'cedar', 'elder', 'hazel', 'holly', 'larch', 'maple', 'rowan', 'yew')
ECB_SITE = 'larch'
WIDTH, HEIGHT = 64, 22

BIRD = '''
.......######.......
.....##########.....
....############....
....###..##..###....
....############....
.....####..####.....
....####....####....
..#####......#####..
.######......######.
.######......######.
.######......######.
..#####......#####..
....####....####....
.....##########.....
......###..###......
....#####..#####....
'''.split()

LETTERS = {
    'E': ('#####', '#....', '#....', '####.', '#....', '#....', '#####'),
    'C': ('.####', '#....', '#....', '#....', '#....', '#....', '.####'),
    'B': ('####.', '#...#', '#...#', '####.', '#...#', '#...#', '####.'),
}


def picture():
    """The picture as HEIGHT strings of WIDTH characters: # is ink, . is paper."""
    canvas = [['.'] * WIDTH for _ in range(HEIGHT)]

    def draw(rows, left, top):
        for y, row in enumerate(rows):
            for x, cell in enumerate(row):
                canvas[top + y][left + x] = cell

    draw(BIRD, 3, 3)
    for index, letter in enumerate('ECB'):
        # Every pixel of the small letter twice across and twice down.
        draw([''.join(cell * 2 for cell in row) for row in LETTERS[letter] for _ in (0, 1)], 27 + 12 * index, 4)
    return [''.join(row) for row in canvas]


def intercepts():
    rng = random.Random(SEED + 1)
    plain = b''.join((b'\xff' if cell == '#' else b'\x00') * 16 for row in picture() for cell in row)
    folder = FILES / 'intercepts'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for site in SITES:
        cipher, iv = aes.AES128(rng.randbytes(16)), rng.randbytes(16)
        if site == ECB_SITE:
            data = cipher.ecb_encrypt(aes.pad(plain))
        else:
            data = cipher.cbc_encrypt(iv, aes.pad(plain))
        (folder / f'{site}.bin').write_bytes(data)
    # What the guide's loop counts: blocks that turn up more than once. One file has them.
    repeats = {}
    for site in SITES:
        data = (folder / f'{site}.bin').read_bytes()
        blocks = [data[i:i + 16] for i in range(0, len(data), 16)]
        repeats[site] = len({block for block in blocks if blocks.count(block) > 1})
    assert [site for site in SITES if repeats[site]] == [ECB_SITE] and repeats[ECB_SITE] == 2, repeats


README = '''Cryptography II - evidence directory

Most of tonight is worked against your box. These files are the warm-up and
two starting points.

  README.txt        this file
  intercepts/       ten files, one from each of ten sites. Every site sent
                    headquarters the same picture on the same day, encrypted
                    with AES-128 under a key of its own. Nine of them used
                    CBC. One used ECB. The picture is 64 pixels wide and a
                    pixel is sixteen bytes, so one pixel is one AES block.
  ecb_start.py      a starting point for the byte-at-a-time attack on
                    /ecb/encrypt
  oracle_start.py   a starting point for the padding oracle on /padding/check
                    In both, the requests are written. The loop that asks
                    the questions is yours.

This directory is read-only. Copy a script to your home directory before you
change it:

  mkdir -p ~/crypto2
  cp oracle_start.py ~/crypto2/oracle.py
  python3 ~/crypto2/oracle.py 172.24.7.20        with your own box's address
'''

ECB_START = '''#!/usr/bin/env python3
\"\"\"A starting point for the byte-at-a-time attack on the vault's ECB page.

    python3 ecb.py 172.24.7.20        with your own box's address

The page encrypts   note= + your bytes + your flag   with AES-128-ECB.
encrypt() sends your bytes and gives back the ciphertext as a list of 16-byte
blocks. ECB turns the same sixteen bytes of plaintext into the same block
every time, and that is the whole weakness: you choose what sits beside the
flag, so you can ask whether a block you built equals a block with one
unknown byte in it.
\"\"\"
import sys

import requests

if len(sys.argv) != 2:
    sys.exit('usage: python3 ecb.py BOX-ADDRESS')
URL = 'http://' + sys.argv[1] + '/ecb/encrypt'
# One connection for every request. Without it each question opens a
# connection of its own and the script is several times slower.
vault = requests.Session()


def encrypt(data):
    \"\"\"AES-ECB of  b'note=' + data + flag  as a list of 16-byte blocks.\"\"\"
    reply = vault.post(URL, json={'input': data.hex()}, timeout=10)
    if reply.status_code != 200:
        sys.exit(f'The box answered {reply.status_code}: {reply.text}')
    raw = bytes.fromhex(reply.json()['ciphertext'])
    return [raw[i:i + 16] for i in range(0, len(raw), 16)]


# Three things to see before you write anything. Run it and read what it
# prints.

# 1. Every extra byte you send pushes the flag one place to the right. The
#    ciphertext grows by a block at the size where  note= + your bytes + the
#    flag  is a whole number of blocks, because the padding then needs a block
#    of its own. That tells you how long the flag is.
for size in range(4):
    print('bytes sent:', size, ' blocks back:', len(encrypt(b'A' * size)))

# 2. The same sixteen bytes in, the same block out. note= is 5 bytes, so 11
#    bytes of yours finish the first block, and the two runs of sixteen As
#    after it are blocks 1 and 2.
blocks = encrypt(b'A' * 11 + b'A' * 16 + b'A' * 16)
print('blocks 1 and 2 are equal:', blocks[1] == blocks[2])

# 3. Send 10 bytes and the first block is  note= + your 10 bytes + the first
#    byte of the flag. You know fifteen of its sixteen bytes. Every flag
#    starts with f:
with_flag = encrypt(b'A' * 10)[0]
with_guess = encrypt(b'A' * 10 + b'f')[0]
print('the first byte is f:', with_flag == with_guess)

# From here on it is yours.
#
# Number 3 asked about one byte with a guess you already knew. For the next
# byte send one byte fewer, so that two bytes of the flag are in the block:
# you know the first of them now, so there is again one unknown, and at most
# 256 guesses for it. When the first block is used up, do the same thing one
# block along. When the script works, take out the prints above and make the
# flag the last line it prints.
'''

ORACLE_START = '''#!/usr/bin/env python3
\"\"\"A starting point for the padding oracle on the vault.

    python3 oracle.py 172.24.7.20        with your own box's address

The vault holds a flag encrypted with AES-128-CBC. good_padding() hands it an
iv and some ciphertext and reports whether the padding was valid once the
vault had decrypted them. That yes or no is all it will ever tell you, and it
is enough to read the flag.
\"\"\"
import sys

import requests

if len(sys.argv) != 2:
    sys.exit('usage: python3 oracle.py BOX-ADDRESS')
BOX = 'http://' + sys.argv[1]
# One connection for every request. The attack asks a few thousand questions,
# and without this each one opens a connection of its own.
vault = requests.Session()


def message():
    \"\"\"The vault's message: its iv, and its ciphertext as 16-byte blocks.\"\"\"
    reply = vault.get(BOX + '/padding/message', timeout=10)
    if reply.status_code != 200:
        sys.exit(f'The box answered {reply.status_code}: {reply.text}')
    raw = bytes.fromhex(reply.json()['ciphertext'])
    blocks = [raw[i:i + 16] for i in range(0, len(raw), 16)]
    return bytes.fromhex(reply.json()['iv']), blocks


def good_padding(iv, ciphertext):
    \"\"\"True when the vault decrypts this and finds valid padding.\"\"\"
    sent = {'iv': bytes(iv).hex(), 'ciphertext': bytes(ciphertext).hex()}
    reply = vault.post(BOX + '/padding/check', json=sent, timeout=10)
    if reply.status_code != 200:
        sys.exit(f'The box answered {reply.status_code}: {reply.text}')
    return reply.json()['padding'] == 'ok'


iv, blocks = message()

# Two questions you already know the answers to. Until these print True and
# then False, nothing after them means anything.
print(good_padding(iv, b''.join(blocks)))    # the real message, untouched
spoiled = bytearray(blocks[0])               # the block before the last one,
spoiled[15] ^= 1                             # with one bit changed,
print(good_padding(spoiled, blocks[1]))      # so the padding ends wrongly

# From here on it is yours.
#
# Work on one ciphertext block at a time, and send it alone:
#
#     good_padding(fake, block)
#
# where fake is a bytearray(16) that you fill in and the vault will use as the
# iv. What the vault gets is D(block) XOR fake, and the only thing you learn is
# whether that ends in valid padding. Try all 256 values of fake[15] until it
# does: then, almost always, D(block)[15] XOR fake[15] is 1. Work to the left
# from there, one byte at a time, and when you have all sixteen bytes of
# D(block), XOR them with the block that really came before it. When the
# script works, take out the two prints above and make the flag the last line
# it prints.
'''


def evidence():
    FILES.mkdir(exist_ok=True)
    for name, text in (('README.txt', README), ('ecb_start.py', ECB_START), ('oracle_start.py', ORACLE_START)):
        (FILES / name).write_text(text, encoding='ascii', newline='\n')
    intercepts()


if __name__ == '__main__':
    aes.selftest()
    digits = keys()
    evidence()
    for path in [PUBLIC] + sorted(path for path in FILES.rglob('*') if path.is_file()):
        print(f'{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}  {path.stat().st_size:>8}  '
              f'{path.relative_to(HERE)}')
    print()
    for row in picture():
        print('    ' + row.replace('.', ' ').rstrip())
    print()
    print(f'task 1, the file that is ECB:                        {ECB_SITE}.bin')
    print(f'task 3, the last six digits of the smaller prime:    {digits}')
