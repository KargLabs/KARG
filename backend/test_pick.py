"""Who works on an objective and on a task: AIs by themselves, agents, several in turn. The real backend, the preview model and a made-up
Claude Code. No real AI, model or window. Run: python3 backend/test_pick.py"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); SUP = T + '/sup'; B = T + '/bins'; W = T + '/work'
for d in (B, W, SUP): os.makedirs(d)
os.environ['KERN_SUPPORT'] = SUP; os.environ['KARG_TRACE_HOME'] = T + '/trace'
import library, team
C, K, BR = 'ai:agent:claude', 'ai:kern', 'b' * 10
assert team.members([C])[0]['model'] == 'agent:claude' and team.members(['ai:agent:nope', 'ai:', 'zz']) == [] and team.words(team.members([C]), 0) == ''
two = team.words(team.members([C, K]), 1); assert 'number 2 of 2' in two and '()' not in two and 'Your role' not in two; print('ok  an AI by itself is an agent without a role')
open(B + '/claude', 'w').write(r'''#!%s
import sys, json, os
if 'auth' in sys.argv: print('{"loggedIn": true, "authMethod": "claude.ai"}'); sys.exit(0)
said = json.loads(sys.stdin.readline()) if '--input-format' in sys.argv else sys.stdin.read()
open(%r, 'a').write(json.dumps({'said': json.dumps(said)}) + '\n')
def p(d): print(json.dumps(d), flush=True)
p({'type': 'system', 'subtype': 'init', 'session_id': 's1', 'model': 'claude-opus-5-6'})
p({'type': 'assistant', 'message': {'model': 'claude-opus-5-6', 'content': [{'type': 'text', 'text': 'CLOUDPART is done.'}]}})
p({'type': 'result', 'is_error': False, 'result': 'CLOUDPART is done.', 'session_id': 's1'})
''' % (sys.executable, T + '/said.log')); os.chmod(B + '/claude', 0o755)
json.dump([{'id': 'a' * 10, 'name': 'Scout', 'role': 'Finds facts', 'model': 'kern'}, {'id': BR, 'name': 'Brady', 'role': 'Writes the code', 'model': 'agent:claude', 'pick': 'opus', 'pick_name': 'Opus 5.6'}], open(SUP + '/agents.json', 'w'))
json.dump({'cloud_ok': {'agent:claude': True}}, open(SUP + '/settings.json', 'w'))
PORT = os.environ.get('PORT', '8997'); U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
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
I = lambda i: next(x for x in O()['items'] if x['id'] == i)
def settle(): time.sleep(.7); until(lambda: not get('/api/arena')['busy'])
def task(**k): t = post('/api/lib/task/save', {'prompt': 'draw it', 'every': 'hand', 'at': '09:00', 'model': '', **k})['task']; post('/api/arena/put', {'kind': 'task', 'id': t['id'], 'objective': o['id']}); return t
T_ = lambda i: next(t for t in library.list_tasks() if t['id'] == i)
team_ = lambda: get('/api/agents')['team']['ids']
try:
    until(lambda: get('/api/arena')); threading.Thread(target=listen, daemon=True).start(); until(lambda: any(e['type'] == 'hello' for e in ev)); until(lambda: any(e['type'] == 'ready' or e['type'] == 'hello' and e['state']['phase'] == 'ready' for e in ev), 60); settle()
    o = post('/api/arena/objective', {'name': 'Game', 'ais': [C, K]})['objective']; assert [(a['id'], a['name']) for a in O()['ais']] == [(C, 'Claude Code'), (K, 'KARG (Qwen3.6 35B)')], O()['ais']
    assert post('/api/arena/objective', {'name': 'Bad', 'ais': ['ai:agent:chatgpt']})['code'] == 400 and len(get('/api/arena')['objectives']) == 1; print('ok  an objective is made with its AIs; one without your OK is refused')
    out = post('/api/arena/output', {'id': o['id']})['chat']; assert library.get_chat(out)['team'] == [C, K]
    i = post('/api/arena/goal/info', {'id': o['id']})['info']; assert i['who'] == ['Claude Code', 'KARG (Qwen3.6 35B)'] and i['to'] == ['Anthropic'], i; print('ok  its output chat and its goal use them')
    t = task(name='Mine', model='team:' + BR); q = task(name='Menu'); assert post('/api/arena/ais', {'id': o['id'], 'ids': [K]})['ok'] and library.get_chat(out)['team'] == [K] and T_(t['id'])['team'] == [BR] and T_(q['id'])['model'] == ''; print('ok  a new choice changes the output chat, not the tasks there')
    post('/api/new', {'objective': o['id']}); settle(); assert team_() == [K]; post('/api/arena/next', {'objective': o['id']}); post('/api/send', {'text': 'hello there'}); time.sleep(1); settle()
    c = next(x for x in O()['items'] if x['kind'] == 'chat'); assert [a['id'] for a in c['agents']] == [K] and c['state'] == 'done', c
    post('/api/new', {'objective': o['id']}); settle(); post('/api/arena/next', {'objective': o['id']}); assert team_() == [K]; post('/api/new', {'objective': None}); settle(); assert team_() == [], team_(); post('/api/arena/next', {'objective': None})
    post('/api/new', {}); settle(); assert team_() == []; print('ok  a new chat in it starts with them, the next ordinary chat does not')
    assert post('/api/arena/agents', {'kind': 'task', 'id': t['id'], 'ids': [BR, K]})['ok'] and T_(t['id'])['model'] == 'team:' + BR and T_(t['id'])['team'] == [BR, K] and [a['state'] for a in I(t['id'])['agents']] == ['idle', 'idle']
    assert I(t['id'])['agents'][0]['ai'] == 'Claude Code, Opus 5.6' and post('/api/arena/agents', {'kind': 'task', 'id': t['id'], 'ids': []})['code'] == 400
    until(lambda: post('/api/lib/task/run', {'id': t['id']}).get('ok')); until(lambda: I(t['id'])['state'] == 'done'); settle(); h = library.get_chat(T_(t['id'])['last_chat'])['history']
    assert [e['agent'] for e in h if e['type'] == 'switch'] == [BR, K] and 'number 1 of 2' in open(T + '/said.log').read() and [a['state'] for a in I(t['id'])['agents']] == ['done', 'done'], h
    assert I(t['id'])['agents'][0]['ai'] == 'Claude Code, Opus 5.6', I(t['id']); print('ok  two agents do a task in turn, each with its exact model')
    s = {k: v for k, v in T_(t['id']).items() if k != 'team'}; post('/api/lib/task/save', {**s, 'name': 'Renamed'}); assert T_(t['id'])['team'] == [BR, K]; post('/api/lib/task/save', {**s, 'model': 'rank'}); assert T_(t['id'])['team'] == []
    assert post('/api/arena/ais', {'id': o['id'], 'ids': [C, 'a' * 10], 'all': True})['ok'] and T_(t['id'])['team'] == T_(q['id'])['team'] == library.get_chat(c['id'])['team'] == [C, 'a' * 10]; assert C in get('/api/library')['tasks_go']['ais']; print('ok  "use them for what is already here too"')
    assert post('/api/arena/ais', {'id': o['id'], 'ids': [C, K, BR, 'a' * 10, 'ai:mock', 'ai:rank', 'ai:agent:chatgpt']})['code'] == 400
    assert post('/api/arena/goal/start', {'id': o['id'], 'goal': 'x', 'hours': 2, 'steps': 20}).get('ok') and 'Stop first' in post('/api/arena/ais', {'id': o['id'], 'ids': [K]})['error']; post('/api/arena/goal/stop', {'id': o['id']}); settle()
    assert post('/api/arena/ais', {'id': o['id'], 'ids': []})['ok'] and O()['ais'] == [] and library.get_chat(out)['team'][:1] == [C]; print('ok  not while its goal runs; without a choice it follows its chats and tasks again')
finally: p.terminate(); p.wait(10)
