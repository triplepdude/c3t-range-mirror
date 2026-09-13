"""Read-only dashboard. A separate process and SELECT-only database credentials.

The only call into the writing API exchanges one-time SSH-proven login tokens.
No task, roster, notes, or asynchronous mutation endpoints exist here.
"""
from datetime import datetime, timedelta
import os
from pathlib import Path
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
import psycopg

from .common import can_view, db, get_cadet, is_admin, is_staff, local_date, now, read_session, secret
from . import queries

ROOT = Path(__file__).parent
app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
templates = Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape(['html']))
PUBLIC_CACHE = None

def render(title, data=None, *, actor=None, stale=False, error=None, projector=False, status=200):
    html = templates.get_template('dashboard.html').render(title=title,data=data or {},actor=actor,
               stale=stale,error=error,projector=projector,generated=now())
    return HTMLResponse(html,status_code=status,headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
                         'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; base-uri 'none'"})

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
LANDINGS = {'detail': '/detail/', 'drop': '/drop'}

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
                return render(c['full_name'],data,actor=a,stale=stale)
            if route.startswith('section/'):
                section = route.split('/',1)[1]
                if not is_staff(a) or (not is_admin(a) and section!=a['section']):
                    raise HTTPException(403,'Section detail is for its Section Leader and command staff.')
                p = queries.practice(conn,request.query_params.get('exercise_id'))
                data = {'practice':p['id'],'section_grid':True,
                        'grid_tasks':conn.execute('SELECT task_id,text,tier FROM tasks WHERE practice_id=%s ORDER BY task_id',(p['id'],)).fetchall(),
                        'progress':[queries.progress(conn,p,c) for c in queries.scoped_cadets(conn,a,section)],'attendance':queries.roster(conn,p,a,section)['roster']}
                return render(section.upper()+' section',data,actor=a,stale=stale)
            if route=='async':
                data = queries.async_rows(conn,a,request.query_params.get('window_id'))
                data['windows'] = conn.execute('SELECT * FROM htb_windows ORDER BY opens').fetchall()
                data['thm_history'] = [row for c in queries.scoped_cadets(conn,a) for row in conn.execute('SELECT uid,path,percent,reported_at,source,set_by FROM thm_progress WHERE uid=%s ORDER BY reported_at',(c['uid'],)).fetchall()]
                return render('Asynchronous training',data,actor=a,stale=stale)
            if route=='season':
                if not is_staff(a):
                    raise HTTPException(403,'Season reporting is for Section Leaders and command staff.')
                # DISTINCT: a night with four Drill Boards is five rows and was five
                # identical reports on the season page.
                practices = conn.execute('SELECT DISTINCT date FROM practices ORDER BY date').fetchall()
                # One report per practice date retains historic attendance and timing.
                data = {'reports':[queries.report(conn,a,str(p['date'])) for p in practices]}
                return render('Season',data,actor=a,stale=stale)
            if route=='range':
                if not is_admin(a):
                    raise HTTPException(403,'Range operations are restricted to command staff and platform owner.')
                data = {'health':conn.execute('SELECT * FROM health_state ORDER BY name').fetchall(),
                        'instances':conn.execute('SELECT * FROM instances WHERE destroyed_at IS NULL AND expires_at>now() ORDER BY expires_at').fetchall()}
                return render('Range operations',data,actor=a,stale=stale)
            if route=='exercises':
                data = {'exercises':conn.execute("SELECT id,date,lesson,kind,definition IS NOT NULL deployed,definition->>'opens' opens,definition->>'closes' closes,deployed_at FROM practices ORDER BY date").fetchall(),
                        'health':conn.execute("SELECT * FROM health_state WHERE name='verifier_ci'").fetchall() if is_staff(a) else []}
                return render('Exercises',data,actor=a,stale=stale)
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
