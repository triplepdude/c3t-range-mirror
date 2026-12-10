"""Read-only dashboard. A separate process and SELECT-only database credentials.

The only call into the writing API exchanges one-time SSH-proven login tokens.
No task, roster, notes, or asynchronous mutation endpoints exist here.
"""
from datetime import datetime, timedelta
from html import escape
import os
from pathlib import Path
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
import psycopg

from .common import can_view, db, get_cadet, is_admin, is_staff, local_date, now, read_session, secret
from . import handbook as handbooks
from . import queries

# The runner publishes each workspace's console on the control gateway at CONSOLE_BASE +
# roster index, because the edge has no route into a cadet network and should not gain one.
CONSOLE_HOST = '172.21.0.1'
CONSOLE_BASE = 17000

ROOT = Path(__file__).parent
app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
class CurrentStatic(StaticFiles):
    """The stylesheets and scripts, with the browser told to ask every time whether its copy is current.

    They were served with no caching header at all, which leaves the browser to guess, and
    its guess is a tenth of the file's age: a stylesheet last changed in November is kept
    for days. So a page drawn by today's upgrade was styled and scripted by last month's
    files until somebody thought to reload it hard. The answer to "is mine current" is
    nearly always a 304 with no body, which costs nothing on a page that asks four times a
    minute anyway.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers['Cache-Control'] = 'no-cache'
        return response


app.mount('/static',CurrentStatic(directory=ROOT/'static'),name='static')
templates = Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape(['html']))
PUBLIC_CACHE = None

def render(title, data=None, *, actor=None, stale=False, error=None, projector=False, status=200, brief=None):
    html = templates.get_template('dashboard.html').render(title=title,data=data or {},actor=actor,
               stale=stale,error=error,projector=projector,generated=now(),brief=brief)
    return HTMLResponse(html,status_code=status,headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
                         'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; base-uri 'none'"})

# The staff brief, on the page that is already open.
#
# The host computes one list of everything waiting on the XO and the CIC and used to show it
# in three places, all of them terminals. In November 2026 it said a backup had failed, under
# ACTION REQUIRED NOW, for three weeks, to nobody. It is published into health_state now and
# drawn here for the same people `c3tctl brief` is written for.
#
# A brief that stopped being recomputed looks exactly like a brief with nothing in it, which
# is the worst thing it could look like. The host refreshes it every five minutes; past
# twenty the page says so instead of showing an old list as if it were the current one.
BRIEF_STALE_AFTER = timedelta(minutes=20)
BRIEF_LEVELS = (('now', 'Action required now'), ('soon', 'Before tonight'), ('later', 'When time allows'))

def shape_brief(data, checked_at, at=None):
    rows = [row for row in ((data or {}).get('items') or []) if isinstance(row, dict) and row.get('summary')]
    groups = [(level, heading, [row for row in rows if row.get('urgency') == level]) for level, heading in BRIEF_LEVELS]
    return {'groups': [group for group in groups if group[2]],
            'now': [row for row in rows if row.get('urgency') == 'now'],
            'count': len(rows), 'hidden': int((data or {}).get('hidden') or 0), 'checked_at': checked_at,
            'stale': checked_at is None or (at or now()) - checked_at > BRIEF_STALE_AFTER}

def brief_for(conn, actor):
    """The brief, for the people it is written for. None for everybody else.

    Command staff and the platform owner only: its items name cadets, and the same rule
    already guards the range page it links to.
    """
    if not actor or not is_admin(actor):
        return None
    row = conn.execute("SELECT data,checked_at FROM health_state WHERE name='brief'").fetchone()
    return shape_brief(row['data'], row['checked_at']) if row else None

def api_available():
    try:
        result = httpx.get(os.getenv('C3T_API_URL','http://c3t-api:8000')+'/health',timeout=1)
        return result.status_code==200
    except httpx.HTTPError:
        return False

def signed_actor(request, conn):
    session = read_session(request.cookies.get('c3t_session',''))
    c = get_cadet(conn,session['uid'])
    if not c['active'] or c['auth_version']!=session['version']:
        raise HTTPException(401,'Account or session revoked. Run c3t web after reconnecting over SSH.')
    return c

def tls_redirect(request):
    if request.url.scheme!='https':
        return RedirectResponse(os.getenv('C3T_PUBLIC_URL','https://172.31.1.2').rstrip('/')+request.url.path+('?' + request.url.query if request.url.query else ''),status_code=307)
    return None

# The browser console and the browser desktop. A cadet opens one page and has their own Kali
# shell with tonight's work underneath it, or their own Kali desktop with tonight's work in a
# drawer beside it. Both are authenticated by the single-use link `c3t web` already issues:
# there is no second password and no client to install.
#
# This process cannot reach a workspace and has no business doing so: it authorises, and the
# edge proxies. /console/auth and /desktop/auth are the subrequests nginx makes before it
# opens a socket, and the only thing that decides whose workspace gets served is the signed
# session cookie. The address is derived here from the roster index; nothing the browser
# sends is trusted for it.
#
# NOTHING INLINE. These pages carry no <style> and no <script> of their own, because the
# policy they are served with forbids both and a browser enforces that silently. The first
# console put its styles and its drag handler in the page. Every line of both was dropped,
# the shell rendered in a frame 150 pixels high, and it shipped, because it had only ever
# been fetched with curl. The policy is the right one. The page has to live inside it.
DESKTOP_BASE = 18000
WORKSPACE_POLICY = "default-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'"

PAGE_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title} - C3T</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/static/workspace.css"><link rel="icon" type="image/svg+xml" href="/static/favicon.svg"></head><body>
<header><b>C3T</b><a href="/console"{console_here}>Shell</a><a href="/desktop"{desktop_here}>Desktop</a><a href="/lab" target="_blank" rel="noopener">Lab guide</a><a href="/detail/">My record</a>{buttons}<span class="who">{who}</span></header>
"""

CONSOLE_HTML = PAGE_HEAD + """<iframe id="term" src="/console/term/" title="Your Kali shell" allow="clipboard-read; clipboard-write"></iframe>
<div class="grip" id="grip" title="Drag to resize"></div>
<main>
  <h2>Tonight</h2>
  <p class="lesson" id="lesson">{lesson}</p>
  <ol id="tasks">{tasks}</ol>
  <p class="asof" id="asof"></p>
</main>
<script src="/static/workspace.js"></script>
</body></html>"""

DESKTOP_HTML = PAGE_HEAD + """<div class="stage">
<iframe id="screen" src="/desktop/vnc/c3t.html" title="Your Kali desktop" allow="fullscreen; clipboard-read; clipboard-write"></iframe>
<aside id="tonight" hidden>
  <h2>Tonight</h2>
  <p class="lesson" id="lesson">{lesson}</p>
  <ol id="tasks">{tasks}</ol>
  <p class="asof" id="asof"></p>
</aside>
</div>
<script src="/static/workspace.js"></script>
</body></html>"""

DESKTOP_BUTTONS = ('<button type="button" id="toggle-tonight" aria-pressed="false" aria-controls="tonight">'
                   "Tonight's tasks</button>"
                   '<button type="button" id="fullscreen">Fullscreen</button>')


def workspace_target(cadet, base):
    """Where this cadet's workspace answers. From the roster index, never from the client."""
    index = cadet.get('roster_index')
    if not index:
        raise HTTPException(409, 'This account has no workspace address yet.')
    return CONSOLE_HOST, base + int(index)


def console_target(cadet):
    return workspace_target(cadet, CONSOLE_BASE)


def desktop_target(cadet):
    return workspace_target(cadet, DESKTOP_BASE)


def authorise(request, header, target):
    """The subrequest nginx makes before it proxies to a workspace.

    Returns the workspace address in a header for the edge to proxy to. nginx discards any
    body here, so the answer is the status and that one header.
    """
    with db() as conn:
        cadet = signed_actor(request, conn)
    host, port = target(cadet)
    return Response(status_code=204, headers={header: f'{host}:{port}', 'Cache-Control': 'no-store'})


@app.get('/console/auth')
def console_auth(request: Request):
    return authorise(request, 'X-C3T-Console', console_target)


@app.get('/desktop/auth')
def desktop_auth(request: Request):
    return authorise(request, 'X-C3T-Desktop', desktop_target)


def tonight_for(conn, cadet):
    """Tonight's lesson and this cadet's tasks, as (lesson line, list items)."""
    rows, lesson = [], 'No practice is deployed tonight.'
    try:
        try:
            # The night's team practice, not a section board: queries.practice picks the
            # same row `c3t status` reports, so the pane and the shell agree.
            practice = queries.practice(conn)
        except HTTPException:
            practice = None
        if practice:
            lesson = f"{practice['date']}  -  {practice['lesson']}"
            for task in queries.task_grid(conn, practice, cadet):
                state, css = 'open', ''
                if task.get('status') == 'complete':
                    state, css = 'done', ' done'
                elif task.get('status') == 'awaiting_review':
                    state, css = 'awaiting sign-off', ' wait'
                rows.append('<li><span class="n">{n}</span><span>{text}</span>'
                            '<span class="state{css}">{state}</span></li>'.format(
                                n=escape(str(task.get('task_id', '-'))),
                                text=escape(str(task.get('text', ''))),
                                css=css, state=escape(state)))
    except (OSError, RuntimeError, ValueError, KeyError):
        rows, lesson = [], 'Tonight could not be read just now; your shell still works.'
    body = ''.join(rows) or ('<li class="empty">Nothing to hand in yet. Try '
                             '<code>c3t tasks</code> in your shell.</li>')
    return lesson, body


def workspace_page(request, template, title, target, buttons=''):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    try:
        with db() as conn:
            cadet = signed_actor(request, conn)
            target(cadet)
            lesson, tasks = tonight_for(conn, cadet)
    except HTTPException as exc:
        # A page a person is looking at, so a page and not a line of JSON: this is where a
        # cadet lands with an expired link, and it has to tell them what to type.
        return render(title, error=exc.detail, status=exc.status_code)
    except (psycopg.Error, OSError):
        return render(title, error='The database is temporarily unavailable. Your SSH session is unaffected; '
                                   'reload this page shortly.', stale=True, status=503)
    return HTMLResponse(
        template.format(title=title, who=escape(f"{cadet['full_name']}  ({cadet['uid']})"),
                        lesson=escape(lesson), tasks=tasks, buttons=buttons,
                        console_here=' class="here" aria-current="page"' if title == 'Console' else '',
                        desktop_here=' class="here" aria-current="page"' if title == 'Desktop' else ''),
        headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': WORKSPACE_POLICY})


@app.get('/console')
def console(request: Request):
    return workspace_page(request, CONSOLE_HTML, 'Console', console_target)


@app.get('/desktop')
def desktop(request: Request):
    return workspace_page(request, DESKTOP_HTML, 'Desktop', desktop_target, DESKTOP_BUTTONS)


@app.get('/console/tasks')
def console_tasks(request: Request):
    """Tonight's list again, for a page that is already open.

    A cadet submits in the shell and looks down. The list used to be drawn once, when the
    page loaded, so it showed what was true at 1640 for the rest of the evening.
    """
    with db() as conn:
        cadet = signed_actor(request, conn)
        lesson, tasks = tonight_for(conn, cadet)
    return JSONResponse({'lesson': lesson, 'tasks': tasks}, headers={'Cache-Control': 'no-store'})


# The handbook, in a browser. The cadet one is open to anybody who can reach this address:
# its first section is how to get on the range the first time, and a page you have to be
# logged in to read cannot tell you how to log in. It says nothing the public repository
# does not. The staff manuals take any signed-in account, the same rule as `c3t howto`.
@app.get('/handbook')
@app.get('/handbook/{which}')
def handbook(request: Request, which: str | None = None):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    actor = None
    try:
        with db() as conn:
            actor = signed_actor(request, conn)
    except (HTTPException, psycopg.Error, OSError):
        actor = None
    try:
        manuals = handbooks.load()
    except ImportError:
        return render('Handbook', error='The manuals are not installed in this image.', status=503)
    yours = handbooks.manual_for(actor['roles']) if actor else 'cadet'
    which = (which or yours).lower()
    if which not in manuals:
        return render('Handbook', actor=actor, status=404,
                      error='There is no manual called that. There are four: ' + ', '.join(sorted(manuals)) + '.')
    if which != 'cadet' and not actor:
        return render('Sign in', status=401,
                      error='The staff manuals open once you are signed in. Run c3t web from your SSH '
                            'session. The cadet handbook needs no sign-in: /handbook/cadet')
    manual = manuals[which]
    article, contents = handbooks.to_html(manual['body'])
    shelf = [(key, handbooks.SHORT[key]) for key in ('cadet', 'sl', 'xo', 'cic') if key in manuals
             and (actor or key == 'cadet')]
    html = templates.get_template('handbook.html').render(
        manual=manual, which=which, yours=yours, actor=actor, article=article, contents=contents, shelf=shelf)
    return HTMLResponse(html, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                                       'X-Content-Type-Options': 'nosniff',
                                       'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"})


def lab_markup(practice, prefix='c3t '):
    """A staged lab as one page of the manuals' markup: the night, the commands, the guide.

    The same front matter `c3t lab` prints. Built a second time here rather than shared,
    because the CLI is a terminal program that draws screens and this process only reads;
    a test holds the two to the same commands.
    """
    definition = practice['definition'] or {}
    tasks = definition.get('tasks') or []
    rows = [('Open it', f'`{prefix}start`')]
    if definition.get('has_files'):
        rows.append(('The evidence', f"`~/exercises/{practice['id']}/` once you have started"))
    if (definition.get('target') or {}).get('profile') != 'none':
        rows.append(('Your box', f'`{prefix}start` prints its address. It is yours alone'))
    rows += [('The tasks', f"`{prefix}tasks`: {len(tasks)} of them, and the first "
                           f"{sum(1 for task in tasks if task.get('tier') == 'all')} are the core everybody finishes"),
             ('Hand one in', f'`{prefix}submit 3 <answer>`, as you finish it and not at the end'),
             ('Stuck', f'`{prefix}hint 3` is the hint for task 3')]
    front = ['## Tonight', '', ' '.join(str(definition.get('scenario') or '').split()), '',
             '| To | Type |', '|---|---|'] + [f'| {name} | {what} |' for name, what in rows]
    if definition.get('objectives'):
        front += ['', '## After tonight you can', ''] + [f'- {line}' for line in definition['objectives']]
    return '\n'.join(front) + '\n\n' + str(definition.get('guide') or '')


# The lab guide, in a browser: what a spring night has where the fall had a deck. Any signed-in
# account may read it, the night before as well as on the night, and it carries nothing a
# task accepts - only what `c3t lab` prints. It does not reload itself: it is a page being read.
@app.get('/lab')
def lab(request: Request):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    try:
        with db() as conn:
            actor = signed_actor(request, conn)
            practice = queries.practice(conn, request.query_params.get('exercise_id'), actor=actor)
    except HTTPException as exc:
        return render('Lab guide', error=exc.detail, status=exc.status_code)
    except (psycopg.Error, OSError):
        return render('Lab guide', error='The database is temporarily unavailable; reload this page shortly.',
                      stale=True, status=503)
    definition = practice['definition'] or {}
    if not definition.get('guide'):
        return render('Lab guide', actor=actor, status=404,
                      error=(f"{practice['lesson']} on {practice['date']} is not a lab, so it has no guide."
                             if definition else
                             f"The lab for {practice['lesson']} on {practice['date']} is staged at 0300 the "
                             'night before. Come back then.'))
    article, contents = handbooks.to_html(lab_markup(practice))
    html = templates.get_template('lab.html').render(
        actor=actor, title=definition.get('title') or practice['lesson'],
        eyebrow=f"{practice['lesson']} - {practice['date']}", subtitle=definition.get('summary') or '',
        article=article, contents=contents)
    return HTMLResponse(html, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                                       'X-Content-Type-Options': 'nosniff',
                                       'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"})


@app.get('/health')
def health():
    with db() as conn:
        conn.execute('SELECT 1')
    return {'status':'ok','database':'ok'}

@app.get('/')
def tonight(request: Request):
    global PUBLIC_CACHE
    stale = not api_available()
    try:
        with db() as conn:
            data = queries.public_snapshot(conn)
            PUBLIC_CACHE = data
    except (psycopg.Error, OSError):
        data,stale = PUBLIC_CACHE,True
    return render('Tonight',data,stale=stale,projector=request.query_params.get('projector')=='1',
                  error='No previous snapshot is available yet.' if not data else None)

# Where a sign-in link is allowed to land. An allowlist and not a path, because `next` comes
# out of a URL a cadet was handed and an open redirect on a page that mints session cookies is
# how a credential ends up somewhere else.
LANDINGS = {'detail': '/detail/', 'drop': '/drop', 'console': '/console', 'desktop': '/desktop'}

@app.get('/auth/{token}')
def exchange(token: str, request: Request, next: str = 'detail'):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    if not re.fullmatch(r'[A-Za-z0-9_-]{40,100}',token):
        return render('Sign in',error='Invalid link. Run c3t web from SSH.',status=401)
    try:
        response = httpx.post(os.getenv('C3T_API_URL','http://c3t-api:8000')+'/internal/web-exchange',
                             json={'token':token},headers={'Authorization':'Bearer '+secret('C3T_WEB_KEY_FILE').decode()},timeout=5)
        if response.status_code!=200:
            return render('Sign in',error='This link expired, was already used, or your account was revoked. Run c3t web again.',status=401)
        response_data = response.json()
    except (httpx.HTTPError,ValueError):
        return render('Sign in',error='The API is unavailable. Existing browser sessions can still view the dashboard.',stale=True,status=503)
    result = RedirectResponse(LANDINGS.get(next,'/detail/'),status_code=303)
    result.set_cookie('c3t_session',response_data['session'],max_age=12*3600,secure=True,httponly=True,samesite='strict')
    result.headers['Cache-Control']='no-store'
    result.headers['Referrer-Policy']='no-referrer'
    return result

@app.get('/detail/{path:path}')
@app.get('/section/{section}')
@app.get('/cadet/{uid}')
@app.get('/async')
@app.get('/season')
@app.get('/range')
@app.get('/exercises')
def detail(request: Request, path: str='', section: str | None=None, uid: str | None=None):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    stale = not api_available()
    try:
        with db() as conn:
            a = signed_actor(request,conn)
            brief = brief_for(conn,a)
            route = request.url.path.removeprefix('/detail').strip('/') or 'self'
            if route=='self':
                route = 'cadet/'+a['uid']
            if route.startswith('cadet/'):
                uid = route.split('/',1)[1]
                c = get_cadet(conn,uid)
                if not can_view(a,c):
                    raise HTTPException(403,'You may view only your own account or your authorized section.')
                # A night has four Drill Boards, one per section, and counting all four as this
                # cadet's own produced nine unsatisfiable required tasks and three false tier
                # warnings on their record. Their own section's board stays: its drills are
                # manual sign-offs that belong to them, unlike the AAR, which drops boards
                # entirely because it counts nights rather than work.
                practices = conn.execute("SELECT * FROM practices WHERE date<=%s AND (definition IS NULL"
                                         " OR definition->>'origin' IS DISTINCT FROM 'section-plan'"
                                         " OR definition->>'section'=%s) ORDER BY date DESC",
                                         (local_date(),c['section'])).fetchall()
                data = {'cadet':{k:c[k] for k in ('uid','full_name','section')},
                        'progress':[{'practice':p['id'],'lesson':p['lesson'],**queries.progress(conn,p,c)} for p in practices],
                        'attendance':conn.execute('SELECT * FROM attendance WHERE uid=%s ORDER BY practice_id',(uid,)).fetchall(),
                        'notes':conn.execute('SELECT * FROM notes WHERE uid=%s ORDER BY practice_id',(uid,)).fetchall(),
                        'artifacts':conn.execute('SELECT DISTINCT practice_id,task_id,artifact_hash FROM submissions WHERE uid=%s AND artifact_hash IS NOT NULL',(uid,)).fetchall()}
                return render(c['full_name'],data,actor=a,stale=stale,brief=brief)
            if route.startswith('section/'):
                section = route.split('/',1)[1]
                if not is_staff(a) or (not is_admin(a) and section!=a['section']):
                    raise HTTPException(403,'Section detail is for its Section Leader and command staff.')
                p = queries.practice(conn,request.query_params.get('exercise_id'))
                data = {'practice':p['id'],'section_grid':True,
                        'grid_tasks':conn.execute('SELECT task_id,text,tier FROM tasks WHERE practice_id=%s ORDER BY task_id',(p['id'],)).fetchall(),
                        'progress':[queries.progress(conn,p,c) for c in queries.scoped_cadets(conn,a,section)],'attendance':queries.roster(conn,p,a,section)['roster']}
                return render(section.upper()+' section',data,actor=a,stale=stale,brief=brief)
            if route=='async':
                data = queries.async_rows(conn,a,request.query_params.get('window_id'))
                data['windows'] = conn.execute('SELECT * FROM htb_windows ORDER BY opens').fetchall()
                data['thm_history'] = [row for c in queries.scoped_cadets(conn,a) for row in conn.execute('SELECT uid,path,percent,reported_at,source,set_by FROM thm_progress WHERE uid=%s ORDER BY reported_at',(c['uid'],)).fetchall()]
                return render('Asynchronous training',data,actor=a,stale=stale,brief=brief)
            if route=='season':
                if not is_staff(a):
                    raise HTTPException(403,'Season reporting is for Section Leaders and command staff.')
                # DISTINCT: a night with four Drill Boards is five rows and was five
                # identical reports on the season page.
                practices = conn.execute('SELECT DISTINCT date FROM practices ORDER BY date').fetchall()
                # One report per practice date retains historic attendance and timing.
                data = {'reports':[queries.report(conn,a,str(p['date'])) for p in practices]}
                return render('Season',data,actor=a,stale=stale,brief=brief)
            if route=='range':
                if not is_admin(a):
                    raise HTTPException(403,'Range operations are restricted to command staff and platform owner.')
                # The brief is drawn as a list above; as a block of JSON under it, it is noise.
                data = {'health':conn.execute("SELECT * FROM health_state WHERE name<>'brief' ORDER BY name").fetchall(),
                        'show_brief':True,
                        'instances':conn.execute('SELECT * FROM instances WHERE destroyed_at IS NULL AND expires_at>now() ORDER BY expires_at').fetchall()}
                return render('Range operations',data,actor=a,stale=stale,brief=brief)
            if route=='exercises':
                data = {'exercises':conn.execute("SELECT id,date,lesson,kind,definition IS NOT NULL deployed,definition->>'opens' opens,definition->>'closes' closes,deployed_at FROM practices ORDER BY date").fetchall(),
                        'health':conn.execute("SELECT * FROM health_state WHERE name='verifier_ci'").fetchall() if is_staff(a) else []}
                return render('Exercises',data,actor=a,stale=stale,brief=brief)
            raise HTTPException(404,'No such dashboard page')
    except HTTPException as exc:
        return render('Dashboard',error=exc.detail,stale=stale,status=exc.status_code)
    except (psycopg.Error,OSError):
        # Fail closed if current account revocation cannot be checked. An API
        # outage alone does not take these pages down: they read Postgres directly.
        return render('Dashboard',error='The database is temporarily unavailable. Account access cannot be checked; reconnect shortly.',stale=True,status=503)

@app.get('/artifact/{sha}')
def artifact(sha: str, request: Request):
    redirect = tls_redirect(request)
    if redirect:
        return redirect
    if not re.fullmatch(r'[a-f0-9]{64}',sha):
        raise HTTPException(404,'Unknown artifact')
    with db() as conn:
        a = signed_actor(request,conn)
        owners = conn.execute('SELECT DISTINCT c.* FROM cadets c JOIN submissions s ON c.uid=s.uid WHERE s.artifact_hash=%s UNION SELECT c.* FROM cadets c JOIN htb_progress h ON c.uid=h.uid WHERE h.evidence_path=%s',(sha,sha)).fetchall()
        if not any(can_view(a,c) for c in owners):
            raise HTTPException(403,'Artifact is outside your authorized record')
    path = Path(os.getenv('C3T_ARTIFACTS','/srv/c3t/artifacts'))/sha
    if not path.is_file():
        raise HTTPException(404,'Artifact unavailable')
    return FileResponse(path,media_type='application/octet-stream',filename=sha,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
