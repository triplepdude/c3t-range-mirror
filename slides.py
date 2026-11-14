"""Slide builders shared by lesson decks and special-day decks."""
from deckgen import *
from deckgen import _para, _tf, _hang
from datetime import date
from schedule import SECTIONS

# The tier line is presentation only, so it lives here. Identity - key, team number, name,
# leader, THM path - comes from schedule.py, which is the file the README tells a maintainer
# to edit. Keeping a second copy here is how a section leader changes in one place only.
SECTION_LEVELS = {
    "black": "Advanced",
    "gold":  "Upper intermediate",
    "grey":  "Intermediate",
    "red":   "Developing",
}

SECTION_META = [(key, str(num), name, lead, path, SECTION_LEVELS[key])
                for key, num, name, lead, path in SECTIONS]

TIMELINE = [
    ("1630-1635", "Accountability & Agenda", "SSH to BFE-Server; Section LDRs confirm the roster to the XO"),
    ("1635-1715", "Main Lesson", "Champion / Section LDR teaches the whole team"),
    ("1715-1820", "Section Leader's Time", "Your Section LDR runs the block: section training and the practical exercise"),
    ("1750-1820", "Conditional Release", "Once your Section LDR has signed off your work"),
]


# ---------------------------------------------------------------- title
def title_slide(d, kicker, topic, datestr, lead, htb_label, subtitle=None):
    s = d._new("1_Blank", numbered=False)
    b, tf = d.text(s, ML, 1.72, 9.6, 0.4)
    tf.margin_left = 0
    _para(tf, kicker.upper(), 13, DKGOLD, bold=True, first=True, space_after=0)

    b, tf = d.text(s, ML, 2.12, 11.4, 1.5)
    tf.margin_left = 0
    _para(tf, topic, 44 if len(topic) <= 30 else 36, NAVY, bold=True, first=True,
          space_after=0, line_spacing=0.92)

    if subtitle:
        b, tf = d.text(s, ML, 3.62, 11.2, 0.7)
        tf.margin_left = 0
        _para(tf, subtitle, 16, MUTED, italic=True, first=True, space_after=0,
              line_spacing=0.95)

    d.card(s, ML, 4.60, 0.075, 0.92, fill=GOLD, line=None, radius=False)

    rows = [("DATE", datestr), ("MAIN LESSON LEAD", lead), ("HTB WINDOW", htb_label)]
    x = ML + 0.30
    for label, val in rows:
        b, tf = d.text(s, x, 4.62, 3.5, 0.9)
        tf.margin_left = 0
        _para(tf, label, 9.5, DKGOLD, bold=True, first=True, space_after=3)
        _para(tf, val, 14.5, INK, bold=True, space_after=0, line_spacing=0.95)
        x += 3.75

    d.card(s, ML, 5.80, CW, 0.02, fill=LINE, line=None, radius=False)
    b, tf = d.text(s, ML, 5.95, CW, 0.4)
    tf.margin_left = 0
    _para(tf, "C3T  |  Cadet Competitive Cyber Team  |  1630-1820  |  "
              "Attendance is mandatory - conditional release begins 1750",
          11, MUTED, first=True, space_after=0)
    return s


# ---------------------------------------------------------------- timeline
def timeline_slide(d, note=None):
    s = d._new(title="Today's Sequence")
    d.eyebrow(s, ML, TOP, 6.0, "Practice schedule")
    y = TOP + 0.34
    rows = list(TIMELINE)
    note_h = 0.74 if note else 0.0
    avail = BOT - y - (note_h + 0.14 if note else 0.0)
    h = min(1.02, (avail - (len(rows) - 1) * 0.12) / len(rows))
    for i, (t, what, who) in enumerate(rows):
        d.card(s, ML, y, CW, h, fill=PAPER if i % 2 == 0 else WHITE)
        # Gold marks the block that ends the practice; a special day has its own
        # timeline with a different number of rows, so index 3 is not always it.
        d.card(s, ML, y, 0.10, h, fill=DKGOLD if i == len(rows) - 1 else NAVY,
               line=None, radius=False)
        b, tf = d.text(s, ML + 0.28, y + (h - 0.30) / 2, 2.0, 0.34)
        tf.margin_left = 0
        _para(tf, t, 16 if h < 0.95 else 17, NAVY, bold=True, font=MONO, first=True,
              space_after=0)
        b, tf = d.text(s, ML + 2.45, y + 0.06, 9.4, h - 0.12)
        tf.margin_left = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, what, 15, INK, bold=True, first=True, space_after=2)
        _para(tf, who, 11.5, MUTED, space_after=0, line_spacing=0.95)
        y += h + 0.12
    if note:
        d.note_card(s, ML, BOT - 0.74, CW, 0.74, "Today", note, size=12.5)
    return s


# ---------------------------------------------------------------- accountability
def accountability_slide(d, extras=None, first_practice=False):
    s = d._new(title="Accountability & Reports")
    d.eyebrow(s, ML, TOP, 10.5,
              "1630-1635  |  Section LDRs take the roll by name and report to the XO"
              if first_practice else
              "1630-1635  |  SSH to BFE-Server on arrival  |  Section LDRs confirm to the XO")
    y = TOP + 0.34
    cw = (CW - 3 * 0.22) / 4
    x = ML
    for key, num, name, lead, path, level in SECTION_META:
        col = SECTION_COLORS[key]
        d.card(s, x, y, cw, 1.62, fill=WHITE)
        d.band(s, x, y, cw, 0.44, f"TEAM {num}  -  {name.upper()}", fill=col, size=11.5)
        b, tf = d.text(s, x + 0.02, y + 0.50, cw - 0.04, 1.05)
        _para(tf, lead, 15, INK, bold=True, first=True, space_after=2)
        _para(tf, "Section Leader", 10, MUTED, space_after=4)
        _para(tf, f"THM path: {path}", 10.5, NAVY, bold=True, space_after=0)
        x += cw + 0.22
    y += 1.85

    # One bottom element only. The note, when present, becomes a third line of the
    # dark strip rather than a separate card that can land on the agenda column.
    strip_h = 1.34 if extras else 0.92
    body_bot = BOT - strip_h - 0.18
    col_h = body_bot - y - 0.32

    if first_practice:
        left = ["Present and absent by name, on paper, handed to the XO",
                "Anyone without a ready team laptop or the team VM installed",
                "Who still needs a TryHackMe or Hack The Box account",
                "Who has not yet opened their roster pull request",
                "Anyone not yet in the team Discord"]
    else:
        left = ["Confirm the draft roster in c3t - absences and excusals by name",
                "Uniform and equipment status; a ready team laptop or team VM",
                "AAR submitted for any practice or competition since last week",
                "Section training plan submitted to XO - approved or denied",
                "Weekly award nomination forwarded to the XO"]
    d.eyebrow(s, ML, y, 8.0,
              "Section leader report - first practice" if first_practice
              else "Section leader report - confirm all five")
    d.bullets(s, ML, y + 0.32, 7.3, col_h, left, size=14, gap=10, middle=True)

    d.eyebrow(s, ML + 7.75, y, 4.4, "CIC agenda update")
    d.bullets(s, ML + 7.75, y + 0.32, 4.45, col_h,
              ["Changes to today's plan", "Upcoming competitions and deadlines",
               "Admin and announcements", "Questions to the XO"],
              size=14, gap=10, middle=True)

    # BFE-Server takes the roll; the Section Leader still owns the report.
    d.card(s, ML, BOT - strip_h, CW, strip_h, fill=CODEBG, line=None)
    b, tf = d.text(s, ML + 0.22, BOT - strip_h + 0.10, CW - 0.44, strip_h - 0.20)
    tf.margin_left = 0
    _para(tf, "TODAY THE ROLL IS TAKEN BY NAME" if first_practice
              else "YOUR LOGIN DRAFTS THE ROLL CALL",
          9.5, CODEAC, bold=True, first=True, space_after=4)
    p = tf.add_paragraph()
    p.space_after = Pt(6 if extras else 0)
    p.line_spacing = 0.95
    r = p.add_run()
    r.text = "no logins yet" if first_practice else "ssh you@172.31.1.2"
    r.font.size = Pt(12.5); r.font.name = MONO; r.font.bold = True
    r.font.color.rgb = CODEAC
    r2 = p.add_run()
    r2.text = ("   - nobody has a key on BFE-Server before today's PE.  Section LDRs "
               "take accountability by name and hand the XO a written list.  From 16SEP "
               "your SSH login is the draft roll."
               if first_practice else
               "   on arrival - that is the draft roster.  Section LDRs: "
               "c3t roster, then c3t roster confirm.  The record stays provisional "
               "until your Section Leader confirms it. Report demo users by name.")
    r2.font.size = Pt(12); r2.font.name = BODY; r2.font.color.rgb = CODEFG
    if extras:
        p2 = tf.add_paragraph()
        p2.space_before = Pt(0)
        p2.space_after = Pt(0)
        p2.line_spacing = 0.95
        r3 = p2.add_run()
        r3.text = "ALSO:  "
        r3.font.size = Pt(11); r3.font.bold = True; r3.font.name = BODY
        r3.font.color.rgb = RGBColor(0xE0, 0x8A, 0x8A)
        r4 = p2.add_run()
        r4.text = extras
        r4.font.size = Pt(12); r4.font.name = BODY; r4.font.color.rgb = CODEFG
    return s


# ---------------------------------------------------------------- objectives
def objectives_slide(d, topic, tagline, objectives, key_terms):
    s = d._new(title="Objectives & Vocabulary")
    d.note_card(s, ML, TOP, CW, 0.80, "Why this matters", tagline, size=14)

    y = TOP + 0.98
    d.eyebrow(s, ML, y, 6.0, "By the end of today you can")
    goals = d.bullets(s, ML, y + 0.32, 6.05, BOT - y - 0.32, objectives, size=15.5, gap=16,
                      marker=False, numbered=True, middle=True)
    d.reveal(s, goals, by_paragraph=True)

    d.eyebrow(s, ML + 6.40, y, 5.9, "Key terms")
    yy = y + 0.34
    step = (BOT - yy) / max(len(key_terms), 1)
    ch = step - 0.06
    for term, definition in key_terms:
        d.card(s, ML + 6.40, yy, 5.83, ch, fill=WHITE)
        b, tf = d.text(s, ML + 6.46, yy + 0.04, 5.72, ch - 0.08)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.space_after = Pt(0)
        p.line_spacing = 0.95
        r = p.add_run(); r.text = term + "   "
        r.font.size = Pt(13); r.font.bold = True; r.font.name = BODY
        r.font.color.rgb = NAVY
        r2 = p.add_run(); r2.text = definition
        r2.font.size = Pt(11.5); r2.font.name = BODY; r2.font.color.rgb = MUTED
        yy += step
    return s


# ---------------------------------------------------------------- concept
def concept_slide(d, c, idx, total, label="Main lesson"):
    s = d._new(title=c["title"])
    d.eyebrow(s, ML, TOP, 7.0, f"{label}  |  {idx} of {total}")

    code = c.get("code")
    has_callout = "callout" in c and c["callout"]
    bottom_h = 1.06
    body_top = TOP + 0.34
    body_h = BOT - bottom_h - 0.16 - body_top

    if code:
        points = d.bullets(s, ML, body_top, 7.05, body_h, c["bullets"], size=16, gap=15,
                           middle=True)
        d.reveal(s, points, by_paragraph=True)
        _, ch = code_fit(4.88, code, 12.5, "Terminal", body_h)
        cy = body_top + max(0.0, (body_h - ch) / 2)
        terminal, _ = d.codeblock(s, ML + 7.35, cy, 4.88, code, size=12.5, title="Terminal",
                                  max_h=body_h)
        d.reveal(s, terminal)
    else:
        points = d.bullets(s, ML, body_top, CW, body_h, c["bullets"], size=18, gap=20,
                           middle=True)
        d.reveal(s, points, by_paragraph=True)

    ytop = BOT - bottom_h
    if has_callout:
        w = (CW - 0.22) / 2
        deeper = d.note_card(s, ML, ytop, w, bottom_h, "Going deeper", c["depth"], size=11.5)
        caution = d.note_card(s, ML + w + 0.22, ytop, w, bottom_h, "Watch out", c["callout"],
                              accent=RGBColor(0x9B, 0x1B, 0x1B),
                              fill=RGBColor(0xFA, 0xF0, 0xEF),
                              size=11.5)
        d.reveal(s, deeper, caution)
    else:
        deeper = d.note_card(s, ML, ytop, CW, bottom_h,
                             "Going deeper - for the experienced end of the room",
                             c["depth"], size=12.5)
        d.reveal(s, deeper)
    d.notes(s, "Floor: make sure the newest cadets can restate the bullets. "
               "Ceiling: the 'going deeper' line is the payoff for cadets who already knew this.")
    return s


# ---------------------------------------------------------------- video
def video_slide(d, clip, idx, total, run_total):
    """A YouTube clip that plays in the slide, straight after the concept it illustrates.

    The frame plays inside PowerPoint, from the clip's start to its end, when the machine at
    the front has the internet. The link under it opens the same clip in a browser for every
    other case: no network, a viewer that cannot stream, or a deck opened from a phone.
    "Watch for" is given before the clip and the question after it, because a video a
    beginner watches without knowing what to look for is three minutes of nodding.
    """
    from lessondata import clip_seconds
    start, end = clip_seconds(clip["start"]), clip_seconds(clip["end"])
    span = end - start
    s = d._new(title=clip["title"])
    d.eyebrow(s, ML, TOP, CW, f"Video {idx} of {total}  |  {clip['channel']}  |  "
                              f"clip {clip['start']}-{clip['end']}, {span // 60}:{span % 60:02d}")
    vw = 8.15
    vh = vw * 9 / 16
    vy = TOP + 0.36
    d.online_video(s, ML, vy, vw, vh, clip["id"], start, end, clip["title"])
    d.link(s, ML, vy + vh + 0.10, vw, "Not playing?  Open the clip:  ",
           youtube_link(clip["id"], start))

    px = ML + vw + 0.28
    pw = CW - vw - 0.28
    ask_h = 1.42
    watch_h = vh - ask_h - 0.18
    d.card(s, px, vy, pw, watch_h, fill=WHITE)
    d.eyebrow(s, px + 0.18, vy + 0.14, pw - 0.36, "Watch for")
    d.bullets(s, px + 0.18, vy + 0.46, pw - 0.36, watch_h - 0.56, clip["watch_for"],
              size=14, gap=10)
    after = d.note_card(s, px, vy + watch_h + 0.18, pw, ask_h, "Ask the room after",
                        clip["ask"], size=13)
    d.reveal(s, after)
    d.notes(s, f"Clip runs {span // 60}:{span % 60:02d}, from {clip['start']} to {clip['end']}, "
               "and stops on its own. Click the frame to play it; it streams, so the "
               "presenting machine needs the internet. If it will not play, the link under it "
               f"opens the same clip in a browser. Read the 'Watch for' list out before you "
               f"press play. Tonight's clips run {run_total // 60}:{run_total % 60:02d} in all.")
    return s


# ---------------------------------------------------------------- demo
def demo_slide(d, demo):
    s = d._new(title="Live Demo")
    d.eyebrow(s, ML, TOP, 8.0, demo["title"])
    d.note_card(s, ML, TOP + 0.30, CW, 0.66, "Setup", demo["setup"], size=13)

    y = TOP + 1.10
    ns = len(demo["steps"])
    steps = d.bullets(s, ML, y, 6.55, BOT - y, demo["steps"],
                      size=15 if ns <= 5 else (14 if ns == 6 else 13),
                      gap=16 if ns <= 5 else (11 if ns == 6 else 8),
                      marker=False, numbered=True, middle=True)
    d.reveal(s, steps, by_paragraph=True)
    _, ch = code_fit(5.33, demo["code"], 12.5, "Follow along", BOT - y)
    d.codeblock(s, ML + 6.90, y + max(0.0, (BOT - y - ch) / 2), 5.33, demo["code"],
                size=12.5, title="Follow along", max_h=BOT - y)
    d.notes(s, "Run this live. Narrate what you are thinking, not just what you are typing. "
               "Pause after each step and ask a newer cadet to predict the next command.")
    return s


# ---------------------------------------------------------------- cheatsheet
def cheatsheet_slide(d, rows, pitfalls):
    s = d._new(title="Cheat Sheet & Pitfalls")
    d.eyebrow(s, ML, TOP, 6.0, "Commands worth memorising")
    half = (len(rows) + 1) // 2
    cols = [rows[:half], rows[half:]]
    pit_h = 1.90
    step = min(0.655, (BOT - pit_h - (TOP + 0.32)) / half)
    x = ML
    for col in cols:
        y = TOP + 0.32
        for cmd, desc in col:
            d.card(s, x, y, 5.95, step - 0.055, fill=WHITE)
            b, tf = d.text(s, x + 0.05, y + 0.03, 5.85, step - 0.115)
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.space_after = Pt(0)
            r = p.add_run(); r.text = cmd + "   "
            r.font.size = Pt(12); r.font.name = MONO; r.font.bold = True
            r.font.color.rgb = NAVY
            r2 = p.add_run(); r2.text = desc
            r2.font.size = Pt(11.5); r2.font.name = BODY; r2.font.color.rgb = MUTED
            y += step
        x += 6.28

    yb = TOP + 0.32 + half * step + 0.16
    d.eyebrow(s, ML, yb, 6.0, "Where cadets lose points", color=RGBColor(0x9B, 0x1B, 0x1B))
    traps = d.bullets(s, ML, yb + 0.30, CW, BOT - yb - 0.30, pitfalls, size=14, gap=10,
                      mcolor=RGBColor(0x9B, 0x1B, 0x1B), middle=True)
    d.reveal(s, traps, by_paragraph=True)
    return s


# ---------------------------------------------------------------- check
def check_slide(d, checks, resources):
    s = d._new(title="Check on Learning")
    d.eyebrow(s, ML, TOP, 7.0, "Cold call - answer before the section break")
    y = TOP + 0.32
    qstep = (BOT - y) / max(len(checks), 1)
    for i, (q, a) in enumerate(checks):
        card = d.card(s, ML, y, 7.35, qstep - 0.16, fill=WHITE)
        b, tf = d.text(s, ML + 0.05, y + 0.10, 7.25, qstep - 0.30)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, f"Q{i+1}", 10, DKGOLD, bold=True, first=True, space_after=4)
        _para(tf, q, 15, INK, space_after=0, line_spacing=0.95)
        d.reveal(s, card, b)
        y += qstep

    d.eyebrow(s, ML + 7.70, TOP, 4.6, "Take it further")
    yy = TOP + 0.32
    rstep = min(1.05, (BOT - yy) / max(len(resources), 1))
    for name, url in resources:
        d.card(s, ML + 7.70, yy, 4.53, rstep - 0.08, fill=PAPER)
        b, tf = d.text(s, ML + 7.75, yy + 0.06, 4.43, rstep - 0.20)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, name, 12.5, NAVY, bold=True, first=True, space_after=3,
              line_spacing=0.92)
        _para(tf, url, 10, MUTED, font=MONO, space_after=0, line_spacing=0.92)
        yy += rstep
    d.notes(s, "ANSWERS:\n" + "\n".join(f"Q{i+1}: {a}" for i, (q, a) in enumerate(checks)))
    return s


# ---------------------------------------------------------------- breakout board
def breakout_board(d, htb_row, note=None):
    s = d._new(title="Section Training - Breakout")
    d.eyebrow(s, ML, TOP, 9.0,
              "1715-1820  |  Section LDRs take their own section - level-matched training, then the practical exercise")
    y = TOP + 0.34
    cw = (CW - 3 * 0.20) / 4
    x = ML
    for key, num, name, lead, path, level in SECTION_META:
        col = SECTION_COLORS[key]
        mach, cat, diff, ai = htb_row[key]
        d.card(s, x, y, cw, 2.88, fill=WHITE)
        d.band(s, x, y, cw, 0.48, f"TEAM {num}  -  {name.upper()}", fill=col, size=12)
        b, tf = d.text(s, x + 0.03, y + 0.54, cw - 0.06, 2.26)
        _para(tf, lead, 15, INK, bold=True, first=True, space_after=1)
        _para(tf, level, 10.5, MUTED, italic=True, space_after=8)
        _para(tf, "THM PATH", 9, DKGOLD, bold=True, space_after=2)
        _para(tf, path, 12, NAVY, bold=True, space_after=8)
        _para(tf, "HTB MACHINE", 9, DKGOLD, bold=True, space_after=2)
        _para(tf, mach, 11.5 if len(mach) < 34 else 9.5, INK, bold=True,
              space_after=2, line_spacing=0.92)
        _para(tf, cat, 10, MUTED, space_after=6, line_spacing=0.92)
        _para(tf, f"{diff}   |   AI: {ai}", 10.5,
              RGBColor(0x9B, 0x1B, 0x1B) if ai == "No" else NAVY, bold=True, space_after=0)
        x += cw + 0.20
    d.note_card(s, ML, y + 3.04, CW, min(1.30, BOT - (y + 3.04)), "Standard",
                (note or "The XO must approve each Section Leader's plan before 1715.") +
                " One ladder: Red, Grey, Gold, Black. Each level includes the lower minimums. "
                "Everyone trains every discipline. THM paths are assignment labels.", size=14)
    return s


def section_slide(d, key, drills, htb_row, topic, plan=None, date=None):
    meta = {m[0]: m for m in SECTION_META}[key]
    _, num, name, lead, path, level = meta
    col = SECTION_COLORS[key]
    s = d._new(title=f"Section Training - {name}")
    d.band(s, ML, TOP, CW, 0.62,
           f"TEAM {num}  -  {name.upper()}      SL: {lead}      {level}      THM: {path}",
           fill=col, size=13.5)
    y = TOP + 0.80
    focus = (plan or {}).get("focus")
    d.eyebrow(s, ML, y, 9.5,
              f"Section drills - {focus}" if focus else f"Section drills - {topic}")
    d.eyebrow(s, ML + 8.55, y, 3.7,
              "SUBMITTED PLAN" if plan else "DEFAULT - NOT YET SUBMITTED",
              color=DKGOLD if plan else RGBColor(0x9B, 0x1B, 0x1B), size=9)
    yy = y + 0.32
    for i, dr in enumerate(drills):
        d.card(s, ML, yy, 8.25, 1.26, fill=WHITE)
        d.card(s, ML, yy, 0.09, 1.26, fill=col, line=None, radius=False)
        b, tf = d.text(s, ML + 0.24, yy + 0.16, 7.95, 1.00)
        tf.margin_left = 0
        _para(tf, f"DRILL {i+1}", 9.5, DKGOLD, bold=True, first=True, space_after=4)
        _para(tf, dr, 15, INK, space_after=0, line_spacing=0.95)
        yy += 1.38

    # The board id is the only way a cadet reaches these three drills on the range, so it
    # belongs on the projector rather than in a message the Section Leader has to relay.
    if date and plan and plan.get("range"):
        b, tf = d.text(s, ML, yy - 0.08, 8.25, 0.24)
        tf.margin_left = tf.margin_top = 0
        _para(tf, f"ON THE RANGE:   c3t --exercise section-{date}-{key} tasks",
              11, DKGOLD, bold=True, first=True, space_after=0)

    mach, cat, diff, ai = htb_row[key]
    d.card(s, ML + 8.55, y + 0.32, 3.68, 2.02, fill=PAPER)
    b, tf = d.text(s, ML + 8.62, y + 0.44, 3.54, 1.82)
    _para(tf, "THIS WINDOW'S HTB", 9, DKGOLD, bold=True, first=True, space_after=4)
    _para(tf, mach, 13 if len(mach) < 30 else 10.5, INK, bold=True, space_after=4,
          line_spacing=0.92)
    _para(tf, cat, 10.5, MUTED, space_after=5, line_spacing=0.92)
    _para(tf, f"{diff}   |   AI allowed: {ai}", 11,
          RGBColor(0x9B, 0x1B, 0x1B) if ai == "No" else NAVY, bold=True, space_after=0)

    d.note_card(s, ML + 8.55, y + 2.50, 3.68, 1.92, "Section leader",
                (plan.get("notes") if plan and plan.get("notes") else
                 "Own the whole 35 minutes. Everyone works, nobody watches. "
                 "Note who is ahead and who is behind - that feeds your weekly "
                 "nomination and the reassessment."), size=11.5)
    return s


# ---------------------------------------------------------------- PE
def pe_slide(d, pe, range_strip=None):
    s = d._new(title="Practical Exercise")
    d.eyebrow(s, ML, TOP, 10.5,
              "Inside the 1715-1820 section block  |  Mandatory  |  Conditional release from 1750 once signed off")
    d.note_card(s, ML, TOP + 0.30, CW, 0.82, pe["title"], pe["scenario"], size=13)

    y = TOP + 1.24
    d.eyebrow(s, ML, y, 7.0, "Tasks - in order, easiest first")
    yy = y + 0.30
    tstep = min(0.72, (BOT - yy) / max(len(pe["tasks"]), 1))
    for i, t in enumerate(pe["tasks"]):
        d.card(s, ML, yy, 7.55, tstep - 0.07, fill=WHITE)
        b, tf = d.text(s, ML + 0.06, yy + 0.03, 7.45, tstep - 0.13)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.space_after = Pt(0)
        p.line_spacing = 0.92
        _hang(p, 0.36)
        r = p.add_run(); r.text = f"{i+1}    "
        r.font.size = Pt(12); r.font.bold = True; r.font.name = MONO
        r.font.color.rgb = DKGOLD
        r2 = p.add_run(); r2.text = t
        r2.font.size = Pt(12); r2.font.name = BODY; r2.font.color.rgb = INK
        yy += tstep

    rh = (BOT - 1.02 - (y + 0.30) - 0.16) / 2
    d.note_card(s, ML + 7.85, y + 0.30, 4.38, rh, "Show your section leader",
                pe["deliverable"], size=12)
    d.note_card(s, ML + 7.85, y + 0.30 + rh + 0.16, 4.38, rh, "Finished early",
                pe["stretch"], accent=NAVY,
                fill=RGBColor(0xEE, 0xF2, 0xF7),
                size=12)
    d.card(s, ML + 7.85, BOT - 0.94, 4.38, 0.94, fill=NAVY, line=None)
    b, tf = d.text(s, ML + 7.94, BOT - 0.86, 4.20, 0.78)
    tf.margin_left = 0
    _para(tf, "ON BFE-SERVER", 9, RGBColor(0xC9, 0xB4, 0x7E), bold=True, first=True,
          space_after=3)
    cmd, sub = range_strip or ("c3t start  >  c3t tasks  >  c3t submit",
                               "c3t notes, then see your SL - release from 1750")
    _para(tf, cmd, 11.5, WHITE, bold=True, font=MONO, space_after=3)
    _para(tf, sub, 11.5, WHITE, space_after=0)
    return s


# ---------------------------------------------------------------- HTB / THM board
def status_slide(d, window_label, htb_row, due_note):
    s = d._new(title="HTB & THM Status")
    d.eyebrow(s, ML, TOP, 9.0, f"Asynchronous requirement  |  Window {window_label}")
    y = TOP + 0.34
    cw = (CW - 3 * 0.20) / 4
    x = ML
    for key, num, name, lead, path, level in SECTION_META:
        col = SECTION_COLORS[key]
        mach, cat, diff, ai = htb_row[key]
        d.card(s, x, y, cw, 2.06, fill=WHITE)
        d.band(s, x, y, cw, 0.44, f"{name.upper()}  -  TEAM {num}", fill=col, size=11.5)
        b, tf = d.text(s, x + 0.03, y + 0.50, cw - 0.06, 1.52)
        _para(tf, mach, 12.5 if len(mach) < 30 else 9.5, INK, bold=True, first=True,
              space_after=3, line_spacing=0.92)
        _para(tf, cat, 10, MUTED, space_after=6, line_spacing=0.92)
        _para(tf, f"Difficulty: {diff}", 10.5, INK, space_after=3)
        _para(tf, f"AI allowed: {ai}", 11,
              RGBColor(0x9B, 0x1B, 0x1B) if ai == "No" else NAVY, bold=True, space_after=6)
        _para(tf, f"THM: {path}", 10.5, NAVY, bold=True, space_after=0)
        x += cw + 0.20

    y += 2.28
    d.eyebrow(s, ML, y, 7.0, "The rules")
    d.bullets(s, ML, y + 0.30, 7.35, 2.0,
              ["Individual work. Your Section LDR checks completion and reviews your notes.",
               "AI-allowed weeks alternate: harder box with AI, then easier box without.",
               "On a no-AI box, no AI at all - that is the point of the rep.",
               "Keep a short writeup for every box. It is your CPTC/NCL revision material."],
              size=14, gap=13, middle=True)
    d.note_card(s, ML + 7.70, y + 0.32, 4.53, min(1.80, BOT - y - 0.32), "Due",
                due_note, size=13.5)
    return s


# ---------------------------------------------------------------- awards
def awards_slide(d, weekly, monthly, semester):
    s = d._new(title="Awards & Recognition")
    tags = [t for t, on in [("week", weekly), ("month", monthly),
                            ("semester", semester)] if on]
    if len(tags) == 1:
        label = tags[0]
    elif len(tags) == 2:
        label = tags[0] + " and " + tags[1]
    else:
        label = ", ".join(tags[:-1]) + " and " + tags[-1]
    d.eyebrow(s, ML, TOP, 11.0, "This is the final practice of the " + label)
    y = TOP + 0.34
    cards = []
    if weekly:
        cards.append((
            "Goldie the Dog", "WEEKLY",
            "Ownership of the team mascot for the coming week.",
            "Highest technical and physical excellence this week, as determined by the "
            "Section LDRs and the XO. Nominations are due from Section LDRs before release.",
            GOLD))
    if monthly:
        cards.append((
            "C3T Cyber Excellence Coin", "MONTHLY",
            "Presented by the XO and CIC.",
            "Highest technical and physical excellence, plus the most contribution to the "
            "betterment of the team - above and beyond expected commitment. Not awarded if "
            "the XO and CIC cannot agree on an individual.",
            NAVY))
    if semester:
        cards.append((
            "Semester Superlatives", "SEMESTER",
            "One for every cadet on the team.",
            "Nominated by the team. Read out at the final practice of the semester.",
            RGBColor(0x9B, 0x1B, 0x1B)))

    nc = len(cards)
    avail = BOT - y
    h = min((avail - 0.20 * (nc - 1)) / nc, 2.60 if nc == 1 else 2.05)
    nsz, bsz = (24, 14) if nc == 1 else ((21, 13) if nc == 2 else (19, 12))
    used = h * nc + 0.20 * (nc - 1)
    for name, cadence, sub, body, col in cards:
        d.card(s, ML, y, CW, h, fill=WHITE)
        d.card(s, ML, y, 0.11, h, fill=col, line=None, radius=False)
        b, tf = d.text(s, ML + 0.28, y + 0.12, 11.7, h - 0.24)
        tf.margin_left = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, cadence, 9.5, DKGOLD, bold=True, first=True, space_after=3)
        _para(tf, name, nsz, NAVY, bold=True, space_after=5)
        _para(tf, sub, bsz, INK, bold=True, space_after=6)
        _para(tf, body, bsz, MUTED, space_after=0, line_spacing=0.98)
        y += h + 0.20

    # Fill any remaining space with the standing award cycle, so the slide reads complete.
    rest = BOT - y
    if rest > 1.10:
        d.card(s, ML, y, CW, rest, fill=PAPER)
        b, tf = d.text(s, ML + 0.28, y + 0.10, 11.7, rest - 0.20)
        tf.margin_left = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        _para(tf, "THE STANDING AWARD CYCLE", 9.5, DKGOLD, bold=True, first=True,
              space_after=6)
        for line in [
            "Weekly - Goldie the dog, to the highest technical and physical excellence. "
            "Section LDRs nominate to the XO before release.",
            "Monthly - the C3T Cyber Excellence Coin, decided by the XO and CIC. Withheld "
            "if they cannot agree on an individual.",
            "Semesterly - superlatives for every cadet, nominated by the team at the final "
            "practice of the semester.",
        ]:
            p2 = tf.add_paragraph()
            p2.space_before = Pt(0)
            p2.space_after = Pt(7)
            p2.line_spacing = 0.95
            _hang(p2, 0.20)
            r0 = p2.add_run(); r0.text = "-  "
            r0.font.size = Pt(13); r0.font.bold = True; r0.font.name = BODY
            r0.font.color.rgb = DKGOLD
            r1 = p2.add_run(); r1.text = line
            r1.font.size = Pt(13); r1.font.name = BODY; r1.font.color.rgb = INK
    return s


# ---------------------------------------------------------------- closeout
def closeout_slide(d, items, next_line, extra_label=None, extra=None):
    s = d._new(title="Closeout")
    d.eyebrow(s, ML, TOP, 7.0, "Before you are released")
    d.bullets(s, ML, TOP + 0.32, 7.5, BOT - 0.80 - TOP - 0.32, items, size=16,
              gap=18, middle=True)
    d.card(s, ML + 7.85, TOP, 4.38, 0.02, fill=LINE, line=None, radius=False)
    d.eyebrow(s, ML + 7.85, TOP, 4.4, "Next practice")
    b, tf = d.text(s, ML + 7.85, TOP + 0.32, 4.4, 1.4)
    tf.margin_left = 0
    _para(tf, next_line, 15, NAVY, bold=True, first=True, space_after=0, line_spacing=0.95)
    if extra:
        d.note_card(s, ML + 7.85, TOP + 1.62, 4.38,
                    min(1.95, BOT - 0.80 - TOP - 1.62),
                    extra_label or "Reminder", extra, size=13.5)
    d.card(s, ML, BOT - 0.62, CW, 0.62, fill=NAVY, line=None)
    b, tf = d.text(s, ML + 0.20, BOT - 0.54, CW - 0.4, 0.5)
    _para(tf, "Conditional release from 1750   |   AARs to the XO   |   Next section plan to the XO",
          13, WHITE, bold=True, first=True, space_after=0)
    return s


# ---------------------------------------------------------------- equipment
def equipment_slide(d):
    """Either supported client is sufficient for the range."""
    s = d._new(title="Equipment - Ready to Connect")
    d.eyebrow(s, ML, TOP, 10.0, "Non-negotiable for every practice from today forward")

    RED = RGBColor(0x9B, 0x1B, 0x1B)
    d.band(s, ML, TOP + 0.32, CW, 0.78,
           "YOU NEED A MACHINE THAT CAN RUN THE TOOLS - EVERY PRACTICE",
           fill=RED, size=19)

    y = TOP + 1.30
    w = (CW - 0.26) / 2
    for x, label, name, lines in [
        (ML, "OPTION A", "Cadet laptop + team VM", [
            "Install the team VM from the Teams page - a Debian build with EECSNet wired in",
            "The VM only reaches the internet with the VPN up, and keeps C3T work off your host",
            "One machine to carry: schoolwork on the host, C3T work in the VM",
        ]),
        (ML + w + 0.26, "OPTION B", "Your team laptop", [
            "Kali with every competition tool: Burp, Wireshark, Ghidra, hashcat, Docker",
            "Where the HTB VPN, TryHackMe work and every practical exercise happens",
            "Bring it charged, updated, and with the tools from last lesson still installed",
        ]),
    ]:
        d.card(s, x, y, w, 2.62, fill=WHITE)
        d.card(s, x, y, 0.10, 2.62, fill=NAVY, line=None, radius=False)
        b, tf = d.text(s, x + 0.28, y + 0.14, w - 0.44, 2.34)
        tf.margin_left = 0
        _para(tf, label, 9.5, DKGOLD, bold=True, first=True, space_after=3)
        _para(tf, name, 20, NAVY, bold=True, space_after=9)
        for ln in lines:
            p = tf.add_paragraph()
            p.space_before = Pt(0)
            p.space_after = Pt(8)
            p.line_spacing = 0.95
            _hang(p, 0.20)
            r0 = p.add_run(); r0.text = "-  "
            r0.font.size = Pt(13); r0.font.bold = True
            r0.font.name = BODY; r0.font.color.rgb = DKGOLD
            r1 = p.add_run(); r1.text = ln
            r1.font.size = Pt(13); r1.font.name = BODY; r1.font.color.rgb = INK

    d.note_card(s, ML, y + 2.78, CW, BOT - (y + 2.78), "Why this is not negotiable",
                "Either option works. What does not work is arriving with a machine that cannot run "
                "the tools - you spend the practical exercise watching somebody else's screen. No "
                "laptop means you are running back to your room to get it. Section Leaders report "
                "missing equipment to the XO at 1630 with everything else.",
                accent=RED, fill=RGBColor(0xFA, 0xF0, 0xEF), size=13.5)
    d.notes(s, "Say this out loud and do not rush it. The single biggest recurring problem is "
               "cadets arriving without a machine that can run the tools and losing the whole "
               "practical exercise block. Point anyone on Option A at the Teams page tonight.")
    return s


# ---------------------------------------------------------------- diagram
def diagram_slide(d, dg):
    """A picture of the mechanism. kind: flow (chain) | stack (layers) | split (two paths)."""
    s = d._new(title=dg["title"])
    d.eyebrow(s, ML, TOP, 9.0, dg.get("eyebrow", "How it actually works"))

    kind = dg.get("kind", "flow")
    nodes = dg["nodes"]
    edges = dg.get("edges", [])
    notes = dg.get("notes", [])

    notes_h = (0.30 + len(notes) * 0.38) if notes else 0.0
    cap_h = 0.46 if dg.get("caption") else 0.0
    art_top = TOP + 0.40
    art_bot = BOT - (notes_h + 0.22 if notes else 0.0) - cap_h
    art_h = art_bot - art_top

    if kind == "stack":
        n = len(nodes)
        bh = min(0.86, (art_h - (n - 1) * 0.14) / n)
        w = 7.4
        x = ML + (CW - w) / 2
        y = art_top + max(0.0, (art_h - (bh * n + 0.14 * (n - 1))) / 2)
        layers = []
        for i, label in enumerate(reversed(nodes)):
            shade = [NAVY, RGBColor(0x1F, 0x3E, 0x63), RGBColor(0x35, 0x55, 0x7A),
                     RGBColor(0x4C, 0x6C, 0x91), RGBColor(0x63, 0x83, 0xA8),
                     RGBColor(0x7A, 0x9A, 0xBF)][min(i, 5)]
            layers.append(d.band(s, x, y, w, bh, label, fill=shade, size=15))
            y += bh + 0.14
        for layer in reversed(layers):
            d.reveal(s, layer)
    else:
        n = len(nodes)
        gap = 0.70
        bw = (CW - gap * (n - 1)) / n
        bh = min(1.30, art_h * 0.62)
        y = art_top + (art_h - bh) / 2
        x = ML
        hop = []
        for i, label in enumerate(nodes):
            fill = NAVY if i in (0, n - 1) else WHITE
            txt = WHITE if i in (0, n - 1) else INK
            shp = d.card(s, x, y, bw, bh, fill=fill,
                         line=None if i in (0, n - 1) else LINE)
            # The first box is the starting point and stays up; every later one arrives with
            # the arrow and label that lead to it, so the chain builds one hop per click.
            if i:
                d.reveal(s, *hop, shp)
            hop = []
            tf = shp.text_frame
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.margin_left = tf.margin_right = Inches(0.08)
            _para(tf, label, fit_size(label, bw - 0.22,
                                      15 if len(label) < 18 else 13, 9.5, bold=True),
                  txt, bold=True, first=True, space_after=0, align=PP_ALIGN.CENTER,
                  line_spacing=0.95)
            if i < n - 1:
                ax = x + bw
                shaft = d.card(s, ax + 0.10, y + bh / 2 - 0.02, gap - 0.20, 0.045,
                               fill=DKGOLD, line=None, radius=False)
                head = s.shapes.add_shape(MSO_SHAPE.ISOSCELES_TRIANGLE,
                                          Inches(ax + gap - 0.22), Inches(y + bh / 2 - 0.10),
                                          Inches(0.16), Inches(0.20))
                head.rotation = 90
                head.fill.solid(); head.fill.fore_color.rgb = DKGOLD
                head.line.fill.background(); head.shadow.inherit = False
                hop = [shaft, head]
                if i < len(edges):
                    # Wider than the gap and centred on it. The label sits above the row, so
                    # the extra width is empty slide, and a word like DuplicateTokenEx stays
                    # one word instead of breaking across lines.
                    b, tf2 = d.text(s, ax - 0.32, y - 0.44, gap + 0.64, 0.38)
                    tf2.margin_left = tf2.margin_right = 0
                    _para(tf2, edges[i], fit_size(edges[i], gap + 0.48, 11, 7.5, mono=True),
                          DKGOLD, bold=True, first=True,
                          space_after=0, align=PP_ALIGN.CENTER, font=MONO)
                    hop.append(b)
            x += bw + gap

    if dg.get("caption"):
        b, tf = d.text(s, ML, art_bot + 0.04, CW, 0.40)
        tf.margin_left = 0
        _para(tf, dg["caption"], 12.5, MUTED, italic=True, first=True,
              space_after=0, align=PP_ALIGN.CENTER)
        d.reveal(s, b)

    if notes:
        points = d.bullets(s, ML, BOT - notes_h, CW, notes_h, notes, size=13.5, gap=8)
        d.reveal(s, points, by_paragraph=True)
    return s
