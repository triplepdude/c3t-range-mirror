"""Section training plans submitted by Section Leaders as YAML.

One file per section per practice date:

    sections/2026-10-14/black.yml

Separate files on purpose - four Section Leaders opening four pull requests in
the same week never touch the same file, so they never conflict.

A plan overrides the default drills that ship in content/<slug>.py. Anything a
Section Leader has not submitted falls back to those defaults, so the deck for
a date always builds.

A merged plan is read twice. The deck generator turns the three drills into the
section's slide, and (unless the plan says `range: false`) the host turns the same
three strings into a Drill Board: a database-only practice for that section's
1715-1820 block whose three tasks are manually signed off by the Section Leader.
One list, two consumers - so the board and the projector can never disagree.

Loading NEVER raises. A malformed plan on a practice day must not take the deck
run down at 1700 - it warns loudly and falls back. `make check` is the strict
gate, and it runs before the pull request is merged.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
PLAN_DIR = os.path.join(ROOT, "sections")


def plans_root():
    """Where submitted plans live.

    Plans are authored in the Gitea repository c3t-lessons, and the deck generator is not
    in that repository. So the XO points the build at their clone of it rather than
    copying files between two trees and hoping the projector and the range agree:

        C3T_PLAN_DIR=~/c3t-lessons/sections  make one DATE=2026-10-14
    """
    return os.environ.get("C3T_PLAN_DIR") or PLAN_DIR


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
MAX_ANSWER_LEN = 80
MAX_ANSWERS = 5
VERIFIERS = ("manual", "flag", "answer")

# A plan with range: true also becomes a Drill Board on BFE-Server. Default true, because
# a Section Leader who writes three drills means to run them; range: false is the opt-out
# for a whiteboard-only or off-range night and needs no XO action to use.
FIELDS = ("drills", "focus", "notes", "submitted_by", "range", "target")

# A plan may name one target from the platform's catalogue, and that is the whole of its
# say in the matter: the image, the profile, the limits and where a flag is planted all
# come from deploy/targets/catalogue.yml on the range host. This is what lets a drill have
# a real box on it without a training plan ever naming an image or shipping a script.
TARGET_KEY = re.compile(r"[a-z][a-z0-9-]{1,30}")
CATALOGUE_FILES = ("sections/TARGETS.yml", "deploy/targets/catalogue.yml")


def catalogue():
    """The targets this checkout knows about, as {key: entry}, possibly empty.

    Looked up rather than required, because this same file is `check.py` inside a bare
    c3t-lessons checkout where the platform tree does not exist. When it finds nothing it
    validates the shape of the name and leaves membership to the host, which checks it
    against the real catalogue when the board is compiled and reports a plan that names a
    target it does not have, the same way it reports any other bad plan.
    """
    import os.path
    for candidate in CATALOGUE_FILES:
        for base in (ROOT, os.path.dirname(ROOT)):
            path = os.path.join(base, candidate)
            if not os.path.isfile(path):
                continue
            try:
                import yaml
                with open(path, encoding="utf-8") as handle:
                    data = yaml.safe_load(handle) or {}
                entries = data.get("targets") or {}
                return {key: value or {} for key, value in entries.items()}
            except Exception:                       # an unreadable catalogue is not a plan error
                return {}
    return {}


def board_id(date, section):
    """The exercise id a plan compiles to. Cadets type this, so it has to be guessable."""
    return f"section-{date}-{section}"


class PlanError(Exception):
    pass


def _flag_place(index, where, target, known):
    """Which hiding place a flag drill named, checked against the published list.

    A place key rather than a path, so the plan never writes one. Checked here when the
    published catalogue is at hand, and again on the host, which is the copy that decides.
    """
    if where is None:
        return "drill-dir"
    if not isinstance(where, str) or not TARGET_KEY.fullmatch(where.strip()):
        raise PlanError(f"drill {index}: 'where:' is one place name, such as root-home")
    where = where.strip()
    places = [str(place.get("key")) for place in (known.get(target, {}).get("flag_places") or [])
              if isinstance(place, dict)]
    if places and where not in places:
        raise PlanError(f"drill {index}: '{target}' has no flag place called '{where}'. "
                        "Available: " + ", ".join(sorted(places)))
    return where


def _answers(index, answers):
    """What an answer-graded drill will accept. One string, or a few.

    The point of this verifier is that a Section Leader can machine-grade "name the SUID
    binary" without writing anything but the answer. So the accepted set is theirs, the
    comparison ignores case and surrounding space unless they ask otherwise, and nothing
    they write is ever executed or interpreted.
    """
    if isinstance(answers, str):
        answers = [answers]
    if not isinstance(answers, list) or not answers:
        raise PlanError(f"drill {index}: 'verify: answer' needs an 'answers:' list of what to accept")
    if len(answers) > MAX_ANSWERS:
        raise PlanError(f"drill {index}: at most {MAX_ANSWERS} accepted answers")
    out = []
    for answer in answers:
        if not isinstance(answer, str) or not answer.strip():
            raise PlanError(f"drill {index}: an accepted answer cannot be blank")
        answer = " ".join(answer.split())
        if len(answer) > MAX_ANSWER_LEN:
            raise PlanError(f"drill {index}: an answer is at most {MAX_ANSWER_LEN} characters")
        if not answer.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in answer):
            raise PlanError(f"drill {index}: answers must be plain ASCII")
        out.append(answer)
    return out


def _validate(path, data):
    """Return a normalised plan dict, or raise PlanError with a message an SL can act on."""
    if not isinstance(data, dict):
        raise PlanError("file must be a YAML mapping (key: value), not a list or a bare string")
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise PlanError(f"unknown field(s): {', '.join(map(str, sorted(unknown, key=str)))}")

    drills = data.get("drills")
    if drills is None:
        raise PlanError("no 'drills:' key found")
    if not isinstance(drills, list):
        raise PlanError("'drills:' must be a list of quoted strings")
    if len(drills) != MAX_DRILLS:
        raise PlanError(f"expected exactly {MAX_DRILLS} drills, found {len(drills)}")

    known = catalogue()
    target = data.get("target")
    if target is not None:
        if not isinstance(target, str) or not TARGET_KEY.fullmatch(target.strip()):
            raise PlanError("'target:' must be one name from the catalogue, such as linux-box")
        target = target.strip()
        if known and target not in known:
            raise PlanError(f"'target: {target}' is not in the catalogue. Available: "
                            + ", ".join(sorted(known)))

    out, specs = [], []
    for i, dr in enumerate(drills, 1):
        # A drill is a line of text, or that same line with `verify: flag` under it. Both
        # forms carry exactly one string the projector prints and the board grades.
        verify, spec = "manual", {}
        if isinstance(dr, dict):
            unknown = set(dr) - {"text", "verify", "where", "answers", "exact"}
            if unknown:
                raise PlanError(f"drill {i} has unknown key(s): {', '.join(sorted(map(str, unknown)))}")
            verify = dr.get("verify", "manual")
            if verify not in VERIFIERS:
                raise PlanError(f"drill {i}: 'verify:' must be one of {', '.join(VERIFIERS)}")
            if verify == "flag":
                if not target:
                    raise PlanError(f"drill {i} is verified by a flag, so the plan needs a "
                                    "'target:' for the platform to plant it in")
                spec["where"] = _flag_place(i, dr.get("where"), target, known)
            elif dr.get("where"):
                raise PlanError(f"drill {i}: 'where:' only means something for a flag")
            if verify == "answer":
                spec["answers"] = _answers(i, dr.get("answers"))
                spec["exact"] = bool(dr.get("exact", False))
            elif dr.get("answers") is not None:
                raise PlanError(f"drill {i}: 'answers:' needs 'verify: answer'")
            dr = dr.get("text")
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
        specs.append({"text": dr, "verify": verify, **spec})

    # drills stays a plain list of strings because the deck, the slide and every existing
    # caller read it that way; drill_specs carries the part only the board needs.
    plan = {"drills": out, "drill_specs": specs, "target": target}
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

    on_range = data.get("range", True)
    if not isinstance(on_range, bool):
        raise PlanError("'range:' must be true or false, with no quotes around it")
    plan["range"] = on_range
    return plan


def _loader():
    """SafeLoader that also refuses duplicate keys, so a pasted-over field is an error.

    Built on demand rather than at import, because PyYAML is a requirement of the deck
    build and not of every caller - `import sectionplans` must not fail without it.
    """
    import yaml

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
    return UniqueLoader


def validate_blob(rel, text):
    """Validate one plan held in memory. Raises PlanError; never touches the filesystem.

    This is what Gitea CI calls on a pushed blob, so a Section Leader sees the same
    message from the pull request that `make check` would have given them, and so the
    only parser a submitted plan ever meets is the one in _loader().
    """
    import yaml
    try:
        data = yaml.load(text, Loader=_loader())
    except PlanError:
        raise
    except Exception as exc:
        raise PlanError(f"could not be read: {exc}")
    return _validate(rel, data)


def load_all(strict=False, plan_dir=None):
    """Every submitted plan, keyed (date, section). Warns and skips bad files unless strict."""
    plans, problems = {}, []
    directory = plans_root() if plan_dir is None else plan_dir
    if not os.path.isdir(directory):
        return plans, problems
    try:
        import yaml
        UniqueLoader = _loader()
    except ImportError:
        problems.append(("<pyyaml>", "PyYAML is not installed - run: pip install -r requirements.txt"))
        if strict:
            raise PlanError(problems[0][1])
        return plans, problems

    try:
        from schedule import BASELINE, DAYS
        from lessondata import takes_section_plans
        valid_dates = {day["date"] for day in DAYS if takes_section_plans(day)}
        # A date a practice has since moved away from. A plan filed there was right when it
        # was filed, and `c3tctl reschedule` carries it to the new date as a pull request;
        # the old file is history and is passed over without a complaint on every compile.
        vacated = ({day["planned"] for day in DAYS if day.get("planned")}
                   | {day["date"] for day in BASELINE} - {day.get("planned", day["date"]) for day in DAYS}
                   ) - valid_dates
    except ImportError:
        # Running as check.py inside a bare c3t-lessons checkout, which holds plans and
        # nothing else. Everything except "is this a practice day" still applies; that one
        # check needs schedule.py and is made again by CI on the host before merge.
        valid_dates, vacated = None, set()
    seen = set()
    for date in sorted(os.listdir(directory)):
        ddir = os.path.join(directory, date)
        if not os.path.isdir(ddir) or date.startswith("."):
            continue
        for fn in sorted(os.listdir(ddir)):
            if not fn.endswith((".yml", ".yaml")):
                continue
            section = fn.rsplit(".", 1)[0]
            rel = os.path.join("sections", date, fn)
            if valid_dates is None:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                    problems.append((rel, "directory must be a practice date, as 2026-10-14"))
                    continue
            elif date not in valid_dates:
                if date not in vacated or strict:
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


def drill_text(entry):
    """The words of a drill, whether it was written as a string or as a graded spec.

    A shipped default may be either. The slide only ever wants the words; the Drill Board
    wants how it is graded as well. One accessor so the two never disagree about which is
    which.
    """
    if isinstance(entry, dict):
        return str(entry.get("text", ""))
    return str(entry)


def drill_spec(entry):
    """A drill as {text, verify, ...} - the shape board_task builds from.

    A bare string is a drill somebody signs off in the room, which is what every shipped
    default used to be. Anything the platform can grade says so explicitly.
    """
    if isinstance(entry, dict):
        return dict(entry)
    return {"text": str(entry), "verify": "manual"}


def apply(date, drills_by_section, plans, problems):
    """Overlay submitted plans onto the default drills for one practice date.

    What comes back is always three strings per section, because the slide is the only
    consumer and a slide has no use for a verifier. The graded form of a shipped default is
    read off the lesson by the host when it compiles the board.
    """
    merged = {key: [drill_text(entry) for entry in value]
              for key, value in drills_by_section.items()}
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
    """`make check`, and `python3 check.py` in a c3t-lessons checkout.

    Strict validation with a report a Section Leader can act on, plus the board id each
    plan will create - which is the string their cadets have to type at 1715.
    """
    plans, problems = load_all()
    try:
        from schedule import DAYS
        valid_dates = {d["date"] for d in DAYS}
    except ImportError:
        valid_dates = None

    if valid_dates is not None:
        for (date, section) in sorted(plans):
            if date not in valid_dates:
                problems.append((f"sections/{date}/{section}.yml",
                                 "date is not a practice day in schedule.py"))

    for (date, section), plan in sorted(plans.items()):
        mark = "ok" if valid_dates is None or date in valid_dates else "!!"
        who = plan.get("submitted_by") or "-"
        board = board_id(date, section) if plan["range"] else "no board (range: false)"
        print(f"  {mark}  {date}  {section:<6} {who:<20} {board}")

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
