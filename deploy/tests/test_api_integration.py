"""Real PostgreSQL acceptance flow.

Set C3T_TEST_DATABASE_URL to a disposable database. Each test uses a random schema
and drops ONLY that schema afterwards; no existing tables are modified.
The runner is replaced at the network boundary, so no Docker targets are launched.
"""
import base64
from contextlib import contextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import uuid

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import api,common,queries,web

def opened(minutes):
    """A window that opened this many minutes ago, but never before today began.

    An exercise has to open on its own date. Half an hour before 00:10 is yesterday, so for
    the first half hour of every day this file failed on a rule that was working.
    """
    instant = common.now()
    zone = __import__('zoneinfo').ZoneInfo(os.getenv('C3T_TIMEZONE','America/New_York'))
    midnight = instant.astimezone(zone).replace(hour=0,minute=0,second=0,microsecond=0)
    return max(instant-timedelta(minutes=minutes),midnight).isoformat()

@pytest.fixture
def platform(tmp_path,monkeypatch):
    url = os.getenv('C3T_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set C3T_TEST_DATABASE_URL for real PostgreSQL integration tests')
    schema = 'c3t_test_'+uuid.uuid4().hex
    with psycopg.connect(url,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    @contextmanager
    def test_db():
        with psycopg.connect(url,row_factory=dict_row,options='-c search_path='+schema) as conn:
            yield conn
    try:
        with test_db() as conn:
            conn.execute((Path(__file__).parents[1]/'schema.sql').read_text())
        monkeypatch.setattr(api,'db',test_db)
        monkeypatch.setattr(web,'db',test_db)
        monkeypatch.setattr(web,'api_available',lambda:False)
        for env in ('C3T_SECRET_FILE','C3T_HOST_KEY_FILE','C3T_WEB_KEY_FILE','C3T_WEB_SESSION_KEY_FILE'):
            path = tmp_path/env
            path.write_text(env+'x'*64)
            monkeypatch.setenv(env,str(path))
        monkeypatch.setenv('C3T_ARTIFACTS',str(tmp_path/'artifacts'))
        host = {'Authorization':'Bearer '+Path(os.environ['C3T_HOST_KEY_FILE']).read_text()}
        client = TestClient(api.app)
        cadets = [{'uid':u,'full_name':u.title(),'section':s,'roles':r,'index':i,'unix_uid':2000+i,'unix_gid':2000+i,'key_digest':'original'}
                  for i,(u,s,r) in enumerate([('alice','gold',[]),('bob','red',[]),('leader','gold',['section_leader']),('xo','black',['xo']),('demo','red',[]),('guest','gold',['guest'])],1)]
        response = client.post('/internal/roster',json={'cadets':cadets},headers=host)
        assert response.status_code==200,response.text
        instant = common.now()
        exercise = {'id':'test-exercise','date':str(common.local_date()),'lesson':'Test practice','title':'Test tasks','mode':'practice',
                    'opens':opened(30),'closes':(instant+timedelta(hours=2)).isoformat(),
                    'target':{'profile':'personal','ttl_minutes':90},'notes_required':True,
                    'tasks':[{'id':i,'tier':'all','text':'Task '+str(i),'verify':v,'points':10,**({'check':'check.sh'} if v=='script' else {})} for i,v in enumerate(('flag','script','artifact','manual'),1)]}
        assert client.post('/internal/exercises',json={'definition':exercise},headers=host).status_code==200
        # Ensure this test represents a session within the practice window.
        with test_db() as conn:
            conn.execute('UPDATE practices SET window_start=%s,window_end=%s',(instant-timedelta(hours=1),instant+timedelta(hours=1)))
        def runner(endpoint,payload):
            if endpoint=='/verify':
                return {'accepted':False,'error':True,'evidence':'Verifier crashed: platform fault, ask SL'}
            return {'instance_id':payload['uid']+'-test','target_ip':'172.24.1.20','profile':'personal','expires_at':(instant+timedelta(minutes=90)).isoformat()}
        monkeypatch.setattr(api,'runner',runner)
        tokens = {}
        for uid in ('alice','bob','leader','xo','demo','guest'):
            response = client.post('/internal/login',json={'uid':uid,'source_ip':'172.31.1.99','key_fp':'SHA256:test','session_id':uid},headers=host)
            assert response.status_code==200,response.text
            tokens[uid] = {'Authorization':'Bearer '+response.json()['token']}
        yield client,host,tokens,test_db,exercise,cadets
    finally:
        with psycopg.connect(url,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def test_four_verifiers_attendance_and_scope(platform):
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}
    for uid in ('alice','bob'):
        assert client.post('/v1/start',json=base,headers=tokens[uid]).status_code==200
    with test_db() as conn:
        assert conn.execute('SELECT count(*) count FROM attendance').fetchone()['count']==0
    roster = client.get('/v1/roster',params=base,headers=tokens['leader']).json()['roster']
    assert {r['uid'] for r in roster}=={'alice','leader','guest'}
    assert client.post('/v1/roster/confirm',json={**base,'statuses':{'bob':{'status':'present'}}},headers=tokens['leader']).status_code==403
    assert client.post('/v1/roster/confirm',json={**base,'statuses':{'alice':{'status':'excused','reason':'SAMI'}}},headers=tokens['leader']).status_code==200
    assert client.post('/v1/submit',json={**base,'task_id':1,'flag':common.flag('alice',exercise['id'],1)},headers=tokens['bob']).json()['accepted'] is False
    assert client.post('/v1/submit',json={**base,'task_id':1,'flag':common.flag('alice',exercise['id'],1)},headers=tokens['alice']).json()['accepted'] is True
    check = client.post('/v1/check',json={**base,'task_id':2},headers=tokens['alice']).json()
    assert check['verifier_error'] and not check['accepted']
    artifact = base64.b64encode(b'#!/bin/sh\necho done\n').decode()
    uploaded = client.post('/v1/upload',json={**base,'task_id':3,'data':artifact},headers=tokens['alice']).json()
    assert uploaded['accepted']
    download = client.get('/v1/artifact',params={'artifact_hash':uploaded['artifact_hash']},headers=tokens['leader'])
    assert download.status_code==200 and download.json()['data']==artifact
    assert client.get('/v1/artifact',params={'artifact_hash':uploaded['artifact_hash']},headers=tokens['bob']).status_code==403
    assert not client.post('/v1/upload',json={**base,'task_id':4,'data':artifact},headers=tokens['alice']).json()['accepted']
    for task in (2,4):
        assert client.post('/v1/review',json={**base,'uid':'alice','task_id':task,'accepted':True,'evidence':'Reviewed work and method'},headers=tokens['leader']).json()['accepted']
    assert client.post('/v1/review',json={**base,'uid':'bob','task_id':4,'accepted':True,'evidence':'Out of scope'},headers=tokens['leader']).status_code==403
    status = client.get('/v1/status',params=base,headers=tokens['alice']).json()
    assert status['progress']['tier_minimum'] and not status['progress']['released']
    assert client.post('/v1/notes',json={**base,'body':'My method and findings.'},headers=tokens['alice']).status_code==200
    assert client.get('/v1/status',params=base,headers=tokens['alice']).json()['progress']['released']
    assert client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':False,'evidence':'Correction: evidence insufficient'},headers=tokens['leader']).status_code==200
    assert not client.get('/v1/status',params=base,headers=tokens['alice']).json()['progress']['tier_minimum']
    report = client.get('/internal/report',params={'week':'true'},headers=host)
    assert report.status_code==200,report.text
    assert 'UNCONFIRMED' in report.json()['text'] and 'Median time' in report.json()['text']
    assert 'demo' not in report.json()['text']

def test_join_date_is_the_local_practice_date_not_the_database_servers(platform, monkeypatch):
    """A cadet added on a practice evening must still appear in that night's AAR.

    The cadets.joined default is CURRENT_DATE, which is the database server's date - UTC.
    Between 2000 local and midnight UTC those differ, so a roster sync in that window
    stamped a cadet with tomorrow, and queries.report drops anyone whose joined date is
    after the practice date. Roster sync runs within five minutes of an XO merge, which
    is exactly when a visitor gets enabled.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    with test_db() as conn:
        server_today = conn.execute('SELECT CURRENT_DATE AS d').fetchone()['d']
    local = server_today - timedelta(days=1)
    monkeypatch.setattr(api,'local_date',lambda: local)
    newcomer = {'uid':'carol','full_name':'Carol','section':'grey','roles':[],'index':7,
                'unix_uid':2007,'unix_gid':2007,'key_digest':'original'}
    assert client.post('/internal/roster',json={'cadets':cadets+[newcomer]},headers=host).status_code==200
    with test_db() as conn:
        joined = conn.execute("SELECT joined FROM cadets WHERE uid='carol'").fetchone()['joined']
    assert joined==local, 'joined must come from the platform clock, not the database server'
    # ... and an existing cadet's join date is history: a later sync must not move it.
    original = None
    with test_db() as conn:
        original = conn.execute("SELECT joined FROM cadets WHERE uid='alice'").fetchone()['joined']
    monkeypatch.setattr(api,'local_date',lambda: local+timedelta(days=3))
    assert client.post('/internal/roster',json={'cadets':cadets+[newcomer]},headers=host).status_code==200
    with test_db() as conn:
        assert conn.execute("SELECT joined FROM cadets WHERE uid='alice'").fetchone()['joined']==original

def test_async_provenance_revocation_and_single_use_web(platform):
    client,host,tokens,test_db,exercise,cadets = platform
    today = common.local_date()
    seed = {'windows':[{'id':'test-window','opens':str(today-timedelta(days=10)),'closes':str(today+timedelta(days=3))}],
            'assignments':[{'window_id':'test-window','section':s,'machine':'Training box','ai_allowed':False} for s in common.SECTIONS],
            'targets':[{'window_id':'test-window','section':'gold','path':'WEBEX','percent':42}]}
    assert client.post('/internal/async-load',json=seed,headers=host).status_code==200
    no_notes = client.post('/v1/htb/root',json={},headers=tokens['alice'])
    assert no_notes.status_code==422 and 'writeup' in no_notes.text
    assert client.post('/v1/htb/root',json={'writeup':'Method and findings'},headers=tokens['alice']).json()['source']=='self'
    assert client.post('/v1/htb/review',json={'uid':'alice','accepted':True},headers=tokens['leader']).status_code==200
    row = client.get('/v1/htb',headers=tokens['alice']).json()['cadets'][0]
    assert row['source']=='section_leader'
    assert client.post('/v1/thm',json={'uid':'bob','percent':55},headers=tokens['leader']).status_code==403
    assert client.post('/v1/thm',json={'uid':'alice','percent':55},headers=tokens['leader']).json()['source']=='section_leader'
    minted = client.post('/v1/web',json={},headers=tokens['alice']).json()['url'].rsplit('/',1)[1]
    web_key = {'Authorization':'Bearer '+Path(os.environ['C3T_WEB_KEY_FILE']).read_text()}
    exchanged = client.post('/internal/web-exchange',json={'token':minted},headers=web_key)
    assert exchanged.status_code==200
    assert client.post('/internal/web-exchange',json={'token':minted},headers=web_key).status_code==401
    expired = client.post('/v1/web',json={},headers=tokens['alice']).json()['url'].rsplit('/',1)[1]
    with test_db() as conn:
        conn.execute('UPDATE web_tokens SET expires_at=now()-interval \'1 second\' WHERE digest=%s',(common.digest(expired),))
    assert client.post('/internal/web-exchange',json={'token':expired},headers=web_key).status_code==401
    browser = TestClient(web.app,base_url='https://172.31.1.2')
    browser.cookies.set('c3t_session',exchanged.json()['session'])
    own = browser.get('/cadet/alice')
    assert own.status_code==200,own.text
    assert 'STALE' in own.text  # API stopped; direct read-only database still works.
    assert browser.get('/cadet/bob').status_code==403
    public = browser.get('/')
    assert public.status_code==200
    assert 'alice' not in public.text and 'bob' not in public.text and 'Attendance</h2>' not in public.text
    cadets[0]['key_digest']='rotated'
    assert client.post('/internal/roster',json={'cadets':cadets},headers=host).status_code==200
    assert client.get('/v1/status',headers=tokens['alice']).status_code==401
    assert browser.get('/cadet/alice').status_code==401

def test_assessment_gates_and_immutability(platform):
    client,host,tokens,test_db,exercise,cadets = platform
    exercise['id']='assessment-test'; exercise['mode']='assessment'; exercise['tasks'][-1]['points']=15
    assert client.post('/internal/exercises',json={'definition':exercise},headers=host).status_code==200
    base = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==403
    assert client.post('/v1/attest',json={**base,'statement':api.ATTESTATION},headers=tokens['alice']).status_code==200
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==200
    assert client.post('/v1/hint',json={**base,'hint_id':1},headers=tokens['alice']).status_code==403
    exercise['source_commit']='new-main-commit-same-instrument'
    assert client.post('/internal/exercises',json={'definition':exercise},headers=host).status_code==200
    exercise['title']='Changed in place'
    assert client.post('/internal/exercises',json={'definition':exercise},headers=host).status_code==409

def test_database_constraints_prevent_invalid_records(platform):
    _,_,_,test_db,_,_ = platform
    with pytest.raises(psycopg.errors.CheckViolation):
        with test_db() as conn:
            conn.execute("INSERT INTO thm_progress(uid,path,percent,source) VALUES('alice','WEBEX',101,'self')")
    with pytest.raises(psycopg.errors.CheckViolation):
        with test_db() as conn:
            conn.execute("INSERT INTO attendance(practice_id,uid,section,status,reason,confirmed_by) VALUES('test-exercise','alice','gold','excused','','leader')")
    with pytest.raises(psycopg.errors.CheckViolation):
        with test_db() as conn:
            conn.execute("INSERT INTO attendance(practice_id,uid,section,status,confirmed_by) VALUES('test-exercise','alice','gold','excused','leader')")

def test_all_dashboard_views_render_with_api_down_and_readonly_db(platform,monkeypatch):
    client,host,tokens,test_db,exercise,cadets = platform
    @contextmanager
    def readonly_db():
        with test_db() as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            yield conn
    monkeypatch.setattr(web,'db',readonly_db)
    browser = TestClient(web.app,base_url='https://172.31.1.2')
    browser.cookies.set('c3t_session',common.sign_session('xo',1,int((common.now()+timedelta(hours=1)).timestamp())))
    for path in ('/','/section/gold','/cadet/alice','/async','/season','/range','/exercises','/detail/'):
        response = browser.get(path)
        assert response.status_code==200,(path,response.text)
        assert 'STALE' in response.text

def test_exercise_window_and_teardown_callback(platform):
    client,host,tokens,test_db,exercise,cadets = platform
    body = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=body,headers=tokens['alice']).status_code==200
    assert client.post('/internal/instances-destroyed',json={},headers=host).status_code==422
    assert client.post('/internal/instances-destroyed',json={**body,'uid':'alice'},headers=host).json()['destroyed']==1
    assert client.post('/v1/extend',json=body,headers=tokens['alice']).status_code==409
    with test_db() as conn:
        conn.execute("UPDATE practices SET definition=jsonb_set(definition,'{closes}',to_jsonb((now()-interval '1 second')::text)) WHERE id=%s",(exercise['id'],))
    assert client.post('/v1/start',json=body,headers=tokens['alice']).status_code==409


def test_a_section_leader_can_award_part_marks_on_any_task(platform):
    """Scoring a task, rather than passing or failing it.

    Every mark before this was all or nothing, so a Section Leader looking at work that was
    most of the way there had to call it a pass or a zero and put the truth in the rationale,
    where nothing could count it. A score is the points awarded; `accepted` stays the separate
    question of whether they met the bar, because that is what the tier minimum reads.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==200

    # Task 4 is manual and worth 10. Part marks on work that passed.
    scored = client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                            'score':6,'evidence':'ran it, no reasoning'},
                         headers=tokens['leader'])
    assert scored.status_code==200, scored.text
    assert scored.json()['score']==6

    grid = client.get('/v1/status',params=base,headers=tokens['alice']).json()['progress']
    task4 = next(t for t in grid['tasks'] if t['task_id']==4)
    assert task4['status']=='complete'          # they met the bar
    assert task4['points']==10                  # what it was worth
    assert task4['awarded']==6                  # what they got
    assert task4['scored_by_hand'] is True

    # A pass with no score is still worth full marks, exactly as before scoring existed.
    assert client.post('/v1/review',json={**base,'uid':'alice','task_id':1,'accepted':True,
                                          'evidence':'correct'},headers=tokens['leader']).status_code==200
    grid = client.get('/v1/status',params=base,headers=tokens['alice']).json()['progress']
    task1 = next(t for t in grid['tasks'] if t['task_id']==1)
    assert task1['awarded']==task1['points'] and task1['scored_by_hand'] is False

    # A later decision that names no score clears the earlier one, or a Section Leader could
    # never undo a partial mark except by inventing another number.
    assert client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                          'evidence':'talked it through, full marks'},
                       headers=tokens['leader']).status_code==200
    grid = client.get('/v1/status',params=base,headers=tokens['alice']).json()['progress']
    task4 = next(t for t in grid['tasks'] if t['task_id']==4)
    assert task4['awarded']==10 and task4['scored_by_hand'] is False


def test_a_score_outside_the_tasks_points_is_refused(platform):
    """The refusal names the number, because the person typing it is marking under time."""
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==200
    for bad in (11, -1, 'six', 4.5):
        answer = client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                                'score':bad,'evidence':'x'},headers=tokens['leader'])
        assert answer.status_code!=200, f'{bad!r} was accepted as a score'
    assert '0 to 10' in client.post('/v1/review',json={**base,'uid':'alice','task_id':4,
                                    'accepted':True,'score':11,'evidence':'x'},
                                    headers=tokens['leader']).text


def test_a_cadet_cannot_score_their_own_task(platform):
    """Scoring is a staff act and a manual decision still has to come from somebody else."""
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==200
    assert client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                          'score':10,'evidence':'me'},
                       headers=tokens['alice']).status_code==403
    assert client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                          'score':10,'evidence':'mate'},
                       headers=tokens['bob']).status_code==403


def test_deploy_and_the_schedule_seed_agree_on_the_attendance_window(platform):
    """The window is what turns a login into attendance evidence, and it had two definitions.

    export_lessons.py seeds 1620 - ten minutes early, deliberately, so a cadet who sits down
    and connects before the block counts. api.deploy hardcoded 1630. ON CONFLICT does not
    update the window, so they only ever disagreed when the practice row was absent, which is
    what `c3tctl retire` leaves behind. Retiring and redeploying 16 SEP on the day moved that
    night's window forward ten minutes and two early logins recorded nothing.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    fresh = dict(exercise, id='window-check')
    assert client.post('/internal/exercises',json={'definition':fresh},headers=host).status_code==200
    with test_db() as conn:
        row = conn.execute("SELECT window_start,window_end FROM practices WHERE id='window-check'").fetchone()
    # Converted before comparing: a timestamptz comes back in the session's zone, which is UTC
    # here, so reading .hour off it asks what time it is in the wrong place.
    from zoneinfo import ZoneInfo
    here = ZoneInfo('America/New_York')
    begin, end = row['window_start'].astimezone(here), row['window_end'].astimezone(here)
    assert (begin.hour, begin.minute) == (16, 20), begin
    assert (end.hour, end.minute) == (18, 20), end

def test_the_web_drop_can_hand_a_file_to_a_task(platform, monkeypatch):
    """A laptop upload has to reach a task, not just a shelf.

    The drop page existed so a cadet could hand in a screenshot from the machine that took
    it, but its only outcome for task work was "Stored. Attach it with c3t upload" - which
    sends them back to the terminal to do the step they came here to avoid. The file had
    arrived; nothing was graded.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    with test_db() as conn:
        alice = api.get_cadet(conn, 'alice')
    monkeypatch.setattr(api, 'drop_actor', lambda request: alice)
    payload = {'filename':'evidence.txt','data':base64.b64encode(b'the output of id\n').decode(),
               'note':'from my laptop'}
    headers = {'X-C3T-Drop':'1'}

    # An upload before `c3t start` is refused for the same reason it is on the command line.
    refused = client.post('/drop', json={**payload,'purpose':'task','task_id':4}, headers=headers)
    assert refused.status_code == 409, refused.text

    assert client.post('/v1/start', json={'exercise_id':exercise['id']}, headers=tokens['alice']).status_code == 200

    # Task 4 is manual. It takes a file, and the point of taking it is that the upload is
    # what puts the work in front of a Section Leader.
    filed = client.post('/drop', json={**payload,'purpose':'task','task_id':4}, headers=headers)
    assert filed.status_code == 200, filed.text
    assert filed.json()['accepted'] is False
    assert 'review' in filed.json()['message']
    assert filed.json()['artifact_hash']

    with test_db() as conn:
        row = conn.execute('SELECT * FROM submissions WHERE uid=%s AND task_id=4',('alice',)).fetchone()
    assert row is not None, 'the web upload never reached the submissions table'
    assert row['artifact_hash'] == filed.json()['artifact_hash']
    assert 'Awaiting Section Leader review' in row['evidence']

    # A flag task does not take a file, and says so rather than storing it anyway.
    wrong = client.post('/drop', json={**payload,'purpose':'task','task_id':1}, headers=headers)
    assert wrong.status_code == 422, wrong.text
    assert 'does not accept an artifact' in wrong.json()['detail']

    # No task chosen is a refusal, not a traceback.
    blank = client.post('/drop', json={**payload,'purpose':'task'}, headers=headers)
    assert blank.status_code == 422, blank.text

    # The page offers the two uploadable tasks and nothing else.
    page = client.get('/drop')
    assert page.status_code == 200, page.text
    assert 'value="task"' in page.text
    assert '<option value="3">' in page.text and '<option value="4">' in page.text
    assert '<option value="1">' not in page.text and '<option value="2">' not in page.text

    # "Just keep it" files nothing against anything, and its message tells the cadet to fetch
    # the file on the box. So the cadet who dropped it can, and nobody else can.
    kept = client.post('/drop', json={**payload,'data':base64.b64encode(b'kept for later\n').decode(),
                                      'purpose':'keep'}, headers=headers)
    assert kept.status_code == 200, kept.text
    wanted = {'artifact_hash': kept.json()['artifact_hash']}
    mine = client.get('/v1/artifact', params=wanted, headers=tokens['alice'])
    assert mine.status_code == 200, mine.text
    assert base64.b64decode(mine.json()['data']) == b'kept for later\n'
    assert client.get('/v1/artifact', params=wanted, headers=tokens['bob']).status_code == 403

def test_a_section_with_no_thm_licences_is_exempt_for_the_semester(platform):
    """Exemption is section-level and window-independent, so it survives new windows."""
    client,host,tokens,test_db,exercise,cadets = platform
    today = str(common.local_date())
    with test_db() as conn:
        conn.execute("INSERT INTO htb_windows(id,opens,closes) VALUES('W1',%s,%s)",
                     (today, str(common.local_date()+timedelta(days=20))))

    def sections_of_exempt():
        rows = client.get('/v1/async', headers=tokens['xo']).json()['cadets']
        return {c['uid']: c['thm_exempt'] for c in rows}

    assert not any(sections_of_exempt().values()), 'nobody is exempt before it is set'

    # A reason is required: this row outlives whoever set it.
    blank = client.post('/internal/thm-exemptions', json={'section':'gold'}, headers=host)
    assert blank.status_code == 422, blank.text

    bad = client.post('/internal/thm-exemptions', json={'section':'purple','reason':'x'}, headers=host)
    assert bad.status_code == 422, bad.text

    set_it = client.post('/internal/thm-exemptions',
                         json={'section':'gold','reason':'not enough licences'}, headers=host)
    assert set_it.status_code == 200, set_it.text
    assert set_it.json()['exempt'] is True

    flags = sections_of_exempt()
    by_section = {c['uid']: c['section'] for c in cadets}
    for uid, exempt in flags.items():
        assert exempt == (by_section[uid] == 'gold'), f'{uid} exemption follows its section'

    # A window added later is covered without anybody setting it again - the point of
    # hanging this off the section rather than off the window.
    with test_db() as conn:
        conn.execute("INSERT INTO htb_windows(id,opens,closes) VALUES('W2',%s,%s)",
                     (today, str(common.local_date()+timedelta(days=40))))
    later = client.get('/v1/async', headers=tokens['xo'], params={'window_id':'W2'}).json()['cadets']
    assert any(c['thm_exempt'] for c in later), 'a new window lost the exemption'

    listed = client.get('/internal/thm-exemptions', headers=host).json()['exemptions']
    assert [row['section'] for row in listed] == ['gold']
    assert listed[0]['reason'] == 'not enough licences'

    cleared = client.post('/internal/thm-exemptions', json={'section':'gold','clear':True}, headers=host)
    assert cleared.status_code == 200 and cleared.json()['exempt'] is False, cleared.text
    assert not any(sections_of_exempt().values()), 'clearing left somebody exempt'
    assert client.get('/internal/thm-exemptions', headers=host).json()['exemptions'] == []

def test_only_staff_can_replace_a_published_deck(platform, monkeypatch, tmp_path):
    """/decks/ has no login in front of it, so this endpoint is the whole gate.

    Nothing here reaches the served directory: c3t-api runs as uid 10001 and /srv/c3t/decks
    is root's. A pass means the bytes are staged for the root-owned publisher, which runs
    the checks that need the database and the schedule.
    """
    import base64 as _b64, io as _io, zipfile as _zip
    client,host,tokens,test_db,exercise,cadets = platform

    def deck(declared='presentationml.presentation.main+xml'):
        buf = _io.BytesIO()
        with _zip.ZipFile(buf,'w',_zip.ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml', f'<Types>{declared}</Types>')
            z.writestr('ppt/presentation.xml','<p/>')
        return _b64.b64encode(buf.getvalue()).decode()

    staging = tmp_path/'deck-uploads'
    monkeypatch.setattr(api,'DECK_UPLOADS',staging)
    today = str(common.local_date())
    body = {'date':today,'filename':'whatever they called it.pptx','data':deck()}
    H = {'X-C3T-Deck':'1'}

    def as_person(uid):
        with test_db() as conn:
            return api.get_cadet(conn,uid)

    # A cadet holds a perfectly valid session. That is not the same as being staff.
    monkeypatch.setattr(api,'drop_actor',lambda request: as_person('alice'))
    assert client.post('/decks/upload',json=body,headers=H).status_code == 403
    assert client.get('/decks/upload').status_code == 403

    monkeypatch.setattr(api,'drop_actor',lambda request: as_person('leader'))
    page = client.get('/decks/upload')
    assert page.status_code == 200 and 'Replace a practice deck' in page.text

    # CSRF: the page header and the origin both have to say this page asked for it.
    assert client.post('/decks/upload',json=body).status_code == 400
    assert client.post('/decks/upload',json=body,
                       headers={**H,'Origin':'https://evil.example'}).status_code == 400

    for bad,why in ((_b64.b64encode(b'<html>').decode(),'html'),
                    (deck('wordprocessingml.document.main+xml'),'a spoofed docx')):
        refused = client.post('/decks/upload',json={**body,'data':bad},headers=H)
        assert refused.status_code == 422, f'{why} was accepted: {refused.text}'

    # "2026-13-99" passes \d{4}-\d{2}-\d{2} and is not a day. Without the calendar check it
    # reached Postgres and came back a 500, blaming the platform for its own missing check.
    for bad_date in ('2026-13-99','２０２６-09-21','2030-01-01','../../etc'):
        refused = client.post('/decks/upload',json={**body,'date':bad_date},headers=H)
        assert refused.status_code == 422, f'{bad_date!r} was accepted: {refused.text}'

    ok = client.post('/decks/upload',json=body,headers=H)
    assert ok.status_code == 200, ok.text
    staged = staging/f'{today}.pptx'
    assert staged.is_file(), 'the deck was accepted and not staged'
    assert 'whatever' not in staged.name, 'the upload named its own file'
    assert json.loads((staging/f'{today}.json').read_text())['by'] == 'leader'
    with test_db() as conn:
        row = conn.execute("SELECT * FROM audit_log WHERE action='deck.upload'").fetchone()
    assert row and row['actor'] == 'leader'

def test_roster_sync_audits_what_changed_and_stays_quiet_otherwise(platform):
    """The audit log is for changes; that a periodic job ran is what journald is for.

    This wrote a row naming all thirty-three accounts on every run, and the timer runs every
    five minutes whether anybody merged anything or not. By mid-October 13,843 of 19,551 rows
    - 70.8% of the forensic record - were identical no-ops, and the events worth having (a
    session invalidated, an exercise started, a deck replaced) were buried among them.
    """
    client,host,tokens,test_db,exercise,cadets = platform

    def audit_rows():
        with test_db() as conn:
            return conn.execute("SELECT * FROM audit_log WHERE action='roster.sync'"
                                ' ORDER BY id').fetchall()

    def auth_version(uid):
        with test_db() as conn:
            return conn.execute('SELECT auth_version FROM cadets WHERE uid=%s',
                                (uid,)).fetchone()['auth_version']

    settled = len(audit_rows())
    before = auth_version('alice')

    # The fixture's own sync already ran. Repeating it must add nothing.
    for _ in range(3):
        assert client.post('/internal/roster',json={'cadets':cadets},headers=host).status_code==200
    assert len(audit_rows()) == settled, 'a sync that changed nothing wrote an audit row'
    assert auth_version('alice') == before, 'a no-op sync invalidated a session'

    moved = [dict(c, section='black') if c['uid']=='alice' else c for c in cadets]
    assert client.post('/internal/roster',json={'cadets':moved},headers=host).status_code==200
    rows = audit_rows()
    assert len(rows) == settled + 1, 'a real change was not audited'
    assert rows[-1]['data']['updated'] == ['alice'], rows[-1]['data']
    assert auth_version('alice') == before + 1, 'a section move must still log them out'

    dropped = [c for c in moved if c['uid'] != 'bob']
    result = client.post('/internal/roster',json={'cadets':dropped},headers=host)
    assert result.json()['deactivated'] == 1, result.json()
    assert audit_rows()[-1]['data']['deactivated'] == ['bob'], audit_rows()[-1]['data']

def test_a_targetless_board_can_still_hand_in_its_graded_drills(platform):
    """There is nothing to start, so requiring a start was a dead end, not a safeguard.

    A Drill Board whose plan declines a box is not written under /srv/c3t/exercises, so
    runner.manifest() cannot resolve it and `c3t start` refuses - correctly. But submit
    required an instance too, so a platform-graded drill on such a board could not be handed
    in by any route. All four boards on 08 OCT were this shape and carried two or three
    answer and flag drills each: ten drills the platform was ready to mark and nobody could
    submit.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    today = str(common.local_date())
    instant = common.now()
    board = {'id':f'section-{today}-gold','date':today,'lesson':'Docker',
             'title':'Gold drills','mode':'practice','origin':'section-plan','section':'gold',
             'opens':opened(10),
             'closes':(instant+timedelta(hours=2)).isoformat(),
             'target':{'profile':'none','ttl_minutes':65},'notes_required':False,
             'tasks':[{'id':1,'tier':'all','text':'Name the port','verify':'answer',
                       'points':10,'answers':['8080']}]}
    assert client.post('/internal/exercises',json={'definition':board},headers=host).status_code==200

    start = client.post('/v1/start',json={'exercise_id':board['id']},headers=tokens['alice'])
    assert start.status_code == 409, 'a board with no box has nothing to start'
    assert 'no target' in start.json()['detail'].lower()
    with test_db() as conn:
        assert conn.execute('SELECT count(*) c FROM instances WHERE practice_id=%s',
                            (board['id'],)).fetchone()['c'] == 0

    ok = client.post('/v1/submit',json={'exercise_id':board['id'],'task_id':1,'flag':'8080'},
                     headers=tokens['alice'])
    assert ok.status_code == 200, ok.text
    assert ok.json()['accepted'] is True, ok.text

    wrong = client.post('/v1/submit',json={'exercise_id':board['id'],'task_id':1,'flag':'9999'},
                        headers=tokens['alice'])
    assert wrong.json()['accepted'] is False, 'a wrong answer must still be wrong'

    # And an exercise that does have a box still requires the box to be up.
    boxed = {**board,'id':f'section-{today}-grey','section':'grey','title':'Grey drills',
             'target':{'profile':'personal','ttl_minutes':65,'catalogue':'linux-box'}}
    assert client.post('/internal/exercises',json={'definition':boxed},headers=host).status_code==200
    refused = client.post('/v1/submit',json={'exercise_id':boxed['id'],'task_id':1,'flag':'8080'},
                          headers=tokens['alice'])
    assert refused.status_code == 409 and 'start' in refused.json()['detail'].lower(), refused.text

def test_the_review_queue_drains_when_somebody_decides(platform):
    """submissions is append-only, so a sign-off adds a row rather than marking the upload.

    Keyed off the upload row's own reviewed_by, the queue never emptied: a hand-in stayed
    listed after it was accepted, and the brief's "oldest for N days" counted up for ever.
    """
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code==200
    upload = {**base,'task_id':4,'filename':'w.txt',
              'data':base64.b64encode(b'the work').decode()}

    def queue():
        return client.get('/v1/review',params=base,headers=tokens['leader']).json()['waiting']

    assert queue() == []
    assert client.post('/v1/upload',json=upload,headers=tokens['alice']).status_code==200
    assert len(queue()) == 1, 'an upload has to reach the queue'

    signed = client.post('/v1/review',json={**base,'uid':'alice','task_id':4,
                                            'accepted':True,'evidence':'looks right'},
                         headers=tokens['leader'])
    assert signed.status_code == 200, signed.text
    assert queue() == [], 'the queue did not drain on a sign-off'

    # A re-submission is waiting again; a rejection clears it again; the fix comes back.
    assert client.post('/v1/upload',json=upload,headers=tokens['alice']).status_code==200
    assert len(queue()) == 1, 'a later upload must reappear'
    client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':False,
                                   'evidence':'redo the third part'},headers=tokens['leader'])
    assert queue() == [], 'a rejection is a decision too'
    assert client.post('/v1/upload',json=upload,headers=tokens['alice']).status_code==200
    assert len(queue()) == 1, 'the fix after a rejection is waiting again'

def test_a_whole_practice_night_works_end_to_end(platform):
    """The composition test. Every piece below had its own test and still did not fit.

    Today's defects were each invisible to a unit test of the thing they were in: the review
    queue drained in no test because no test signed anything off and then looked again. This
    walks one night in order - log in, read the night, be refused before the block, hand in a
    board drill with no box, upload a manual task, find it as staff, sign it off with a part
    mark, see it land - and asserts the boundaries hold throughout.
    """
    import base64 as _b64
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}

    # Logging in is the roll.
    with test_db() as conn:
        assert conn.execute('SELECT count(*) c FROM attendance_events WHERE uid=%s',
                            ('alice',)).fetchone()['c'] >= 1

    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code == 200
    upload = {**base,'task_id':4,'filename':'proof.txt','note':'ran both commands',
              'data':_b64.b64encode(b'id; ip -br a').decode()}
    assert client.post('/v1/upload',json=upload,headers=tokens['alice']).status_code == 200

    # The cadet sees it waiting on a person, not failed.
    tasks = client.get('/v1/tasks',params=base,headers=tokens['alice']).json()['tasks']
    assert next(t['status'] for t in tasks if t['task_id']==4) == 'awaiting_review'

    # Staff find it without being told who or which task, and the note travels with it.
    queue = client.get('/v1/review',params=base,headers=tokens['leader']).json()['waiting']
    assert len(queue) == 1, queue
    assert 'ran both commands' in (queue[0]['evidence'] or ''), queue[0]

    signed = client.post('/v1/review',json={**base,'uid':'alice','task_id':4,'accepted':True,
                                            'score':8,'evidence':'both present'},
                         headers=tokens['leader'])
    assert signed.status_code == 200, signed.text
    assert client.get('/v1/review',params=base,headers=tokens['leader']).json()['waiting'] == []

    after = client.get('/v1/tasks',params=base,headers=tokens['alice']).json()['tasks']
    row = next(t for t in after if t['task_id']==4)
    assert row['status'] == 'complete' and row['awarded'] == 8 and row['scored_by_hand'], row

    # And the boundaries hold.
    mine = client.post('/v1/review',json={**base,'uid':'alice','task_id':1,'accepted':True,
                                          'evidence':'me'},headers=tokens['alice'])
    assert mine.status_code in (403,404), 'a cadet signed off their own work'
    assert client.get('/v1/review',params={**base,'uid':'leader'},
                      headers=tokens['alice']).status_code == 403

def test_a_cadet_cannot_take_the_api_down_with_one_request(platform):
    """A cadet's CLI talks to the API directly, so nginx's body caps never apply to it.

    Every size check in api.py runs inside a handler - after Starlette has buffered the whole
    body into memory. One POST declaring a 1.5 GiB body against a 1 GiB container with a
    single uvicorn worker is an outage for all 34 cadets, and `restart: unless-stopped` makes
    it a loop. The ceiling has to be enforced before the body is read.

    The other half of this test matters as much: the obvious fix is a blanket /v1 limit, and
    /v1/{command:path} is ONE route, so a blanket limit either permits an upload (and is no
    limit) or breaks `c3t notes` and `c3t upload`.
    """
    import base64 as _b64
    client,host,tokens,test_db,exercise,cadets = platform
    base = {'exercise_id':exercise['id']}

    # Legitimate and large: both of these must still work.
    assert client.post('/v1/notes',json={**base,'body':'x'*200000},
                       headers=tokens['alice']).status_code == 200
    # json escapes non-ASCII as \uXXXX, so this is a ~1.2 MB body for a real deliverable.
    assert client.post('/v1/notes',json={**base,'body':'漢'*200000},
                       headers=tokens['alice']).status_code == 200
    assert client.post('/v1/start',json=base,headers=tokens['alice']).status_code == 200
    just_under = _b64.b64encode(b'\0'*(10*1024*1024 - 16)).decode()
    assert client.post('/v1/upload',json={**base,'task_id':3,'filename':'f.bin',
                                          'data':just_under},
                       headers=tokens['alice']).status_code == 200

    # Oversized: refused before anything is stored.
    for payload, where in (
            ({**base,'body':'y'*9_000_000}, '/v1/notes'),
            ({**base,'task_id':1,'flag':'z'*900_000}, '/v1/submit'),
            ({**base,'task_id':3,'filename':'f','data':_b64.b64encode(b'\0'*(20*1024*1024)).decode()},
             '/v1/upload')):
        refused = client.post(where,json=payload,headers=tokens['alice'])
        assert refused.status_code == 413, f'{where} accepted an oversized body: {refused.status_code}'
        assert 'Nothing was stored' in refused.text

    # And a body that simply arrives large, whatever it declared.
    raw = client.post('/v1/submit',content=b'{"flag":"' + b'q'*300_000 + b'"}',
                      headers={**tokens['alice'],'Content-Type':'application/json'})
    assert raw.status_code == 413, raw.status_code

def test_the_body_ceiling_matches_what_each_handler_already_allows():
    """A ceiling below a documented limit is a feature removed, not a defence added."""
    from app.api import body_ceiling, MAX_ARTIFACT, MAX_DECK
    assert body_ceiling('/v1/upload') > 4 * ((MAX_ARTIFACT + 2) // 3), 'would break c3t upload'
    assert body_ceiling('/decks/upload') > 4 * ((MAX_DECK + 2) // 3), 'would break a 30 MiB deck'
    assert body_ceiling('/v1/notes') > 200000 * 6, 'would break a note in a non-Latin script'
    assert body_ceiling('/v1/submit') < body_ceiling('/v1/upload'), 'a flag is not a file'
    assert body_ceiling('/anything/else') <= 64 * 1024
