"""Regression checks for actual generator/data integration failure modes."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

import export_lessons
import lessondata
import sectionplans
from schedule import DAYS


class LessonDataTests(unittest.TestCase):
    def test_all_scheduled_lessons_satisfy_contract(self):
        for day in DAYS:
            with self.subTest(date=day["date"]):
                lessondata.day_content(day)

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
        self.assertEqual(len(seed["practices"]), 25)
        # Five windows, not six: the sixth set is not run this year and box 1 runs to
        # 19OCT instead, so every practice day's htb index moved with it.
        self.assertEqual(len(seed["windows"]), 5)
        self.assertEqual(len(seed["assignments"]), 20)
        self.assertEqual(seed["targets"], [])
        practices = {practice["date"]: practice for practice in seed["practices"]}
        self.assertEqual(practices["2026-10-29"]["window_start"], "2026-10-29T16:20:00-04:00")
        self.assertEqual(practices["2026-11-02"]["window_start"], "2026-11-02T16:20:00-05:00")

    def test_export_preserves_content_and_detects_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(export_lessons.export(directory), 24)
            root = Path(directory)
            self.assertEqual(export_lessons.verify_exercises(root / "exercises"), [])
            seed = json.loads((root / "platform-seed.json").read_text())
            self.assertEqual(len(seed["practices"]), len(DAYS))
            path = root / "exercises" / "2026-09-21-linux-cli-networking" / "exercise.yml"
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
        day = next(day for day in DAYS if day["date"] == "2026-09-21")
        with tempfile.TemporaryDirectory() as directory, patch.object(build, "OUT", directory):
            name, count = build.build_lesson(DAYS.index(day), day)
            deck = Presentation(Path(directory) / name)
            self.assertEqual(len(deck.slides), count)
            pe_slides = [slide for slide in deck.slides if any(
                shape.has_text_frame and shape.text == "Practical Exercise" for shape in slide.shapes)]
            self.assertEqual(len(pe_slides), 1)
            text = "\n".join(shape.text for shape in pe_slides[0].shapes if shape.has_text_frame)
            for task in export_lessons.exercise_metadata(day)["tasks"]:
                self.assertIn(task["text"], text)
            all_text = "\n".join(shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
            self.assertIn("team VM", all_text)
            self.assertNotIn("Both Laptops", all_text)
            self.assertIn("provisional", all_text)


if __name__ == "__main__":
    unittest.main()
