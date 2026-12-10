"""Regression checks for actual generator/data integration failure modes."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

import build
import deckgen
import export_lessons
import lessondata
import sectionplans
import schedule
from schedule import DAYS


class LessonDataTests(unittest.TestCase):
    def test_all_scheduled_lessons_satisfy_contract(self):
        for day in DAYS:
            with self.subTest(date=day["date"]):
                if schedule.has_deck(day):
                    lessondata.day_content(day)
                else:
                    # A lab night and a session have no deck, and asking for one says so
                    # rather than handing back somebody else's.
                    with self.assertRaises(lessondata.LessonError):
                        lessondata.day_content(day)

    def test_a_plan_can_be_filed_for_a_lab_night_and_not_for_a_session(self):
        kinds = {day["kind"]: lessondata.takes_section_plans(day) for day in DAYS
                 if day["kind"] in ("lesson", "lab", "session")}
        self.assertEqual(kinds, {"lesson": True, "lab": True, "session": False})

    def test_loading_data_does_not_execute_python(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "content").mkdir()
            (root / "content" / "malicious.py").write_text(
                "LESSON = __import__('pathlib').Path('executed.txt').write_text('bad')",
                encoding="utf-8")
            with patch.object(lessondata, "ROOT", root):
                with self.assertRaises(lessondata.LessonError):
                    lessondata.load_lesson("malicious")

    def test_unknown_slug_and_bad_shape_raise_useful_errors(self):
        with self.assertRaises(lessondata.LessonError):
            lessondata.load_lesson("../build")
        errors = lessondata.validate_lesson([], "missing")
        self.assertTrue(any("must be a mapping" in error for error in errors))
        lesson = copy.deepcopy(lessondata.load_lesson("nmap"))
        lesson["pe"]["tasks"][0] = "x" * 106
        self.assertTrue(any("pe.tasks[1]" in error for error in lessondata.validate_lesson(lesson, "nmap")))


class SectionPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def plan(self, text, filename="black.yml", date="2026-10-14"):
        parent = self.root / date
        parent.mkdir(exist_ok=True)
        (parent / filename).write_text(text, encoding="utf-8")

    def test_malformed_yaml_falls_back_while_strict_gate_fails(self):
        self.plan("drills: [broken")
        plans, problems = sectionplans.load_all(plan_dir=self.root)
        self.assertFalse(plans)
        self.assertTrue(problems)
        defaults = {key: ["one", "two", "three"] for key in sectionplans.SECTION_KEYS}
        drills, meta = sectionplans.apply("2026-10-14", defaults, plans, problems)
        self.assertEqual(drills, defaults)
        self.assertFalse(meta)
        with self.assertRaises(sectionplans.PlanError):
            sectionplans.load_all(strict=True, plan_dir=self.root)

    def test_duplicates_never_silently_select_a_plan(self):
        self.plan("drills: [one, two, three]\nnotes: first\nnotes: second\n")
        plans, problems = sectionplans.load_all(plan_dir=self.root)
        self.assertFalse(plans)
        self.assertIn("duplicate YAML key", problems[0][1])
        self.plan("drills: [one, two, three]")
        self.plan("drills: [four, five, six]", "black.yaml")
        plans, problems = sectionplans.load_all(plan_dir=self.root)
        self.assertFalse(plans)
        self.assertTrue(any("duplicate plan" in problem for _, problem in problems))

    def test_reject_wrong_dates_and_host_only_workshop(self):
        for value in ("2026-10-13", "2026-11-23", "bad-date"):
            self.plan("drills: [one, two, three]", date=value)
        plans, problems = sectionplans.load_all(plan_dir=self.root)
        self.assertFalse(plans)
        self.assertEqual(len(problems), 3)

    def test_optional_fields_obey_slide_limits_and_types(self):
        for field, value in (("focus", "Smart \u201cquotes\u201d"), ("notes", "x" * 181),
                             ("submitted_by", ["Someone"]), ("extra", "typo")):
            with self.subTest(field=field):
                with self.assertRaises(sectionplans.PlanError):
                    sectionplans._validate("test", {"drills": ["one", "two", "three"], field: value})

    def test_missing_directory_is_a_valid_default(self):
        self.assertEqual(sectionplans.load_all(strict=True, plan_dir=self.root / "missing"), ({}, []))


class ExportTests(unittest.TestCase):
    def test_practice_times_follow_daylight_saving_change(self):
        seed = export_lessons.platform_seed()
        self.assertEqual(len(seed["practices"]), len(DAYS))
        # Five windows, not six: the sixth set is not run this year and box 1 runs to
        # 19OCT instead, so every practice day's htb index moved with it.
        self.assertEqual(len(seed["windows"]), 5)
        self.assertEqual(len(seed["assignments"]), 5 * len(sectionplans.SECTION_KEYS))
        self.assertEqual(seed["targets"], [])
        practices = {practice["date"]: practice for practice in seed["practices"]}
        self.assertEqual(practices["2026-10-29"]["window_start"], "2026-10-29T16:20:00-04:00")
        self.assertEqual(practices["2026-11-02"]["window_start"], "2026-11-02T16:20:00-05:00")
        # and again in the spring, when the clocks go the other way on 14 MAR 2027
        self.assertEqual(practices["2027-03-11"]["window_start"], "2027-03-11T16:20:00-05:00")
        self.assertEqual(practices["2027-03-16"]["window_start"], "2027-03-16T16:20:00-04:00")

    def test_the_seed_carries_both_semesters_and_dates_the_fall_windows_in_the_fall(self):
        seed = export_lessons.platform_seed()
        by_id = {practice["id"]: practice for practice in seed["practices"]}
        self.assertEqual(by_id["sp27-pcap-analysis"]["kind"], "lab")
        self.assertEqual(by_id["sp27-pc8-r1-hotwash"]["kind"], "session")
        self.assertIn("2026-09-21-networking", by_id, "a fall practice keeps the id its records are under")
        # The window labels carry no year. With January on the calendar they must not
        # become windows in 2027.
        self.assertEqual({window["opens"][:4] for window in seed["windows"]}, {"2026"})

    def test_a_lab_night_and_a_session_get_no_authoring_draft(self):
        for day in DAYS:
            if not schedule.has_deck(day):
                with self.subTest(date=day["date"]):
                    self.assertIsNone(export_lessons.exercise_metadata(day))

    def test_export_preserves_content_and_detects_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            # Every night that has a practical exercise gets a draft; the workshop has none.
            self.assertEqual(export_lessons.export(directory),
                             sum(1 for day in DAYS if export_lessons.exercise_metadata(day)))
            root = Path(directory)
            self.assertEqual(export_lessons.verify_exercises(root / "exercises"), [])
            seed = json.loads((root / "platform-seed.json").read_text())
            self.assertEqual(len(seed["practices"]), len(DAYS))
            path = root / "exercises" / "2026-09-16-linux-cli" / "exercise.yml"
            data = yaml.safe_load(path.read_text())
            self.assertIs(data["draft"], True)
            # Rewording a task is no longer drift. An authored exercise tiers its tasks
            # and the slide renders this manifest's floor, so the deck follows the range
            # rather than carrying a copy that can fall out of step with it.
            data["tasks"][0]["text"] = "Reworded while authoring"
            path.write_text(yaml.safe_dump(data), encoding="utf-8")
            self.assertEqual(export_lessons.verify_exercises(root / "exercises"), [])

            # Losing the floor is. Tier every task above red and the slide would render an
            # empty list in front of the team, with nothing for red section to do.
            for task in data["tasks"]:
                task["tier"] = "gold+"
            path.write_text(yaml.safe_dump(data), encoding="utf-8")
            errors = export_lessons.verify_exercises(root / "exercises")
            self.assertTrue(any("tier: all" in error for error in errors), errors)


class DeckIntegrationTests(unittest.TestCase):
    def test_unknown_date_is_an_error_not_a_successful_empty_build(self):
        import build
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                build.main(["2026-10-13"])
        self.assertEqual(error.exception.code, 2)

    def test_deck_contains_one_pe_and_exact_shared_tasks(self):
        import build
        from pptx import Presentation
        day = next(day for day in build.DAYS if day["date"] == "2026-09-21")
        with tempfile.TemporaryDirectory() as directory, patch.object(build, "OUT", directory):
            name, count = build.build_lesson(build.DAYS.index(day), day)
            deck = Presentation(Path(directory) / name)
            self.assertEqual(len(deck.slides), count)
            pe_slides = [slide for slide in deck.slides if any(
                shape.has_text_frame and shape.text == "Practical Exercise" for shape in slide.shapes)]
            self.assertEqual(len(pe_slides), 1)
            text = "\n".join(shape.text for shape in pe_slides[0].shapes if shape.has_text_frame)
            for task in export_lessons.exercise_metadata(day)["tasks"]:
                self.assertIn(task["text"], text)


class VideoTests(unittest.TestCase):
    """YouTube clips a concept slide is followed by, and how they reach PowerPoint."""

    def test_a_bad_clip_is_refused_with_the_reason(self):
        lesson = copy.deepcopy(lessondata.load_lesson("rf-basics"))
        clip = lesson["concepts"][0]["video"]
        cases = [({"id": "not-a-youtube-id"}, "11-character YouTube video id"),
                 ({"start": "2:00", "end": "1:00"}, "must come after start"),
                 ({"start": "0:00", "end": "9:00"}, "exceeds the 6-minute limit"),
                 ({"start": "90"}, "must both be m:ss"),
                 ({"autoplay": True}, "unknown field")]
        for change, reason in cases:
            with self.subTest(change=change):
                lesson["concepts"][0]["video"] = {**clip, **change}
                errors = lessondata.validate_lesson(lesson, "rf-basics")
                self.assertTrue(any(reason in error for error in errors), errors)

    def test_every_clip_has_a_committed_poster(self):
        """A host build runs from the installed tree and must never need the network."""
        for path in sorted((lessondata.ROOT / "content").glob("*.py")):
            for clip in lessondata.lesson_videos(lessondata.load_lesson(path.stem)):
                with self.subTest(lesson=path.stem, video=clip["id"]):
                    self.assertTrue((lessondata.ROOT / "content/posters" / f"{clip['id']}.jpg").is_file())

    def test_a_clip_is_written_the_way_powerpoint_writes_online_video(self):
        import zipfile
        deck = deckgen.Deck(str(lessondata.ROOT / "base.pptx"), "test")
        slide = deck._new(title="Clip")
        with patch.object(deckgen, "poster", return_value=io.BytesIO(deckgen.stand_in_poster())):
            pic = deck.online_video(slide, 1, 1, 8, 4.5, "XnoHXyb7dkY", 317, 432, "AM & FM")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.pptx"
            deck.save(str(path))
            package = zipfile.ZipFile(path)
            rels = package.read("ppt/slides/_rels/slide1.xml.rels").decode()
            xml = package.read("ppt/slides/slide1.xml").decode()
        link = pic.xpath(".//a:videoFile/@r:link")[0]
        self.assertIn(f'Id="{link}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                      'relationships/video" Target="https://www.youtube.com/embed/XnoHXyb7dkY?'
                      'start=317&amp;end=432&amp;rel=0&amp;feature=oembed" TargetMode="External"',
                      rels)
        self.assertIn('title="AM &amp; FM"', xml)
        self.assertIn(f'<p:spTgt spid="{pic.xpath("./p:nvPicPr/p:cNvPr/@id")[0]}"/>', xml)
        self.assertNotIn("p14:media", xml)


class AnimationTests(unittest.TestCase):
    """Click builds and slide fades, checked on a real built deck."""

    @classmethod
    def setUpClass(cls):
        from pptx import Presentation
        # Bound at import, before anything else can put /opt/c3t on sys.path: admin.py does,
        # and the installed tree lags the repo, so this once built its deck from the old
        # slide code and failed only when the whole suite ran together.
        assert Path(build.__file__).parent == Path(__file__).resolve().parents[1], build.__file__
        cls.tmp = tempfile.TemporaryDirectory()
        with contextlib.redirect_stdout(io.StringIO()):
            build.main(["2026-11-16", "--out", cls.tmp.name])
        cls.prs = Presentation(str(next(Path(cls.tmp.name).glob("*.pptx"))))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def clicks(self, slide):
        return slide._element.xpath(
            './p:timing//p:seq/p:cTn[@nodeType="mainSeq"]/p:childTnLst/p:par')

    def test_every_slide_fades_in(self):
        for n, slide in enumerate(self.prs.slides, 1):
            with self.subTest(slide=n):
                self.assertTrue(slide._element.xpath("./p:transition/p:fade"))

    def test_a_concept_builds_bullet_by_bullet_then_terminal_then_notes(self):
        concept = lessondata.load_lesson("rf-basics")["concepts"][0]
        slide = next(s for s in self.prs.slides
                     if s.shapes.title is not None and s.shapes.title.text == concept["title"])
        self.assertEqual(len(self.clicks(slide)), len(concept["bullets"]) + 2)

    def test_every_timing_tree_is_internally_consistent(self):
        for n, slide in enumerate(self.prs.slides, 1):
            x = slide._element.xpath
            ids = [int(v) for v in x("./p:timing//p:cTn/@id")]
            shapes = {int(v) for v in x(".//p:cNvPr/@id")}
            targets = {int(v) for v in x("./p:timing//p:spTgt/@spid")}
            built = {int(v) for v in x("./p:timing/p:bldLst/p:bldP/@spid")}
            with self.subTest(slide=n):
                self.assertEqual(len(ids), len(set(ids)))
                self.assertLessEqual(targets, shapes)
                self.assertLessEqual(built, targets)

    def test_a_video_slide_keeps_its_player_and_holds_the_question_back(self):
        videos = [s for s in self.prs.slides if s._element.xpath("./p:timing//p:video")]
        self.assertEqual(len(videos), len(lessondata.lesson_videos(lessondata.load_lesson("rf-basics"))))
        for slide in videos:
            self.assertEqual(len(self.clicks(slide)), 1)

    def test_admin_slides_do_not_make_the_presenter_click(self):
        for slide in self.prs.slides:
            title = slide.shapes.title.text if slide.shapes.title is not None else ""
            if title.startswith(("Section Training", "Practical Exercise", "Closeout")):
                self.assertEqual(self.clicks(slide), [], title)


class DiagramFitTests(unittest.TestCase):
    """A diagram label that does not fit its box is broken mid-word on the projector.

    PowerPoint shrinks nothing by itself: it breaks the word. That shipped for months as
    "spoolss RPC coercio / n", so the renderer now sizes text to the longest word and this
    keeps any new lesson from reintroducing a label no box can hold.
    """

    GAP = 0.70

    def labels(self):
        for path in sorted((lessondata.ROOT / "content").glob("*.py")):
            lesson = lessondata.load_lesson(path.stem)
            for diagram in lesson.get("diagrams", []):
                if diagram.get("kind") == "stack":
                    continue                      # 7.4in wide; never tight
                count = len(diagram["nodes"])
                width = (deckgen.CW - self.GAP * (count - 1)) / count
                for node in diagram["nodes"]:
                    yield path.stem, diagram["title"], node, width - 0.22, 9.5, False
                for edge in diagram.get("edges", []):
                    yield path.stem, diagram["title"], edge, self.GAP + 0.48, 7.5, True

    def test_every_diagram_label_fits_its_box_as_whole_words(self):
        for slug, title, text, room, floor, mono in self.labels():
            with self.subTest(lesson=slug, diagram=title, label=text):
                longest = max(len(word) for word in text.split())
                needed = longest * (0.60 if mono else 0.58) * floor
                self.assertLessEqual(
                    needed, room * 72,
                    f"{text!r} needs {needed / 72:.2f}in of {room:.2f}in even at {floor}pt; "
                    "shorten the label or use fewer nodes")

    def test_fit_size_never_returns_below_the_floor_or_above_the_cap(self):
        self.assertEqual(deckgen.fit_size("x" * 80, 1.0, 15, 9.5), 9.5)
        self.assertEqual(deckgen.fit_size("hi", 6.0, 15, 9.5), 15)


class DeckIndexTests(unittest.TestCase):
    """The decks page: a dropdown per night, each offering both the slideshow and the file."""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location(
            'deck_index_admin', root / 'deploy/host/admin.py')
        cls.admin = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(root / 'deploy/host'))
        spec.loader.exec_module(cls.admin)

    def build(self, names, today='2026-11-16'):
        with tempfile.TemporaryDirectory() as directory:
            decks = Path(directory)
            for name in names:
                (decks / name).write_bytes(b'x' * 2048)
            with patch.object(self.admin, 'DECKS', decks), \
                 patch.object(self.admin.dt, 'date', wraps=self.admin.dt.date) as fake:
                fake.today.return_value = self.admin.dt.date.fromisoformat(today)
                self.admin.deck_index()
            return (decks / 'index.html').read_text()

    def test_each_night_is_its_own_dropdown_and_a_pdf_is_not_a_night(self):
        page = self.build(['2026-11-16-rf-basics.pptx', '2026-11-16-rf-basics.pdf',
                           '2026-11-20-password-cracking.pptx'])
        self.assertEqual(page.count('<li><details'), 2)
        self.assertIn('<summary><b>RF Basics</b>', page)

    def test_a_night_with_a_preview_offers_the_slideshow_and_the_file(self):
        page = self.build(['2026-11-16-rf-basics.pptx', '2026-11-16-rf-basics.pdf'])
        self.assertIn('2026-11-16-rf-basics.pdf#view=Fit', page)
        self.assertIn('href="2026-11-16-rf-basics.pptx" download', page)
        self.assertNotIn('class="pending"', page)

    def test_a_night_with_no_preview_still_offers_the_download(self):
        page = self.build(['2026-11-16-rf-basics.pptx'])
        self.assertNotIn('#view=Fit', page)
        self.assertIn('class="pending"', page)
        self.assertIn('href="2026-11-16-rf-basics.pptx" download', page)

    def test_tonight_opens_and_the_rest_stay_shut(self):
        page = self.build(['2026-11-16-rf-basics.pptx', '2026-11-20-password-cracking.pptx'],
                          today='2026-11-16')
        self.assertEqual(page.count('<details open>'), 1)
        opened = page.index('<details open>')
        self.assertIn('RF Basics', page[opened:opened + 200])


class SlideshowFrameTests(unittest.TestCase):
    """The frames a browser pages through, and the contract the viewer reads them by.

    A PDF of these decks is the lesson with the teaching removed: every build already
    finished, every clip a still. The frame builder reads the deck's own click order instead,
    so state k is the deck with everything revealed after click k taken out.
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / 'deploy/render'))
        spec = importlib.util.spec_from_file_location('c3t_frames', root / 'deploy/render/frames.py')
        cls.frames = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.frames)
        cls.tmp = tempfile.TemporaryDirectory()
        import build
        with contextlib.redirect_stdout(io.StringIO()):
            build.main(['2026-11-16', '--out', cls.tmp.name])
        cls.deck = next(Path(cls.tmp.name).glob('*.pptx'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_plan_finds_the_builds_and_the_clips_the_deck_declares(self):
        slides, width, height = self.frames.plan(self.deck)
        self.assertEqual([entry['slide'] for entry in slides], list(range(1, len(slides) + 1)))
        self.assertGreaterEqual(max(entry['clicks'] for entry in slides), 3,
                                'a lesson slide builds a bullet at a time; none was found')
        clips = [entry['video'] for entry in slides if entry['video']]
        self.assertEqual(len(clips), len(lessondata.lesson_videos(lessondata.load_lesson('rf-basics'))))
        for clip in clips:
            self.assertIn('youtube', clip['url'])
            # Somewhere on the slide and smaller than it, or the viewer floats it off the edge.
            self.assertTrue(0 < clip['cx'] <= width and 0 < clip['cy'] <= height, clip)

    def test_holding_back_a_click_removes_what_it_reveals(self):
        from pptx import Presentation
        prs = Presentation(str(self.deck))
        slide = next(s for s in prs.slides if len(self.frames.click_groups(s)) >= 3)
        before = len(slide.shapes)
        text_before = sum(len(s.text_frame.paragraphs) for s in slide.shapes if s.has_text_frame)
        self.frames.hold_back(slide, 0)
        after = len(slide.shapes)
        text_after = sum(len(s.text_frame.paragraphs) for s in slide.shapes if s.has_text_frame)
        self.assertLess((after, text_after), (before, text_before),
                        'state 0 must show less than the finished slide')

    def test_state_zero_keeps_the_title_so_no_slide_opens_blank(self):
        from pptx import Presentation
        prs = Presentation(str(self.deck))
        for slide in prs.slides:
            if not self.frames.click_groups(slide):
                continue
            title = slide.shapes.title.text if slide.shapes.title is not None else ''
            self.frames.hold_back(slide, 0)
            still = slide.shapes.title.text if slide.shapes.title is not None else ''
            self.assertEqual(title, still)
            break

    def test_a_video_slide_reports_a_youtube_embed_and_a_rectangle(self):
        from pptx import Presentation
        prs = Presentation(str(self.deck))
        found = [self.frames.video_on(s) for s in prs.slides]
        clips = [v for v in found if v]
        self.assertTrue(clips, 'the RF deck carries clips')
        for clip in clips:
            self.assertIn('youtube.com/embed/', clip['url'])
            for key in ('x', 'y', 'cx', 'cy'):
                self.assertGreater(clip[key], 0, key)


class ViewerPolicyTests(unittest.TestCase):
    """The viewer has to survive the policy /decks/ is served under.

    It did not. The script was an inline <script> block while nginx sent
    script-src 'self', so every browser refused to run it and the slideshow sat on
    "Loading the slideshow..." for good. Nothing in a log said so: a CSP violation is
    reported to the console and nowhere else.
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.html = (root / 'deploy/render/viewer.html').read_text()
        cls.js = (root / 'deploy/render/viewer.js').read_text()
        cls.nginx = (root / 'deploy/nginx.conf').read_text()

    def decks_policy(self):
        block = self.nginx.split('location /decks/ {', 1)[1]
        line = next(l for l in block.splitlines() if 'Content-Security-Policy' in l)
        return line

    def test_the_viewer_carries_no_inline_script(self):
        self.assertNotIn('<script>', self.html,
                         "script-src 'self' refuses an inline block; keep it in viewer.js")
        self.assertIn('<script src="viewer.js"></script>', self.html)

    def test_the_policy_allows_the_viewer_its_own_script_and_a_clip(self):
        policy = self.decks_policy()
        self.assertIn("script-src 'self'", policy)
        self.assertIn("connect-src 'self'", policy)
        self.assertIn('frame-src https://www.youtube.com', policy)
        self.assertNotIn("script-src 'unsafe-inline'", policy)

    def test_the_viewer_uses_nothing_the_policy_forbids(self):
        for forbidden in ('eval(', 'new Function(', 'document.write'):
            self.assertNotIn(forbidden, self.js)
        # Styles are inline in the page, which style-src 'unsafe-inline' permits; scripts
        # are not, which is the whole point of the file being separate.
        self.assertIn("style-src 'unsafe-inline'", self.decks_policy())

    def test_the_success_path_clears_the_loading_notice(self):
        success = self.js.split('if (!order.length)', 1)[1].split('.catch(', 1)[0]
        self.assertIn('loading.remove()', success)
        self.assertIn('show(0)', success)

    def test_decks_without_the_slash_redirects_rather_than_404s(self):
        """/decks fell through to the web app and answered 404. Redirect, not alias: the
        index links relatively, and served at /decks every link would resolve against /."""
        self.assertIn('location = /decks {', self.nginx)
        block = self.nginx.split('location = /decks {', 1)[1].split('}', 1)[0]
        self.assertIn('return 301 /decks/', block)


if __name__ == "__main__":
    unittest.main()
