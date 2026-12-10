#!/usr/bin/env python3
"""A starting point for the byte-at-a-time attack on the vault's ECB page.

    python3 ecb.py 172.24.7.20        with your own box's address

The page encrypts   note= + your bytes + your flag   with AES-128-ECB.
encrypt() sends your bytes and gives back the ciphertext as a list of 16-byte
blocks. ECB turns the same sixteen bytes of plaintext into the same block
every time, and that is the whole weakness: you choose what sits beside the
flag, so you can ask whether a block you built equals a block with one
unknown byte in it.
"""
import sys

import requests

if len(sys.argv) != 2:
    sys.exit('usage: python3 ecb.py BOX-ADDRESS')
URL = 'http://' + sys.argv[1] + '/ecb/encrypt'
# One connection for every request. Without it each question opens a
# connection of its own and the script is several times slower.
vault = requests.Session()


def encrypt(data):
    """AES-ECB of  b'note=' + data + flag  as a list of 16-byte blocks."""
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
