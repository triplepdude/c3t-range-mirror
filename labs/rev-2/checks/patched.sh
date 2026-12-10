#!/bin/bash
# Task 11: crackme3, patched so that it takes any license key.
#
# /work is the cadet's home and /exercise is the lab, both read-only. Exit 0 accepts, 1
# refuses with the line printed, and anything else is a fault that sends the cadet to a
# person.
#
# The program a cadet hands in is run here, so it is held to two things first: it is the
# size of the original, and it differs from it in no more than sixteen bytes. That is a
# patch. A new program that prints the right line is not one, and nothing that passes can do
# much the original does not.
#
# The file is read once and that copy is what is compared and what is run, so a file that
# changes between the comparison and the run changes nothing. The copy is run from a memory
# file. It cannot be run from anywhere a checker can write: this container's /tmp is mounted
# noexec (Docker's default for --tmpfs), and /work and /exercise are read-only.
#
# What the program prints is never shown to the cadet. It is compared with the two lines the
# original prints, and described.
exec python3 - <<'PY'
import errno
import os
import resource
import secrets
import stat
import subprocess
import sys
import tempfile

PATCHED = '/work/rev-2/crackme3-patched'
ORIGINAL = '/exercise/files/crackme3'
ACCEPTED = b'License key accepted. Full version unlocked.'
REJECTED = b'License key rejected. Running in demo mode.'
MOST = 16


class Refused(Exception):
    """The cadet's work is not right yet. The message is what they are told."""


def handed_in(size):
    """The cadet's file, read once. A regular file or nothing: it is opened without
    following a link and without waiting, and judged by what was opened, so a link, a pipe
    or a directory left under that name is refused and never read."""
    try:
        handle = os.open(PATCHED, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise Refused('There is no ~/rev-2/crackme3-patched. Copy crackme3 to that name, patch the '
                      'copy, and check again.') from None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Refused('~/rev-2/crackme3-patched is a link. Leave the patched program itself '
                          'there, as a file.') from None
        raise Refused(f'~/rev-2/crackme3-patched cannot be read ({exc.strerror}). It has to be a file '
                      'you can read.') from None
    try:
        facts = os.fstat(handle)
        if not stat.S_ISREG(facts.st_mode):
            raise Refused('~/rev-2/crackme3-patched is not a file.')
        if facts.st_size != size:
            raise Refused(f'~/rev-2/crackme3-patched is {facts.st_size} bytes and crackme3 is {size}. '
                          'A patch changes bytes where they stand. It does not add or remove any.')
        data = b''
        while len(data) <= size:
            more = os.read(handle, size + 1 - len(data))
            if not more:
                break
            data += more
    finally:
        os.close(handle)
    if len(data) != size:
        raise Refused('~/rev-2/crackme3-patched changed size while it was being read. Check again '
                      'when it is finished.')
    return data


def run(patched, key):
    """What the copy prints for one key, and how it ended."""
    program = os.memfd_create('crackme3-patched', 0)
    try:
        os.write(program, patched)
        with tempfile.TemporaryFile(dir='/tmp') as printed:
            ended = subprocess.run(
                ['crackme3', key], executable=f'/proc/self/fd/{program}', pass_fds=[program],
                stdin=subprocess.DEVNULL, stdout=printed, stderr=subprocess.DEVNULL, timeout=5,
                cwd='/tmp', env={'PATH': '/usr/bin:/bin'},
                # One line is all the original prints. A patched loop does not get to fill /tmp.
                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536)))
            printed.seek(0)
            return printed.read(65536).splitlines(), ended.returncode
    except subprocess.TimeoutExpired:
        raise Refused('Your patched program was still running after five seconds. The original '
                      'prints one line and exits, and a patched one should too.') from None
    finally:
        os.close(program)


def check():
    with open(ORIGINAL, 'rb') as handle:
        original = handle.read()
    patched = handed_in(len(original))
    changed = sum(1 for ours, theirs in zip(original, patched) if ours != theirs)
    if changed > MOST:
        raise Refused(f'~/rev-2/crackme3-patched differs from crackme3 in {changed} bytes. Changing one '
                      f'branch takes one or two. More than {MOST} is another program, not a patch of '
                      'this one.')
    # Two keys that are wrong in different ways: one the shape and length of a real key, one
    # not. A patch that lets only one of them through has moved the check, not removed it.
    digits = secrets.token_hex(8).upper()
    shaped = '-'.join(digits[at:at + 4] for at in range(0, 16, 4))
    for key, what in ((shaped, 'a key of the right length that is not the right key'),
                      (secrets.token_hex(3), 'a key of the wrong length')):
        lines, status = run(patched, key)
        if ACCEPTED in lines:
            continue
        if changed == 0:
            raise Refused('~/rev-2/crackme3-patched is crackme3 exactly as it came: not one byte is '
                          'different. Find the jump in main that follows the call to check_license, '
                          'and change it.')
        if REJECTED in lines:
            raise Refused(f'Your patched program still rejects {what}. It has to print the accepted '
                          'line whatever it is given.')
        if status < 0:
            raise Refused(f'Your patched program crashed (signal {-status}) when it was given {what}. '
                          'The bytes you wrote are not a whole instruction, or are not at the offset '
                          'you meant.')
        raise Refused(f'Your patched program printed neither of the lines crackme3 prints when it was '
                      f'given {what}. The patch has changed more than the branch.')
    return (f'crackme3-patched prints the accepted line for two wrong keys, and differs from crackme3 in '
            f'{changed} byte{"" if changed == 1 else "s"}. That is a patch.')


try:
    print(check())
except Refused as refusal:
    print(refusal)
    sys.exit(1)
except Exception as exc:                                # noqa: BLE001
    # Not the cadet's doing: the original is missing, or this container will not run a copy.
    print(f'The checker could not do its work ({type(exc).__name__}: {exc}).')
    sys.exit(3)
PY
