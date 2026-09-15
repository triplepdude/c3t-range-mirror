"""The manuals must describe the platform that exists, and `make manuals` must build them.

WHY THIS IS A TEST AND NOT A REMINDER. A manual is the one artifact that goes stale silently:
nothing breaks, no command fails, and the first person to find out is a cadet at 1750 typing
something that was true last month. Every other kind of drift in this tree is caught by
something. This is that something.

It does not check prose - nobody can test whether a sentence is still true. It checks the
mechanical half, which is where drift actually shows up: a manual naming a command that has
been renamed or removed, and a command shipping with no manual telling anybody it exists.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'docs'))
sys.path.insert(0, str(ROOT / 'deploy/app'))

import manuals                                                        # noqa: E402
import cli                                                            # noqa: E402

# Flags, not commands. `c3t --exercise 7 tasks` is one invocation of `tasks`.
NOT_A_COMMAND = re.compile(r'^-')


def cadet_commands():
    return set(cli.parser()._subparsers._group_actions[0].choices)


def ctl_commands():
    """Every c3tctl subcommand, read out of the source that declares them.

    admin.py builds its parser inside main(), so importing it to ask argparse would mean
    running the whole thing as root. The two shapes it declares subcommands in are a literal
    add('name', ...) and a loop over a tuple of (name, brief, detail); both are read here.
    """
    source = (ROOT / 'deploy/host/admin.py').read_text()
    names = set(re.findall(r"add\('([a-z-]+)'", source))
    block = source[source.index('for cmd, brief, detail in ('):source.index('):\n        add(cmd')]
    names |= set(re.findall(r"\('([a-z-]+)',", block))
    return names


def named_in_manuals():
    cadet, ctl = set(), set()
    for manual in manuals.MANUALS.values():
        ctl |= set(re.findall(r'\bc3tctl\s+([a-z-]+)', manual['body']))
        cadet |= {word for word in re.findall(r'(?<!c3tctl )\bc3t\s+([a-z-]+)', manual['body'])
                  if not NOT_A_COMMAND.match(word)}
    return cadet, ctl


class ManualsDescribeTheRealPlatform(unittest.TestCase):

    def test_no_manual_names_a_cadet_command_that_does_not_exist(self):
        named, _ = named_in_manuals()
        missing = sorted(named - cadet_commands())
        self.assertEqual(missing, [], f'docs/manuals.py tells cadets to run {missing}, '
                                      'which c3t does not have. Fix the manual or the CLI.')

    def test_no_manual_names_a_c3tctl_command_that_does_not_exist(self):
        _, named = named_in_manuals()
        missing = sorted(named - ctl_commands())
        self.assertEqual(missing, [], f'docs/manuals.py tells staff to run {missing}, '
                                      'which c3tctl does not have. Fix the manual or c3tctl.')

    def test_every_cadet_command_is_documented_somewhere(self):
        named, _ = named_in_manuals()
        undocumented = sorted(cadet_commands() - named)
        self.assertEqual(undocumented, [], f'c3t ships {undocumented} and no manual mentions '
                                           'them. A command nobody is told about is a command '
                                           'nobody uses.')

    def test_every_c3tctl_command_is_documented_somewhere(self):
        _, named = named_in_manuals()
        undocumented = sorted(ctl_commands() - named)
        self.assertEqual(undocumented, [], f'c3tctl ships {undocumented} and no manual '
                                           'mentions them.')

    def test_there_is_a_manual_for_every_role_the_platform_has(self):
        self.assertEqual(set(manuals.MANUALS), {'cadet', 'sl', 'xo', 'cic'})

    def test_every_manual_carries_what_the_renderer_needs(self):
        for key, manual in manuals.MANUALS.items():
            with self.subTest(manual=key):
                for field in ('filename', 'eyebrow', 'title', 'subtitle', 'accent', 'footer', 'body'):
                    self.assertIn(field, manual)
                self.assertTrue(manual['filename'].endswith('.docx'))
                self.assertRegex(manual['accent'], r'^[0-9A-F]{6}$')
                self.assertTrue(manual['body'].strip().startswith('## '))

    def test_manuals_are_plain_ascii(self):
        # They are rendered to Word and read on four different machines. A smart quote that
        # arrived by copy and paste is how a command stops working when somebody retypes it.
        for key, manual in manuals.MANUALS.items():
            with self.subTest(manual=key):
                offenders = {character for character in manual['body'] if ord(character) > 127}
                self.assertEqual(offenders, set(), f'{key} manual has non-ASCII {offenders}')


class ManualsStillBuild(unittest.TestCase):

    def test_the_renderer_produces_a_document_for_each_role(self):
        try:
            import docx                                               # noqa: F401
        except ImportError:
            self.skipTest('python-docx not importable; pip install --target /tmp/c3t-libs python-docx')
        import tempfile
        import manualgen
        with tempfile.TemporaryDirectory() as directory:
            for key, manual in manuals.MANUALS.items():
                with self.subTest(manual=key):
                    written = manualgen.render(manual, Path(directory) / manual['filename'])
                    self.assertTrue(written.exists())
                    self.assertGreater(written.stat().st_size, 10_000)


if __name__ == '__main__':
    unittest.main()


class TargetsInTheManual(unittest.TestCase):
    """The Section Leader manual names the boxes a plan may ask for, and that list is a copy.

    The catalogue is the only authority on what exists. The manual has to repeat it, because a
    Section Leader reading a Word document on their phone at 1700 has no checkout, and the
    manual shipped with exactly two boxes for as long as there were exactly two. The first
    person to find out that it is short is the one who asks for a box that has been there all
    term, or picks the one box the manual still names.
    """

    def setUp(self):
        import yaml
        self.listed = set(yaml.safe_load((ROOT / 'sections/TARGETS.yml').read_text())['targets'])
        self.named = set(re.findall(r'^target: ([a-z][a-z0-9-]+)', manuals.SECTION_LEADER['body'], re.M))

    def test_the_manual_names_every_target_a_plan_may_ask_for(self):
        self.assertEqual(self.listed - self.named, set(),
                         'in the catalogue and missing from the Section Leader manual')

    def test_the_manual_names_no_target_that_does_not_exist(self):
        self.assertEqual(self.named - self.listed, set(),
                         'named in the manual and not in the catalogue')
