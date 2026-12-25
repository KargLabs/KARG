"""The output chat of an objective with stand-ins: the real backend, the preview model and a made-up Claude Code. No real AI, model or window.
Run: python3 backend/test_output.py"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); SUP = T + '/sup'; B = T + '/bins'; W = T + '/work'; G = T + '/game'
for d in (B, W, G, SUP): os.makedirs(d)
os.environ['KERN_SUPPORT'] = SUP; os.environ['KARG_TRACE_HOME'] = T + '/trace'
import arena, cloud, library
u = {'type': 'user', 'text': 'x'}; done = {'type': 'done', 'by': 'AI'}; C = lambda h, **k: {'id': 'c1', 'history': h, **k}
assert arena.result(C([u, {'type': 'text', 'delta': 'half'}])) is None and arena.result(C([u, {'type': 'error'}, done])) is None and arena.result(C([])) is None
r = arena.result(C([u, {'type': 'text', 'delta': 'Looking.'}, {'type': 'tool', 'id': 1}, {'type': 'tool_result', 'id': 1, 'ok': True, 'file': '/a/b.md'}, {'type': 'text', 'delta': 'The '}, {'type': 'text', 'delta': 'map.'}, done]))
assert (r['text'], r['files'], r['home'], r['looked']) == ('The map.', ['/a/b.md'], True, False)
assert arena.result(C([u, {'type': 'tool', 'id': 1, 'name': 'search_history'}, {'type': 'text', 'delta': 'k'}, done], cloud={'from': 0}))['looked'] and not arena.result(C([u, {'type': 'text', 'delta': 'k'}, done], cloud={'from': 0}))['home']
ev_ = [{**r, 'kind': 'task', 'title': 'Map'}, {**r, 'title': 'Out', 'text': 'cloudy', 'home': False}]
assert 'The map' not in cloud.brief(ev_) and 'cloudy' in cloud.brief(ev_) and 'The map' in cloud.brief(ev_, home=True) and 'cloudy' not in cloud.brief([{**ev_[1], 'looked': True}], home=True); print('ok  a result is the last finished answer; private ones are left out for a company')
open(B + '/claude', 'w').write(r'''#!%s
import sys, json
if 'auth' in sys.argv: print('{"loggedIn": true, "authMethod": "claude.ai"}'); sys.exit(0)
import os
open(%r, 'a').write(json.dumps({'said': sys.stdin.read(), 'cwd': os.getcwd()}) + '\n')
def p(d): print(json.dumps(d), flush=True)
p({'type': 'system', 'subtype': 'init', 'session_id': 's1'})
p({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'CLOUDRESULT the map is drawn.'}]}})
p({'type': 'result', 'is_error': False, 'result': 'CLOUDRESULT the map is drawn.', 'session_id': 's1'})
''' % (sys.executable, T + '/said.log')); os.chmod(B + '/claude', 0o755)
json.dump([{'id': 'a' * 10, 'name': 'Scout', 'role': 'Finds facts', 'model': 'kern'}, {'id': 'b' * 10, 'name': 'Robin', 'role': 'Writes the code', 'model': 'agent:claude'}], open(SUP + '/agents.json', 'w'))
json.dump({'cloud_ok': {'agent:claude': True}}, open(SUP + '/settings.json', 'w'))
PORT = os.environ.get('PORT', '8994'); U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server.py'), '--port', PORT, '--token', 't', '--workspace', W, '--mock'], env={**os.environ, 'KARG_AGENT_BINS': B}, stdout=subprocess.DEVNULL, stderr=open(T + '/err', 'w'))
def post(u, b):
    try: return json.load(urllib.request.urlopen(urllib.request.Request(U + u, json.dumps(b).encode(), H)))
    except urllib.error.HTTPError as e: return {'code': e.code, **json.loads(e.read())}
def get(u): return json.load(urllib.request.urlopen(urllib.request.Request(U + u, headers=H)))
ev = []
def listen():
    for l in urllib.request.urlopen(U + '/api/events?token=t'):
        if l.startswith(b'data:'): ev.append(json.loads(l[5:]))
def until(f, n=40):
    end = time.time() + n
    while True:
        try: x = f()
        except urllib.error.URLError: x = None
        if x: return x
        assert time.time() < end, ('too long', [e.get('text') or e['type'] for e in ev][-20:], open(T + '/err').read()[-1500:]); time.sleep(.1)
O = lambda: get('/api/arena')['objectives'][0]
def settle(): time.sleep(.7); until(lambda: not get('/api/arena')['busy'])
def opened(cid): post('/api/chat/open', {'id': cid}); until(lambda: get('/api/library')['chat']['id'] == cid); settle(); return library.get_chat(cid)
def say(t): n = len([e for e in ev if e['type'] == 'idle']); post('/api/send', {'text': t}); until(lambda: len([e for e in ev if e['type'] == 'idle']) > n); settle()
def task(**k): t = post('/api/lib/task/save', {'prompt': 'draw it', 'every': 'hand', 'at': '09:00', 'model': '', **k})['task']; post('/api/arena/put', {'kind': 'task', 'id': t['id'], 'objective': o['id']}); return t
def run(t): until(lambda: post('/api/lib/task/run', {'id': t['id']}).get('ok')); until(lambda: next(x for x in O()['items'] if x['id'] == t['id'])['state'] == 'done'); settle()
sent = lambda: [json.loads(l) for l in open(T + '/said.log')]
try:
    until(lambda: get('/api/arena')); threading.Thread(target=listen, daemon=True).start(); until(lambda: any(e['type'] == 'hello' for e in ev)); time.sleep(2)
    o = post('/api/arena/objective', {'name': 'Make a video game'})['objective']; assert O()['output'] == {'chat': None, 'folder': None, 'state': 'idle', 'results': 0, 'new': 0, 'last': None}
    pr = post('/api/lib/project/add', {'name': 'Game', 'folder': G})['project']
    t1 = task(name='Draw the map', model='team:' + 'b' * 10, project=pr['id']); run(t1); x = O()['output']; assert x['new'] == 1 and x['last'] == {'title': 'Draw the map', 'who': 'Robin'}, x
    cid = post('/api/arena/output', {'id': o['id']})['chat']; assert post('/api/arena/output', {'id': o['id']})['chat'] == cid and post('/api/arena/output', {'id': 'nope'})['code'] == 400
    c = opened(cid); res = [h for h in c['history'] if h['type'] == 'result']; assert c['folder'] == G and c['team'] == ['b' * 10] and [(r['title'], r['who'], r['text'], r['home']) for r in res] == [('Draw the map', 'Robin', 'CLOUDRESULT the map is drawn.', False)], c
    assert get('/api/library')['folder'] == G and get('/api/agents')['team']['ids'] == ['b' * 10] and O()['output']['new'] == 0; print('ok  the output chat opens in the objective\'s folder with its agents and the result')
    assert not any('was made on this Mac and stays here' in str(h.get('text')) for h in c['history'])
    n = len(sent()); say('put it together'); m = sent()[n]; assert 'CLOUDRESULT' in m['said'] and 'Draw the map' in m['said'] and 'put it together' in m['said'] and os.path.realpath(m['cwd']) == G, m; print('ok  its agent is told the results')
    n = len(sent()); say('and again'); assert 'New results' not in sent()[n]['said'] and sent()[n]['said'].count('CLOUDRESULT') == 0, sent()[n]; print('ok  each result is told once')
    t2 = task(name='Write the story', model=''); run(t2); assert library.get_chat(next(t for t in library.list_tasks() if t['id'] == t2['id'])['last_chat'])['folder'] == G; print('ok  a task without a folder works in the objective\'s folder')
    assert O()['output']['new'] == 1; c = opened(cid); home = [h for h in c['history'] if h['type'] == 'result'][-1]; assert home['title'] == 'Write the story' and home['home'] and home['text']
    n = len(sent()); say('what is new'); assert home['text'][:60] not in sent()[n]['said'] and 'Write the story' not in sent()[n]['said'], sent()[n]; print('ok  a result made on this Mac is shown, not sent to a company')
    c = opened(cid); assert len([h for h in c['history'] if h['type'] == 'result']) == 2
    assert post('/api/arena/put', {'kind': 'chat', 'id': cid, 'objective': None})['code'] == 400 and not any(x['id'] == cid for x in get('/api/arena')['loose']); print('ok  no result twice; the output chat stays with its objective')
    post('/api/new', {}); settle(); post('/api/lib/chat/delete', {'id': cid}); assert O()['output']['chat'] is None; new = post('/api/arena/output', {'id': o['id']})['chat']; assert new != cid and len([h for h in opened(new)['history'] if h['type'] == 'result']) == 2; print('ok  a deleted output chat is made again, with its results')
    o2 = post('/api/arena/objective', {'name': 'Plan / a trip'})['objective']; c2 = opened(post('/api/arena/output', {'id': o2['id']})['chat']); assert c2['folder'] == W + '/Plan   a trip' and os.path.isdir(c2['folder']), c2['folder']
    say('hello'); assert post('/api/arena/remove', {'id': o2['id']})['ok'] and library.get_chat(c2['id']); print('ok  an empty objective gets a folder of its own; deleting it leaves the chat')
finally: p.terminate(); p.wait(10)
