import argparse
import os, sys, datetime
import yaml
from deckgen import Deck
from slides import *
import schedule
from schedule import HTB_WINDOWS, SECTIONS
from specials import SPECIALS
import sectionplans
from lessondata import clip_seconds, concept_videos, lesson_videos, load_lesson, special_key

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out")
TEMPLATE = os.path.join(ROOT, "base.pptx")
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
# The practices a deck is built for. The spring's lab nights and sessions are on the
# calendar and not in here: a lab is taught from `c3t lab`, not from a projector, so the
# last deck of the year is still the last one before leave and says so.
DAYS = [day for day in schedule.DAYS if schedule.has_deck(day)]


def load(slug):
    return load_lesson(slug)


def dstr(iso):
    dt = datetime.date.fromisoformat(iso)
    return f"{dt.strftime('%a')}, {dt.day:02d} {MONTHS[dt.month-1]} {dt.year}"


def flags():
    """Mark the final practice of each week / month / semester.

    The intro meeting is not a practice - nobody has trained yet, so there is no week of
    performance to award - and it is the only day in its week, so it would otherwise be
    marked the last practice of that week and carry an award slide.
    """
    parsed = [datetime.date.fromisoformat(d["date"]) for d in DAYS]
    last_wk, last_mo = {}, {}
    for i, dt in enumerate(parsed):
        if DAYS[i]["kind"] == "intro":
            continue
        last_wk[dt.isocalendar()[:2]] = i
        last_mo[(dt.year, dt.month)] = i
    out = []
    for i, dt in enumerate(parsed):
        # .get, not [], because a skipped week is never recorded above.
        out.append(dict(
            weekly=last_wk.get(dt.isocalendar()[:2]) == i,
            monthly=last_mo.get((dt.year, dt.month)) == i,
            semester=i == len(parsed) - 1,
        ))
    return out


FLAGS = flags()

# Section Leaders submit their 1715-1750 drills as YAML under sections/<date>/.
# A submitted plan overrides the default drills shipped in content/.
PLANS, PLAN_PROBLEMS = sectionplans.load_all()


def next_line(i):
    if i + 1 >= len(DAYS):
        return "Final practice of the semester. Enjoy leave - see you in January."
    nx = DAYS[i + 1]
    # A non-lesson day carries no leader in DAYS; its lead lives in the specials entry.
    lead = nx.get("leader")
    if not lead and nx["kind"] != "lesson":
        lead = SPECIALS.get(special_key(nx), {}).get("lead")
    return f"{dstr(nx['date'])}\n{nx['topic']}" + (f"\nLead: {lead}" if lead else "")


def build_lesson(i, day):
    L = load(day["slug"])
    win_label, htb_row = HTB_WINDOWS[day["htb"]]
    fl = FLAGS[i]
    footer = f"C3T Practice  |  {dstr(day['date'])}  |  {L['topic']}"
    d = Deck(TEMPLATE, footer)

    title_slide(d, "C3T Synchronous Practice", L["topic"], dstr(day["date"]),
                day["leader"], win_label, L["tagline"])
    timeline_slide(d, ("EQUIPMENT: bring a dedicated team laptop or your cadet laptop running "
                       "the team VM. Run C3T work inside that environment."
                       if day.get("equipment") else
                       f"Main lesson: {L['topic']}, taught by {day['leader']}. "
                       "Section training and the practical exercise follow."))
    accountability_slide(
        d,
        "Section LDRs: report anyone without a ready team laptop or team VM by name. "
        "Both setups connect to BFE-Server over SSH."
        if day.get("equipment") else None)
    if day.get("equipment"):
        equipment_slide(d)
    prior = previous_lesson(i)
    if prior:
        recap_slide(d, prior, load(prior["slug"]))
    objectives_slide(d, L["topic"], L["tagline"], L["objectives"], L["key_terms"])
    clips = lesson_videos(L)
    run_total = sum(clip_seconds(c["end"]) - clip_seconds(c["start"]) for c in clips)
    shown = 0
    for n, c in enumerate(L["concepts"]):
        concept_slide(d, c, n + 1, len(L["concepts"]))
        for clip in concept_videos(c):
            shown += 1
            video_slide(d, clip, shown, len(clips), run_total)
    for dg in L.get("diagrams", []):
        diagram_slide(d, dg)
    demo_slide(d, L["demo"])
    cheatsheet_slide(d, L["cheatsheet"], L["pitfalls"])
    check_slide(d, L["checks"], L["resources"])
    breakout_board(d, htb_row)
    drills, plan_meta = sectionplans.apply(day["date"], L["section_drills"],
                                           PLANS, PLAN_PROBLEMS)
    for key, _, _, _, _, _ in SECTION_META:
        section_slide(d, key, drills[key], htb_row, L["topic"],
                      plan=plan_meta.get(key), date=day["date"])
    pe_slide(d, authored_pe(day, L["pe"]))
    status_slide(d, win_label, htb_row,
                 f"Window closes {win_label.split('-')[1]}. Section LDRs verify completion "
                 "and review notes before the window ends.")
    if fl["weekly"] or fl["monthly"] or fl["semester"]:
        awards_slide(d, fl["weekly"], fl["monthly"], fl["semester"])
    closeout_slide(
        d,
        ([ "Bring your team laptop or cadet laptop with the team VM, charged and ready" ]
         if day.get("equipment") else []) +
        ["No AI during practice - the AI overview on a web search is the only exception",
         "Log your HTB progress with your Section Leader",
         "Section LDRs: AAR to the XO for anything since last week",
         "Section LDRs: next section training plan to the XO for approval",
         "Keep working your assigned TryHackMe path - check your target percentage",
         "Check the calendar for this weekend's CTF and whether it is an AI event"],
        next_line(i),
        "Weekly nominations" if fl["weekly"] else "Standing requirement",
        "Section LDRs send weekly award nominations to the XO before release."
        if fl["weekly"] else
        "XO submits the PT practice schedule NLT recall. PT incorporates informal "
        "competition by section to build stronger teams.")

    fn = f"{day['date']} C3T Practice - {L['topic'].replace('/', '-')}.pptx"
    d.save(os.path.join(OUT, fn))
    return fn, len(d.prs.slides._sldIdLst)


def covered_before(i):
    """Lesson topics taught since the previous review day.

    A reassessment tests what has been taught; it does not review it, so it must not close
    the block. It used to, which is why the 21 NOV review deck - the one that follows the
    17-18 NOV reassessment - shipped a "This Block at a Glance" slide with nothing on it.
    """
    out = []
    for day in DAYS[:i]:
        if day["kind"] == "lesson":
            out.append((day["date"], day["topic"], day["leader"]))
        elif day["kind"] == "review":
            out = []
    return out


def previous_lesson(i):
    """The lesson taught before this one, or None when this is the first.

    Specials and reviews are skipped: a recap is there to reconnect tonight to the last
    thing that was actually taught, and a competition night taught nothing.
    """
    for day in reversed(DAYS[:i]):
        if day["kind"] == "lesson":
            return day
    return None


def recap_slide(d, day, L):
    """Open the night by naming what the last one taught.

    Every deck starts here now. A practice is a fortnight of asynchronous work apart from
    the one before it, and the room has been asked to pick up a thread it last touched two
    weeks ago; starting cold on tonight's objectives spends the first ten minutes of the
    main lesson rebuilding context that a slide can restate in thirty seconds.

    Key terms rather than objectives: an objective is what somebody was meant to leave with,
    and a term with its definition beside it is the thing they can be asked to recall out
    loud. The point is a question to the room, not a paragraph to read at them.
    """
    from deckgen import ML, TOP, BOT, CW, WHITE, Pt
    s = d._new(title=f"Last time: {L['topic']}")
    d.eyebrow(s, ML, TOP, CW,
              f"{dstr(day['date'])}  |  taught by {day['leader']}  |  recall before we build on it")
    d.note_card(s, ML, TOP + 0.34, CW, 0.80, "Where we left off", L["tagline"], size=14)

    terms = list(L.get("key_terms") or [])[:4]
    if not terms:
        return
    y = TOP + 1.42
    step = (BOT - y) / max(len(terms), 1)
    ch = step - 0.08
    for term, definition in terms:
        card = d.card(s, ML, y, CW, ch, fill=WHITE)
        b, tf = d.text(s, ML + 0.12, y + 0.05, CW - 0.24, ch - 0.10)
        # One term per click: the room says what it means before the card says it for them.
        d.reveal(s, card, b)
        from deckgen import MSO_ANCHOR
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = tf.paragraphs[0]
        para.space_after = Pt(0)
        run = para.add_run()
        run.text = f"{term} - "
        run.font.bold = True
        run.font.size = Pt(14)
        tail = para.add_run()
        tail.text = str(definition)
        tail.font.size = Pt(13.5)
        y += step


def block_review_slide(d, items):
    from deckgen import ML, TOP, BOT, CW, WHITE, NAVY, MUTED, DKGOLD, PAPER, INK, Pt, Inches
    s = d._new(title="This Block at a Glance")
    d.eyebrow(s, ML, TOP, 9.0, "Every lesson since the last review - recall one technique from each")
    n = len(items) or 1
    cols = 2 if n > 6 else 1
    per = (n + cols - 1) // cols
    cw = (CW - 0.24) / cols if cols == 2 else CW
    avail = BOT - (TOP + 0.34)
    h = min(1.00, (avail - (per - 1) * 0.10) / max(per, 1))
    for k, (dt, topic, leader) in enumerate(items):
        col, row = k // per, k % per
        x = ML + col * (cw + 0.24)
        y = TOP + 0.34 + row * (h + 0.10)
        d.card(s, x, y, cw, h, fill=WHITE)
        b, tf = d.text(s, x + 0.10, y + 0.06, cw - 0.20, h - 0.12)
        from deckgen import MSO_ANCHOR
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.space_after = Pt(0)
        p.line_spacing = 0.95
        r = p.add_run(); r.text = dt[8:10] + " " + ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"][int(dt[5:7])-1] + "    "
        r.font.size = Pt(11); r.font.bold = True; r.font.name = "Courier New"
        r.font.color.rgb = DKGOLD
        r2 = p.add_run(); r2.text = topic
        r2.font.size = Pt(14); r2.font.bold = True; r2.font.name = "Arial"
        r2.font.color.rgb = INK
        if leader:
            r3 = p.add_run(); r3.text = "    " + leader
            r3.font.size = Pt(11); r3.font.name = "Arial"; r3.font.color.rgb = MUTED
    return s


def authored_pe(day, pe):
    """The floor of the authored exercise, when there is one, instead of the deck's own copy.

    The practical exercise is authored in c3t-exercises and tiered across red, grey, gold and
    black. The deck carried its own copy of the task text, written when the lesson was, and
    the two drifted the moment anybody tiered a night: the projector promised six tasks the
    range no longer had. The slide is the floor of the night, so it shows the tier: all tasks
    from the merged manifest and the range is the single source of both.

    Point C3T_EXERCISE_DIR at a checkout of c3t-exercises, the same way C3T_PLAN_DIR points at
    c3t-lessons. Unset, or no manifest for that date, and the deck's own text is used exactly
    as before, so a night nobody has authored still builds.
    """
    root = os.environ.get("C3T_EXERCISE_DIR")
    if not root:
        return pe
    import glob
    matches = sorted(glob.glob(os.path.join(root, f"{day['date']}-*", "exercise.yml")))
    if not matches:
        return pe
    try:
        with open(matches[0], encoding="utf-8") as handle:
            manifest = yaml.safe_load(handle)
        floor = [t["text"] for t in manifest["tasks"] if t.get("tier") == "all"]
    except (OSError, KeyError, TypeError, yaml.YAMLError) as exc:
        print(f"{matches[0]}: {exc}; slide falls back to the deck text", file=sys.stderr)
        return pe
    if not floor:
        return pe
    return {**pe, "tasks": floor}


def build_special(i, day):
    key = special_key(day)
    S = SPECIALS[key]
    win_label, htb_row = HTB_WINDOWS[day["htb"]]
    fl = FLAGS[i]
    footer = f"C3T Practice  |  {dstr(day['date'])}  |  {day['topic']}"
    d = Deck(TEMPLATE, footer)

    title_slide(d, "C3T Synchronous Practice", day["topic"], dstr(day["date"]),
                S["lead"], win_label, S["tagline"])

    tl = S.get("timeline")
    if tl:
        import slides
        saved = slides.TIMELINE
        try:
            slides.TIMELINE = tl
            timeline_slide(d, S["tagline"])
        finally:
            slides.TIMELINE = saved
    else:
        timeline_slide(d, S["tagline"])

    accountability_slide(d, S.get("accountability_note"),
                         first_practice=(day["kind"] == "intro"))
    prior = previous_lesson(i)
    if prior:
        recap_slide(d, prior, load(prior["slug"]))
    if S.get("objectives"):
        objectives_slide(d, day["topic"], S["tagline"], S["objectives"], S["key_terms"])
    if day["kind"] == "review":
        block_review_slide(d, covered_before(i))
    for n, c in enumerate(S["blocks"]):
        concept_slide(d, c, n + 1, len(S["blocks"]),
                      "Host brief" if S.get("host_only") else "Main lesson")
    for dg in S.get("diagrams", []):
        diagram_slide(d, dg)
    if S.get("demo"):
        demo_slide(d, S["demo"])
    if S.get("cheatsheet"):
        cheatsheet_slide(d, S["cheatsheet"], S["pitfalls"])
    if S.get("checks"):
        check_slide(d, S["checks"], S["resources"])
    # no_breakout, not a missing drills block. The intro's drills are real onboarding
    # work and belong in the file for the night sections do break out; what the intro
    # does not have is a block to run them in. Its agenda goes straight from the
    # whole-team brief at 1730 into the practical exercise at 1750, so announcing a
    # 1715-1750 section block on the slide contradicted the agenda two slides earlier.
    if S.get("drills") and not S.get("no_breakout"):
        breakout_board(d, htb_row,
                       "Section Leaders run their own section through the block below. "
                       "The XO must have approved today's section plan before 1715.")
        drills, plan_meta = sectionplans.apply(day["date"], S["drills"],
                                               PLANS, PLAN_PROBLEMS)
        for skey, _, _, _, _, _ in SECTION_META:
            section_slide(d, skey, drills[skey], htb_row, day["topic"],
                          plan=plan_meta.get(skey), date=day["date"])
    if S.get("pe"):
        pe_slide(d, authored_pe(day, S["pe"]), S.get("range_strip"))
    status_slide(d, win_label, htb_row,
                 f"Window closes {win_label.split('-')[1]}. Section LDRs verify completion "
                 "and review notes before the window ends.")
    if not S.get("no_awards") and (fl["weekly"] or fl["monthly"] or fl["semester"]):
        awards_slide(d, fl["weekly"], fl["monthly"], fl["semester"])
    closeout_slide(
        d, S["closeout"], S.get("next_practice") or next_line(i),
        S.get("reminder_label") or ("Weekly nominations" if fl["weekly"]
                                    else "Standing requirement"),
        S.get("reminder") or
        ("Section LDRs send weekly award nominations to the XO before release."
         if fl["weekly"] else
         "XO submits the PT practice schedule NLT recall. PT incorporates informal "
         "competition by section to build stronger teams."))

    fn = f"{day['date']} C3T Practice - {day['topic'].replace('/', '-')}.pptx"
    d.save(os.path.join(OUT, fn))
    return fn, len(d.prs.slides._sldIdLst)


def main(argv=None):
    global OUT
    parser = argparse.ArgumentParser(description="Build C3T practice decks from the approved schedule.")
    parser.add_argument("date", nargs="?", choices=[day["date"] for day in DAYS],
                        help="one exact practice date (YYYY-MM-DD), or omit for all dates")
    parser.add_argument("--out", default=OUT, help="output directory")
    args = parser.parse_args(argv)
    OUT = os.path.abspath(args.out)
    os.makedirs(OUT, exist_ok=True)
    sectionplans.warn(PLAN_PROBLEMS)
    if PLANS:
        print(f"{len(PLANS)} section plan(s) loaded from {sectionplans.plans_root()}")
    for i, day in enumerate(DAYS):
        if args.date and args.date != day["date"]:
            continue
        fn, n = (build_lesson if day["kind"] == "lesson" else build_special)(i, day)
        print(f"{n:3d} slides  {fn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
