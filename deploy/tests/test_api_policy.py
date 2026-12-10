"""Critical pure policy and HTTP boundary regressions; no server needed."""
from datetime import timedelta
import io
import json
from pathlib import Path
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import api, common, colours, queries, web

@pytest.fixture
def keys(tmp_path,monkeypatch):
    for key in ('C3T_SECRET_FILE','C3T_HOST_KEY_FILE','C3T_RUNNER_KEY_FILE','C3T_WEB_KEY_FILE','C3T_WEB_SESSION_KEY_FILE'):
        path = tmp_path/key
        path.write_text(key+'x'*64)
        monkeypatch.setenv(key,str(path))

def cadet(uid='cadet',section='grey',roles=None):
    return {'uid':uid,'section':section,'roles':roles or []}

def definition():
    return {'id':'test-exercise','date':'2026-09-21','lesson':'Test','title':'Test','mode':'practice',
            'opens':'2026-09-21T17:50:00-04:00','closes':'2026-10-01T20:00:00-04:00',
            'target':{'profile':'personal'},'tasks':[{'id':1,'tier':'all','text':'Flag','verify':'flag','points':10}]}

def test_tier_ladder_and_above_tier():
    assert common.TIERS['grey+']=={'grey','gold','black'}
    assert common.TIERS['gold+']=={'gold','black'}
    assert common.required({'tier':'all'},'red')
    assert not common.required({'tier':'black'},'red')

def test_section_scope_and_guest_role_override():
    leader = cadet('sl','gold',['section_leader'])
    assert common.can_view(leader,cadet('own','gold'))
    assert not common.can_view(leader,cadet('other','grey'))
    with pytest.raises(HTTPException):
        common.require_staff(leader,cadet('other','grey'))
    guest = cadet('guest','gold',['guest','xo','section_leader'])
    assert not common.is_admin(guest)
    assert not common.can_view(guest,cadet('other','gold'))

def test_section_leader_authority_stops_at_the_coaches():
    leader = cadet('sl','gold',['section_leader'])
    coach = cadet('coach','gold',['platform_owner'])
    # A coach carries a section only because an enabled roster entry needs one to set a
    # tier minimum. A cadet does not grade the coach who is standing behind them.
    assert not common.can_view(leader,coach)
    with pytest.raises(HTTPException):
        common.require_staff(leader,coach)
    # The XO and the CIC are cadets in a section and stay on its attendance roster.
    assert common.can_view(leader,cadet('xo','gold',['xo']))
    assert common.can_view(leader,cadet('cic','gold',['cic']))
    # The coach loses nothing: admin authority is section-wide and covers themselves.
    assert common.can_view(coach,coach)
    assert common.can_view(coach,cadet('other','red'))

def test_flags_bind_account_exercise_and_task(keys):
    flag = common.flag('alice','lesson-a',1)
    assert flag.startswith('flag{c3t_')
    assert flag!=common.flag('bob','lesson-a',1)
    assert flag!=common.flag('alice','lesson-b',1)
    assert flag!=common.flag('alice','lesson-a',2)

def test_session_signature_expiry_and_tampering(keys):
    token = common.sign_session('alice',4,int((common.now()+timedelta(hours=1)).timestamp()))
    assert common.read_session(token)['uid']=='alice'
    with pytest.raises(HTTPException):
        common.read_session(token[:-1]+('0' if token[-1]!='0' else '1'))
    with pytest.raises(HTTPException):
        common.read_session(common.sign_session('alice',4,1))

def test_host_and_web_credentials_cannot_cross_scopes(keys):
    client = TestClient(api.app)
    host = Path(__import__('os').environ['C3T_HOST_KEY_FILE']).read_text()
    web_key = Path(__import__('os').environ['C3T_WEB_KEY_FILE']).read_text()
    assert client.post('/internal/roster',json={'cadets':[]}).status_code==401
    assert client.post('/internal/roster',json={'cadets':[]},headers={'Authorization':'Bearer '+web_key}).status_code==403
    assert client.post('/internal/web-exchange',json={'token':'dummy'},headers={'Authorization':'Bearer '+host}).status_code==403

def test_drafts_shared_flags_and_weak_assessments_are_rejected():
    d = definition(); api.validate_definition(d)
    d['draft']=True
    with pytest.raises(ValueError,match='Draft'):
        api.validate_definition(d)
    d.pop('draft'); d['target']['profile']='shared'
    with pytest.raises(ValueError,match='Per-cadet'):
        api.validate_definition(d)
    d['target']['profile']='personal'; d['mode']='assessment'
    with pytest.raises(ValueError,match='one third'):
        api.validate_definition(d)
    d['tasks'].append({'id':2,'tier':'all','text':'Explain method','verify':'manual','points':5})
    api.validate_definition(d)

def test_html_escapes_cadet_notes():
    html = web.render('Cadet',{'notes':[{'practice_id':'test','body':'<script>alert(1)</script>'}]},actor=cadet()).body.decode()
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;' in html

def test_tls_detail_redirect_and_no_mutations():
    client = TestClient(web.app,follow_redirects=False)
    assert client.get('/section/black').status_code==307
    assert client.get('/section/black').headers['location'].startswith('https://172.31.1.2/')
    assert client.post('/v1/submit',json={}).status_code in (404,405)

def test_web_cookie_has_tls_privacy_flags(keys,monkeypatch):
    class Exchange:
        status_code=200
        def json(self):
            return {'session':'signed-session'}
    monkeypatch.setattr(web.httpx,'post',lambda *a,**k:Exchange())
    result = TestClient(web.app,base_url='https://172.31.1.2',follow_redirects=False).get('/auth/'+'a'*43)
    assert result.status_code==303
    cookie = result.headers['set-cookie']
    assert 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=strict' in cookie

def test_monochrome_overrides_and_non_tty(monkeypatch):
    # A stream that says it is a terminal, because pytest's never is: without one, every
    # "no colour here" below would pass whatever the rule said.
    class Terminal(io.StringIO):
        def isatty(self): return True
    monkeypatch.setenv('TERM','xterm')
    monkeypatch.delenv('NO_COLOR',raising=False)
    assert colours.supports_colour(stream=Terminal())
    assert not colours.supports_colour(stream=io.StringIO()), 'a pipe is not a terminal'
    monkeypatch.setenv('TERM','dumb')
    assert not colours.supports_colour(stream=Terminal())
    monkeypatch.setenv('TERM','xterm')
    monkeypatch.setenv('NO_COLOR','1')
    assert not colours.supports_colour(stream=Terminal())
    assert '\033[' not in colours.colour('complete','ok')
    assert '\033[' in colours.colour('complete','ok','always'), 'asked for outright, it is given'

def test_unauthenticated_detail_fails_closed(keys,monkeypatch):
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*args): return False
    monkeypatch.setattr(web,'db',Connection)
    monkeypatch.setattr(web,'api_available',lambda:False)
    response = TestClient(web.app,base_url='https://172.31.1.2').get('/detail/')
    assert response.status_code==401
    assert 'STALE' in response.text
    assert 'Run c3t web' in response.text


def test_parse_time_accepts_what_postgres_and_authors_actually_write():
    """Postgres renders timestamptz with a two-digit offset, and Python 3.10 -
    what Ubuntu 22.04 ships and what this platform runs on - rejects that from
    fromisoformat. Reading a stored window back used to raise ValueError, which
    the API turns into a 422 blaming the caller for the platform's own value."""
    for text in ('2026-09-21 17:50:00+00',            # Postgres timestamptz::text
                 '2026-09-21 17:50:00.123456+00',     # ... with microseconds
                 '2026-09-21 17:50:00.12345+00',      # ... which it prints without trailing zeros,
                 '2026-09-21T17:50:00.5+00:00',       # so one in ten is not six digits long
                 '2026-09-21T17:50:00.123456789Z',    # and Go, which Gitea is written in, prints nine
                 '2026-09-21T17:50:00Z',              # hand-authored YAML
                 '2026-09-21T17:50:00+00:00',
                 '2026-09-21 17:50:00-0400'):
        assert common.parse_time(text).utcoffset() is not None, text
    assert common.parse_time('2026-09-21 17:50:00+00') == \
           common.parse_time('2026-09-21T17:50:00+00:00')
    assert common.parse_time('2026-09-21T17:50:00-04:00').utcoffset() == timedelta(hours=-4)

def test_parse_time_still_refuses_a_timestamp_with_no_offset():
    for text in ('2026-09-21T17:50:00', '2026-09-21', 'not a time', ''):
        with pytest.raises(ValueError):
            common.parse_time(text)


# --------------------------------------------------------------- Drill Boards
#
# A board is a section plan compiled into a database-only practice. It must never be
# startable, never be the answer to an unqualified command, and never grade across
# sections. These are the three ways it could quietly corrupt a different instrument.

def board(section='black',date='2026-10-14'):
    return {'id':f'section-{date}-{section}','date':date,'lesson':'Nmap','lead':'LeaderA',
            'title':f'{section.capitalize()} section drills - Nmap','mode':'practice',
            'opens':f'{date}T17:15:00-04:00','closes':f'{date}T17:50:00-04:00',
            'target':{'profile':'none'},
            'tasks':[{'id':n,'tier':'all','text':f'Drill {n}','verify':'manual','points':10}
                     for n in (1,2,3)],
            'origin':'section-plan','section':section}

class FakeCursor:
    def __init__(self,rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows

class FakeConn:
    """Answers only the queries a test names, and fails loudly on anything else."""
    def __init__(self,answers): self.answers, self.seen = answers, []
    def execute(self,sql,params=None):
        self.seen.append(sql)
        for fragment,rows in self.answers.items():
            if fragment in sql:
                return FakeCursor(rows)
        raise AssertionError('unexpected query: '+sql)

def targeted(section='black',date='2026-10-14'):
    """A board whose plan named a catalogue target, as admin.board_definition builds it."""
    d = board(section,date)
    d['target'] = {'profile':'personal','ttl_minutes':45,'catalogue':'linux-box'}
    d['tasks'][2] = {'id':3,'tier':'all','text':'Hand in the flag','verify':'flag',
                     'points':10,'flag_location':'/opt/drill/flags/drill3.txt'}
    return d

def test_a_board_is_accepted_with_no_box_and_with_one_from_the_catalogue():
    api.validate_definition(board())
    api.validate_definition(targeted())

def test_a_board_may_never_name_its_own_machine():
    # The whole reason a Section Leader can put a box on a drill without review: the plan
    # names a catalogue key and the platform supplies everything else. A definition that
    # carries an image, a compose path or a golden has not come from the catalogue.
    for field, value in (('image','evil/image:latest'), ('compose','targets/mine.yml'),
                         ('golden','win2019'), ('lab','ad')):
        d = targeted(); d['target'][field] = value
        with pytest.raises(ValueError, match='cannot set'):
            api.validate_definition(d)

def test_a_board_target_must_say_which_catalogue_entry_it_is():
    d = targeted(); d['target'].pop('catalogue')
    with pytest.raises(ValueError, match='catalogue'):
        api.validate_definition(d)

def test_a_board_may_not_ask_for_a_shared_or_vm_target():
    for profile in ('shared','vm'):
        d = targeted(); d['target']['profile'] = profile
        with pytest.raises(ValueError):
            api.validate_definition(d)

def test_a_board_can_never_carry_a_checker_path():
    d = targeted(); d['tasks'][0]['check'] = 'checks/run.sh'
    with pytest.raises(ValueError, match='checker path'):
        api.validate_definition(d)
    # Nor a way of grading that needs one. An artifact carries no path, so this is the rule
    # about verifiers and not the rule about paths answering a second time.
    d = targeted(); d['tasks'][0]['verify'] = 'artifact'
    with pytest.raises(ValueError, match='signed off by hand'):
        api.validate_definition(d)

def test_a_board_with_a_target_can_be_started():
    # The refusal below is about a board with nothing to attack, not about boards.
    conn = FakeConn({'pg_advisory_xact_lock':[]})
    d = targeted()
    try:
        api.instance_action(conn,cadet(),{'id':d['id'],'definition':d},'start')
    except Exception:
        pass
    assert any('pg_advisory_xact_lock' in sql for sql in conn.seen)   # it got past the guard

def test_a_board_cannot_be_started():
    conn = FakeConn({})
    with pytest.raises(HTTPException) as caught:
        api.instance_action(conn,cadet(),{'id':board()['id'],'definition':board()},'start')
    assert caught.value.status_code==409
    assert 'no target' in caught.value.detail
    assert conn.seen==[]      # refused before the advisory lock, so before the runner

def test_a_leader_cannot_grade_their_own_cadet_on_another_sections_board():
    # require_staff already stops a Section Leader touching another section's cadet. The
    # gap it does not close: a gold leader grading a gold cadet on the BLACK board, which
    # can_view permits because the cadet is theirs. The board is the boundary here.
    row = {'id':board('black')['id'],'definition':board('black'),'date':'2026-10-14'}
    leader = cadet('sl','gold',['section_leader'])
    body = {'uid':'c25smith','task_id':1,'accepted':True,'evidence':'signed off'}
    conn = FakeConn({'FROM tasks':[{'task_id':1,'tier':'all','verify':'manual','definition':{}}],
                     'FROM cadets':[cadet('c25smith','gold')]})
    with pytest.raises(HTTPException) as caught:
        api.submit(conn,leader,row,'review',body)
    assert caught.value.status_code==403
    assert 'black' in caught.value.detail and 'gold' in caught.value.detail
    # ... and the same leader on their own board is not obstructed by it.
    own = {'id':board('gold')['id'],'definition':board('gold'),'date':'2026-10-14'}
    with pytest.raises(HTTPException) as caught:
        api.submit(FakeConn({'FROM tasks':[],'FROM cadets':[cadet('c25smith','gold')]}),
                   leader,own,'review',body)
    assert caught.value.status_code==404      # unknown task, i.e. it got past the guard

def test_nobody_signs_off_their_own_manual_task():
    # require_staff(actor, target) passes when target IS the actor, because can_view's first
    # clause is what lets anyone read their own record. On a grading route that let a Section
    # Leader, XO or CIC accept their own drill and have it stored as a staff sign-off.
    own = {'id':board('gold')['id'],'definition':board('gold'),'date':'2026-10-14'}
    for who in (cadet('sl','gold',['section_leader']), cadet('x.officer','gold',['xo']),
                cadet('l.sabetta','gold',['cic'])):
        body = {'uid':who['uid'],'task_id':1,'accepted':True,'evidence':'I did it'}
        conn = FakeConn({'FROM tasks':[{'task_id':1,'tier':'all','verify':'manual','definition':{}}],
                         'FROM cadets':[who]})
        with pytest.raises(HTTPException) as caught:
            api.submit(conn,who,own,'review',body)
        assert caught.value.status_code==403
        assert 'somebody else' in caught.value.detail
        assert not any('INSERT INTO submissions' in sql for sql in conn.seen)
    # Grading somebody else on the same board is untouched.
    leader = cadet('sl','gold',['section_leader'])
    conn = FakeConn({'FROM tasks':[],'FROM cadets':[cadet('c25smith','gold')]})
    with pytest.raises(HTTPException) as caught:
        api.submit(conn,leader,own,'review',
                   {'uid':'c25smith','task_id':1,'accepted':True,'evidence':'signed off'})
    assert caught.value.status_code==404      # unknown task, i.e. it cleared the guard


def test_confirming_a_roster_twice_keeps_the_first_human_decision(monkeypatch):
    # The second run replaced every considered status, reason and signer with the
    # login-evidence default, and the audit row did not record what it erased.
    import contextlib
    roster = {'roster':[
        {'uid':'a.one','section':'gold','first_seen':None,
         'confirmed':{'status':'excused','reason':'academic conflict','confirmed_by':'sl',
                      'evidence_default':False}},
        {'uid':'a.two','section':'gold','first_seen':'2026-10-14T17:20:00','confirmed':None},
    ]}
    conn = FakeConn({'INSERT INTO attendance':[], 'INSERT INTO audit_log':[]})
    monkeypatch.setattr(api.queries,'roster',lambda *a,**k: roster)
    monkeypatch.setattr(api.queries,'practice',lambda *a,**k: {'id':'2026-10-14-pe','definition':None})
    monkeypatch.setattr(api,'db',lambda: contextlib.nullcontext(conn))

    out = api.write_command('roster/confirm',{},cadet('sl','gold',['section_leader']))

    writes = [sql for sql in conn.seen if 'INSERT INTO attendance' in sql]
    assert len(writes)==1 and out['count']==1        # only the unconfirmed cadet is touched
    # Naming the already-confirmed cadet explicitly is still how you correct a decision.
    conn2 = FakeConn({'INSERT INTO attendance':[], 'INSERT INTO audit_log':[]})
    monkeypatch.setattr(api,'db',lambda: contextlib.nullcontext(conn2))
    out = api.write_command('roster/confirm',
                            {'statuses':{'a.one':{'status':'present'}}},
                            cadet('sl','gold',['section_leader']))
    assert out['count']==2


def test_a_default_this_command_wrote_is_refreshed_not_frozen(monkeypatch):
    # The loop writes a row for EVERY cadet in scope, so the first confirm of the night
    # manufactures login-evidence rows for cadets nobody has considered. Skipping on the
    # mere presence of a row froze those: a cadet marked absent at 1635 because they had
    # not logged in yet stayed absent for the season.
    import contextlib
    roster = {'roster':[
        # decided by a person at 1635, and it must survive
        {'uid':'a.one','section':'gold','first_seen':None,
         'confirmed':{'status':'excused','reason':'SAMI','confirmed_by':'sl','evidence_default':False}},
        # defaulted to absent at 1635, has since logged in, and must be corrected
        {'uid':'a.two','section':'gold','first_seen':'2026-09-11T16:52:00',
         'confirmed':{'status':'absent','reason':None,'confirmed_by':'sl','evidence_default':True}},
    ]}
    conn = FakeConn({'INSERT INTO attendance':[], 'INSERT INTO audit_log':[]})
    monkeypatch.setattr(api.queries,'roster',lambda *a,**k: roster)
    monkeypatch.setattr(api.queries,'practice',lambda *a,**k: {'id':'2026-09-11-pe','definition':None})
    monkeypatch.setattr(api,'db',lambda: contextlib.nullcontext(conn))

    out = api.write_command('roster/confirm',{},cadet('sl','gold',['section_leader']))

    assert out['count']==1                        # a.two refreshed, a.one left alone
    audits = [sql for sql in conn.seen if 'INSERT INTO audit_log' in sql]
    assert len(audits)==1


def test_an_htb_claim_belongs_inside_its_window(monkeypatch):
    window = {'id':'w1','opens':__import__('datetime').date(2026,9,6),
              'closes':__import__('datetime').date(2026,9,19)}
    monkeypatch.setattr(api.queries,'async_rows',lambda *a,**k: {'window':window})
    monkeypatch.setattr(api,'local_date',lambda: __import__('datetime').date(2026,9,30))
    conn = FakeConn({})
    with pytest.raises(HTTPException) as caught:
        api.htb_write(conn,cadet('a.one','gold'),'evidence',{'writeup':'x'})
    assert caught.value.status_code==409
    assert '2026-09-06' in caught.value.detail and '2026-09-19' in caught.value.detail
    assert conn.seen==[]      # refused before it touched htb_progress
    # Staff review of a closed window still works: it returns before this check.
    monkeypatch.setattr(api,'get_cadet',lambda conn,uid: cadet(uid,'gold'))
    conn = FakeConn({'FROM htb_progress':[{'state':'complete'}],
                     'UPDATE htb_progress':[], 'INSERT INTO audit_log':[]})
    out = api.htb_write(conn,cadet('sl','gold',['section_leader']),'review',
                        {'uid':'a.one','accepted':True})
    assert out=={'reviewed':True,'accepted':True}


def test_attendance_never_counts_a_board_as_a_second_night():
    # The board window sits inside the practice window, so the SELECT that finds "every
    # open practice" would otherwise return five rows for one login.
    assert "definition->>'origin' IS DISTINCT FROM 'section-plan'" in api.NOT_A_BOARD
    conn = FakeConn({'INSERT INTO attendance_events':[]})
    api.add_attendance(conn,'c25smith')
    assert api.NOT_A_BOARD in conn.seen[0]

def test_the_default_practice_is_the_night_not_a_board():
    from app import queries
    conn = FakeConn({'FROM practices WHERE date':[{'id':'2026-10-14-pe','definition':None}]})
    assert queries.practice(conn)['id']=='2026-10-14-pe'
    ordering = conn.seen[0]
    assert "ORDER BY (definition->>'origin' IS DISTINCT FROM 'section-plan') DESC" in ordering

def test_an_unnamed_review_on_a_board_night_is_refused_not_guessed():
    # The failure this prevents: `c3t review c25smith --task 1 --accept` at 1720 resolves
    # to the team practice, whose task 1 also exists, and is accepted against it.
    night = {'id':'2026-10-14-pe','date':'2026-10-14','definition':{'id':'2026-10-14-pe'}}
    leader = cadet('sl','gold',['section_leader'])
    conn = FakeConn({"origin'='section-plan'":[{'id':'section-2026-10-14-black'},
                                               {'id':'section-2026-10-14-gold'}]})
    with pytest.raises(HTTPException) as caught:
        api.require_named_instrument(conn,leader,night)
    assert caught.value.status_code==409
    # It has to name the leader's own board, not just complain.
    assert 'section-2026-10-14-gold' in caught.value.detail
    assert '2026-10-14-pe' in caught.value.detail

def test_an_unnamed_review_is_untouched_on_a_night_with_no_boards():
    night = {'id':'2026-10-14-pe','date':'2026-10-14','definition':{'id':'2026-10-14-pe'}}
    conn = FakeConn({"origin'='section-plan'":[]})
    assert api.require_named_instrument(conn,cadet('sl','gold',['section_leader']),night) is None


def test_a_section_leader_never_has_to_name_their_section():
    """Omitting --section gives them their own, which is the only scope they have."""
    conn = FakeConn({'FROM cadets':[cadet('a.one','gold'),cadet('b.two','black')]})
    rows = queries.scoped_cadets(conn,cadet('sl','gold',['section_leader']))
    assert [c['uid'] for c in rows]==['a.one']


def test_naming_somebody_elses_section_is_answered_rather_than_emptied():
    # The filter is an intersection, so a gold Section Leader asking for black used to get
    # an empty list and no reason for it, which reads as "black section did nothing".
    conn = FakeConn({'FROM cadets':[cadet('b.two','black')]})
    with pytest.raises(HTTPException) as caught:
        queries.scoped_cadets(conn,cadet('sl','gold',['section_leader']),'black')
    assert caught.value.status_code==403
    assert 'gold' in caught.value.detail


def test_the_cic_may_still_name_any_section():
    conn = FakeConn({'FROM cadets':[cadet('a.one','gold'),cadet('b.two','black')]})
    rows = queries.scoped_cadets(conn,cadet('cic','black',['cic']),'gold')
    assert [c['uid'] for c in rows]==['a.one']


def test_late_is_an_attendance_status_and_an_invented_one_is_not(monkeypatch):
    import contextlib
    roster = {'roster':[{'uid':'a.one','section':'gold','first_seen':None,'confirmed':None}]}
    conn = FakeConn({'INSERT INTO attendance':[], 'INSERT INTO audit_log':[]})
    monkeypatch.setattr(api.queries,'roster',lambda *a,**k: roster)
    monkeypatch.setattr(api.queries,'practice',lambda *a,**k: {'id':'2026-09-21-pe','definition':None})
    monkeypatch.setattr(api,'db',lambda: contextlib.nullcontext(conn))
    def confirm(status):
        return api.write_command('roster/confirm',{'statuses':{'a.one':{'status':status}}},
                                 cadet('sl','gold',['section_leader']))
    assert confirm('late')['count']==1
    with pytest.raises(ValueError):
        confirm('tardy')



def test_a_number_names_a_practice_and_a_board_is_never_numbered():
    # A number has to mean the same thing next week. Numbering the Drill Boards too would
    # renumber every night after the first board appeared, and a cadet who wrote 7 on
    # their hand would be pointed at something else.
    rows = [{'id':'2026-09-21-a','date':'2026-09-21'},{'id':'2026-09-23-b','date':'2026-09-23'}]
    conn = FakeConn({'SELECT id,date FROM practices':rows})
    assert queries.resolve(conn,'2')=='2026-09-23-b'
    assert queries.resolve(conn,'2026-09-21-a')=='2026-09-21-a'   # the full id still works
    assert queries.resolve(conn,None) is None
    assert "definition->>'origin' IS DISTINCT FROM 'section-plan'" in queries.NUMBERED

def test_a_number_nobody_has_is_refused_with_the_list():
    conn = FakeConn({'SELECT id,date FROM practices':[{'id':'x','date':'2026-09-21'}],
                     'SELECT id FROM practices':[], 'SELECT id,date FROM practices WHERE date>=':[]})
    with pytest.raises(HTTPException) as caught:
        queries.resolve(conn,'9')
    assert caught.value.status_code==404
    assert 'c3t exercises' in caught.value.detail

def test_board_means_your_own_section_today():
    conn = FakeConn({'SELECT id FROM practices WHERE date=':[{'id':'section-2026-09-21-gold'}]})
    assert queries.resolve(conn,'board',cadet('sl','gold',['section_leader']))=='section-2026-09-21-gold'

def test_rebuilding_a_workspace_does_not_need_a_practice(monkeypatch):
    # The one repair a cadet can make without an administrator used to answer "no
    # scheduled practice" on every night that was not a practice night.
    import contextlib
    conn = FakeConn({'INSERT INTO audit_log':[]})
    monkeypatch.setattr(api.queries,'practice',
                        lambda *a,**k: (_ for _ in ()).throw(HTTPException(404,'none')))
    monkeypatch.setattr(api,'db',lambda: contextlib.nullcontext(conn))
    sent = {}
    def fake_runner(endpoint,payload=None):
        sent['endpoint'],sent['payload'] = endpoint,payload
        return {'workspace':'c3t-ws-a.one'}
    monkeypatch.setattr(api,'runner',fake_runner)
    who = {**cadet('a.one','gold'),'roster_index':4,'unix_uid':5004,'unix_gid':5004}
    out = api.write_command('reset',{},who)
    assert sent['endpoint']=='/rebuild'
    assert out['rebuilt'] and 'home directory' in out['message']


# --------------------------------------------------------------------------------------
# Replacing a published deck. /decks/ is served without a login, so the only thing standing
# between an upload and every cadet's browser is what these functions refuse.

def a_presentation(extra=None, declared='presentationml.presentation.main+xml'):
    import zipfile
    buf = io.BytesIO()
    # Deflated, like a real pptx. Stored, the bomb fixture below is genuinely 600 MB.
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('[Content_Types].xml', f'<Types>{declared}</Types>')
        bundle.writestr('ppt/presentation.xml', '<p/>')
        for name, body in (extra or {}).items():
            bundle.writestr(name, body)
    return buf.getvalue()

def test_a_real_presentation_is_accepted():
    assert api.looks_like_a_deck(a_presentation()) is None

@pytest.mark.parametrize('payload,because', [
    (b'hello world', 'plain text'),
    (b'<html><script>alert(1)</script></html>', 'html'),
    (b'%PDF-1.7 something', 'a pdf'),
    (b'', 'nothing at all'),
])
def test_things_that_are_not_presentations_are_refused(payload, because):
    complaint = api.looks_like_a_deck(payload)
    assert complaint, f'{because} was accepted as a deck'
    assert 'pptx' in complaint or 'presentation' in complaint

def test_a_zip_that_only_resembles_a_presentation_is_refused():
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as bundle:
        bundle.writestr('notes.txt', 'nothing to see')
    whole = a_presentation()
    bomb = a_presentation(extra={'payload': b'\0' * (600 * 1024 * 1024)})
    assert len(bomb) < 2 * 1024 * 1024, 'the fixture should be small on disk'
    for payload, because in (
            (buf.getvalue(), 'a zip of something else'),
            # A docx renamed, or a zip built to carry the right member names. The names alone
            # are attacker-chosen; the declared type is the part Office actually writes.
            (a_presentation(declared='wordprocessingml.document.main+xml'), 'the wrong declared type'),
            (bomb, 'a zip bomb, refused without decompressing it'),
            (whole[:len(whole) // 2], 'a truncated upload, a sentence and not a traceback')):
        assert api.looks_like_a_deck(payload), because

@pytest.mark.parametrize('headers,allowed', [
    ({}, True),
    ({'sec-fetch-site': 'same-origin'}, True),
    ({'sec-fetch-site': 'none'}, True),
    ({'sec-fetch-site': 'cross-site'}, False),
    ({'sec-fetch-site': 'same-site'}, False),
    ({'origin': 'https://172.31.1.2'}, True),
    ({'origin': 'https://evil.example'}, False),
])
def test_a_post_another_site_asked_for_is_refused(headers, allowed):
    # same-site rather than same-origin is deliberately refused: the range serves Gitea from
    # this same origin, so "same-site" is not a statement that this page asked for it.
    request = type('R', (), {'headers': headers})()
    assert api.same_origin(request) is allowed


def _artifact(data=b'evidence'):
    import base64
    return {'data': base64.b64encode(data).decode()}

def test_an_upload_is_refused_before_it_can_fill_the_disk(tmp_path, monkeypatch):
    monkeypatch.setenv('C3T_ARTIFACTS', str(tmp_path))
    nearly_full = type('usage', (), {'total': 1000, 'used': 950, 'free': 50})
    monkeypatch.setattr(api.shutil, 'disk_usage', lambda _: nearly_full)
    with pytest.raises(HTTPException) as refused:
        api.store_artifact(_artifact())
    assert refused.value.status_code == 507
    assert 'Section Leader' in refused.value.detail
    assert list(tmp_path.iterdir()) == []

def test_a_hand_in_already_stored_needs_no_space(tmp_path, monkeypatch):
    monkeypatch.setenv('C3T_ARTIFACTS', str(tmp_path))
    sha, _ = api.store_artifact(_artifact())
    monkeypatch.setattr(api.shutil, 'disk_usage', lambda _: type('u', (), {'total': 1, 'free': 0}))
    assert api.store_artifact(_artifact())[0] == sha

def test_a_write_that_runs_out_of_quota_leaves_nothing_behind(tmp_path, monkeypatch):
    """The name is the hash and an existing name is trusted, so a short file under it would
    be served as every later copy of the same bytes."""
    import errno
    monkeypatch.setenv('C3T_ARTIFACTS', str(tmp_path))
    real_open = Path.open
    def over_quota(self, mode='r', *args, **kwargs):
        if 'x' in mode:
            stream = real_open(self, mode, *args, **kwargs)
            stream.write(b'half')
            stream.close()
            raise OSError(errno.EDQUOT, 'Disk quota exceeded')
        return real_open(self, mode, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', over_quota)
    with pytest.raises(HTTPException) as refused:
        api.store_artifact(_artifact())
    assert refused.value.status_code == 507
    assert list(tmp_path.iterdir()) == []


# The staff brief on the dashboard. In November 2026 it said a backup had failed, under
# ACTION REQUIRED NOW, for three weeks - in three places, all of them terminals nobody opened.
BRIEF = {'at': '2026-12-01T17:41:00-05:00', 'hidden': 2, 'items': [
    {'urgency': 'now', 'kind': 'platform', 'summary': 'c3t-backup.service failed',
     'detail': 'The unit will not retry without intervention.', 'do': 'journalctl -u c3t-backup.service -n 50'},
    {'urgency': 'now', 'kind': 'review', 'summary': '1 hand-in(s) waiting for a sign-off',
     'detail': 'b.cadet task 1', 'do': ''},
    {'urgency': 'soon', 'kind': 'attendance', 'summary': '8 practice night(s) with no attendance confirmed',
     'detail': '', 'do': 'c3t roster confirm'},
    {'urgency': 'later', 'kind': 'platform', 'summary': 'Shared demo account is enabled', 'detail': '', 'do': ''},
]}

def staff(*roles):
    return {'uid': 'l.sabetta', 'section': 'black', 'roles': list(roles)}

def test_the_brief_is_grouped_by_urgency_in_the_order_it_should_be_read():
    shaped = web.shape_brief(BRIEF, web.now())
    assert [level for level, _, _ in shaped['groups']] == ['now', 'soon', 'later']
    assert len(shaped['now']) == 2 and shaped['count'] == 4 and shaped['hidden'] == 2
    assert not shaped['stale']
    assert web.shape_brief({'items': []}, web.now())['groups'] == []

def test_command_staff_see_what_needs_action_on_every_page_they_open():
    html = web.render('Sabetta', {}, actor=staff('cic'), brief=web.shape_brief(BRIEF, web.now())).body.decode()
    assert '2 things need action now' in html
    assert 'c3t-backup.service failed' in html and 'and 1 more' in html
    assert 'href="/range"' in html

def test_one_thing_is_one_thing():
    one = {'items': BRIEF['items'][:1]}
    html = web.render('Sabetta', {}, actor=staff('xo'), brief=web.shape_brief(one, web.now())).body.decode()
    assert '1 thing needs action now' in html and 'more' not in html.split('action now')[1].split('</p>')[0]

def test_the_range_page_carries_the_whole_list_with_the_command_for_each():
    html = web.render('Range operations', {'show_brief': True}, actor=staff('xo'),
                      brief=web.shape_brief(BRIEF, web.now())).body.decode()
    for text in ('Waiting on you', 'Action required now', 'Before tonight', 'When time allows',
                 'journalctl -u c3t-backup.service -n 50', 'b.cadet task 1', '2 already hidden'):
        assert text in html, text
    assert 'things need action now' not in html, 'not said twice on the page that lists them'

def test_a_brief_that_stopped_updating_says_so_instead_of_looking_empty():
    shaped = web.shape_brief({'items': []}, web.now() - timedelta(minutes=21))
    assert shaped['stale']
    html = web.render('Range operations', {'show_brief': True}, actor=staff('cic'), brief=shaped).body.decode()
    assert 'The brief has stopped updating' in html
    assert 'c3t-plans.timer' in html

def test_a_range_page_with_no_brief_published_says_how_to_get_one():
    html = web.render('Range operations', {'show_brief': True}, actor=staff('cic')).body.decode()
    assert 'has not published a brief yet' in html

def test_the_brief_is_read_for_command_staff_and_for_nobody_else():
    class Conn:
        def __init__(self):
            self.asked = 0
        def execute(self, sql, *args):
            self.asked += 1
            assert "name='brief'" in sql
            return type('Rows', (), {'fetchone': lambda rows: {'data': BRIEF, 'checked_at': web.now()}})()
    for roles, allowed in ((('cic',), True), (('xo',), True), (('platform_owner',), True),
                           (('section_leader',), False), ((), False), (('cic', 'guest'), False)):
        conn = Conn()
        assert (web.brief_for(conn, staff(*roles)) is not None) == allowed, roles
        assert (conn.asked > 0) == allowed, 'its items name cadets; it is not even read for anybody else'
    assert web.brief_for(Conn(), None) is None

def test_the_projector_page_gets_a_count_of_platform_problems_and_never_an_item():
    assert queries.platform_problems(BRIEF) == 1, 'platform and now: not the hand-in, not the later item'
    assert queries.platform_problems(None) == 0 and queries.platform_problems({'items': 'nonsense'}) == 0
    data = {'practice': None, 'sections': [], 'assessment': False,
            'health': {'disk_free_percent': 80, 'running_instances': 0}, 'platform_problems': 1}
    html = web.render('Tonight', data).body.decode()
    assert 'Platform: 1 problem needs staff' in html
    assert 'backup' not in html and 'leaderb' not in html
    data['platform_problems'] = 0
    assert 'Platform:' not in web.render('Tonight', data).body.decode()

def test_the_shell_and_the_desktop_are_linked_from_the_page_a_sign_in_lands_on():
    # The console was built, tested and proxied, and nothing anywhere linked to it.
    html = web.render('Cadet', {}, actor=cadet()).body.decode()
    assert '<a href="/console">Shell</a>' in html
    assert '<a href="/desktop">Desktop</a>' in html
    assert web.LANDINGS['console'] == '/console' and web.LANDINGS['desktop'] == '/desktop'


# The browser console and desktop. The first console was only ever fetched with curl. It
# carried its styles and its script inline under a policy that forbids both, so a browser
# dropped every line and drew the shell in a frame 150 pixels high.
import re as _re

STATIC = Path(web.__file__).parent / 'static'

def member(index=7, uid='a.cadet'):
    return {'uid': uid, 'full_name': 'CADET, A.', 'section': 'red', 'roles': [], 'roster_index': index,
            'active': True, 'auth_version': 1}

class _Connection:
    def __enter__(self): return self
    def __exit__(self, *args): return False

def signed_in(monkeypatch, who=None, tonight=('2026-12-01  -  WireGuard', '<li>one</li>')):
    monkeypatch.setattr(web, 'db', _Connection)
    monkeypatch.setattr(web, 'signed_actor', lambda request, conn: who or member())
    monkeypatch.setattr(web, 'tonight_for', lambda conn, cadet: tonight)
    return TestClient(web.app, base_url='https://172.31.1.2', follow_redirects=False)

def test_neither_page_carries_a_line_of_inline_style_or_script(monkeypatch):
    client = signed_in(monkeypatch)
    for template in (client.get('/console').text, client.get('/desktop').text):
        assert '<style' not in template
        assert not _re.search(r'<script(?![^>]*\bsrc=)[^>]*>', template), 'an inline script the policy would drop'
        assert not _re.search(r'\sstyle\s*=', template) and not _re.search(r'\son[a-z]+\s*=', template)
        assert '<link rel="stylesheet" href="/static/workspace.css">' in template
        assert 'href="/static/favicon.svg"' in template, 'or every page costs a 404 for /favicon.ico'
        assert '<script src="/static/workspace.js"></script>' in template
    assert (STATIC / 'workspace.css').is_file() and (STATIC / 'workspace.js').is_file()

def test_the_policy_those_pages_are_served_with_allows_nothing_inline():
    assert "'unsafe-inline'" not in web.WORKSPACE_POLICY and "'unsafe-eval'" not in web.WORKSPACE_POLICY
    assert "frame-src 'self'" in web.WORKSPACE_POLICY, 'the shell and the desktop are frames from this origin'
    assert "frame-ancestors 'none'" in web.WORKSPACE_POLICY

def test_the_page_shown_when_a_workspace_is_down_lives_inside_the_same_rules():
    page = (STATIC / 'workspace-down.html').read_text()
    assert '<style' not in page and '<script' not in page
    assert 'ssh ' in page, 'it has to say how to start the workspace'

def test_the_console_page_frames_the_shell_and_lists_tonight(monkeypatch):
    response = signed_in(monkeypatch).get('/console')
    assert response.status_code == 200
    assert 'src="/console/term/"' in response.text
    assert '<ol id="tasks"><li>one</li></ol>' in response.text and 'WireGuard' in response.text
    assert response.headers['content-security-policy'] == web.WORKSPACE_POLICY
    assert 'class="here" aria-current="page">Shell' in response.text

def test_the_desktop_page_frames_the_desktop_with_tonight_in_a_drawer(monkeypatch):
    response = signed_in(monkeypatch).get('/desktop')
    assert response.status_code == 200
    assert 'src="/desktop/vnc/c3t.html"' in response.text
    assert 'id="toggle-tonight"' in response.text and 'id="fullscreen"' in response.text
    assert '<aside id="tonight" hidden>' in response.text
    assert 'class="here" aria-current="page">Desktop' in response.text
    assert response.headers['content-security-policy'] == web.WORKSPACE_POLICY

def test_the_edge_is_told_which_workspace_from_the_roster_index_alone(monkeypatch):
    client = signed_in(monkeypatch, member(index=7))
    shell = client.get('/console/auth', headers={'X-C3T-Console': '172.21.0.1:17001'})
    desk = client.get('/desktop/auth?index=1')
    assert shell.status_code == 204 and shell.headers['x-c3t-console'] == '172.21.0.1:17007'
    assert desk.status_code == 204 and desk.headers['x-c3t-desktop'] == '172.21.0.1:18007'

def test_nobody_reaches_a_workspace_without_a_session(keys, monkeypatch):
    monkeypatch.setattr(web, 'db', _Connection)
    client = TestClient(web.app, base_url='https://172.31.1.2', follow_redirects=False)
    assert client.get('/console/auth').status_code == 401
    assert client.get('/desktop/auth').status_code == 401
    assert client.get('/console/tasks').status_code == 401

def test_an_expired_link_gets_a_page_that_says_what_to_type(keys, monkeypatch):
    monkeypatch.setattr(web, 'db', _Connection)
    client = TestClient(web.app, base_url='https://172.31.1.2', follow_redirects=False)
    for path in ('/console', '/desktop'):
        response = client.get(path)
        assert response.status_code == 401
        assert response.headers['content-type'].startswith('text/html')
        assert 'Run c3t web' in response.text

def test_an_account_with_no_workspace_address_is_told_so(monkeypatch):
    response = signed_in(monkeypatch, member(index=None)).get('/desktop')
    assert response.status_code == 409 and 'no workspace address' in response.text

def test_the_task_list_can_be_asked_for_again_and_is_escaped(monkeypatch):
    client = signed_in(monkeypatch)
    monkeypatch.undo()
    monkeypatch.setattr(web, 'db', _Connection)
    monkeypatch.setattr(web, 'signed_actor', lambda request, conn: member())
    monkeypatch.setattr(web.queries, 'practice', lambda conn: {'id': 'p', 'date': '2026-12-01', 'lesson': 'VPN <b>'})
    monkeypatch.setattr(web.queries, 'task_grid', lambda conn, p, c: [
        {'task_id': 1, 'text': 'Find <script>alert(1)</script>', 'status': 'complete'},
        {'task_id': 2, 'text': 'Hand in the config', 'status': 'awaiting_review'},
        {'task_id': 3, 'text': 'Stretch'}])
    data = client.get('/console/tasks').json()
    assert data['lesson'] == '2026-12-01  -  VPN <b>', 'plain text; the page sets it with textContent'
    assert '<script>' not in data['tasks'] and '&lt;script&gt;' in data['tasks']
    assert data['tasks'].count('<li>') == 3
    assert 'state done">done' in data['tasks'] and 'state wait">awaiting sign-off' in data['tasks']

def test_a_night_that_cannot_be_read_does_not_take_the_shell_page_down(monkeypatch):
    def broken(conn):
        raise RuntimeError('database went away')
    monkeypatch.setattr(web.queries, 'practice', broken)
    lesson, tasks = web.tonight_for(None, member())
    assert 'could not be read' in lesson and 'c3t tasks' in tasks


# The handbook in a browser. The cadet handbook opens with how to get on the range for the
# first time, and the only places to read it were a terminal on the range and a Word file.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'docs'))
from app import handbook as handbooks                                # noqa: E402

def test_the_small_vocabulary_becomes_the_obvious_html():
    html, contents = handbooks.to_html(
        '## Getting on\n\nFirst **generate** a key with `ssh-keygen`, wrapped\nonto a second line.\n\n'
        '- one bullet that is\n  wrapped\n- and another\n\n1. first\n2. second\n\n'
        '> A callout\n> on two lines.\n\n### If it fails\n')
    assert '<h2 id="getting-on">Getting on</h2>' in html and contents == [('getting-on', 'Getting on')]
    assert '<p>First <strong>generate</strong> a key with <code>ssh-keygen</code>, wrapped onto a second line.</p>' in html
    assert '<ul><li>one bullet that is wrapped</li><li>and another</li></ul>' in html
    assert '<ol><li>first</li><li>second</li></ol>' in html
    assert '<p class="note">A callout on two lines.</p>' in html
    assert '<h3 id="if-it-fails">If it fails</h3>' in html

def test_a_command_block_is_kept_exactly_and_escaped():
    html, _ = handbooks.to_html('```\nsudo c3tctl restore --verify   <- rehearse\n  indented & kept\n```\n')
    assert '<pre>sudo c3tctl restore --verify   &lt;- rehearse\n  indented &amp; kept</pre>' in html

def test_a_bar_inside_code_does_not_split_a_table_cell():
    html, _ = handbooks.to_html("| Command | Does |\n|---|---|\n| `grep -E 'a|b' f` | finds either |\n")
    assert html.count('<td>') == 2
    assert "<code>grep -E &#x27;a|b&#x27; f</code>" in html
    assert '<th>Command</th><th>Does</th>' in html

def test_a_line_that_only_looks_like_the_start_of_a_block_is_text_and_the_parser_finishes():
    # "-Y http.request" wrapped to the start of a line matched no block and was refused by the
    # paragraph too: the parser gave back an empty paragraph for ever and the page never came.
    import itertools
    for line in ('-Y http.request', '#hashtag', '>9000 ports', '|x', '| head -5', '-', '#', '-p-'):
        alone = list(itertools.islice(handbooks.blocks(line), 50))
        assert alone == [('p', line)], (line, alone[:3])
        wrapped = list(itertools.islice(handbooks.blocks(f'Filter with\n{line}\nand read on.'), 50))
        assert wrapped == [('p', f'Filter with {line} and read on.')], (line, wrapped[:3])

def test_a_wrapped_line_may_begin_with_a_number_or_a_dash_and_a_list_begins_after_a_blank_line():
    got = list(handbooks.blocks('The server answers\n200. Read the status first\n- then the body.\n\n'
                                '1. one\n2. two\n\n- scan with nmap\n  -p- so no port is missed\n- read it\n'))
    assert got == [('p', 'The server answers 200. Read the status first - then the body.'),
                   ('ol', ['one', 'two']), ('ul', ['scan with nmap -p- so no port is missed', 'read it'])]

def test_nothing_in_a_manual_can_become_markup():
    html, _ = handbooks.to_html('## <script>alert(1)</script>\n\nA <b>paragraph</b> with `<img src=x>`.\n')
    assert '<script>' not in html and '<b>' not in html and '<img' not in html
    assert '&lt;script&gt;' in html

def test_two_headings_with_the_same_words_get_different_anchors():
    _, contents = handbooks.to_html('## The night\n\ntext\n\n## The night\n')
    assert [name for name, _ in contents] == ['the-night', 'the-night-2']

def test_every_real_manual_renders_with_square_tables_and_no_markup_left_over():
    manuals = handbooks.load()
    assert set(manuals) == {'cadet', 'sl', 'xo', 'cic'}
    for key, manual in manuals.items():
        for kind, payload in handbooks.blocks(manual['body']):
            if kind == 'table':
                assert len({len(row) for row in payload}) == 1, (key, payload[0])
        html, contents = handbooks.to_html(manual['body'])
        assert len(contents) >= 5, key
        assert '```' not in html and '**' not in html.replace('**bold**', ''), key

def test_the_browser_and_the_terminal_give_a_role_the_same_manual():
    for roles in (['cic'], ['xo'], ['platform_owner'], ['section_leader'], ['coach'], [], ['guest'], None):
        assert handbooks.manual_for(roles) == api.manual_for(roles), roles

def anonymous(monkeypatch):
    def nobody(request, conn):
        raise HTTPException(401, 'Run c3t web from your SSH session to sign in.')
    monkeypatch.setattr(web, 'db', _Connection)
    monkeypatch.setattr(web, 'signed_actor', nobody)
    return TestClient(web.app, base_url='https://172.31.1.2', follow_redirects=False)

def test_a_cadet_who_cannot_log_in_yet_can_read_how_to(monkeypatch):
    response = anonymous(monkeypatch).get('/handbook/cadet')
    assert response.status_code == 200
    assert 'Getting on the range, the first time' in response.text
    assert 'You do not need to be signed in to read this' in response.text
    assert '/handbook/xo' not in response.text, 'the staff manuals are not offered to somebody not signed in'
    assert anonymous(monkeypatch).get('/handbook').status_code == 200

def test_the_staff_manuals_take_an_account_and_say_how_to_get_one(monkeypatch):
    for which in ('sl', 'xo', 'cic'):
        response = anonymous(monkeypatch).get('/handbook/' + which)
        assert response.status_code == 401
        assert 'Run c3t web' in response.text and '/handbook/cadet' in response.text

def test_signed_in_you_land_on_your_own_manual_and_may_read_the_rest(monkeypatch):
    officer = {'uid': 'x.officer', 'full_name': 'OFFICER, X.', 'section': 'gold', 'roles': ['xo'], 'roster_index': 3}
    client = signed_in(monkeypatch, officer)
    mine = client.get('/handbook')
    assert mine.status_code == 200 and '<h1>Executive Officer Manual</h1>' in mine.text
    assert 'XO manual (yours)' in mine.text
    assert all(f'href="/handbook/{key}"' in mine.text for key in ('cadet', 'sl', 'xo', 'cic'))
    assert '<h1>Cadet Handbook</h1>' in client.get('/handbook/cadet').text
    assert client.get('/handbook/nonsense').status_code == 404

def test_the_handbook_page_lives_inside_the_same_content_policy(monkeypatch):
    response = anonymous(monkeypatch).get('/handbook/cadet')
    assert "default-src 'self'" in response.headers['content-security-policy']
    assert '<style' not in response.text and '<script' not in response.text
    assert not _re.search(r'\sstyle\s*=', response.text)
    assert 'http-equiv="refresh"' not in response.text, 'a page being read must not reload itself'
    assert (STATIC / 'handbook.css').is_file()

def test_the_handbook_is_linked_from_where_a_new_cadet_would_look():
    data = {'practice': None, 'sections': [], 'assessment': False,
            'health': {'disk_free_percent': 80, 'running_instances': 0}}
    public = web.render('Tonight', data).body.decode()
    assert 'href="/handbook/cadet"' in public
    assert 'Run <code>c3t web</code>' in public, 'the public page says how to sign in'
    assert '<a href="/handbook">Handbook</a>' in web.render('Cadet', {}, actor=cadet()).body.decode()


# The live page. It used to reload itself whole every fifteen seconds, which threw a Section
# Leader back to the top of their grid four times a minute. It now replaces its own <main>.

def test_the_dashboard_keeps_itself_current_without_reloading_and_still_does_with_scripts_off():
    html = web.render('Tonight', {'practice': None, 'sections': [], 'assessment': False,
                                  'health': {}, 'platform_problems': 0}).body.decode()
    assert '<noscript><meta http-equiv="refresh" content="15"></noscript>' in html
    assert _re.findall(r'<meta http-equiv="refresh"[^>]*>', html.replace(
        '<noscript><meta http-equiv="refresh" content="15"></noscript>', '')) == [], \
        'a bare meta refresh reloads the page under the script that is keeping it current'
    assert '<script src="/static/dashboard.js"></script>' in html
    # The policy is default-src 'self'. An inline script or handler is dropped in silence.
    assert _re.findall(r'<script(?![^>]*\bsrc=)', html) == []
    assert _re.findall(r'\son[a-z]+="', html) == []
    script = (STATIC / 'dashboard.js').read_text()
    assert 'window.location.href' in script and "querySelector('main')" in script
    assert 'eval(' not in script and 'innerHTML' not in script
    assert _re.search(r'PERIOD = (\d+)', script).group(1) == '15000', 'the footer says fifteen seconds'
    assert 'Refreshes every 15 seconds' in html and 'id="asof"' in html


def test_a_browser_is_told_to_check_its_copy_of_the_stylesheet_and_the_script_every_time():
    # Without a caching header the browser guesses, and keeps a stylesheet for a tenth of
    # its age: the page from today's upgrade wore last month's styles on the projector.
    client = TestClient(web.app, base_url='https://172.31.1.2')
    for name in ('dashboard.css', 'dashboard.js', 'handbook.css'):
        first = client.get(f'/static/{name}')
        assert first.status_code == 200 and first.headers['cache-control'] == 'no-cache', name
        again = client.get(f'/static/{name}', headers={'If-None-Match': first.headers['etag']})
        assert again.status_code == 304 and again.headers['cache-control'] == 'no-cache', name


def test_every_dashboard_view_is_the_one_template_so_every_one_of_them_refreshes():
    for data in ({'section_grid': True, 'practice': 'p', 'grid_tasks': [], 'progress': []},
                 {'reports': [{'text': 'AAR'}]}, {'exercises': [{'date': 'd', 'lesson': 'l', 'deployed': True}]}):
        html = web.render('A page', data, actor=cadet()).body.decode()
        assert '/static/dashboard.js' in html, sorted(data)


def test_a_lab_night_is_drawn_as_one_lab_and_a_task_board():
    data = {'practice': {'id': 'sp27-pcap-analysis', 'date': '2027-01-07', 'lesson': 'PCAP Analysis',
                         'lead': None, 'kind': 'lab'},
            'timeline': [{'clock': '1645', 'label': 'The lab, one for everyone', 'current': True}],
            'sections': [{'section': 'red', 'members': 5, 'minimum': 2, 'started': 4, 'points': 70, 'solves': 9}],
            'assessment': False, 'health': {}, 'platform_problems': 0,
            'board': [{'task_id': 1, 'tier': 'all', 'points': 10, 'solved': 4, 'of': 5, 'hints': 3,
                       'title': 'Find the evidence'},
                      {'task_id': 7, 'tier': 'stretch', 'points': 30, 'solved': 0, 'of': 5, 'hints': 0,
                       'title': None}]}
    html = web.render('Tonight', data).body.decode()
    assert 'finished the core tasks' in html and 'at tier minimum' not in html
    assert '9 solves' in html
    assert '<td>core</td>' in html and '<td>stretch</td>' in html
    assert '4 of 5' in html and '0 of 5' in html
    assert '1 · Find the evidence' in html and '<td>3</td>' in html
    assert '<table class="board">' in html
    # Twenty tasks is the most a lab may have, and the whole board has to stay on the one
    # screen at the front of the room. Past twelve it is drawn closer together.
    data['board'] = [{'task_id': number, 'tier': 'all', 'points': 10, 'solved': 0, 'of': 5, 'hints': 0,
                      'title': 'A task'} for number in range(1, 17)]
    assert '<table class="board dense">' in web.render('Tonight', data).body.decode()
    assert '.board.dense' in (STATIC / 'dashboard.css').read_text()
    data['practice']['kind'], data['board'] = 'lesson', []
    html = web.render('Tonight', data).body.decode()
    assert 'at tier minimum' in html and 'task by task' not in html


def test_the_lab_guide_says_the_same_thing_in_a_browser_as_in_a_terminal():
    # Two copies of the front of the guide: one in the CLI, one in the read-only web tier.
    # Held to each other here, because a command the terminal names and the page does not is
    # a cadet reading the wrong one.
    import io, contextlib, importlib.util
    spec = importlib.util.spec_from_file_location('c3t_cli_for_guide', Path(web.__file__).parent / 'cli.py')
    sys.path.insert(0, str(Path(web.__file__).parent))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    tasks = [{'id': 1, 'tier': 'all'}, {'id': 2, 'tier': 'all'}, {'id': 3, 'tier': 'stretch'}]
    practice = {'id': 'sp27-kickoff', 'lesson': 'Kickoff', 'date': '2027-01-05', 'definition': {
        'scenario': 'Tonight you touch every part of the range once.', 'objectives': ['Open a lab'],
        'guide': '## The evidence\n\nRead-only, and the same for everybody.\n', 'has_files': True,
        'target': {'profile': 'personal'}, 'tasks': tasks}}
    page = web.lab_markup(practice)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        cli.show_lab({'title': 'Range check', 'lesson': 'Kickoff', 'date': '2027-01-05',
                      'scenario': practice['definition']['scenario'], 'objectives': ['Open a lab'],
                      'files': '~/exercises/sp27-kickoff/', 'target': True, 'tasks': 3, 'core': 2,
                      'body': practice['definition']['guide']},
                     type('Args', (), {'color': 'never', 'exercise': None})())
    terminal = ' '.join(printed.getvalue().split())
    for said in ('c3t start', '~/exercises/sp27-kickoff/', 'It is yours alone', '3 of them, and the first 2 are the core',
                 'c3t submit 3 <answer>', 'c3t hint 3', 'After tonight you can', 'Open a lab', 'Read-only, and the same'):
        assert said in page, said
        assert said in terminal, said
