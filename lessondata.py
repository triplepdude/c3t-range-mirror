"""Read lesson data without executing it, and enforce the published slide contract."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Words that are structural English before they are anybody's answer. "Name the call", "only
# one frame", "which of the four" - these turn up in ordinary drill prose constantly, and
# flagging them teaches an author to work around the check rather than read it. Deliberately
# NOT in here: post, get, put, head. In a training set a bare "POST" is an HTTP method, and
# that is exactly the kind of token that gives another drill away.
ORDINARY = frozenset("""
one two three four five six seven eight nine ten zero
name path file line word none all any both yes no true false
""".split())
TARGET_KEY = re.compile(r"[a-z][a-z0-9-]{1,30}")
SECTIONS = ("black", "gold", "grey", "red")

# content/SCHEMA.md: "No placeholders (no TODO, no lorem, no xxx)". A draft line that
# reaches the deck is read out loud to the whole team before anyone notices it.
PLACEHOLDER = re.compile(r"\b(todo|lorem|fixme|tbd|xxx+)\b", re.I)


# A YouTube clip a concept slide is followed by. A clip, not the film: the main lesson is forty
# minutes, and one video taking a quarter of it is a lesson somebody else is teaching.
YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
CLIP_STAMP = re.compile(r"(\d{1,2}):([0-5]\d)")
MAX_CLIP_SECONDS = 6 * 60


class LessonError(ValueError):
    pass


def clip_seconds(stamp):
    """'5:17' as 317. The stamp is checked by validate_lesson before anything reads it."""
    found = CLIP_STAMP.fullmatch(stamp)
    return int(found.group(1)) * 60 + int(found.group(2))


def concept_videos(concept):
    """A concept's clips as a list: `video` is one mapping, or a list of up to two."""
    value = concept.get("video")
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def lesson_videos(lesson):
    return [clip for concept in lesson.get("concepts", []) for clip in concept_videos(concept)]


def load_lesson(slug):
    if not isinstance(slug, str) or not slug or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in slug):
        raise LessonError("lesson slug must contain lowercase letters, numbers and hyphens")
    path = ROOT / "content" / f"{slug}.py"
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
            raise ValueError("expected only LESSON = {...}")
        assignment = tree.body[0]
        if len(assignment.targets) != 1 or not isinstance(assignment.targets[0], ast.Name) or assignment.targets[0].id != "LESSON":
            raise ValueError("expected only LESSON = {...}")
        lesson = ast.literal_eval(assignment.value)
    except (OSError, SyntaxError, ValueError) as exc:
        raise LessonError(f"{path.name}: {exc}") from exc
    problems = validate_lesson(lesson, slug)
    if problems:
        raise LessonError(f"{path.name}: " + "\n  ".join(problems))
    return lesson


def validate_lesson(lesson, slug):
    problems = []

    def fail(where, message):
        problems.append(f"{where}: {message}")

    def mapping(value, where, required, optional=()):
        if not isinstance(value, dict):
            fail(where, "must be a mapping")
            return {}
        for key in sorted(set(required) - value.keys()):
            fail(f"{where}.{key}", "required field is missing")
        for key in sorted(value.keys() - set(required) - set(optional)):
            fail(f"{where}.{key}", "unknown field")
        return value

    def string(value, where, limit):
        if not isinstance(value, str) or not value.strip():
            fail(where, "must be a nonempty string")
        elif not value.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            fail(where, "must be printable ASCII on one line")
        elif len(value) > limit:
            fail(where, f"{len(value)} characters exceeds {limit}")
        # A separate if, not another elif: an over-long line is very often the draft one.
        if isinstance(value, str):
            hit = PLACEHOLDER.search(value)
            if hit:
                fail(where, f"placeholder text {hit.group(0)!r} - SCHEMA.md forbids drafts")

    def sequence(value, where, low, high):
        if not isinstance(value, (list, tuple)):
            fail(where, "must be a list")
            return []
        if not low <= len(value) <= high:
            fail(where, f"expected {low}-{high} items, found {len(value)}")
        return value

    def strings(value, where, low, high, limit):
        for i, item in enumerate(sequence(value, where, low, high), 1):
            if where.endswith(".code") and item == "":
                continue  # HTTP examples need an empty line between headers and body.
            string(item, f"{where}[{i}]", limit)

    def graded_drills(value, where):
        """Three drills, each a plain string or a spec that says how it is graded.

        A bare string is a drill the Section Leader signs off standing in the room, and that
        is all a shipped default could ever be. A spec is the same words plus the grading, in
        exactly the vocabulary a submitted plan uses - so a default and a plan compile through
        one path and a drill cannot be graded one way on the slide and another on the range.
        """
        for i, item in enumerate(sequence(value, where, 3, 3), 1):
            place = f"{where}[{i}]"
            if isinstance(item, str):
                string(item, place, 105)
                continue
            if not isinstance(item, dict):
                fail(place, "must be a string or a mapping")
                continue
            for key in sorted(item.keys() - {"text", "verify", "answers", "exact", "where"}):
                fail(f"{place}.{key}", "unknown field")
            string(item.get("text"), f"{place}.text", 105)
            verify = item.get("verify", "manual")
            if verify not in ("manual", "answer", "flag"):
                fail(f"{place}.verify", "must be manual, answer or flag")
            if verify == "answer":
                answers = item.get("answers")
                if not isinstance(answers, (list, tuple)) or not 1 <= len(answers) <= 5:
                    fail(f"{place}.answers", "an answered drill needs 1-5 accepted answers")
                else:
                    for j, answer in enumerate(answers, 1):
                        string(answer, f"{place}.answers[{j}]", 80)
                if "exact" in item and not isinstance(item["exact"], bool):
                    fail(f"{place}.exact", "must be true or false")
            elif "answers" in item or "exact" in item:
                fail(place, "answers and exact belong to a verify: answer drill")
            if verify == "flag" and not lesson.get("section_target"):
                fail(place, "a flag drill needs the lesson to name a section_target")
            if verify != "flag" and "where" in item:
                fail(f"{place}.where", "a flag place belongs to a verify: flag drill")

    def answers_are_not_on_another_slide(drills):
        """No drill's accepted answer may be printed in another drill's words.

        Every section sees every section's slide. On 16 SEP a Black drill and a Grey drill
        both named port 9001 in their text, and 9001 was the whole accepted answer to Red
        drill 3 - so the newest section was handed a graded answer off somebody else's slide
        before they read their own. Short answers are skipped: a one or two character answer
        is not given away by appearing somewhere, and matching them would flag everything.
        """
        entries = [(section, i, item)
                   for section in SECTIONS
                   for i, item in enumerate(drills.get(section) or [], 1)
                   if isinstance(item, dict)]
        words = {(section, i): str(item.get("text", "")).lower()
                 for section, i, item in entries}
        for section, i, item in entries:
            for answer in item.get("answers") or []:
                answer = str(answer).strip()
                if len(answer) < 3 or answer.lower() in ORDINARY:
                    continue
                pattern = re.compile(r"(?<![a-z0-9])" + re.escape(answer.lower()) + r"(?![a-z0-9])")
                for (other, j), text in words.items():
                    if (other, j) != (section, i) and pattern.search(text):
                        fail(f"section_drills.{section}[{i}].answers",
                             f"{answer!r} is printed in section_drills.{other}[{j}], "
                             "and every section reads every slide")

    def pairs(value, where, low, high, limits):
        for i, pair in enumerate(sequence(value, where, low, high), 1):
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                fail(f"{where}[{i}]", "must be a pair")
                continue
            for j, limit in enumerate(limits):
                string(pair[j], f"{where}[{i}][{j + 1}]", limit)

    required = ("slug", "topic", "tagline", "objectives", "key_terms", "concepts", "demo", "cheatsheet", "section_drills", "pe", "pitfalls", "resources", "checks")
    lesson = mapping(lesson, "LESSON", required, ("diagrams", "section_target"))
    if lesson.get("slug") != slug:
        fail("slug", "must match the content filename")
    for key, limit in (("topic", 40), ("tagline", 110)):
        string(lesson.get(key), key, limit)
    strings(lesson.get("objectives"), "objectives", 4, 4, 95)
    pairs(lesson.get("key_terms"), "key_terms", 6, 6, (22, 80))
    for i, raw in enumerate(sequence(lesson.get("concepts"), "concepts", 5, 6), 1):
        where = f"concepts[{i}]"
        concept = mapping(raw, where, ("title", "bullets", "depth"), ("code", "callout", "video"))
        string(concept.get("title"), f"{where}.title", 45)
        strings(concept.get("bullets"), f"{where}.bullets", 3, 5, 100)
        string(concept.get("depth"), f"{where}.depth", 130)
        if "code" in concept:
            strings(concept["code"], f"{where}.code", 2, 7, 60)
        if "callout" in concept:
            string(concept["callout"], f"{where}.callout", 120)
        if "video" in concept:
            clips = sequence(concept_videos(concept), f"{where}.video", 1, 2)
            for j, raw_clip in enumerate(clips, 1):
                place = f"{where}.video[{j}]"
                clip = mapping(raw_clip, place,
                               ("id", "title", "channel", "start", "end", "watch_for", "ask"))
                if not (isinstance(clip.get("id"), str) and YOUTUBE_ID.fullmatch(clip["id"])):
                    fail(f"{place}.id", "must be an 11-character YouTube video id")
                string(clip.get("title"), f"{place}.title", 45)
                string(clip.get("channel"), f"{place}.channel", 30)
                stamps = [clip.get(key) for key in ("start", "end")]
                if not all(isinstance(t, str) and CLIP_STAMP.fullmatch(t) for t in stamps):
                    fail(f"{place}.start", "start and end must both be m:ss, like 5:17")
                else:
                    span = clip_seconds(stamps[1]) - clip_seconds(stamps[0])
                    if span <= 0:
                        fail(f"{place}.end", "must come after start")
                    elif span > MAX_CLIP_SECONDS:
                        fail(f"{place}.end", f"a {span // 60}:{span % 60:02d} clip exceeds the "
                                             f"{MAX_CLIP_SECONDS // 60}-minute limit")
                strings(clip.get("watch_for"), f"{place}.watch_for", 2, 3, 70)
                string(clip.get("ask"), f"{place}.ask", 100)
    demo = mapping(lesson.get("demo"), "demo", ("title", "setup", "steps", "code"))
    string(demo.get("title"), "demo.title", 45)
    string(demo.get("setup"), "demo.setup", 110)
    strings(demo.get("steps"), "demo.steps", 5, 7, 95)
    strings(demo.get("code"), "demo.code", 4, 8, 60)
    pairs(lesson.get("cheatsheet"), "cheatsheet", 9, 10, (34, 55))
    drills = mapping(lesson.get("section_drills"), "section_drills", SECTIONS)
    for section in SECTIONS:
        graded_drills(drills.get(section), f"section_drills.{section}")
    # The catalogue box a section gets when nobody filed a plan. Optional, and the name is
    # only shape-checked here: whether it exists is the range's question, and this file is
    # also read in a checkout that has no catalogue in it.
    target = lesson.get("section_target")
    if target is not None and not (isinstance(target, str) and TARGET_KEY.fullmatch(target)):
        fail("section_target", "must be a catalogue name like linux-box")
    answers_are_not_on_another_slide(drills)
    pe = mapping(lesson.get("pe"), "pe", ("title", "scenario", "tasks", "deliverable", "stretch"))
    for key, limit in (("title", 45), ("scenario", 200), ("deliverable", 120), ("stretch", 120)):
        string(pe.get(key), f"pe.{key}", limit)
    strings(pe.get("tasks"), "pe.tasks", 5, 6, 105)
    strings(lesson.get("pitfalls"), "pitfalls", 4, 4, 100)
    pairs(lesson.get("resources"), "resources", 4, 5, (40, 70))
    pairs(lesson.get("checks"), "checks", 3, 3, (90, 90))
    for i, diagram in enumerate(sequence(lesson.get("diagrams", []), "diagrams", 0, 6), 1):
        where = f"diagrams[{i}]"
        dg = mapping(diagram, where, ("title", "nodes"), ("kind", "eyebrow", "edges", "notes", "caption"))
        if dg.get("kind", "flow") not in ("flow", "stack", "split"):
            fail(f"{where}.kind", "must be flow, stack or split")
        for key, limit in (("title", 45), ("eyebrow", 110), ("caption", 120)):
            if key in dg:
                string(dg[key], f"{where}.{key}", limit)
        strings(dg.get("nodes"), f"{where}.nodes", 2, 6, 40)
        strings(dg.get("edges", []), f"{where}.edges", 0, max(len(dg.get("nodes", [])) - 1, 0), 22)
        strings(dg.get("notes", []), f"{where}.notes", 0, 4, 120)
    return problems


def special_key(day):
    """Which specials.py entry a non-lesson day uses.

    Days whose kind does not name exactly one entry - intro, and the two reassessment
    days - carry `special=` in schedule.py. Keying off the date instead, as this did,
    meant moving a practice silently shipped the wrong deck.
    """
    key = day.get("special") or {"review": "REVIEW", "workshop": "RF"}.get(day["kind"])
    if key is None:
        raise LessonError(
            "%s: kind %r names no specials.py entry; add special=\"...\" to its "
            "schedule.py entry" % (day["date"], day["kind"]))
    return key


def day_content(day):
    if day["kind"] == "lesson":
        return load_lesson(day["slug"])
    if day["kind"] in ("lab", "session"):
        raise LessonError("%s: a %s has no deck content; a lab's teaching is its guide "
                          "under labs/" % (day["date"], day["kind"]))
    from specials import SPECIALS
    return SPECIALS[special_key(day)]


def takes_section_plans(day):
    """Whether a Section Leader can file a plan for this practice.

    Every night with a 1715 block: a lesson, a special whose deck has drills, and a lab
    night, where a Section Leader may still want three drills of their own beside the lab.
    A session has no block to run them in.
    """
    if day["kind"] in ("lesson", "lab"):
        return True
    if day["kind"] == "session":
        return False
    from specials import SPECIALS
    return bool(SPECIALS[special_key(day)].get("drills"))


def main():
    from schedule import DAYS
    from datetime import date
    problems = []
    seen = set()
    for day in DAYS:
        try:
            parsed = date.fromisoformat(day["date"])
            if day["date"] in seen:
                raise LessonError("duplicate practice date")
            if day.get("day") != parsed.strftime("%a"):
                raise LessonError("weekday does not match date")
            seen.add(day["date"])
            # A lab night is checked by labs/check.py, which knows what a lab is. A session
            # has nothing to check.
            if day["kind"] not in ("lab", "session"):
                day_content(day)
        except (LessonError, ValueError, KeyError) as exc:
            problems.append(f"{day['date']}: {exc}")
    # The other direction: a lesson file nothing schedules. Renaming a slug in schedule.py
    # leaves the old content/<slug>.py behind, and nothing else in the tree looks for it.
    scheduled = {day["slug"] for day in DAYS if day["kind"] == "lesson"}
    for path in sorted((ROOT / "content").glob("*.py")):
        if path.stem not in scheduled:
            problems.append(f"content/{path.name}: no schedule.py entry uses this slug")

    for problem in problems:
        print(f"FAIL {problem}")
    if problems:
        return 1
    print(f"{len(DAYS)} practice dates and all scheduled lesson content are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
