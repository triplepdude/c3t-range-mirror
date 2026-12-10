"""SELECT-only reporting shared by the API and the isolated web process."""
from datetime import timedelta
import os
from statistics import median

from fastapi import HTTPException
from .common import SECTIONS, can_view, get_cadet, is_admin, is_staff, local_date, now, parse_time, required

# A team practice is what a night is; the four section Drill Boards are instruments inside
# it. Numbering only the practices keeps a number stable for the season: a board appearing
# on its own date would otherwise renumber every night after it, and a cadet who wrote 7 on
# their hand would be pointed at something else the following week.
NUMBERED = ("SELECT id,date FROM practices WHERE definition IS NULL"
            " OR definition->>'origin' IS DISTINCT FROM 'section-plan' ORDER BY date,id")


def numbers(conn):
    """{id: number} and {number: id} for every team practice, oldest first."""
    rows = conn.execute(NUMBERED).fetchall()
    return {row['id']: index for index, row in enumerate(rows, 1)}


def resolve(conn, value, actor=None):
    """Turn what somebody typed after --exercise into an exercise id.

    Three spellings, because 2026-09-21-linux-cli-networking is not something anybody types
    twice. A number is the practice's place in the season. The word `board` is the caller's
    own section's board for today, which is the only board they ever want. Anything else is
    taken literally, so every id that worked before still works.
    """
    if value is None:
        return None
    value = str(value).strip()
    if value in ('board', 'drills', 'mine'):
        if not actor:
            raise HTTPException(404, 'Name a board with --exercise section-<date>-<section>.')
        row = conn.execute("SELECT id FROM practices WHERE date=%s"
                           " AND definition->>'origin'='section-plan' AND definition->>'section'=%s",
                           (local_date(), actor['section'])).fetchone()
        if not row:
            raise HTTPException(404, f"No {actor['section']} Drill Board today. "
                                     + pick_one(conn))
        return row['id']
    if value.isdigit():
        rows = conn.execute(NUMBERED).fetchall()
        index = int(value)
        if not 1 <= index <= len(rows):
            raise HTTPException(404, f'There is no exercise {index}. ' + pick_one(conn))
        return rows[index - 1]['id']
    return value


def pick_one(conn, asked=None):
    """What to name with --exercise, said out loud.

    "Select one with --exercise ID" and then no list is a dead end: the cadet is told to
    supply an id and given no way to learn one, and on a night that is not a practice night
    that is every command they have. So the refusal carries the ids that would work.
    """
    open_now = conn.execute(
        "SELECT id FROM practices WHERE definition IS NOT NULL"
        " AND (definition->>'opens')::timestamptz<=now()"
        " AND (definition->>'closes')::timestamptz>now() ORDER BY date DESC, id").fetchall()
    if open_now:
        return ('Open now: ' + ', '.join(r['id'] for r in open_now)
                + '. Name one with --exercise before the command, or `c3t exercises` for all of them.')
    soon = conn.execute('SELECT id,date FROM practices WHERE date>=%s ORDER BY date, id LIMIT 3',
                        (local_date(),)).fetchall()
    unknown = f"There is no exercise called {asked}. " if asked else ''
    if soon:
        return (unknown + 'Nothing is open. Next: '
                + ', '.join(f"{r['id']} on {r['date']}" for r in soon)
                + '. `c3t exercises` lists every one, and `c3t htb` and `c3t async` work tonight.')
    return unknown + 'Nothing is scheduled. `c3t exercises` lists what exists.'


def practice(conn, exercise_id=None, require_open=False, actor=None):
    exercise_id = resolve(conn, exercise_id, actor)
    if exercise_id:
        row = conn.execute('SELECT * FROM practices WHERE id=%s', (exercise_id,)).fetchone()
    else:
        # A section Drill Board is reachable only by naming it with --exercise. Its window
        # is inside the night's, so without the first ORDER BY term a bare `c3t status` at
        # 1720 would answer about whichever board sorted last. The team practice is what
        # the night is; the boards are four instruments inside it.
        row = conn.execute("SELECT * FROM practices WHERE date=%s ORDER BY (definition->>'origin' IS DISTINCT FROM 'section-plan') DESC, window_start DESC, id LIMIT 1", (local_date(),)).fetchone()
        if not row:
            row = conn.execute("SELECT * FROM practices WHERE definition IS NOT NULL AND definition->>'origin' IS DISTINCT FROM 'section-plan' AND (definition->>'opens')::timestamptz<=now() AND (definition->>'closes')::timestamptz>now() ORDER BY date DESC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(404, 'No scheduled practice today. ' + pick_one(conn, exercise_id))
    if require_open:
        definition = row['definition']
        if not definition:
            raise HTTPException(409, 'This practice has no approved exercise deployed yet.')
        # parse_time, not fromisoformat: these values come back out of Postgres, and a
        # bare fromisoformat both rejects its offset format on 3.10 and would silently
        # accept a timestamp with no offset at all.
        opens, closes = parse_time(definition['opens']), parse_time(definition['closes'])
        if not opens <= now() < closes:
            # Say when, not just no.
            #
            # "The exercise is not open." is every cadet who tried during the main lesson,
            # told nothing about whether to come back in five minutes or next week. Across
            # the weeks every exercise opened at 1750 inside a 1620-1820 window, so this
            # sentence was the entire answer for 90 of every 110 minutes, and a cadet who
            # read it had no reason to run the command again that night - or any night.
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(os.getenv('C3T_TIMEZONE', 'America/New_York'))
            local = opens.astimezone(zone)
            if now() < opens:
                when = ('at ' + local.strftime('%H%M') if local.date() == local_date()
                        else local.strftime('on %a %d %b at %H%M'))
                raise HTTPException(409, f"This exercise opens {when}. Until then: "
                                         'c3t tasks to read what is coming, c3t drills for '
                                         "your section's board.")
            raise HTTPException(409, 'This exercise closed '
                                     + closes.astimezone(zone).strftime('on %a %d %b at %H%M')
                                     + '. c3t exercises lists what is open.')
    return row

def scoped_cadets(conn, actor, section=None):
    """The cadets on a roster the actor may see.

    Membership of a training roster, not merely permission to look. A coach carries a section
    so an enabled entry has a tier minimum, and can_view says yes to an admin looking at
    anybody, so the two together were putting the coaches into `c3t roster`, `c3t progress`
    and the after-action report as though they were cadets: three permanent zeroes in black
    section's numbers, three names to account for at 1635, three cadets reported as never
    having met a tier minimum they were never set.
    """
    if section and section not in SECTIONS:
        raise HTTPException(404, 'Unknown section')
    # Naming somebody else's section used to return an empty list rather than an answer: the
    # filter below is an intersection, so a black Section Leader asking for gold got nothing
    # and no reason why. A Section Leader never has to name a section at all - their own is
    # what they get - so the flag exists for the XO and the CIC looking across the team.
    if section and not is_admin(actor) and actor['section'] != section:
        raise HTTPException(403, f"You lead {actor['section']} section. Leave --section off "
                                 'and you get your own; it is there for the XO and the CIC.')
    cadets = conn.execute("SELECT * FROM cadets WHERE active AND NOT ('platform_owner'=ANY(roles))"
                          ' ORDER BY section,uid').fetchall()
    return [c for c in cadets if can_view(actor, c) and (not section or c['section'] == section)]

def task_grid(conn, p, cadet):
    tasks = conn.execute('SELECT * FROM tasks WHERE practice_id=%s ORDER BY task_id', (p['id'],)).fetchall()
    attempts = conn.execute('SELECT task_id,accepted,submitted_at,verifier_error,reviewed_by,score,artifact_hash FROM submissions WHERE practice_id=%s AND uid=%s ORDER BY submitted_at,id', (p['id'], cadet['uid'])).fetchall()
    by_id = {}
    for row in attempts:
        state = by_id.setdefault(row['task_id'],{'complete':False,'completed_at':None,'verifier_error':False,'score':None,'awaiting':False})
        state['verifier_error'] = row['verifier_error']
        # Handed in and nobody has looked at it yet. A manual task is accepted only by a
        # staff sign-off, so the upload itself is stored accepted=false - which is the same
        # value a failed checker writes, and both rendered as "attempted". A cadet who did
        # the work and a cadet whose script was rejected looked identical, and the one piece
        # of real work anybody has handed in sat unreviewed for twenty days.
        state['awaiting'] = bool(row['artifact_hash']) and not row['accepted'] \
            and not row['reviewed_by'] and not row['verifier_error']
        # The latest hand-written score is the one that stands, and a later decision that names
        # no score clears an earlier one - otherwise a Section Leader could not undo a partial
        # mark except by inventing another number.
        if row['reviewed_by']:
            state['score'] = row['score']
        if row['accepted']:
            state['complete'] = True
            state['completed_at'] = state['completed_at'] or row['submitted_at']
        elif row['reviewed_by']:
            # An explicit later staff rejection revokes acceptance; an ordinary
            # failed retry never erases earlier successful work.
            state['complete'],state['completed_at'] = False,None
    result = []
    for task in tasks:
        state = by_id.get(task['task_id'], {})
        result.append({'task_id': task['task_id'], 'tier': task['tier'], 'text': task['text'], 'verify': task['verify'],
                       'points': task['points'], 'required': required(task, cadet['section']),
                       # Whether there is a hint to take, never the hint: `c3t hint N` hands
                       # that over and records that it did.
                       'title': (task['definition'] or {}).get('title'),
                       'hint': bool((task['definition'] or {}).get('hint')),
                       'status': ('complete' if state.get('complete')
                                  else 'awaiting_review' if state.get('awaiting')
                                  else 'attempted' if state else 'not_started'),
                       # What the task is worth, and what they actually got. A hand-written
                       # score wins over both; without one a pass is worth full marks and
                       # anything else is worth nothing, exactly as before scoring existed.
                       'awarded': (state['score'] if state.get('score') is not None
                                   else task['points'] if state.get('complete') else 0),
                       'scored_by_hand': state.get('score') is not None,
                       'completed_at': state.get('completed_at'), 'verifier_error': state.get('verifier_error', False)})
    return result

def progress(conn, p, cadet):
    tasks = task_grid(conn, p, cadet)
    needed = [t for t in tasks if t['required']]
    start = conn.execute('SELECT min(started_at) started_at,count(*)-1 resets FROM instances WHERE practice_id=%s AND uid=%s', (p['id'],cadet['uid'])).fetchone()
    notes = conn.execute('SELECT body,submitted_at FROM notes WHERE practice_id=%s AND uid=%s', (p['id'],cadet['uid'])).fetchone()
    minimum = bool(needed) and all(t['status'] == 'complete' for t in needed)
    notes_required = (p['definition'] or {}).get('notes_required', False)
    minimum_at = max((t['completed_at'] for t in needed), default=None) if minimum else None
    first = min((t['completed_at'] for t in tasks if t['completed_at']), default=None)
    origin = start['started_at']
    return {'uid': cadet['uid'], 'full_name': cadet['full_name'], 'section': cadet['section'],
            'guest': 'guest' in cadet['roles'], 'demo': cadet['uid'] == 'demo', 'started_at': origin,
            'resets': max(0, start['resets']), 'tasks': tasks, 'complete': sum(t['status']=='complete' for t in tasks),
            'required_complete': sum(t['status']=='complete' for t in needed), 'required_total': len(needed),
            'tier_minimum': minimum, 'released': minimum and (bool(notes and notes['body'].strip()) or not notes_required),
            'notes_required': notes_required, 'notes_submitted': bool(notes),
            'first_task_seconds': max(0, (first-origin).total_seconds()) if first and origin else None,
            'tier_minimum_seconds': max(0, (minimum_at-origin).total_seconds()) if minimum_at and origin else None,
            'above_tier_complete': sum(t['status']=='complete' and not t['required'] for t in tasks)}

def roster(conn, p, actor, section=None):
    cadets = scoped_cadets(conn, actor, section)
    result = []
    for c in cadets:
        if c['uid'] == 'demo':
            continue
        evidence = conn.execute('SELECT min(seen_at) first_seen FROM attendance_events WHERE practice_id=%s AND uid=%s', (p['id'],c['uid'])).fetchone()
        confirmed = conn.execute('SELECT status,reason,confirmed_by,confirmed_at,evidence_default FROM attendance WHERE practice_id=%s AND uid=%s', (p['id'],c['uid'])).fetchone()
        result.append({'uid': c['uid'], 'name': c['full_name'], 'section': c['section'], 'guest': 'guest' in c['roles'],
                       'first_seen': evidence['first_seen'], 'draft': 'present' if evidence['first_seen'] else 'not_seen', 'confirmed': confirmed})
    return {'practice': p['id'], 'window_start': p['window_start'], 'window_end': p['window_end'], 'roster': result}

def async_rows(conn, actor, window_id=None):
    if window_id:
        window = conn.execute('SELECT * FROM htb_windows WHERE id=%s', (window_id,)).fetchone()
    else:
        window = conn.execute('SELECT * FROM htb_windows WHERE opens<=%s AND closes>=%s ORDER BY opens DESC LIMIT 1', (local_date(),local_date())).fetchone()
    if not window:
        return {'window': None, 'cadets': [], 'message': 'No asynchronous assignment window is active.'}
    # One query, not one per cadet: this is a handful of rows that never varies inside a
    # listing, and it is read for every person on the roster.
    exempt = {row['section']: row for row in
              conn.execute('SELECT section,reason FROM thm_exemptions').fetchall()}
    rows = []
    for c in scoped_cadets(conn, actor):
        if c['uid'] == 'demo':
            continue
        assignment = conn.execute('SELECT * FROM htb_assignments WHERE window_id=%s AND section=%s', (window['id'],c['section'])).fetchone()
        claim = conn.execute('SELECT * FROM htb_progress WHERE window_id=%s AND uid=%s', (window['id'],c['uid'])).fetchone()
        target = conn.execute('SELECT * FROM thm_targets WHERE window_id=%s AND section=%s', (window['id'],c['section'])).fetchone()
        path = target['path'] if target else {'black':'CPTC','gold':'WEBEX','grey':'FORENSICS','red':'NCL'}[c['section']]
        thm = conn.execute('SELECT * FROM thm_progress WHERE uid=%s AND path=%s ORDER BY reported_at DESC,id DESC LIMIT 1', (c['uid'],path)).fetchone()
        state = claim['state'] if claim else 'not_started'
        rows.append({'uid':c['uid'], 'section':c['section'], 'guest':'guest' in c['roles'], 'assignment':assignment,
                     'htb':claim or {'state':state}, 'source':'section_leader' if claim and claim['confirmed_by'] else 'self' if claim else 'none',
                     'thm':thm, 'thm_path':path, 'thm_target':target['percent'] if target else None,
                     # A section with no licences is not behind on TryHackMe; it was never
                     # given the chance to be. The progress row still travels if somebody on
                     # an exempt section did report one - an exemption is permission to skip
                     # it, not an instruction to throw away work that was actually done.
                     'thm_exempt':c['section'] in exempt,
                     'thm_exempt_reason':(exempt[c['section']]['reason']
                                          if c['section'] in exempt else None),
                     'days_left':(window['closes']-local_date()).days,
                     'stalled':state=='not_started' and 0<=(window['closes']-local_date()).days<4})
    return {'window':window, 'cadets':rows}

def report(conn, actor, day=None, week=False):
    from datetime import date
    end = date.fromisoformat(day) if day else local_date()
    begin = end-timedelta(days=6) if week else end
    # Drill Boards are not practice nights. Each night has one per section, and every board
    # carries the whole scoped roster, so counting them here produced five copies of a single
    # evening and reported every cadet as behind on the three other sections' drills, which
    # they are not allowed to be graded on. Same predicate as api.NOT_A_BOARD, inlined
    # because queries cannot import api without a cycle.
    practices = conn.execute("SELECT * FROM practices WHERE date BETWEEN %s AND %s"
                             " AND (definition IS NULL OR definition->>'origin' IS DISTINCT FROM 'section-plan')"
                             " ORDER BY date", (begin,end)).fetchall()
    nights, timings, first_timings, behind = [], [], [], []
    lines = [f'C3T AAR | {begin} through {end}', 'Training observations / sustain / improve: [Section Leader adds judgement]', '']
    for p in practices:
        cadets = [c for c in scoped_cadets(conn, actor) if c['joined']<=p['date']]
        # Historical section membership, rather than the latest roster, governs old reports.
        for c in cadets:
            historical = conn.execute('SELECT section FROM section_history WHERE uid=%s AND effective<=%s ORDER BY effective DESC,id DESC LIMIT 1', (c['uid'],p['window_end'])).fetchone()
            if historical:
                c['section'] = historical['section']
        grids = [progress(conn,p,c) for c in cadets if c['uid']!='demo']
        att = conn.execute('SELECT * FROM attendance WHERE practice_id=%s', (p['id'],)).fetchall()
        att_by = {a['uid']:a for a in att}
        lines.append(f"{p['date']} | {p['lesson']}")
        for g in grids:
            status = att_by.get(g['uid'],{}).get('status','UNCONFIRMED')
            line = f"  {g['uid']} ({g['section']}{', GUEST' if g['guest'] else ''}): {status}; {g['required_complete']}/{g['required_total']} tier tasks; "
            line += ', '.join(f"{t['task_id']}={t['status']}" for t in g['tasks'])
            lines.append(line)
            if g['guest']:
                continue
            if g['tier_minimum_seconds'] is not None:
                timings.append(g['tier_minimum_seconds'])
            if g['first_task_seconds'] is not None:
                first_timings.append(g['first_task_seconds'])
            if g['required_total'] and not g['released']:
                behind.append(f"{g['uid']} ({p['date']})")
        nights.append({'practice':p['id'], 'date':p['date'], 'cadets':grids, 'attendance':[a for a in att if any(g['uid']==a['uid'] for g in grids)]})
    lines += ['', 'Median time to first task: '+(f'{median(first_timings)/60:.1f} min' if first_timings else 'not yet available'),
              'Median time to tier minimum: '+(f'{median(timings)/60:.1f} min' if timings else 'not yet available'),
              'Behind / missing deliverable: '+(', '.join(behind) or 'none'), 'Guest records are separate and excluded from team timing.']
    return {'begin':begin,'end':end,'nights':nights,'behind':behind,'text':'\n'.join(lines)}

def platform_problems(brief):
    """How many things are wrong with the platform itself right now, from the staff brief.

    Platform items only - a failed unit, a stale backup, a full disk. The brief's other
    items are about people, and this number goes on a page nobody signs in to see.
    """
    return sum(1 for row in ((brief or {}).get('items') or [])
               if isinstance(row, dict) and row.get('kind') == 'platform' and row.get('urgency') == 'now')

def public_snapshot(conn):
    try:
        p = practice(conn)
    except HTTPException:
        p = None
    # This result is the sole unauthenticated dashboard data source. Never add rows
    # or attendance: group aggregates only, with demo and guests excluded.
    sections, everyone, counted = [], [], []
    for section in SECTIONS:
        # platform_owner alongside guest and demo: the projector's section counts are a
        # picture of the team, and a coach standing at the back is not one of black section's
        # five cadets.
        members = conn.execute("SELECT * FROM cadets WHERE active AND section=%s AND uid<>'demo'"
                               " AND NOT ('guest'=ANY(roles)) AND NOT ('platform_owner'=ANY(roles))",
                               (section,)).fetchall()
        grids = [progress(conn,p,c) for c in members] if p else []
        everyone += grids
        counted += [c['uid'] for c in members]
        sections.append({'section':section,'members':len(members),'started':sum(bool(g['started_at']) for g in grids),
                         'minimum':sum(g['tier_minimum'] for g in grids),'points':sum(t['awarded'] for g in grids for t in g['tasks']),
                         'solves':sum(t['status']=='complete' for g in grids for t in g['tasks'])})
    # Assessment mode suppresses public completion aggregates and standings.
    assessment = bool(p and p['definition'] and p['definition'].get('mode')=='assessment')
    if assessment:
        for section in sections:
            for key in ('started','minimum','points','solves'):
                section[key] = None
    # The lab, task by task: how many of the team have each one. Every cadet works the same
    # lab on a spring night, so this is where the room is - which task everybody has, and
    # which one the whole team is stuck on. Counts only, like everything else on this page:
    # no cadet's name, and a task's short title but never its text, because nobody signs in
    # to read it.
    board = []
    if p and p['definition'] and not assessment and everyone:
        # How many took the hint for each task. That is where the room is stuck, which is
        # what a lead walking it wants to know and what the lab told cadets it would show.
        hinted = {int(row['task']): row['took'] for row in conn.execute(
            "SELECT data->>'task' task, count(DISTINCT actor) took FROM audit_log"
            " WHERE action='hint.read' AND data->>'practice'=%s AND data->>'task' IS NOT NULL"
            ' AND actor=ANY(%s) GROUP BY 1', (p['id'], counted)).fetchall()}
        for index, task in enumerate(everyone[0]['tasks']):
            board.append({'task_id':task['task_id'],'tier':task['tier'],'points':task['points'],
                          'title':task.get('title'),
                          'solved':sum(g['tasks'][index]['status']=='complete' for g in everyone),
                          'hints':hinted.get(task['task_id'], 0),'of':len(everyone)})
    health = conn.execute("SELECT data,checked_at FROM health_state WHERE name='range'").fetchone()
    raw = health['data'] if health else {}
    # A count and nothing else. The brief's items name cadets and this page is the one
    # nobody signs in to see; "the platform has a problem" is safe to put on a projector,
    # and a room that can see it is a room in which somebody asks.
    brief = conn.execute("SELECT data FROM health_state WHERE name='brief'").fetchone()
    problems = platform_problems(brief['data'] if brief else None)
    window = conn.execute('SELECT * FROM htb_windows WHERE opens<=%s AND closes>=%s ORDER BY opens DESC LIMIT 1',(local_date(),local_date())).fetchone()
    asynchronous = []
    if window:
        for section in SECTIONS:
            members = conn.execute("SELECT c.uid,h.state,h.confirmed_by FROM cadets c LEFT JOIN htb_progress h ON h.uid=c.uid AND h.window_id=%s WHERE c.active AND c.section=%s AND c.uid<>'demo' AND NOT ('guest'=ANY(c.roles))",(window['id'],section)).fetchall()
            asynchronous.append({'section':section,'members':len(members),'complete':sum(c['state']=='complete' for c in members),
                                 'confirmed':sum(c['state']=='complete' and bool(c['confirmed_by']) for c in members)})
    timeline = []
    countdown = None
    if p:
        from zoneinfo import ZoneInfo
        import os
        instant = now().astimezone(ZoneInfo(os.getenv('C3T_TIMEZONE','America/New_York')))
        # What the night is decides what its blocks are. A lab night is one lab for the
        # whole team from the moment the brief ends; a session is its lead's to run.
        if p['kind']=='lab':
            blocks = [('1630','Accountability'),('1635','Lab brief'),('1645','The lab, one for everyone'),('1750','Conditional release'),('1820','End')]
        elif p['kind']=='session':
            blocks = [('1630','Accountability'),('1635',p['lesson']),('1820','End')]
        else:
            blocks = [('1630','Accountability'),('1635','Main lesson'),('1715',"Section Leader's time"),('1750','Conditional release'),('1820','End')]
        minute = instant.hour*60+instant.minute
        for i,(clock,label) in enumerate(blocks):
            starts = int(clock[:2])*60+int(clock[2:])
            ends = int(blocks[i+1][0][:2])*60+int(blocks[i+1][0][2:]) if i+1<len(blocks) else 24*60
            timeline.append({'clock':clock,'label':label,'current':p['date']==instant.date() and starts<=minute<ends})
            if p['date']==instant.date() and starts>minute and countdown is None:
                countdown = f'{starts-minute} min until {label.lower()}'
    return {'practice':{key:p[key] for key in ('id','date','lesson','lead','kind','window_start','window_end')} if p else None,
            'sections':sections,'assessment':assessment,'board':board,
            'async_window':window['id'] if window else None,'async_sections':asynchronous,
            'timeline':timeline,'countdown':countdown,
            'health':{k:raw.get(k) for k in ('disk_free_percent','running_instances')},'health_checked':health['checked_at'] if health else None,
            'platform_problems':problems}
