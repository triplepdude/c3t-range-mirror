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
from app import api, common, colours, web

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

def test_public_template_contains_no_individual_fields():
    data = {'practice':None,'sections':[{'section':'black','members':5,'started':2,'minimum':1,'points':10}],
            'assessment':False,'health':{'disk_free_percent':80,'running_instances':2}}
    html = web.render('Tonight',data).body.decode()
    assert 'Attendance</h2>' not in html
    assert '/cadet/' not in html
    assert 'Run <code>c3t web</code>' in html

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
    monkeypatch.setenv('NO_COLOR','1')
    assert '\033[' not in colours.colour('complete','ok')
    assert '\033[' in colours.colour('complete','ok','always')
    monkeypatch.delenv('NO_COLOR')
    assert not colours.supports_colour(stream=io.StringIO())
    monkeypatch.setenv('TERM','dumb')
    assert not colours.supports_colour()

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
