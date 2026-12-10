#!/usr/bin/env python3
"""What the slides and the labs tell a cadet to type has to be there when they type it.

The lessons show commands, in code blocks and on the cheat sheets, and the workspace image
is where a cadet runs them. A lab names its tools in lab.yml, and those are held to the image
the same way: a lab whose guide says `vol` on a range with no `vol` is a night that stops at
the first task.

In this docstring "the lessons" means both. For a whole semester nothing connected the two. `wg genkey` was
task five on the WireGuard night and wireguard-tools was not in the image; the reversing
deck walks through gdb and there was no gdb; the privilege escalation deck compiles an
exploit and there was no compiler. Twenty-five tools in all, found on 1 DEC 2026 by doing
what this file now does on every test run and every image build.

  the test    every command the lessons show is either in lesson-commands.txt or in
              NOT_ON_THE_RANGE below with the reason, so a new lesson cannot name a tool
              without somebody deciding whether the range has it
  the build   every name in lesson-commands.txt resolves inside the image, or the image is
              not built

    python3 deploy/workspace/lessontools.py --write     after changing a lesson
    python3 lessontools.py --check FILE                 what the image build runs
"""
import importlib.util
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
LISTED = HERE / 'lesson-commands.txt'

# Words that start a line of shell without being a program on disk.
SHELL = frozenset('''cd echo for do done if then else fi while export set unset alias source read exit return true
false test printf wait kill jobs fg bg history type which command exec eval time local declare in case esac function
break continue sudo watch xargs env nohup'''.split())

# Words that come before the program on a line: something else runs it, or the shell is
# deciding whether to.
PREFIXES = frozenset(('sudo', 'time', 'watch', 'xargs', 'nohup', 'env', 'exec',
                      'do', 'then', 'else', 'if', 'elif', 'while', 'until', '!'))

# Shown on a slide, and deliberately not expected in a workspace. Every entry says why, and
# the test fails on an entry no lesson uses any more, so this cannot become a place where
# missing tools are quietly parked.
WINDOWS = 'a Windows command, shown for the Windows half of the lesson'
FILTER = 'a Wireshark display filter, typed into Wireshark and not into a shell'
ASSEMBLY = 'an instruction in a disassembly listing'
OUTPUT = 'part of some sample output or a file name in an example, not a command'
CODE = 'a line of Python, SQL or JavaScript shown as code'
NOT_ON_THE_RANGE = {
    'accesschk.exe': WINDOWS, 'cmd': WINDOWS, 'cmdkey': WINDOWS, 'dir': WINDOWS, 'netsh': WINDOWS,
    'reg': WINDOWS, 'schtasks': WINDOWS, 'wmic': WINDOWS,
    'http.request': FILTER, 'http.request.method': FILTER, 'http2': FILTER, 'ip.addr': FILTER,
    'tcp': FILTER, 'tcp.flags.ack': FILTER, 'tcp.flags.reset': FILTER, 'tcp.flags.syn': FILTER,
    'tcp.port': FILTER, 'tcp.stream': FILTER, 'frame': FILTER, 'not': FILTER,
    'call': ASSEMBLY, 'eax': ASSEMBLY, 'jne': ASSEMBLY, 'lea': ASSEMBLY, 'mov': ASSEMBLY,
    'ft': WINDOWS,
    'document.cookie': CODE, 'import': CODE, 'from': CODE, 'data': CODE, 'resp': CODE, 'payload': CODE,
    'io': CODE, 'information_schema.tables': CODE,
    'location': 'a line of nginx configuration',
    'run': 'typed at the gdb prompt, not the shell', 'info': 'typed at the gdb prompt, not the shell',
    'dev': 'a directive in an OpenVPN profile', 'proto': 'a directive in an OpenVPN profile',
    'pass': 'one alternative inside a grep pattern, split off at its | by the extraction',
    'rockyou.txt': OUTPUT, 'ids.txt': OUTPUT, 'hashes.txt': OUTPUT, 'disk.dd': OUTPUT, 'f.txt': OUTPUT,
    'shell.php.jpg': OUTPUT, 'id+1': OUTPUT, 'replay': OUTPUT, 'word': OUTPUT, 'result': OUTPUT,
    'load': OUTPUT, 'first': OUTPUT, 'fields': OUTPUT, 'magic': OUTPUT,
    'docker': 'needs a Docker daemon, which a workspace must never be given; the Docker night '
              'reads and writes Dockerfiles here and runs them on the instructor machine',
    'resolvectl': 'talks to systemd-resolved, which a container does not run; shown for a '
                  'laptop with a VPN up',
}


def expected(content=None):
    """Every command the lessons show that a workspace is expected to have, sorted."""
    return sorted(set(candidates(content)) - set(NOT_ON_THE_RANGE))


def first_words(line):
    """The program each piece of a shell line starts with."""
    line = re.sub(r'#.*$', '', line).strip()
    line = re.sub(r'^[$>]\s+', '', line)
    for segment in re.split(r'\|\||&&|[|;]|\$\(|`', line):
        tokens = segment.strip().split()
        while tokens:
            head = tokens[0]
            if head in PREFIXES or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', head):
                tokens = tokens[1:]
            elif head.startswith('-'):
                # An option of the prefix just dropped: `sudo -u www-data id` is running id.
                tokens = tokens[2:] if head in ('-u', '-g', '-n', '-p') and len(tokens) > 1 else tokens[1:]
            else:
                break
        if tokens and re.fullmatch(r'[a-z][a-z0-9._+-]{1,24}', tokens[0]) and tokens[0] not in SHELL:
            yield tokens[0]


def candidates(content=None):
    """{word: {lessons}} for every word that starts a shell line on a slide."""
    content = pathlib.Path(content) if content else HERE.parents[1] / 'content'
    found = {}

    def note(line, lesson):
        for word in first_words(str(line)):
            found.setdefault(word, set()).add(lesson)

    def walk(value, lesson, key=''):
        if isinstance(value, dict):
            for name, inner in value.items():
                walk(inner, lesson, name)
        elif isinstance(value, (list, tuple)):
            if key in ('code', 'commands', 'steps') and all(isinstance(item, str) for item in value):
                for line in value:
                    note(line, lesson)
            else:
                for inner in value:
                    walk(inner, lesson, key)

    # The labs beside them. A lab says outright which programs it uses, so there is nothing
    # to work out from prose: the list is the list. Only when reading the real tree; a test
    # that points this at a directory of its own is asking about lessons.
    labs = content.parent / 'labs' if content == HERE.parents[1] / 'content' else None
    for manifest in sorted(labs.glob('*/lab.yml')) if labs and labs.is_dir() else []:
        import yaml
        for tool in (yaml.safe_load(manifest.read_text()) or {}).get('tools') or []:
            found.setdefault(str(tool), set()).add('lab:' + manifest.parent.name)

    for path in sorted(content.glob('*.py')):
        spec = importlib.util.spec_from_file_location('c3t_lesson_' + path.stem.replace('-', '_'), path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        lesson = getattr(module, 'LESSON', None)
        if not isinstance(lesson, dict):
            continue
        walk(lesson, path.stem)
        for entry in lesson.get('cheatsheet') or []:
            if isinstance(entry, (list, tuple)) and entry:
                note(entry[0], path.stem)
            elif isinstance(entry, dict):
                note(entry.get('cmd', ''), path.stem)
    return found


def check(listing):
    """Inside the image: every listed command has to resolve. Returns the ones that do not."""
    missing = []
    for line in pathlib.Path(listing).read_text().splitlines():
        name = line.split('#', 1)[0].strip()
        if name and not shutil.which(name, path='/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'):
            missing.append(line.strip())
    return missing


if __name__ == '__main__':
    if sys.argv[1:2] == ['--check']:
        absent = check(sys.argv[2])
        if absent:
            sys.exit('the lessons show commands this image does not have:\n  ' + '\n  '.join(absent))
        print(f'every command the lessons show is in this image ({sys.argv[2]})')
    elif sys.argv[1:2] == ['--write']:
        shown = candidates()
        LISTED.write_text(
            '# Every command a lesson shows on a slide or a lab names, and expects a workspace to have.\n'
            '# Written by: python3 deploy/workspace/lessontools.py --write\n'
            '# The image build checks each one resolves. Do not edit by hand.\n'
            + ''.join(f"{name:<22} # {', '.join(sorted(shown[name]))}\n" for name in expected()))
        print(f'{LISTED.name}: {len(expected())} commands from {len(shown)} candidates')
    elif sys.argv[1:2] == ['--candidates']:
        for word, lessons in sorted(candidates().items()):
            print(word, ','.join(sorted(lessons)))
    else:
        sys.exit(__doc__)
