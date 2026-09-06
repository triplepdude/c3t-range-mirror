"""Section training plans submitted by Section Leaders as YAML.

One file per section per practice date:

    sections/2026-10-14/black.yml

Separate files on purpose - four Section Leaders opening four pull requests in
the same week never touch the same file, so they never conflict.

A plan overrides the default drills that ship in content/<slug>.py. Anything a
Section Leader has not submitted falls back to those defaults, so the deck for
a date always builds.

Loading NEVER raises. A malformed plan on a practice day must not take the deck
run down at 1700 - it warns loudly and falls back. `make check` is the strict
gate, and it runs before the pull request is merged.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
PLAN_DIR = os.path.join(ROOT, "sections")

SECTION_KEYS = ("black", "gold", "grey", "red")

# A plan is submitted days ahead and read off the slide at 1715. A leftover TODO is
# the one thing a Section Leader cannot fix once it is on the projector.
PLACEHOLDER = re.compile(r"\b(todo|lorem|fixme|tbd|xxx+)\b", re.I)

# Slide limits. A drill is one line on the section slide.
MAX_DRILLS = 3
MAX_DRILL_LEN = 105
MAX_FOCUS_LEN = 70
MAX_NOTES_LEN = 180
MAX_NAME_LEN = 60


class PlanError(Exception):
    pass


def _validate(path, data):
    """Return a normalised plan dict, or raise PlanError with a message an SL can act on."""
    if not isinstance(data, dict):
        raise PlanError("file must be a YAML mapping (key: value), not a list or a bare string")
    unknown = set(data) - {"drills", "focus", "notes", "submitted_by"}
    if unknown:
        raise PlanError(f"unknown field(s): {', '.join(map(str, sorted(unknown, key=str)))}")

    drills = data.get("drills")
    if drills is None:
        raise PlanError("no 'drills:' key found")
    if not isinstance(drills, list):
        raise PlanError("'drills:' must be a list of quoted strings")
    if len(drills) != MAX_DRILLS:
        raise PlanError(f"expected exactly {MAX_DRILLS} drills, found {len(drills)}")

    out = []
    for i, dr in enumerate(drills, 1):
        if not isinstance(dr, str) or not dr.strip():
            raise PlanError(f"drill {i} is empty or not a string")
        dr = " ".join(dr.split())
        if len(dr) > MAX_DRILL_LEN:
            raise PlanError(
                f"drill {i} is {len(dr)} characters, limit is {MAX_DRILL_LEN} "
                f"- it has to fit one line on the slide")
        if not dr.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in dr):
            raise PlanError(f"drill {i} contains non-ASCII characters (smart quotes?)")
        hit = PLACEHOLDER.search(dr)
        if hit:
            raise PlanError(f"drill {i} still contains placeholder text {hit.group(0)!r}")
        out.append(dr)

    plan = {"drills": out}
    for field, limit in (("focus", MAX_FOCUS_LEN), ("notes", MAX_NOTES_LEN),
                         ("submitted_by", MAX_NAME_LEN)):
        value = data.get(field)
        if value is not None:
            if not isinstance(value, str):
                raise PlanError(f"'{field}:' must be a single quoted string")
            value = " ".join(value.split())
            if not value.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise PlanError(f"'{field}:' must contain printable ASCII only")
            if len(value) > limit:
                raise PlanError(f"'{field}:' is {len(value)} characters, limit is {limit}")
            hit = PLACEHOLDER.search(value)
            if hit:
                raise PlanError(f"'{field}:' still contains placeholder text {hit.group(0)!r}")
        plan[field] = value
    return plan


def load_all(strict=False, plan_dir=None):
    """Every submitted plan, keyed (date, section). Warns and skips bad files unless strict."""
    plans, problems = {}, []
    plan_dir = PLAN_DIR if plan_dir is None else plan_dir
    if not os.path.isdir(plan_dir):
        return plans, problems
    try:
        import yaml
    except ImportError:
        problems.append(("<pyyaml>", "PyYAML is not installed - run: pip install -r requirements.txt"))
        if strict:
            raise PlanError(problems[0][1])
        return plans, problems

    class UniqueLoader(yaml.SafeLoader):
        pass

    def unique_mapping(loader, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in mapping:
                raise PlanError(f"duplicate YAML key: {key}")
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)
    from schedule import DAYS
    from lessondata import special_key
    from specials import SPECIALS
    valid_dates = {day["date"] for day in DAYS if day["kind"] == "lesson"
                   or SPECIALS[special_key(day)].get("drills")}
    seen = set()
    for date in sorted(os.listdir(plan_dir)):
        ddir = os.path.join(plan_dir, date)
        if not os.path.isdir(ddir) or date.startswith("."):
            continue
        for fn in sorted(os.listdir(ddir)):
            if not fn.endswith((".yml", ".yaml")):
                continue
            section = fn.rsplit(".", 1)[0]
            rel = os.path.join("sections", date, fn)
            if date not in valid_dates:
                problems.append((rel, "date is not a practice day with section training in schedule.py"))
                continue
            if section not in SECTION_KEYS:
                problems.append((rel, f"filename must be one of {', '.join(SECTION_KEYS)}"))
                continue
            key = (date, section)
            if key in seen:
                plans.pop(key, None)
                problems.append((rel, "duplicate plan (.yml and .yaml) - keep only one file per section"))
                continue
            seen.add(key)
            try:
                with open(os.path.join(ddir, fn), encoding="utf-8") as fh:
                    data = yaml.load(fh, Loader=UniqueLoader)
                plans[key] = _validate(rel, data)
            except PlanError as e:
                problems.append((rel, str(e)))
            except Exception as e:                      # malformed YAML, encoding, anything
                problems.append((rel, f"could not be read: {e}"))

    if strict and problems:
        raise PlanError("; ".join(f"{p}: {m}" for p, m in problems))
    return plans, problems


def apply(date, drills_by_section, plans, problems):
    """Overlay submitted plans onto the default drills for one practice date."""
    merged = dict(drills_by_section)
    meta = {}
    for key in SECTION_KEYS:
        plan = plans.get((date, key))
        if plan:
            merged[key] = plan["drills"]
            meta[key] = plan
    return merged, meta


def warn(problems):
    for path, msg in problems:
        print(f"  !! {path}: {msg}", file=sys.stderr)
    if problems:
        print(f"  !! {len(problems)} section plan(s) ignored - those sections fall back "
              f"to the defaults in content/. Run 'make check' for detail.", file=sys.stderr)


def main():
    """`make check` - strict validation with a report a Section Leader can act on."""
    plans, problems = load_all()
    from schedule import DAYS
    valid_dates = {d["date"] for d in DAYS}

    for (date, section) in sorted(plans):
        if date not in valid_dates:
            problems.append((f"sections/{date}/{section}.yml",
                             "date is not a practice day in schedule.py"))

    for (date, section), plan in sorted(plans.items()):
        mark = "ok" if date in valid_dates else "!!"
        who = plan.get("submitted_by") or "-"
        print(f"  {mark}  {date}  {section:<6} {who}")

    if problems:
        print()
        for path, msg in problems:
            print(f"  FAIL  {path}\n        {msg}")
        print(f"\n{len(problems)} problem(s). Fix these before opening the pull request.")
        return 1

    print(f"\n{len(plans)} section plan(s), all valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
