"""The lessons and the workspace image, held to each other.

For a semester nothing connected them. The WireGuard night's tasks began `wg genkey` and
the image had no wg; the reversing deck stepped through gdb and there was no gdb. Twenty-
nine commands shown on slides answered "command not found" on the range.
"""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'deploy/workspace'))

import lessontools                                                    # noqa: E402

DOCKERFILE = (ROOT / 'deploy/workspace/Dockerfile').read_text()


def listed():
    return [line.split('#', 1)[0].strip() for line in lessontools.LISTED.read_text().splitlines()
            if line.split('#', 1)[0].strip()]


class TheSlidesAndTheImageAgree(unittest.TestCase):
    def test_the_committed_list_is_exactly_what_the_lessons_show(self):
        self.assertEqual(listed(), lessontools.expected(),
                         'a lesson changed what it shows. Decide whether the range has the new '
                         'command, then: python3 deploy/workspace/lessontools.py --write')

    def test_the_image_build_stops_on_a_command_it_does_not_have(self):
        self.assertIn('COPY deploy/workspace/lesson-commands.txt /usr/local/share/c3t/lesson-commands.txt',
                      DOCKERFILE)
        self.assertIn('RUN python3 /usr/local/lib/c3t-lessontools.py --check '
                      '/usr/local/share/c3t/lesson-commands.txt', DOCKERFILE)

    def test_the_check_names_what_is_missing_and_which_lesson_wanted_it(self):
        with tempfile.TemporaryDirectory() as folder:
            listing = Path(folder) / 'commands.txt'
            listing.write_text('# a comment\nsh                     # linux-cli\n'
                               'no-such-tool-here      # reverse-engineering\n\n')
            self.assertEqual(lessontools.check(listing), ['no-such-tool-here      # reverse-engineering'])

    def test_the_tools_that_were_missing_are_ones_the_range_is_now_held_to(self):
        # Each of these was on a slide, and absent, on 1 DEC 2026.
        for name in ('wg', 'wg-quick', 'gdb', 'gcc', 'crontab', 'foremost', 'steghide', 'vol',
                     'checksec', 'gitleaks', 'git-dumper', 'ufw', 'auditctl', 'last'):
            with self.subTest(command=name):
                self.assertIn(name, listed())
                self.assertNotIn(name, lessontools.NOT_ON_THE_RANGE)

    def test_a_name_on_a_slide_resolves_even_where_kali_renamed_the_tool(self):
        for shown, real in (('crackmapexec', '/usr/bin/nxc'), ('secretsdump.py', '/usr/bin/impacket-secretsdump'),
                            ('evtx_dump.py', '/usr/bin/evtx_dump'), ('pyinstxtractor.py', '/usr/bin/pyinstxtractor'),
                            ('linpeas.sh', '/usr/share/peass/linpeas/linpeas.sh')):
            with self.subTest(command=shown):
                self.assertIn(shown, listed())
                self.assertIn(f'ln -sf {real} /usr/local/bin/{shown}', DOCKERFILE)

    def test_the_wordlist_is_unpacked_under_the_name_the_slides_use(self):
        self.assertIn('gunzip -k /usr/share/wordlists/rockyou.txt.gz', DOCKERFILE)


class WhatIsLeftOutSaysWhy(unittest.TestCase):
    """The exclusions must not become the place a missing tool is quietly parked."""

    def test_every_exclusion_has_a_reason_a_person_wrote(self):
        for name, reason in lessontools.NOT_ON_THE_RANGE.items():
            with self.subTest(excluded=name):
                self.assertGreater(len(reason.split()), 4)

    def test_an_exclusion_no_lesson_uses_any_more_has_to_go(self):
        shown = set(lessontools.candidates())
        stale = sorted(set(lessontools.NOT_ON_THE_RANGE) - shown)
        self.assertEqual(stale, [], 'these are excluded and no lesson shows them')

    def test_nothing_is_both_listed_and_excluded(self):
        self.assertEqual(set(listed()) & set(lessontools.NOT_ON_THE_RANGE), set())


class ReadingACommandOffASlide(unittest.TestCase):
    def words(self, line):
        return list(lessontools.first_words(line))

    def test_sudo_and_a_prompt_are_not_the_command(self):
        self.assertEqual(self.words('$ sudo wg-quick up wg0'), ['wg-quick'])
        self.assertEqual(self.words('sudo -u www-data id'), ['id'], 'the user is not the program')
        self.assertEqual(self.words('watch -n 2 ss -tlnp'), ['ss'])

    def test_each_side_of_a_pipe_is_a_command(self):
        self.assertEqual(self.words('strings -n 8 a.out | grep -i flag | sort -u'), ['strings', 'grep', 'sort'])
        self.assertEqual(self.words('make && ./exploit; id'), ['make', 'id'])

    def test_an_assignment_in_front_is_skipped_and_a_comment_is_dropped(self):
        self.assertEqual(self.words('LHOST=10.10.14.3 nc -lvnp 4444   # listener'), ['nc'])
        self.assertEqual(self.words('# nmap would be next'), [])

    def test_shell_words_are_not_programs(self):
        self.assertEqual(self.words('for f in *.pcap; do tshark -r "$f"; done'), ['tshark'])
        self.assertEqual(self.words('if grep -q root /etc/passwd; then id; fi'), ['grep', 'id'])
        self.assertEqual(self.words('cd /tmp && echo done'), [])
