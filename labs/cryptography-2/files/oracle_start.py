#!/usr/bin/env python3
"""A starting point for the padding oracle on the vault.

    python3 oracle.py 172.24.7.20        with your own box's address

The vault holds a flag encrypted with AES-128-CBC. good_padding() hands it an
iv and some ciphertext and reports whether the padding was valid once the
vault had decrypted them. That yes or no is all it will ever tell you, and it
is enough to read the flag.
"""
import sys

import requests

if len(sys.argv) != 2:
    sys.exit('usage: python3 oracle.py BOX-ADDRESS')
BOX = 'http://' + sys.argv[1]
# One connection for every request. The attack asks a few thousand questions,
# and without this each one opens a connection of its own.
vault = requests.Session()


def message():
    """The vault's message: its iv, and its ciphertext as 16-byte blocks."""
    reply = vault.get(BOX + '/padding/message', timeout=10)
    if reply.status_code != 200:
        sys.exit(f'The box answered {reply.status_code}: {reply.text}')
    raw = bytes.fromhex(reply.json()['ciphertext'])
    blocks = [raw[i:i + 16] for i in range(0, len(raw), 16)]
    return bytes.fromhex(reply.json()['iv']), blocks


def good_padding(iv, ciphertext):
    """True when the vault decrypts this and finds valid padding."""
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
