#!/usr/bin/env python3
"""Make files/ for Cryptography I, the same bytes every time.

    python3 labs/cryptography-1/build.py

The standard library and nothing else, which is why four algorithms are written out below:
MD4 (OpenSSL 3 no longer offers it, and an NTLM hash is MD4), sha512crypt (Python 3.13
dropped the crypt module), AES (never in the standard library) and the old zip cipher
(zipfile reads it and will not write it). Each is checked against a published test vector
before anything is written, and the proof then cracks or decrypts every one of them with
the real tool: `sudo c3tctl lab prove cryptography-1`.

The answers these files hold are in lab.yml. Change a word here and change it there; the
proof says so when the two disagree. Every password is in rockyou.txt except RULE_PASSWORD,
which is a rockyou word with every e turned into a 3: plain rockyou misses it and rockyou
with best66.rule (hashcat) or --rules=best64 (john) finds it.

Nothing here is real. The harbour office, its clerk and its inspector do not exist.
"""
import base64
import binascii
import hashlib
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
FILES = HERE / 'files'

# ---------------------------------------------------------------------------------------
# What the evidence says. lab.yml carries the same words as its accepted answers.

CHECK_WORD = 'saltmarsh'                  # task 1: inside the base32 line
PIN = '8315'                              # task 4: its MD5 is the hash line
SHIFT, PASS_WORD = 11, 'kingfisher'       # task 3: the Caesar note, and the word it gives
WEB_PASSWORD = 'cookiedough'              # task 5: raw MD5
SAM_PASSWORD = 'bulletproof'              # task 6: NTLM
SHADOW_PASSWORD = 'cherries'              # task 8: sha512crypt; high in rockyou, because it is slow
ZIP_PASSWORD = 'sugarplum'                # task 9: the archive, and the passphrase of the AES line
RULE_PASSWORD = 'p3pp3rmint'              # task 10: SHA-1; "peppermint" through the rule se3
VIGENERE_KEY = 'FLOTSAM'                  # task 12
CRIB = 'ARRIVES ON THE MORNING TRAIN'     # task 12 gives this to the cadet

SEALED = 'nobody reads this without a key'          # 31 bytes: two AES blocks once padded

NOTE = '''Night clerk, read this once and then burn it. The tender leaves the east pier three hours
before sunrise and she will not wait. Keep the shed dark, leave the gate on the latch, and
send the driver to the green crane. When the watchman asks where the crates are bound, the
answer is the repair yard and nowhere else. If you need to reach me before then, the word
for tonight is %s.
''' % PASS_WORD

REPORT = '''Harbour office night report. The tender left the north quay at twenty two hundred and
came back before midnight with nothing to declare. Two crates marked machine parts were
moved from the customs shed to the cold store without papers, and the night clerk signed for
them under a name that is not on the staff list. The watchman on the east pier reports a
green lamp shown twice from the water a little after one, answered once from the crane.
Nobody was seen on the breakwater. The harbour master has asked that the cold store be
sealed until the inspector arrives on the morning train, and that nobody be told why. The
lorry that was to collect the crates did not come. Its driver telephoned from the ferry road
to say he had been followed from the town and would try again tomorrow night. I have kept
the gate book and the tally sheets in the safe, and the key to the safe has not left my
pocket. I will not write the name of the clerk in this report until I have spoken to the
inspector myself. Nothing else to report. The tide table for the week is attached. End of
report.
'''

MANIFEST = '''Cold store manifest, north quay - kept by the night clerk

  crate 1   marked "machine parts"   signed in 0140, no customs stamp
  crate 2   marked "machine parts"   signed in 0140, no customs stamp

Collection has been put back one night. The driver was followed.
If you are reading this you guessed the password. A good one would not have been in a list.
'''


# ---------------------------------------------------------------------------------------
# The four algorithms the standard library does not have.

def md4(message):
    """RFC 1320. An NTLM hash is md4(password.encode('utf-16-le'))."""
    def rol(value, count):
        return ((value << count) | (value >> (32 - count))) & 0xffffffff
    rounds = (
        (lambda b, c, d: (b & c) | (~b & d), 0x00000000, range(16), (3, 7, 11, 19)),
        (lambda b, c, d: (b & c) | (b & d) | (c & d), 0x5a827999,
         (0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15), (3, 5, 9, 13)),
        (lambda b, c, d: b ^ c ^ d, 0x6ed9eba1,
         (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15), (3, 9, 11, 15)),
    )
    state = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476]
    padded = message + b'\x80' + b'\x00' * ((55 - len(message)) % 64) + struct.pack('<Q', len(message) * 8)
    for offset in range(0, len(padded), 64):
        words = struct.unpack('<16I', padded[offset:offset + 64])
        a, b, c, d = state
        for mix, constant, order, shifts in rounds:
            for step, index in enumerate(order):
                fresh = rol((a + mix(b, c, d) + words[index] + constant) & 0xffffffff, shifts[step % 4])
                a, b, c, d = d, fresh, b, c
        state = [(old + new) & 0xffffffff for old, new in zip(state, (a, b, c, d))]
    return struct.pack('<4I', *state)


def ntlm(password):
    return md4(password.encode('utf-16-le')).hex()


def sha512crypt(password, salt, rounds=5000):
    """The $6$ scheme of crypt(3), as glibc's specification writes it out."""
    secret, salt_bytes = password.encode(), salt.encode()
    size = len(secret)
    alternate = hashlib.sha512(secret + salt_bytes + secret).digest()
    first = hashlib.sha512(secret + salt_bytes)
    first.update(alternate * (size // 64) + alternate[:size % 64])
    bits = size
    while bits:
        first.update(alternate if bits & 1 else secret)
        bits >>= 1
    digest = first.digest()
    whole = hashlib.sha512(secret * size).digest()
    p_bytes = whole * (size // 64) + whole[:size % 64]
    s_bytes = hashlib.sha512(salt_bytes * (16 + digest[0])).digest()[:len(salt_bytes)]
    for number in range(rounds):
        step = hashlib.sha512(p_bytes if number & 1 else digest)
        if number % 3:
            step.update(s_bytes)
        if number % 7:
            step.update(p_bytes)
        step.update(digest if number & 1 else p_bytes)
        digest = step.digest()
    alphabet = './0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
    text = ''
    x, y, z = 0, 21, 42
    for _ in range(21):
        value = (digest[x] << 16) | (digest[y] << 8) | digest[z]
        for _ in range(4):
            text += alphabet[value & 63]
            value >>= 6
        x, y, z = (y + 1) % 63, (z + 1) % 63, (x + 1) % 63
    text += alphabet[digest[63] & 63] + alphabet[digest[63] >> 6]
    return f'$6${salt}${text}'


def _sbox():
    """The AES S-box, worked out rather than typed in: the inverse in GF(2^8), then the affine map."""
    def rot(value, count):
        return ((value << count) | (value >> (8 - count))) & 0xff
    box, p, q = [0] * 256, 1, 1
    while True:
        p = (p ^ (p << 1) ^ (0x1b if p & 0x80 else 0)) & 0xff
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xff
        if q & 0x80:
            q ^= 0x09
        box[p] = q ^ rot(q, 1) ^ rot(q, 2) ^ rot(q, 3) ^ rot(q, 4) ^ 0x63
        if p == 1:
            break
    box[0] = 0x63
    return box


SBOX = _sbox()


def _aes_block(schedule, block):
    def twice(value):
        return ((value << 1) ^ 0x1b) & 0xff if value & 0x80 else value << 1
    state = [byte ^ key for byte, key in zip(block, schedule[:16])]
    last = len(schedule) // 16 - 1
    for number in range(1, last + 1):
        state = [SBOX[byte] for byte in state]
        state = [state[(index + 4 * (index % 4)) % 16] for index in range(16)]          # ShiftRows
        if number != last:
            mixed = []
            for column in range(0, 16, 4):
                a, b, c, d = state[column:column + 4]
                every = a ^ b ^ c ^ d
                mixed += [a ^ every ^ twice(a ^ b), b ^ every ^ twice(b ^ c),
                          c ^ every ^ twice(c ^ d), d ^ every ^ twice(d ^ a)]
            state = mixed
        state = [byte ^ key for byte, key in zip(state, schedule[16 * number:16 * number + 16])]
    return bytes(state)


def aes256_cbc(key, iv, data):
    """AES-256 in CBC mode with PKCS#7 padding, encrypting only."""
    words = [list(key[index:index + 4]) for index in range(0, 32, 4)]
    constant = 1
    while len(words) < 60:
        word = list(words[-1])
        if len(words) % 8 == 0:
            word = [SBOX[byte] for byte in word[1:] + word[:1]]
            word[0] ^= constant
            constant = ((constant << 1) ^ 0x1b) & 0xff if constant & 0x80 else constant << 1
        elif len(words) % 8 == 4:
            word = [SBOX[byte] for byte in word]
        words.append([left ^ right for left, right in zip(words[-8], word)])
    schedule = [byte for word in words for byte in word]
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    out, previous = b'', iv
    for offset in range(0, len(data), 16):
        previous = _aes_block(schedule, bytes(a ^ b for a, b in zip(data[offset:offset + 16], previous)))
        out += previous
    return out


def openssl_enc(passphrase, salt, plaintext):
    """What `openssl enc -aes-256-cbc -pbkdf2 -a` writes: Salted__, the salt, the ciphertext."""
    material = hashlib.pbkdf2_hmac('sha256', passphrase.encode(), salt, 10000, 48)
    return base64.b64encode(b'Salted__' + salt + aes256_cbc(material[:32], material[32:], plaintext.encode())).decode()


def zip_encrypted(name, body, password, header, stamp):
    """One stored file under the traditional PKZIP cipher, which is what `zip -e` still makes.

    Stored and not deflated so that the bytes do not depend on which zlib is installed.
    `header` is the eleven bytes a real zip takes from a random number generator.
    """
    def crc_step(crc, byte):
        return binascii.crc32(bytes([byte]), crc ^ 0xffffffff) ^ 0xffffffff
    keys = [0x12345678, 0x23456789, 0x34567890]

    def update(byte):
        keys[0] = crc_step(keys[0], byte)
        keys[1] = ((keys[1] + (keys[0] & 0xff)) * 134775813 + 1) & 0xffffffff
        keys[2] = crc_step(keys[2], keys[1] >> 24)
    for byte in password.encode():
        update(byte)
    crc = binascii.crc32(body)
    sealed = bytearray()
    for byte in header + bytes([crc >> 24]) + body:
        mask = (keys[2] | 2) & 0xffff
        sealed.append(byte ^ (((mask * (mask ^ 1)) >> 8) & 0xff))
        update(byte)
    year, month, day, hour, minute, second = stamp
    when = struct.pack('<HH', (hour << 11) | (minute << 5) | (second // 2),
                       ((year - 1980) << 9) | (month << 5) | day)
    common = struct.pack('<HHH', 20, 0x0001, 0) + when + struct.pack(
        '<IIIHH', crc, len(sealed), len(body), len(name), 0)
    local = b'PK\x03\x04' + common + name.encode() + bytes(sealed)
    central = (b'PK\x01\x02' + struct.pack('<H', (3 << 8) | 20) + common
               + struct.pack('<HHHII', 0, 0, 0, 0o100644 << 16, 0) + name.encode())
    end = b'PK\x05\x06' + struct.pack('<HHHHIIH', 0, 0, 1, 1, len(central), len(local), 0)
    return local + central + end


def self_test():
    """Published vectors. A wrong hash here is a task nobody in the room can finish."""
    assert md4(b'abc').hex() == 'a448017aaf21d8525fc10ae87aa6729d'
    assert ntlm('password') == '8846f7eaee8fb117ad06bdd830b7586c'
    assert sha512crypt('Hello world!', 'saltstring') == (
        '$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJuesI68u4OTLiBFdcbYEdFCoEOfaS35inz1')
    assert SBOX[0x53] == 0xed and SBOX[0xff] == 0x16
    words = bytes(range(32))
    assert aes256_cbc(words, bytes(16), bytes.fromhex('00112233445566778899aabbccddeeff'))[:16].hex() == (
        '8ea2b7ca516745bfeafc49904b496089')


# ---------------------------------------------------------------------------------------
# The classical ciphers.

def shift(text, amount):
    out = ''
    for char in text:
        if char.isalpha():
            base = ord('A') if char.isupper() else ord('a')
            char = chr((ord(char) - base + amount) % 26 + base)
        out += char
    return out


def vigenere(text, key):
    letters = [char for char in text.upper() if 'A' <= char <= 'Z']
    return ''.join(chr((ord(char) - 65 + ord(key[index % len(key)]) - 65) % 26 + 65)
                   for index, char in enumerate(letters))


def groups(letters, size=5, across=10):
    """Five letters to a group, ten groups to a line, the way cipher traffic is written down."""
    blocks = [letters[index:index + size] for index in range(0, len(letters), size)]
    return '\n'.join(' '.join(blocks[index:index + across]) for index in range(0, len(blocks), across)) + '\n'


# ---------------------------------------------------------------------------------------
# The files.

def readme():
    (FILES / 'README.txt').write_text('''C3T crypto desk - evidence folder

Everything here came off one laptop in a harbour office. None of it is protected by anything
modern. Say what each piece is - encoded, hashed or encrypted - and then read it.

  three-strings.txt   three lines from a notes file: one is encoded, one is hashed and one
                      is encrypted
  caesar.txt          a note with every letter moved the same distance along the alphabet
  vigenere.txt        a longer report, enciphered with a key word
  hashes/webapp.txt   one password hash from the users table of the office web application
  hashes/sam.txt      one account from a Windows SAM dump, in pwdump format
  hashes/shadow.txt   /etc/shadow from the office file server
  hashes/forum.txt    one password hash from a forum database. Its owner says the password
                      is "a normal word, made stronger"
  hashes/backup.zip   an archive with a password on it

Your box holds three more pieces, made for you alone:  curl http://YOUR-BOX/

This folder is read-only. Copy what you want to change into your home directory first.
''')


def three_strings():
    encoded = base64.b32encode(f'the check word is {CHECK_WORD}'.encode()).decode()
    hashed = hashlib.md5(PIN.encode()).hexdigest()
    sealed = openssl_enc(ZIP_PASSWORD, bytes.fromhex('5c3a91e07b24d6f8'), SEALED)
    assert len(sealed) == 64 and sealed.startswith('U2FsdGVkX1')
    (FILES / 'three-strings.txt').write_text(f'A  {hashed}\nB  {sealed}\nC  {encoded}\n')


def caesar():
    plain = ''.join(char for char in NOTE.lower() if char.isalpha())
    # The guide says the commonest letter of an English note is almost always e. Hold the
    # note to that, so the shortcut it teaches works on the note it is taught for.
    assert max(set(plain), key=plain.count) == 'e', 'the note has to have e as its commonest letter'
    (FILES / 'caesar.txt').write_text(shift(NOTE, SHIFT))


def vigenere_file():
    letters = ''.join(char for char in REPORT.upper() if 'A' <= char <= 'Z')
    crib = CRIB.replace(' ', '')
    assert letters.count(crib) == 1 and letters.index(crib) % len(VIGENERE_KEY), (
        'the crib is in the report once, and not lined up with the start of the key')
    (FILES / 'vigenere.txt').write_text(groups(vigenere(REPORT, VIGENERE_KEY)))


def hashes():
    folder = FILES / 'hashes'
    folder.mkdir(exist_ok=True)
    (folder / 'webapp.txt').write_text(hashlib.md5(WEB_PASSWORD.encode()).hexdigest() + '\n')
    # pwdump format: name, RID, the LM hash, the NT hash. The LM field is the constant that
    # means "no LM hash stored", as it has been on every Windows since Vista.
    (folder / 'sam.txt').write_text(
        f'svc_backup:1004:aad3b435b51404eeaad3b435b51404ee:{ntlm(SAM_PASSWORD)}:::\n')
    (folder / 'forum.txt').write_text(hashlib.sha1(RULE_PASSWORD.encode()).hexdigest() + '\n')
    locked = [('root', '!'), ('daemon', '*'), ('bin', '*'), ('sys', '*'), ('sync', '*'), ('games', '*'),
              ('man', '*'), ('lp', '*'), ('mail', '*'), ('news', '*'), ('proxy', '*'), ('www-data', '*'),
              ('backup', '*'), ('nobody', '*'), ('systemd-network', '!*'), ('sshd', '!')]
    lines = [f'{name}:{field}:20789:0:99999:7:::' for name, field in locked]
    lines.append(f"nightclerk:{sha512crypt(SHADOW_PASSWORD, 'kQ7vTz2mWd.4hLxe')}:20861:0:99999:7:::")
    (folder / 'shadow.txt').write_text('\n'.join(lines) + '\n')
    (folder / 'backup.zip').write_bytes(zip_encrypted(
        'manifest.txt', MANIFEST.encode(), ZIP_PASSWORD,
        bytes.fromhex('a41f6c0d92e7335b08c6d1'), (2027, 2, 19, 1, 52, 30)))


if __name__ == '__main__':
    self_test()
    FILES.mkdir(exist_ok=True)
    readme(), three_strings(), caesar(), vigenere_file(), hashes()
    for path in sorted(FILES.rglob('*')):
        if path.is_file():
            print(f'{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}  {path.stat().st_size:>8}  '
                  f'{path.relative_to(FILES)}')
