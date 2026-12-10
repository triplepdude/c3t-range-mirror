"""Export the deck's PE text and calendar for the separately authored range repository.

Exports are drafts until the XO supplies and rehearses targets, verification and
offline assets. No target or completion claim is fabricated from lesson prose.
"""
import argparse
from datetime import date, datetime, time
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import yaml

from lessondata import day_content
from schedule import DAYS, HTB_WINDOWS, has_deck, practice_id

ROOT = Path(__file__).resolve().parent
MONTHS = {name: i for i, name in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}


def window_dates(label, year):
    start, end = label.split("-")
    opens = date(year, MONTHS[start[2:]], int(start[:2]))
    closes = date(year, MONTHS[end[2:]], int(end[:2]))
    if closes < opens:
        closes = closes.replace(year=year + 1)
    return opens, closes


def timestamp(iso_date, hour, minute):
    return datetime.combine(date.fromisoformat(iso_date), time(hour, minute),
                            ZoneInfo("America/New_York")).isoformat()


def exercise_id(day):
    return practice_id(day)


def exercise_metadata(day):
    # A lab night has no deck and so no Practical Exercise to draft from one: the lab under
    # labs/ is the exercise, and `c3tctl deploy` stages it. A session has no range work.
    if not has_deck(day):
        return None
    content = day_content(day)
    if "pe" not in content:
        return None
    pe = content["pe"]
    _, closes = window_dates(HTB_WINDOWS[day["htb"]][0], window_year(day["htb"]))
    return {
        "id": exercise_id(day), "date": day["date"], "lesson": day["topic"],
        "lead": day.get("leader") or content.get("lead"),
        **{key: pe[key] for key in ("title", "scenario", "deliverable", "stretch")},
        "mode": "assessment" if day["kind"] == "reassessment" else
                "review" if day["kind"] == "review" else "practice",
        "opens": timestamp(day["date"], 17, 50),
        "closes": timestamp(closes.isoformat(), 23, 59),
        "draft": True,
        "target": {"profile": "none", "ttl_minutes": 130},
        "tasks": [{"id": i, "text": text, "tier": "all", "verify": "manual", "points": 10}
                  for i, text in enumerate(pe["tasks"], 1)],
    }


def window_year(index):
    """The year an HTB window opens in: the year of the first practice that falls in it.

    The labels are 06SEP-19OCT, with no year, and were unambiguous while the calendar held
    one semester. It holds two now, so the year comes from the practices that point at the
    window instead of from the calendar as a whole.
    """
    years = sorted(int(day["date"][:4]) for day in DAYS if day.get("htb") == index)
    if not years:
        raise ValueError(f"HTB window {HTB_WINDOWS[index][0]} has no practice in it, so it has no year")
    return years[0]


def platform_seed():
    windows, assignments = [], []
    for index, (label, sections) in enumerate(HTB_WINDOWS):
        opens, closes = window_dates(label, window_year(index))
        windows.append({"id": label, "opens": opens.isoformat(), "closes": closes.isoformat()})
        for section, (machine, category, difficulty, ai_allowed) in sections.items():
            if ai_allowed not in ("Yes", "No"):
                raise ValueError(f"{label}/{section}: AI permission must be Yes or No")
            assignments.append({"window_id": label, "section": section, "machine": machine,
                                "category": category, "difficulty": difficulty,
                                "ai_allowed": ai_allowed == "Yes"})
    return {
        # The window opens at 1620, ten minutes before the night does. It is only what turns a
        # login into attendance evidence, and a cadet who sits down early and connects should
        # have that count rather than be told to log in again. Every slide still says 1630 to
        # 1820, because that is when the block runs.
        "practices": [{"id": exercise_id(day), "date": day["date"], "lesson": day["topic"],
                       "lead": day.get("leader") or (day_content(day).get("lead") if has_deck(day) else None),
                       "kind": day["kind"],
                       "window_start": timestamp(day["date"], 16, 20),
                       "window_end": timestamp(day["date"], 18, 20)} for day in DAYS],
        "windows": windows, "assignments": assignments,
        "targets": [],  # THM target percentages are not in the repository's source data.
    }


def verify_exercises(directory):
    """Catch divergence between the merged range definitions and the slides."""
    errors = []
    for day in DAYS:
        expected = exercise_metadata(day)
        if expected is None:
            continue
        path = Path(directory) / expected["id"] / "exercise.yml"
        try:
            actual = yaml.safe_load(path.read_text(encoding="utf-8"))
            for field in ("id", "date", "lesson", "title", "scenario", "deliverable", "stretch"):
                if str(actual.get(field)) != str(expected[field]):
                    errors.append(f"{path}: {field} differs from the deck source")
            # Not a comparison against the deck's own copy of the task text any more. An
            # authored exercise tiers its tasks across red, grey, gold and black, so equality
            # with six slide lines rejected every tiered night on the calendar. The drift it
            # was guarding against is closed at the source instead: build.py renders the
            # slide from this manifest's tier: all tasks when C3T_EXERCISE_DIR points at a
            # checkout, so the projector shows the range's own floor rather than a copy.
            #
            # What is still worth asserting is that the floor exists. A manifest whose tasks
            # are all grey+ or above has nothing for a red cadet, and the slide would render
            # an empty task list in front of the team.
            floor = [t for t in actual.get("tasks", []) if t.get("tier") == "all"]
            if not floor:
                errors.append(f"{path}: no tier: all tasks, so red section has nothing to do "
                              "and the practical exercise slide would be blank")
        except (OSError, ValueError, AttributeError, TypeError, yaml.YAMLError) as exc:
            errors.append(f"{path}: {exc}")
    return errors


def export(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "platform-seed.json").write_text(json.dumps(platform_seed(), indent=2) + "\n", encoding="utf-8")
    count = 0
    for day in DAYS:
        metadata = exercise_metadata(day)
        if metadata is None:
            continue
        target = directory / "exercises" / metadata["id"]
        target.mkdir(parents=True, exist_ok=True)
        path = target / "exercise.yml"
        path.write_text("# AUTHORING DRAFT: complete and rehearse before setting draft: false.\n" +
                        yaml.safe_dump(metadata, sort_keys=False, allow_unicode=False, width=110), encoding="utf-8")
        (target / "README.md").write_text(
            f"# {metadata['title']}\n\n"
            "This draft preserves the exact PE text from the practice deck. It is not deployable.\n\n"
            "Before XO approval, author and rehearse the target, assign task tiers on the cumulative "
            "Red -> Grey -> Gold -> Black ladder, and replace manual checks where machine verification "
            "is appropriate. Set points deliberately. Add offline/ assets and instructions sufficient "
            "to run this PE without BFE-Server. Write ci/solve.sh and ci/break.sh so CI can prove "
            "the verifiers. Only then set draft: false and open the pull request.\n\n"
            "Keep the title, scenario, deliverable and stretch the deck source gives, and at least "
            "one tier: all task. export_lessons.py --verify checks both against this checkout.\n",
            encoding="utf-8")
        count += 1
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "range")
    parser.add_argument("--verify", type=Path, help="check an exercises directory still carries each deck's title, scenario, "
                             "deliverable and stretch, and has a tier: all task")
    args = parser.parse_args(argv)
    if args.verify:
        errors = verify_exercises(args.verify)
        for error in errors:
            print(f"FAIL {error}")
        if not errors:
            print("Every exercise carries its deck's title, scenario, deliverable and stretch, "
                  "and has a tier: all task.")
        return int(bool(errors))
    count = export(args.out)
    print(f"Exported {count} authoring drafts and platform-seed.json to {args.out}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
