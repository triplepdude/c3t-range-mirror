"""Dependency-free SSH CLI. Token is injected by the host into the workspace."""
import argparse
import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

try:
    from .colours import colour, supports_colour
    from . import tui
except ImportError:
    from colours import colour, supports_colour
    import tui

ATTESTATION = 'I affirm that I will use no AI and receive no assistance during this assessment.'

def request(path, data=None, query=None):
    token = os.getenv('C3T_TOKEN')
    if not token:
        token = Path(os.getenv('C3T_TOKEN_FILE','/run/c3t/token')).read_text().strip()
    url = os.getenv('C3T_API_URL','http://172.21.0.10:8000').rstrip('/')+'/v1/'+path
    if query:
        url += '?'+urllib.parse.urlencode({k:v for k,v in query.items() if v is not None})
    req = urllib.request.Request(url,data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=50) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            message = json.load(exc).get('detail',str(exc))
        except (ValueError,AttributeError):
            message = str(exc)
        raise RuntimeError(message) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError('C3T API unavailable. Previously recorded work is safe; ask your Section Leader for the offline bundle.') from exc

DRAFT = None

def edit_notes(filename=None):
    """Open the editor on a draft that outlives this process.

    The draft used to live in a TemporaryDirectory, so the moment the POST after it failed -
    the API briefly unreachable, a window closed, anything - the cadet's typed writeup was
    deleted before they saw the error, and the error they saw said their work was safe. It
    now sits in their home directory, which is a persistent bind mount in the workspace, and
    the failure path tells them where it is and how to resend it.
    """
    global DRAFT
    if filename:
        return Path(filename).read_text(encoding='utf-8')
    DRAFT = Path(os.path.expanduser('~'))/'.c3t-draft.md'
    if not DRAFT.exists():
        DRAFT.write_text('',encoding='utf-8')
    # $EDITOR is an argv string, never a shell command.
    result = subprocess.run(shlex.split(os.getenv('EDITOR','nano'))+[str(DRAFT)],check=False)
    if result.returncode:
        raise RuntimeError(f'Editor failed; your draft is kept at {DRAFT}')
    return DRAFT.read_text(encoding='utf-8')

def draft_kept():
    """The line to append to an error after the editor has already run."""
    if DRAFT and DRAFT.exists() and DRAFT.read_text(encoding='utf-8').strip():
        return f'\nYour text is saved at {DRAFT}. Resend it with: c3t notes --file {DRAFT}'
    return ''

def draft_done():
    if DRAFT:
        DRAFT.unlink(missing_ok=True)

def file_data(filename):
    path = Path(filename)
    if path.stat().st_size>10*1024*1024:
        raise RuntimeError('Artifacts are limited to 10 MiB. Large training images belong in the managed artifact library.')
    return {'filename':path.name,'data':base64.b64encode(path.read_bytes()).decode()}

def parser():
    p = argparse.ArgumentParser(prog='c3t',description='C3T BFE-Server terminal training log')
    p.add_argument('--color',choices=('auto','always','never'),default='auto')
    p.add_argument('--exercise',metavar='N|board|ID',
                   help='Which exercise: its number from `c3t exercises`, the word board '
                        'for your own section\'s Drill Board today, or the full id')
    p.add_argument('--json',action='store_true',help='Machine-readable output')
    p.add_argument('--plain',action='store_true',
                   help='Never draw a screen; print and exit, the way flags always did')
    sub = p.add_subparsers(dest='command')
    for name in ('status','start','tasks','reset','extend','history','web','exercises','async'):
        sub.add_parser(name)
    help_cmd = sub.add_parser('help')
    help_cmd.add_argument('topic',nargs='?')
    flag = sub.add_parser('submit'); flag.add_argument('task_id',type=int); flag.add_argument('flag')
    check = sub.add_parser('check'); check.add_argument('task_id',type=int)
    upload = sub.add_parser('upload'); upload.add_argument('task_id',type=int); upload.add_argument('file')
    notes = sub.add_parser('notes'); notes.add_argument('--file')
    hint = sub.add_parser('hint'); hint.add_argument('hint_id',type=int)
    attest = sub.add_parser('attest'); attest.add_argument('--agree',action='store_true')
    roster = sub.add_parser('roster'); roster.add_argument('action',nargs='?',choices=('confirm',)); roster.add_argument('--section')
    roster.add_argument('--absent',action='append',default=[]); roster.add_argument('--present',action='append',default=[])
    roster.add_argument('--late',action='append',default=[])
    roster.add_argument('--excused',action='append',nargs=2,metavar=('USER','REASON'),default=[])
    progress = sub.add_parser('progress'); progress.add_argument('--section')
    report = sub.add_parser('report'); report.add_argument('--week',action='store_true'); report.add_argument('--date')
    plan = sub.add_parser('plan'); plan.add_argument('--date'); plan.add_argument('--file')
    plan.add_argument('--show',action='store_true',help='just print what you have written so far')
    review = sub.add_parser('review'); review.add_argument('uid',nargs='?'); review.add_argument('--task',type=int)
    review.add_argument('--download',metavar='SHA256'); review.add_argument('--output',metavar='FILE')
    decision = review.add_mutually_exclusive_group(); decision.add_argument('--accept',action='store_true'); decision.add_argument('--reject',action='store_true')
    review.add_argument('--reason')
    thm = sub.add_parser('thm'); thm.add_argument('values',nargs='*'); thm.add_argument('--path'); thm.add_argument('--note')
    htb = sub.add_parser('htb'); htb.add_argument('action',nargs='?',choices=('start','user','root','evidence','review'))
    htb.add_argument('value',nargs='?'); htb.add_argument('--notes',action='store_true'); htb.add_argument('--file'); htb.add_argument('--window')
    decision = htb.add_mutually_exclusive_group(); decision.add_argument('--confirm',action='store_true'); decision.add_argument('--reject',action='store_true')
    htb.add_argument('--reason')
    return p

def dim_note(text, mode):
    return colour(text,'muted',mode)

def state_line(task, mode):
    state = task['status']
    marker,style = {'complete':('[OK]','ok'),'attempted':('[..]','warning'),'not_started':('[--]','muted')}[state]
    note = ' [verifier error: ask SL]' if task.get('verifier_error') else ''
    return f"{task['task_id']:>2}  {task['tier'].upper():6} {task['text']}  "+colour(f'{marker} {state.replace("_"," ")}',style,mode)+note

def display(value, mode='auto'):
    if 'text' in value and 'nights' in value:
        print(value['text']); return
    if 'tasks' in value:
        print(colour(' #  TIER   TASK / STATUS','heading',mode))
        for task in value['tasks']:
            print(state_line(task,mode))
        return
    if 'account' in value:
        a,p,g = value['account'],value['practice'],value['progress']
        print(colour('C3T BFE-Server','accent',mode)+'  '+a['uid']+'  '+colour(a['section'].upper(),a['section'],mode))
        print(f"{p['date']} | {p['lesson']} | {g['required_complete']}/{g['required_total']} tier tasks")
        print('Attendance: '+value['attendance'])
        # Being told there is no practice and nothing else is how the CLI felt broken on
        # every night that is not a practice night. Name what exists and what still works.
        if not p.get('id') and value.get('available'):
            print()
            print(colour('WHAT IS COMING','heading',mode))
            for item in value['available']:
                mark = 'ready' if item.get('deployed') else 'not staged yet'
                number = f"{item['number']:>3}" if item.get('number') else '  -'
                print(f"  {number}  {item['date']}  {str(item.get('lesson') or item['id'])[:34]:<34} {dim_note(mark,mode)}")
            print('\n  Name one any time by number:  c3t --exercise 2 tasks')
            print('  Tonight, without a practice: c3t htb | c3t async | c3t thm | c3t history | c3t exercises')
        if g['notes_required'] and not g['notes_submitted']:
            print(colour('Deliverable needed: c3t notes','warning',mode))
        if value.get('demo_warning'):
            print(colour(value['demo_warning'],'warning',mode))
        display(value['async'],mode)
        return
    if 'window' in value:
        if not value['window']:
            print(value.get('message','No current asynchronous window')); return
        print(colour('Asynchronous | '+value['window']['id'],'heading',mode))
        for c in value['cadets']:
            box = c.get('assignment') or {}
            thm = c.get('thm') or {}
            print(f"{c['uid']} | {box.get('machine','unassigned')} | HTB {c['htb']['state']} ({c['source']}) | {c['days_left']} days left")
            percent,target = thm.get('percent'),c['thm_target']
            bar = '['+'#'*(percent//5)+'-'*(20-percent//5)+']' if percent is not None else '[no report]'
            print(f"  THM {c['thm_path']} {bar} {percent if percent is not None else '?'}% | target {target if target is not None else 'not configured'} | source {thm.get('source','none')}")
            if c['stalled']:
                print(colour('  [!] STALLED — fewer than four days remain','warning',mode))
        return
    if 'cadets' in value:
        for c in value['cadets']:
            print(colour(f"{c['uid']} {c['section'].upper()}",c['section'],mode)+f" | {c['required_complete']}/{c['required_total']} tier | {'minimum met' if c['tier_minimum'] else 'behind'} | resets {c['resets']}")
            for task in c['tasks']:
                print('  '+state_line(task,mode))
        return
    if 'roster' in value:
        print(colour('Attendance DRAFT — login evidence requires human confirmation','heading',mode))
        for c in value['roster']:
            confirmed = c.get('confirmed') or {}
            seen = tui.stamp(c['first_seen'])
            note = f" ({confirmed['reason']})" if confirmed.get('reason') else ''
            print(f"{c['uid']:22} {c['draft']:10} {seen:18} | confirmed: {confirmed.get('status','none')}{note}"+(' GUEST' if c['guest'] else ''))
        print('Take attendance with c3t roster on a terminal, which opens the screen. The flags')
        print('still work: c3t roster confirm [--present U] [--late U] [--absent U] [--excused U REASON]')
        return
    if 'exercises' in value:
        print(colour('  #  DATE        LESSON                             STATE','heading',mode))
        for item in value['exercises']:
            state = 'ready' if item.get('deployed') else 'not staged'
            number = f"{item['number']:>3}" if item.get('number') else '  -'
            name = item.get('lesson') or item['id']
            if item.get('origin') == 'section-plan':
                name, number = f"{(item.get('section') or '').capitalize()} drills", '  -'
            print(f"{number}  {item['date']}  {str(name)[:33]:<33}  {state}")
            print(f"     {dim_note(item['id'],mode)}")
        print('\nName one before the command, by number:  c3t --exercise 7 tasks')
        print('Your own section board today:            c3t --exercise board tasks')
        return
    if value.get('queued'):
        print(colour('[OK] '+value['message'],'ok',mode))
        return
    if value.get('rebuilt'):
        print(colour('[OK] '+value['message'],'ok',mode))
        if value.get('ip'):
            print(f"Workspace {value.get('workspace','')} at {value['ip']}")
        return
    if 'url' in value:
        print(value['url']); print(value['message']); return
    if 'accepted' in value:
        print(colour('[OK] accepted' if value['accepted'] else '[FAIL] not accepted','ok' if value['accepted'] else 'fail',mode))
        if value.get('evidence'):
            print(value['evidence'])
        return
    if 'rule' in value:
        print(colour(value['rule'],'warning',mode))
        print(f"Ready | target {value.get('target_ip') or 'workspace only'} | expires {value['expires_at']}")
        return
    print(json.dumps(value,indent=2,ensure_ascii=False))

def menu(state, mode):
    display(state,mode)
    print('\n'+colour('START HERE','heading',mode))
    print('  c3t start                 start your exercise\n  c3t tasks                 task list and completion\n  c3t submit N FLAG         hand in a flag\n  c3t check N               verify your work\n  c3t upload N FILE         hand in an artifact\n  c3t notes                 write the required deliverable')
    print('\n'+colour('ASYNCHRONOUS','heading',mode))
    print('  c3t htb                   current box and claim\n  c3t htb root --notes      submit writeup and mark complete\n  c3t thm PERCENT           report path progress\n  c3t async                 visible asynchronous progress')
    print('\n'+colour('ANY TIME','heading',mode))
    print('  c3t status / history      your record\n  c3t reset / extend        manage instance lifetime\n  c3t web                   single-use dashboard link\n  c3t exercises             deployed exercises\n  c3t help COMMAND          detailed usage')
    if set(state['account']['roles']).intersection(('section_leader','xo','cic','platform_owner')):
        print('\nSection Leader commands: c3t help sl')

def ask_for_a_box(args, state, date):
    """Nothing in the catalogue fits. Say what would, and it reaches the CIC at their login.

    A Section Leader who wants a box the list does not have has exactly two options without
    this: write a drill that does not fit the box they were given, or drop the idea. Both
    are invisible to the person who could have built it.
    """
    print('\n  The catalogue is a short list somebody reviewed, so wanting something else is')
    print('  normal. Say what the box should be and it goes to the CIC.')
    summary = tui.ask('  in one line, what should the box be')
    if len(summary.strip()) < 10:
        print('  Nothing asked for.')
        return
    detail = tui.ask('  anything more: services, what a cadet should be able to do (enter to skip)')
    result = request('target-request', {'summary': summary, 'detail': detail, 'date': date})
    print(colour('  [OK] ' + result['message'], 'ok', args.color))


def choose_grading(args, state, index, text, target):
    """How this drill is graded, in words. Returns the drill spec, or None if they backed out.

    Three kinds, and the reason there are three is that a flag alone is not enough. A flag
    answers "did you get there". Most drills are "what did you find", and for those the
    Section Leader already knows the answer and should be able to type it now rather than
    stand over five cadets at 1748.
    """
    options = [('you sign it off', 'you watched them do it'),
               ('they answer a question', 'you type the answer now; the platform compares it')]
    if target:
        options.append(('they find a flag on the box', 'the platform hides one per cadet'))
    pick = tui.choose(f'Drill {index}: how is it graded?', options)
    if pick is None:
        return None
    if pick == 0:
        return {'text': text, 'verify': 'manual'}

    if pick == 1:
        print(f'\n  "{text}"')
        print('  What should a cadet type for c3t submit to accept it?')
        answers = []
        while len(answers) < 5:
            answer = tui.ask('  accepted answer' if not answers else '  another (enter to stop)')
            if not answer:
                break
            if len(answer) > state['limits']['answer_chars']:
                print(f"  At most {state['limits']['answer_chars']} characters.")
                continue
            answers.append(answer)
        if not answers:
            print('  An answered drill needs at least one answer.')
            return choose_grading(args, state, index, text, target)
        exact = tui.choose('Does capitalisation matter?',
                           [('no', 'find, FIND and Find are all accepted'),
                            ('yes', 'exactly as you typed it')])
        if exact is None:
            return None
        return {'text': text, 'verify': 'answer', 'answers': answers, 'exact': bool(exact)}

    place = choose_place(state, target, index)
    if place is None:
        return None
    spec = {'text': text, 'verify': 'flag', 'where': place['key']}
    path = f"{str(place['dir']).rstrip('/')}/drill{index}.txt"
    print('\n  The flag will be at ' + colour(path, 'accent', args.color)
          + ', different for every cadet.')
    if place['key'] != 'drill-dir':
        print('  They can only read it once they have got that far, which is the drill.')
    add = tui.choose('Add the path to the drill text, so they know where to look?',
                     [('no', 'the drill already says, or you want them to find it'),
                      ('yes', f'appends "the flag is at {path}"')])
    if add is None:
        return None
    if add:
        longer = f'{text} (the flag is at {path})'
        if len(longer) > state['limits']['drill_chars']:
            print('  That would run the drill past the line limit, so it was left as written.')
        else:
            spec['text'] = longer
    return spec


def choose_place(state, target, index):
    places = state['targets'][target].get('flag_places') or []
    if not places:
        return {'key': 'drill-dir', 'dir': '/opt/drill/flags'}
    pick = tui.choose(f'Drill {index}: where should the flag be?',
                      [(place['key'], place.get('label', '')) for place in places])
    return None if pick is None else places[pick]


def write_plan(args, state):
    """Ask for a section training plan, one question at a time.

    A Section Leader should not have to learn YAML, a repository layout and a git workflow
    to write down three drills. They answer, this sends the answers, and the host opens the
    pull request, because a workspace cannot reach Gitea and should not hold a credential
    for it. The XO still merges; nothing about the gate changes.
    """
    limits = state['limits']
    upcoming = list(state['dates'])
    if not upcoming:
        print('No practice dates are scheduled.')
        return None
    pick = tui.choose('Which practice night?',
                      [(str(d['date']), (d['lesson'] or '')
                        + ('   already written' if d['written'] else '')) for d in upcoming],
                      hint='a number picks it, enter chooses, q cancels')
    if pick is None:
        return None
    date = str(upcoming[pick]['date'])
    lesson = upcoming[pick]['lesson']

    names = sorted(state['targets'])
    while True:
        options = [('no box', 'three drills you sign off or answer, as boards were')]
        options += [(name, state['targets'][name]['summary']) for name in names]
        options.append(('ask for a different box', 'none of these fit; tell the CIC what would'))
        pick = tui.choose(f'A box for the block? ({state["section"]} section, {date})', options,
                          hint='a number picks it, enter chooses, q cancels')
        if pick is None:
            return None
        if pick == len(options) - 1:
            ask_for_a_box(args, state, date)
            continue
        target = names[pick - 1] if pick else None
        break
    if target:
        print(f"\n  {target}: {state['targets'][target].get('good_for','')}")
        ports = state['targets'][target].get('ports')
        if ports:
            print(f"  open ports: {', '.join(str(port) for port in ports)}")

    heading = colour(f"{limits['drills']} drills for {date}", 'heading', args.color)
    print('\n' + heading + '  ' + colour(lesson or '', 'muted', args.color))
    print(f"Each one line, at most {limits['drill_chars']} characters, plain ASCII.")
    print('A drill is a task with an outcome you can see from across the room.\n')
    drills = []
    while len(drills) < limits['drills']:
        text = tui.ask(f'  drill {len(drills) + 1}')
        if not text:
            print('  A drill cannot be blank. q at the next menu backs out.')
            continue
        if len(text) > limits['drill_chars']:
            print(f'  That is {len(text)} characters; the limit is {limits["drill_chars"]}. '
                  'It has to fit one line on your slide.')
            continue
        if not text.isascii():
            print('  Plain ASCII only. Smart quotes pasted from a document are the usual cause.')
            continue
        spec = choose_grading(args, state, len(drills) + 1, text, target)
        if spec is None:
            return None
        drills.append(spec)

    focus = tui.ask('  focus, replaces the topic on your slide (enter to skip)')[:limits['focus_chars']]
    notes = tui.ask('  a note for your slide (enter to skip)')[:limits['notes_chars']]

    fields = {'date': date, 'drills': drills, 'target': target,
              'focus': focus or None, 'notes': notes or None}
    print('\n' + colour(f'{state["section"].upper()} SECTION, {date}', 'heading', args.color))
    for line in plain_summary(fields, state, args.color):
        print(line)
    if tui.choose('Send it?', [('not yet', 'nothing is written'),
                               ('send it', 'the host opens the pull request; the XO merges')]) != 1:
        print('Nothing was sent.')
        return None
    return fields


def plain_summary(fields, state, mode):
    """The plan read back in words, because it was written in words."""
    lines = []
    if fields.get('target'):
        lines.append('  Box: ' + colour(fields['target'], 'accent', mode)
                     + '  ' + state['targets'][fields['target']]['summary'])
    else:
        lines.append('  ' + colour('No box', 'muted', mode) + '  drills only')
    for index, drill in enumerate(fields['drills'], 1):
        if drill['verify'] == 'manual':
            how = 'you sign it off'
        elif drill['verify'] == 'answer':
            how = ('accepts: ' + ', '.join(drill['answers'])
                   + ('' if drill.get('exact') else '   any capitalisation'))
        else:
            place = next((p for p in state['targets'][fields['target']].get('flag_places') or []
                          if p['key'] == drill.get('where')), {'dir': '/opt/drill/flags'})
            how = f"flag at {str(place['dir']).rstrip('/')}/drill{index}.txt"
        lines.append(f'  {index}. {drill["text"]}')
        lines.append('     ' + colour(how, 'muted', mode))
    if fields.get('focus'):
        lines.append('  Focus: ' + fields['focus'])
    if fields.get('notes'):
        lines.append('  Note:  ' + fields['notes'])
    return lines


def show_plans(state, mode):
    print(colour(f'{state["section"].upper()} SECTION PLANS', 'heading', mode))
    if state.get('requests'):
        for row in state['requests']:
            note = f"  {row['note']}" if row.get('note') else ''
            print(f"  box request #{row['id']}  {row['state']:<9} {str(row['summary'])[:52]}{note}")
        print()
    if not state['plans']:
        print('  Nothing written yet. Run c3t plan to write one.')
        return
    for row in state['plans']:
        where = row.get('pull_url') or ''
        mark = {'pending': 'waiting for the host to open the pull request',
                'submitted': f"pull request #{row.get('pull_number')} {where}",
                'failed': 'FAILED: ' + str(row.get('detail') or '')}[row['state']]
        print(f"  {row['practice_date']}  {row['state']:<10} {mark}")
    print('\n  Written is not merged. The XO merges it, and merge is the approval.')


def screens_on(args):
    """Whether this invocation gets a screen rather than a print.

    Three ways to say no, and all of them are somebody telling us they are not a person at a
    keyboard: --json, --plain, and not being a terminal at all. Everything the CLI could do
    before it could draw, it can still do without drawing.
    """
    return not args.json and not args.plain and tui.usable()


def take_attendance(draft, body, args):
    """The roster screen, then the confirm, then the roster as it now stands."""
    span = f"{tui.clock(draft.get('window_start'))} to {tui.clock(draft.get('window_end'))}"
    decided = tui.attendance(draft['roster'], 'ATTENDANCE  ' + str(draft['practice']), span)
    if decided is None:
        print('Cancelled. Nothing was recorded.')
        return None
    outcome = request('roster/confirm', {**body, 'section': args.section, 'statuses': decided})
    print(colour(f"Confirmed {outcome['count']} of {len(draft['roster'])}.", 'ok', args.color))
    return request('roster', query={'exercise_id': args.exercise, 'section': args.section})


def sign_off(args, body, query):
    """Pick a cadet, pick a task, accept or reject, say what you saw.

    Backing out at any step leaves the cadet's record on screen and writes nothing, so this
    is also the way to just read somebody's work.
    """
    uid = args.uid
    if not uid:
        people = request('progress', query=query)['cadets']
        if not people:
            print('Nobody is in scope on this instrument.')
            return None
        pick = tui.choose('Sign off whose work?',
                          [(c['uid'], f"{c['required_complete']}/{c['required_total']} tier"
                            + ('  minimum met' if c['tier_minimum'] else '')) for c in people])
        if pick is None:
            return None
        uid = people[pick]['uid']
    record = request('review', query={**query, 'uid': uid})
    tasks = record['progress']['tasks']
    if not tasks:
        return record
    pick = tui.choose(f'{uid} - which task?',
                      [(f"{t['task_id']:>2} {t['tier'].upper():6} {t['text'][:62]}",
                        f"{t['verify']} / {t['status'].replace('_', ' ')}") for t in tasks],
                      hint='up/down to move, enter to choose, q to just read the record')
    if pick is None:
        return record
    task = tasks[pick]
    decision = tui.choose(f"Task {task['task_id']}: {task['text'][:60]}", ['accept', 'reject'])
    if decision is None:
        return record
    reason = tui.ask('  what you saw (required, and the reassessment reads it)')
    if not reason:
        print('A manual decision needs a written rationale. Nothing was recorded.')
        return record
    return request('review', {**body, 'uid': uid, 'task_id': task['task_id'],
                              'accepted': decision == 0, 'evidence': reason})


def htb_sign_off(args, body):
    """The same shape for a Hack The Box claim: pick, read it, decide, say why."""
    uid = args.value
    if not uid:
        rows = request('async', query={'window_id': args.window})['cadets']
        waiting = [c for c in rows if (c.get('htb') or {}).get('state') == 'complete'
                   and not (c.get('htb') or {}).get('confirmed_by')]
        if not waiting:
            print('No complete claim is waiting on you.')
            return None
        pick = tui.choose('Which claim?', [(c['uid'], (c.get('assignment') or {}).get('machine', 'unassigned'))
                                           for c in waiting])
        if pick is None:
            return None
        uid = waiting[pick]['uid']
    claim = request('htb', query={'uid': uid, 'window_id': args.window})
    display(claim, args.color)
    decision = tui.choose(f'{uid}: the claim above', ['reject', 'confirm'], start=1)
    if decision is None:
        return claim
    reason = tui.ask('  reason' + (' (required)' if decision == 0 else ' (optional)'))
    if decision == 0 and not reason:
        print('A rejection needs a reason. Nothing was recorded.')
        return claim
    return request('htb/review', {**body, 'uid': uid, 'accepted': decision == 1, 'reason': reason})


def build_argv(action, args):
    """Turn a menu choice into the argv somebody could have typed themselves.

    Deliberately literal: the menu runs the same command line a cadet would, so what they
    learn from using it transfers the moment they want to type it.
    """
    prefix = ['--exercise', args.exercise] if args.exercise else []
    if isinstance(action, list):
        return prefix + action
    if action == 'submit':
        task, flag = tui.ask('  task number'), tui.ask('  flag')
        return prefix + ['submit', task, flag] if task and flag else None
    if action == 'check':
        task = tui.ask('  task number')
        return prefix + ['check', task] if task else None
    if action == 'upload':
        task, path = tui.ask('  task number'), tui.ask('  file')
        return prefix + ['upload', task, path] if task and path else None
    if action == 'thm':
        percent = tui.ask('  percent complete')
        return prefix + ['thm', percent] if percent else None
    if action == 'reset':
        return prefix + ['reset'] if tui.confirm('Rebuild the container? Your home directory survives.') else None
    return None


CADET_ACTIONS = [("Start tonight's exercise", ['start']), ('Task list', ['tasks']),
                 ('Hand in a flag', 'submit'), ('Verify a task', 'check'),
                 ('Upload an artifact', 'upload'), ('Write the deliverable', ['notes']),
                 ('Hack The Box', ['htb']), ('Report a THM percentage', 'thm'),
                 ('Dashboard link', ['web']), ('My record', ['status']),
                 ('Rebuild my workspace', 'reset')]
STAFF_ACTIONS = [('Take attendance', ['roster']), ('Section progress', ['progress']),
                 ('Sign off a task', ['review']), ('Review a Hack The Box claim', ['htb', 'review']),
                 ("This week's report", ['report', '--week'])]


def run_menu(state, args):
    """The printed menu, and then the same list you can drive with the arrow keys."""
    staff = bool(set(state['account']['roles']) & {'section_leader', 'xo', 'cic', 'platform_owner'})
    actions = (STAFF_ACTIONS if staff else []) + CADET_ACTIONS
    while True:
        pick = tui.choose('What next?', [label for label, _ in actions],
                          hint='up/down to move, enter to run it, q to leave')
        if pick is None:
            return 0
        argv = build_argv(actions[pick][1], args)
        if argv is None:
            continue
        print()
        try:
            main(argv)
        except SystemExit:                    # a bad number reached argparse; stay in the menu
            pass
        except KeyboardInterrupt:             # abandon this one command, not the session
            print('\nStopped.')
        print()


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    command = args.command
    tui.PLAIN = not supports_colour(args.color)
    if command=='help':
        if args.topic=='sl':
            print("""Most of these open a screen you drive with the arrow keys. You never have to
learn the flags, and they are all still there when you want them.

  c3t roster        take attendance. left/right or p l x a set present, late,
                    excused, absent; e writes a note; s saves. Rows you did not
                    touch are filled in from login evidence and can still change.
  c3t review        pick a cadet, pick a task, accept or reject, say what you saw.
  c3t htb review    the same, for a Hack The Box claim.
  c3t progress      your section, task by task. You never pass --section: your own
                    is what you get. The flag is there for the XO and the CIC.
  c3t report --week the week, for your AAR.

The same things, typed, for a script or a hurry:

  c3t roster confirm --present a.cadet --late s.smith --excused z.ning "ACFT retest"
  c3t review a.cadet --task 2 --accept --reason "explained the flags"
  c3t htb review a.cadet --confirm | --reject --reason TEXT
  c3t thm set a.cadet 55 --path NCL

--exercise goes BEFORE the command, and takes a short name:

  c3t --exercise board roster        your own section's Drill Board, today
  c3t --exercise board review        sign off a drill on it
  c3t --exercise 7 tasks             practice number 7; `c3t exercises` lists them

The full id still works everywhere. Drills you sign off yourself; a board whose plan
names a target is also something your cadets can `c3t start`.
--plain anywhere prints and exits instead of drawing a screen.""")
        elif args.topic:
            p.parse_args([args.topic,'--help'])
        else:
            p.print_help()
        return 0
    body = {'exercise_id':args.exercise}
    query = {'exercise_id':args.exercise}
    try:
        if not command:
            state = request('status',query=query)
            menu(state,args.color)
            return run_menu(state,args) if screens_on(args) else 0
        if command in ('status','tasks','history','async','exercises','progress','report'):
            for key in ('section','date','week'):
                if hasattr(args,key):
                    query[key] = str(getattr(args,key)).lower() if key=='week' else getattr(args,key)
            result = request(command,query=query)
        elif command in ('start','reset','extend','web'):
            result = request(command,body)
        elif command in ('submit','check','upload'):
            body['task_id'] = args.task_id
            if command=='submit':
                body['flag'] = args.flag
            elif command=='upload':
                body.update(file_data(args.file))
            result = request(command,body)
        elif command=='notes':
            body['body'] = edit_notes(args.file); result = request(command,body); draft_done()
        elif command=='hint':
            body['hint_id'] = args.hint_id; result = request(command,body)
        elif command=='attest':
            if not args.agree:
                print(ATTESTATION+'\nRun c3t attest --agree to record this affirmation.'); return 1
            body['statement'] = ATTESTATION; result = request(command,body)
        elif command=='roster':
            # Without `confirm` this command only shows the draft, so the decision flags were
            # accepted and then silently dropped: `c3t roster --present a.cadet` printed the
            # same unconfirmed list and signed nothing. Say so rather than look like a no-op.
            if args.action!='confirm' and (args.absent or args.present or args.excused or args.late):
                named = args.absent + args.present + args.late + [u for u,_ in args.excused]
                raise RuntimeError(
                    'Attendance decisions need the confirm action: '
                    'c3t roster confirm ' + ' '.join(
                        [f'--present {u}' for u in args.present] +
                        [f'--late {u}' for u in args.late] +
                        [f'--absent {u}' for u in args.absent] +
                        [f'--excused {u} "{r}"' for u,r in args.excused]) +
                    f'\nWithout it this only shows the draft, and {", ".join(named)} '
                    'would not have been recorded.')
            if args.action=='confirm':
                # `confirm` means do it now and ask nothing, which is what makes it the
                # escape hatch for scripts and for anybody who has learned the flags. The
                # screen below only ever appears on the bare `c3t roster`.
                body['section'] = args.section
                body['statuses'] = {u:{'status':'absent'} for u in args.absent}
                body['statuses'].update({u:{'status':'present'} for u in args.present})
                body['statuses'].update({u:{'status':'late'} for u in args.late})
                body['statuses'].update({u:{'status':'excused','reason':reason} for u,reason in args.excused})
                result = request('roster/confirm',body)
            else:
                draft = request('roster',query={**query,'section':args.section})
                if screens_on(args) and draft.get('roster'):
                    result = take_attendance(draft,body,args)
                    if result is None:
                        return 0
                else:
                    result = draft
        elif command=='plan':
            state = request('plan')
            if args.show:
                show_plans(state,args.color); return 0
            if args.file:
                # Somebody who would rather write the YAML themselves. Same endpoint, same
                # validator, same pull request; they just skipped the questions.
                import yaml as _yaml
                data = _yaml.safe_load(Path(args.file).read_text()) or {}
                if not args.date:
                    p.error('--file needs --date')
                fields = {'date':args.date,'drills':data.get('drills'),'target':data.get('target'),
                          'focus':data.get('focus'),'notes':data.get('notes')}
            elif screens_on(args):
                fields = write_plan(args,state)
                if fields is None:
                    return 0
            else:
                p.error('c3t plan needs a terminal, or --file PLAN.yml --date DATE')
            result = request('plan',fields)
        elif command=='review':
            if args.download:
                if not args.output:
                    p.error('Artifact download requires --output FILE')
                data = request('artifact',query={'artifact_hash':args.download})
                # Never overwrite a local deliverable accidentally.
                with Path(args.output).open('xb') as target:
                    target.write(base64.b64decode(data['data'],validate=True))
                result = {'downloaded':args.output,'artifact_hash':args.download}
            elif args.accept or args.reject:
                if not args.uid:
                    p.error('Name the cadet: c3t review USER --task N --accept --reason TEXT')
                if not args.task or not args.reason:
                    p.error('Review decisions require --task and --reason')
                result = request('review',{**body,'uid':args.uid,'task_id':args.task,'accepted':args.accept,'evidence':args.reason})
            elif screens_on(args):
                result = sign_off(args,body,query)
                if result is None:
                    return 0
            else:
                if not args.uid:
                    p.error('Name the cadet: c3t review USER')
                result = request('review',query={**query,'uid':args.uid})
        elif command=='thm':
            if not args.values:
                result = request('htb')
            else:
                if args.values[0]=='set':
                    if len(args.values)!=3:
                        p.error('Use c3t thm set USER PERCENT')
                    body['uid'],body['percent'] = args.values[1],int(args.values[2])
                elif len(args.values)==1:
                    body['percent'] = int(args.values[0])
                else:
                    p.error('Use c3t thm PERCENT or c3t thm set USER PERCENT')
                body.update(path=args.path,note=args.note); result = request('thm',body)
        elif command=='htb':
            body['window_id'] = args.window
            if not args.action:
                result = request('htb',query={'window_id':args.window})
            elif args.action=='review':
                if args.confirm or args.reject:
                    if not args.value:
                        p.error('HTB review requires a cadet account')
                    result = request('htb/review',{**body,'uid':args.value,'accepted':args.confirm,'reason':args.reason})
                elif screens_on(args):
                    result = htb_sign_off(args,body)
                    if result is None:
                        return 0
                else:
                    if not args.value:
                        p.error('HTB review requires a cadet account')
                    result = request('htb',query={'uid':args.value,'window_id':args.window})
            elif args.action=='evidence':
                if not args.value:
                    p.error('HTB evidence requires a file')
                result = request('htb/evidence',{**body,**file_data(args.value)})
            else:
                if args.action=='root' and (args.notes or args.file):
                    body['writeup'] = edit_notes(args.file)
                result = request('htb/'+args.action,body); draft_done()
        else:
            p.error('Unknown command')
        if args.json:
            print(json.dumps(result,ensure_ascii=False))
        else:
            display(result,args.color)
        return 1 if result.get('accepted') is False else 0
    except (OSError,RuntimeError,ValueError) as exc:
        print(colour('[FAIL] '+str(exc)+draft_kept(),'fail',args.color),file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Ctrl-C is a decision, not a fault. A page of traceback over a cadet's shell reads
        # like the range broke, and the draft-kept note is the one thing they need to see.
        print('\nStopped.'+draft_kept(),file=sys.stderr)
        return 130

if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(130)
