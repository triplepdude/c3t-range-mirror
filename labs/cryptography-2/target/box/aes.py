"""AES-128 in pure Python, for a box that is built with no network and so has no crypto library.

    python3 aes.py        hold it to the published vectors, and to Cryptodome where that exists

The pinned base image is Python and nothing else, and a lab that needs the internet to build
cannot be rebuilt on the night the internet is what is broken. So the cipher is here, about
a hundred and fifty lines, and three things keep it honest:

  the tables are computed, not typed: the S-box is the inverse in GF(2^8) and the affine
      map, as FIPS 197 defines it, so there are no 256 numbers to get one of wrong
  selftest() runs the published vectors (FIPS 197 appendix C.1, SP 800-38A F.1.1, F.2.1 and
      F.5.1), and the server refuses to say it is ready unless they pass
  run as a program in a cadet workspace, it also checks a thousand random messages in every
      mode against Cryptodome, which is the library a cadet's own script uses

It is the textbook table implementation. It is not constant time and nothing here needs it
to be: the lab is about how a mode was used, never about the cipher.

build.py imports this too, to make the evidence, so the box and the files agree by
construction.
"""
import struct

BLOCK = 16


def _xtime(a):
    """a times x in GF(2^8), reduced by the AES polynomial x^8 + x^4 + x^3 + x + 1."""
    a <<= 1
    return a ^ 0x11B if a & 0x100 else a


def _times(a, b):
    out = 0
    while b:
        if b & 1:
            out ^= a
        a, b = _xtime(a), b >> 1
    return out


def _tables():
    # Powers of 3, which generates the field, give every inverse: 3^i * 3^(255-i) = 1.
    power, log, x = [0] * 255, [0] * 256, 1
    for i in range(255):
        power[i], log[x] = x, i
        x ^= _xtime(x)
    sbox, inverse = [0] * 256, [0] * 256
    for a in range(256):
        b = power[(255 - log[a]) % 255] if a else 0
        s = b
        for _ in range(4):                             # b ^ rotl(b,1) ^ ... ^ rotl(b,4) ^ 0x63
            b = ((b << 1) | (b >> 7)) & 0xFF
            s ^= b
        sbox[a] = s ^ 0x63
        inverse[sbox[a]] = a

    def rotations(word):
        return [((word >> shift) | (word << (32 - shift))) & 0xFFFFFFFF for shift in (0, 8, 16, 24)]

    # One table lookup does SubBytes and MixColumns for one byte of the state; the other
    # three tables are the same words turned, which is ShiftRows' work.
    te = [rotations((_times(s, 2) << 24) | (s << 16) | (s << 8) | _times(s, 3)) for s in sbox]
    td = [rotations((_times(s, 14) << 24) | (_times(s, 9) << 16) | (_times(s, 13) << 8) | _times(s, 11))
          for s in inverse]
    return sbox, inverse, list(zip(*te)), list(zip(*td))


SBOX, INVERSE, (TE0, TE1, TE2, TE3), (TD0, TD1, TD2, TD3) = _tables()


def xor(a, b):
    """Two byte strings of the same length, XORed."""
    return (int.from_bytes(a, 'big') ^ int.from_bytes(b, 'big')).to_bytes(len(a), 'big')


def pad(data):
    """PKCS#7: n bytes of value n, and a whole block of 16s when the data already fits."""
    n = BLOCK - len(data) % BLOCK
    return data + bytes([n]) * n


def unpad(data):
    """The data without its PKCS#7 padding. ValueError when the padding is not there."""
    if not data or len(data) % BLOCK:
        raise ValueError('not a whole number of blocks')
    n = data[-1]
    if not 1 <= n <= BLOCK or data[-n:] != bytes([n]) * n:
        raise ValueError('bad padding')
    return data[:-n]


class AES128:
    """One 16-byte key, expanded once. Every method takes and returns bytes."""

    def __init__(self, key):
        if len(key) != 16:
            raise ValueError('an AES-128 key is 16 bytes')
        words, rcon = list(struct.unpack('>4I', key)), 1
        for i in range(4, 44):
            t = words[i - 1]
            if i % 4 == 0:
                t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
                t = (SBOX[t >> 24] << 24) | (SBOX[(t >> 16) & 255] << 16) | (SBOX[(t >> 8) & 255] << 8) | SBOX[t & 255]
                t ^= rcon << 24
                rcon = _xtime(rcon)
            words.append(words[i - 4] ^ t)
        self._forward = words
        # Decryption walks the round keys backwards, and the middle nine go through
        # InvMixColumns so that the same table trick works in that direction.
        self._backward = []
        for r in range(10, -1, -1):
            chunk = words[4 * r:4 * r + 4]
            if 0 < r < 10:
                chunk = [TD0[SBOX[w >> 24]] ^ TD1[SBOX[(w >> 16) & 255]] ^ TD2[SBOX[(w >> 8) & 255]] ^ TD3[SBOX[w & 255]]
                         for w in chunk]
            self._backward += chunk

    def encrypt_block(self, block):
        k = self._forward
        s0, s1, s2, s3 = struct.unpack('>4I', block)
        s0, s1, s2, s3 = s0 ^ k[0], s1 ^ k[1], s2 ^ k[2], s3 ^ k[3]
        for i in range(4, 40, 4):
            s0, s1, s2, s3 = (
                TE0[s0 >> 24] ^ TE1[(s1 >> 16) & 255] ^ TE2[(s2 >> 8) & 255] ^ TE3[s3 & 255] ^ k[i],
                TE0[s1 >> 24] ^ TE1[(s2 >> 16) & 255] ^ TE2[(s3 >> 8) & 255] ^ TE3[s0 & 255] ^ k[i + 1],
                TE0[s2 >> 24] ^ TE1[(s3 >> 16) & 255] ^ TE2[(s0 >> 8) & 255] ^ TE3[s1 & 255] ^ k[i + 2],
                TE0[s3 >> 24] ^ TE1[(s0 >> 16) & 255] ^ TE2[(s1 >> 8) & 255] ^ TE3[s2 & 255] ^ k[i + 3])
        s = SBOX
        return struct.pack(
            '>4I',
            ((s[s0 >> 24] << 24) | (s[(s1 >> 16) & 255] << 16) | (s[(s2 >> 8) & 255] << 8) | s[s3 & 255]) ^ k[40],
            ((s[s1 >> 24] << 24) | (s[(s2 >> 16) & 255] << 16) | (s[(s3 >> 8) & 255] << 8) | s[s0 & 255]) ^ k[41],
            ((s[s2 >> 24] << 24) | (s[(s3 >> 16) & 255] << 16) | (s[(s0 >> 8) & 255] << 8) | s[s1 & 255]) ^ k[42],
            ((s[s3 >> 24] << 24) | (s[(s0 >> 16) & 255] << 16) | (s[(s1 >> 8) & 255] << 8) | s[s2 & 255]) ^ k[43])

    def decrypt_block(self, block):
        k = self._backward
        s0, s1, s2, s3 = struct.unpack('>4I', block)
        s0, s1, s2, s3 = s0 ^ k[0], s1 ^ k[1], s2 ^ k[2], s3 ^ k[3]
        for i in range(4, 40, 4):
            s0, s1, s2, s3 = (
                TD0[s0 >> 24] ^ TD1[(s3 >> 16) & 255] ^ TD2[(s2 >> 8) & 255] ^ TD3[s1 & 255] ^ k[i],
                TD0[s1 >> 24] ^ TD1[(s0 >> 16) & 255] ^ TD2[(s3 >> 8) & 255] ^ TD3[s2 & 255] ^ k[i + 1],
                TD0[s2 >> 24] ^ TD1[(s1 >> 16) & 255] ^ TD2[(s0 >> 8) & 255] ^ TD3[s3 & 255] ^ k[i + 2],
                TD0[s3 >> 24] ^ TD1[(s2 >> 16) & 255] ^ TD2[(s1 >> 8) & 255] ^ TD3[s0 & 255] ^ k[i + 3])
        s = INVERSE
        return struct.pack(
            '>4I',
            ((s[s0 >> 24] << 24) | (s[(s3 >> 16) & 255] << 16) | (s[(s2 >> 8) & 255] << 8) | s[s1 & 255]) ^ k[40],
            ((s[s1 >> 24] << 24) | (s[(s0 >> 16) & 255] << 16) | (s[(s3 >> 8) & 255] << 8) | s[s2 & 255]) ^ k[41],
            ((s[s2 >> 24] << 24) | (s[(s1 >> 16) & 255] << 16) | (s[(s0 >> 8) & 255] << 8) | s[s3 & 255]) ^ k[42],
            ((s[s3 >> 24] << 24) | (s[(s2 >> 16) & 255] << 16) | (s[(s1 >> 8) & 255] << 8) | s[s0 & 255]) ^ k[43])

    # The modes. ECB and CBC take whole blocks: pad() first, unpad() after.

    def ecb_encrypt(self, data):
        return b''.join(self.encrypt_block(data[i:i + BLOCK]) for i in range(0, len(data), BLOCK))

    def cbc_encrypt(self, iv, data):
        out, previous = [], iv
        for i in range(0, len(data), BLOCK):
            previous = self.encrypt_block(xor(data[i:i + BLOCK], previous))
            out.append(previous)
        return b''.join(out)

    def cbc_decrypt(self, iv, data):
        out, previous = [], iv
        for i in range(0, len(data), BLOCK):
            block = data[i:i + BLOCK]
            out.append(xor(self.decrypt_block(block), previous))
            previous = block
        return b''.join(out)

    def ctr(self, nonce, data, first=0):
        """Encrypts and decrypts. The counter block is an 8-byte nonce and a 64-bit big-endian
        count from `first`, which is what Cryptodome does with an 8-byte nonce."""
        blocks = (len(data) + BLOCK - 1) // BLOCK
        stream = b''.join(self.encrypt_block(nonce + struct.pack('>Q', (first + n) % 2 ** 64))
                          for n in range(blocks))
        return xor(data, stream[:len(data)])


def selftest():
    """The published vectors. AssertionError names the first one that does not match."""
    def same(what, got, want):
        assert got == bytes.fromhex(want), f'AES self-test failed: {what}: {got.hex()} is not {want}'

    assert (SBOX[0x00], SBOX[0x53], INVERSE[0x63]) == (0x63, 0xED, 0x00), 'AES self-test failed: S-box'
    # FIPS 197, appendix C.1.
    plain = bytes.fromhex('00112233445566778899aabbccddeeff')
    cipher = AES128(bytes(range(16)))
    same('FIPS 197 C.1 encrypt', cipher.encrypt_block(plain), '69c4e0d86a7b0430d8cdb78070b4c55a')
    same('FIPS 197 C.1 decrypt', cipher.decrypt_block(bytes.fromhex('69c4e0d86a7b0430d8cdb78070b4c55a')),
         plain.hex())
    # SP 800-38A, appendix F: four blocks under one key in each mode.
    cipher = AES128(bytes.fromhex('2b7e151628aed2a6abf7158809cf4f3c'))
    plain = bytes.fromhex('6bc1bee22e409f96e93d7e117393172a' 'ae2d8a571e03ac9c9eb76fac45af8e51'
                          '30c81c46a35ce411e5fbc1191a0a52ef' 'f69f2445df4f9b17ad2b417be66c3710')
    ecb = ('3ad77bb40d7a3660a89ecaf32466ef97' 'f5d3d58503b9699de785895a96fdbaaf'
           '43b1cd7f598ece23881b00e3ed030688' '7b0c785e27e8ad3f8223207104725dd4')
    cbc = ('7649abac8119b246cee98e9b12e9197d' '5086cb9b507219ee95db113a917678b2'
           '73bed6b8e3c1743b7116e69e22229516' '3ff1caa1681fac09120eca307586e1a7')
    ctr = ('874d6191b620e3261bef6864990db6ce' '9806f66b7970fdff8617187bb9fffdff'
           '5ae4df3edbd5d35e5b4f09020db03eab' '1e031dda2fbe03d1792170a0f3009cee')
    iv = bytes(range(16))
    same('SP 800-38A F.1.1 ECB', cipher.ecb_encrypt(plain), ecb)
    same('SP 800-38A F.2.1 CBC encrypt', cipher.cbc_encrypt(iv, plain), cbc)
    same('SP 800-38A F.2.2 CBC decrypt', cipher.cbc_decrypt(iv, bytes.fromhex(cbc)), plain.hex())
    same('SP 800-38A F.5.1 CTR', cipher.ctr(bytes.fromhex('f0f1f2f3f4f5f6f7'), plain, 0xF8F9FAFBFCFDFEFF), ctr)
    for size in range(0, 34):
        data = bytes(range(size))
        assert unpad(pad(data)) == data and len(pad(data)) % BLOCK == 0, 'AES self-test failed: padding'
    for bad in (b'', b'x' * 15, b'x' * 15 + b'\x00', b'x' * 15 + b'\x11', b'x' * 14 + b'\x01\x02'):
        try:
            unpad(bad)
        except ValueError:
            continue
        raise AssertionError(f'AES self-test failed: unpad accepted {bad!r}')


def against_cryptodome(rounds=1000, seed=20270311):
    """Random keys and messages in every mode, compared with the library. Returns how many."""
    import random
    from Cryptodome.Cipher import AES
    rng = random.Random(seed)
    for _ in range(rounds):
        key, iv, nonce = rng.randbytes(16), rng.randbytes(16), rng.randbytes(8)
        data = rng.randbytes(rng.randrange(0, 200))
        ours, whole = AES128(key), pad(data)
        assert ours.ecb_encrypt(whole) == AES.new(key, AES.MODE_ECB).encrypt(whole), 'ECB'
        assert ours.cbc_encrypt(iv, whole) == AES.new(key, AES.MODE_CBC, iv=iv).encrypt(whole), 'CBC encrypt'
        assert ours.cbc_decrypt(iv, whole) == AES.new(key, AES.MODE_CBC, iv=iv).decrypt(whole), 'CBC decrypt'
        assert ours.ctr(nonce, data) == AES.new(key, AES.MODE_CTR, nonce=nonce).encrypt(data), 'CTR'
        assert ours.decrypt_block(whole[:16]) == AES.new(key, AES.MODE_ECB).decrypt(whole[:16]), 'decrypt'
    return rounds


if __name__ == '__main__':
    selftest()
    print('published vectors: ok')
    try:
        print(f'against Cryptodome: {against_cryptodome()} random messages in every mode, ok')
    except ImportError:
        print('against Cryptodome: not installed here; run this in a cadet workspace for that check')
