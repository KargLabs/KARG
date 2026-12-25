"""Persistent mode with stand-ins: the real backend, the preview model and a made-up Claude Code that plans, works, tests, asks and runs out.
No real AI, model or window. Run: python3 backend/test_goal.py"""
import json, os, signal, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); SUP = T + '/sup'; B = T + '/bins'; W = T + '/work'
for d in (B, W, SUP): os.makedirs(d)
os.environ['KERN_SUPPORT'] = SUP; os.environ['KARG_TRACE_HOME'] = T + '/trace'
import goal, longjob
# ---- the rules, without a server
assert goal.verdicts('**PASS 1:** ran it\n2. FAIL: no sound\nPASS 9: x\nPASS 3 - fine', 3) == {1: (True, 'ran it'), 2: (False, 'no sound'), 3: (True, 'fine')}
assert goal.lines('**CHECK:** It opens\n- CHECK: It has sound\nNEXT: [Robin] The map', 'CHECK') == ['It opens', 'It has sound']
g = goal.save('o', {'goal': 'g', 'checks': ['a', 'a', ' b ']}); assert [c['text'] for c in g['checks']] == ['a', 'b'] and (g['hours'], g['steps'], g['ask'], g['more']) == (8, 40, 'risky', False)
for bad in ({'goal': ''}, {'goal': 'x', 'hours': 9}, {'goal': 'x', 'steps': 7}, {'goal': 'x', 'ask': 'never'}):
    try: goal.save('o', bad); assert 0, bad
    except ValueError: pass
P = lambda c: goal.ask('o', 'run', {'command': c}, '', c, 'B')
ok, q = P('git push'); assert not ok and q and P('git push') == (False, None); goal.answer('o', q['id'], True); assert P('git push --force')[0] is False and P('git push') == (True, None) and P('git push')[0] is False; print('ok  "Allow once" lets exactly that command run, one time')
q = P('git tag')[1]; goal.after('o', 'plan', 'x', 1, 0, True, None); goal.answer('o', q['id'], True); [goal.after('o', k, '', 1, 1, True, None) for k in ('do', 'check')]
assert 'one time' in goal.words(goal.get('o'), 'do', [], None, False) and P('git tag') == (True, None); print('ok  an OK that comes in the middle of a step is still there for the next one')
q = P('sudo x')[1]; goal.answer('o', q['id'], False); assert P('sudo x') == (False, None) and not any(a['name'] == 'x' for a in goal.open_asks(goal.get('o'))); print('ok  a skipped step is not asked again')
goal.after('o', 'plan', 'Plan\nNEXT: go', 1, 0, True, None); g = goal.after('o', 'check', 'PASS 1: ok\nPASS 2: ok', 0, 0, True, None); assert g['state'] == 'working' and not any(c['state'] == 'passed' for c in g['checks']); print('ok  a check does not pass when nothing was tried out')
assert 'Plan\n' not in goal.words(g, 'do', [], None, True) and 'The plan:\nPlan' in goal.words(g, 'do', [], None, False); goal.remove('o'); print('ok  what was made only on this Mac is not told to a company')
j = {'goal': 'o', 'allow': False}; assert not longjob.allows(j, 'run', {'command': 'ls'}) and longjob.allows(j, 'web_search', {}) and longjob.allows({**j, 'allow': True}, 'run', {'command': 'ls'}) and not longjob.allows({**j, 'allow': True}, 'run', {'command': 'git push'})

open(B + '/claude', 'w').write(r'''#!%s
import sys, json, os, time, urllib.request
a = sys.argv
if 'auth' in a: print('{"loggedIn": true, "authMethod": "claude.ai"}'); sys.exit(0)
said = json.loads(sys.stdin.readline())['message']['content'] if '--input-format' in a else sys.stdin.read(); said = said if isinstance(said, str) else json.dumps(said)
open(%r, 'a').write(json.dumps(said) + '\n'); mode = open(%r).read()
p = lambda o: print(json.dumps(o), flush=True); c = json.load(open(a[a.index('--mcp-config') + 1]))['mcpServers']['karg']
p({'type': 'system', 'subtype': 'init', 'session_id': 's1'}); n = [0]
def tool(name, inp, ask=True):
    n[0] += 1; t = f't{os.getpid()}-{n[0]}'; ok = True; p({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': t, 'name': name, 'input': inp}]}})
    if ask:
        q = urllib.request.Request(c['url'], json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'ask', 'arguments': {'tool_name': name, 'input': inp, 'tool_use_id': t}}}).encode(), {'Content-Type': 'application/json', **c['headers']})
        ok = json.loads(json.load(urllib.request.urlopen(q))['result']['content'][0]['text'])['behavior'] == 'allow'
    if ok and inp.get('command', '').startswith('git push'): open('pushed.txt', 'a').write('x')
    p({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': t, 'content': 'ok' if ok else 'no', 'is_error': not ok}]}}); return ok
def say(t):
    p({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': t}]}}); p({'type': 'result', 'is_error': False, 'result': t, 'session_id': 's1'}); sys.exit(0)
if mode == 'limit': p({'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected', 'resetsAt': time.time() + 3600}}); p({'type': 'result', 'is_error': True, 'result': "You've hit your limit", 'session_id': 's1'}); sys.exit(0)
if 'only the plan' in said: tool('Glob', {'pattern': '*'}, False); say('First the map, then the push.\nCHECK: The map is there\nCHECK: It is pushed\nNEXT: [Robin] Draw the map')
if 'only the test' in said:
    tool('Read', {'file_path': 'map.txt'}, False); f = lambda i, n: ('PASS' if os.path.exists(n) else 'FAIL') + f' {i}: looked at {n}'
    say(f(1, 'map.txt') + '\n' + f(2, 'pushed.txt'))
if 'Do the next part' in said or 'better still' in said:
    if mode == 'slow': time.sleep(3)
    if not os.path.exists('pushed.txt'): tool('Bash', {'command': 'git push origin main'})
    if tool('Bash', {'command': 'echo map > map.txt'}): open('map.txt', 'w').write('map')
    say('DID: Drew the map\nNEXT: [Robin] Push it' + ('\nREADY' if 'better' not in said else ''))
say('Hello.')
''' % (sys.executable, T + '/said.log', T + '/mode')); os.chmod(B + '/claude', 0o755)
def mode(m): open(T + '/mode', 'w').write(m)
mode('fast'); open(T + '/said.log', 'w')
json.dump([{'id': 'a' * 10, 'name': 'Robin', 'role': 'Writes the code', 'model': 'agent:claude'}, {'id': 'b' * 10, 'name': 'Penny', 'role': 'Tests everything', 'model': 'agent:claude'}], open(SUP + '/agents.json', 'w'))
json.dump({'cloud_ok': {'agent:claude': True}}, open(SUP + '/settings.json', 'w'))
PORT = os.environ.get('PORT', '8993'); U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
def start(): return subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server.py'), '--port', PORT, '--token', 't', '--workspace', W, '--mock'], env={**os.environ, 'KARG_AGENT_BINS': B, 'KARG_GOAL_IDLE': '3', 'KARG_GOAL_PAUSE': '.5'}, stdout=subprocess.DEVNULL, stderr=open(T + '/err', 'a'))
def post(u, b):
    try: return json.load(urllib.request.urlopen(urllib.request.Request(U + u, json.dumps(b).encode(), H)))
    except urllib.error.HTTPError as e: return {'code': e.code, **json.loads(e.read())}
def get(u): return json.load(urllib.request.urlopen(urllib.request.Request(U + u, headers=H)))
ev = []
def listen():
    for l in urllib.request.urlopen(U + '/api/events?token=t'):
        if l.startswith(b'data:'): ev.append(json.loads(l[5:]))
def until(f, n=30):
    end = time.time() + n
    while True:
        try: x = f()
        except urllib.error.URLError: x = None
        if x: return x
        assert time.time() < end, ('too long', G(), [str(e.get('text') or e['type'])[:300] for e in ev if e['type'] != 'context'][-25:], open(T + '/err').read()[-1500:]); time.sleep(.1)
G = lambda: next(x for x in get('/api/arena')['objectives'] if x['id'] == o['id'])['goal']
def act(w, **k): r = post('/api/arena/goal/' + w, {'id': o['id'], **k}); assert r.get('ok'), r; return r
def edit(**k): d = json.load(open(goal.FILE)); d[o['id']].update(k); json.dump(d, open(goal.FILE, 'w'))
chat = lambda: get('/api/library')['chat']['id']; said = lambda: [json.loads(l) for l in open(T + '/said.log')]
def up(): until(lambda: get('/api/arena')); threading.Thread(target=listen, daemon=True).start(); until(lambda: any(e['type'] == 'hello' and e['state']['phase'] == 'ready' or e['type'] == 'ready' for e in ev))
p = start(); o = None
try:
    up(); o = post('/api/arena/objective', {'name': 'Game'})['objective']; o2 = post('/api/arena/objective', {'name': 'Other'})['objective']; assert G() is None
    assert act('info')['info']['to'] == []
    out = post('/api/arena/output', {'id': o['id']})['chat']; r_ = post('/api/arena/agents', {'kind': 'chat', 'id': out, 'ids': ['a' * 10, 'b' * 10]}); assert r_.get('ok'), r_
    i = act('info')['info']; assert i['to'] == ['Anthropic'] and i['who'] == ['Robin', 'Penny'] and i['backup'], i; F = i['folder']
    assert post('/api/arena/goal/start', {'id': o['id'], 'goal': ''})['code'] == 400
    act('start', goal='Make a game with a map'); q = until(lambda: (G()['asks'] or [None])[0]); assert 'git push' in q['preview'] and q['who'] == 'Robin' and post('/api/arena/goal/start', {'id': o2['id'], 'goal': 'x'})['code'] == 400
    g = until(lambda: (x := G()) and x['checks'] and x['checks'][0]['state'] == 'passed' and x); assert [c['text'] for c in g['checks']] == ['The map is there', 'It is pushed'] and g['checks'][1]['state'] == 'open' and os.path.exists(F + '/map.txt') and not os.path.exists(F + '/pushed.txt') and len(g['asks']) == 1; print('ok  it plans, writes its own checks, works on while a question is open, and never runs that step')
    act('answer', q=q['id'], allow=True); g = until(lambda: (x := G()) and x['state'] == 'done' and x); assert open(F + '/pushed.txt').read() == 'x' and g['tester'] == 'Penny' and g['used'] >= 5 and not g['asks'], g; print('ok  after "Allow once" it ran one time; Penny tested every check; done')
    until(lambda: ev[-1]['type'] != 'text' and any(e['type'] == 'idle' for e in ev)); h = [e for e in ev if e['type'] in ('goal_step', 'goal_end', 'question', 'answered')]; assert [e['kind'] for e in h if 'kind' in e][:3] == ['plan', 'do', 'check'] and h[-1]['state'] == 'done' and chat() == out
    n = len(said()); post('/api/send', {'text': 'hi there'}); until(lambda: len(said()) >= n + 2); time.sleep(1); print('ok  afterwards the output chat answers as usual')
    mode('slow'); act('improve'); until(lambda: (G()['live'] or {}).get('kind') == 'do'); time.sleep(1); assert post('/api/new', {}).get('ok'); until(lambda: G()['held'] and chat() is None); assert G()['state'] == 'working'; until(lambda: chat() == out and (G()['live'] or {}).get('kind') == 'do'); print('ok  it makes room when another chat is opened, and goes back to work')
    until(lambda: 'cut off' in said()[-1]); post('/api/send', {'text': 'make the enemies faster'}); until(lambda: any('enemies faster' in s and 'since the last step' in s for s in said())); print('ok  it reads a message sent while it works')
    act('stop'); until(lambda: G()['state'] == 'stopped' and not get('/api/arena')['busy']); n = len(said()); time.sleep(1); assert len(said()) == n; act('go'); until(lambda: len(said()) > n); post('/api/stop', {}); until(lambda: G()['state'] == 'stopped' and not get('/api/arena')['busy']); print('ok  Stop stops it, here and in the chat; Continue goes on')
    edit(spent=8 * 3600 - 1); act('go'); g = until(lambda: (x := G()) and x['state'] == 'limit' and x); assert g['why'] == 'time'; until(lambda: not get('/api/arena')['busy']); act('extend'); g = until(lambda: (x := G()) and x['live'] and x); assert 11.9 < g['hours'] < 12.1, g; print('ok  the time limit stops it, and it can get 4 more hours')
    p.send_signal(signal.SIGKILL); p.wait(); edit(beat=time.time() - 4000); n = len(said()); ev.clear(); p = start(); up(); until(lambda: len(said()) > n); g = G(); assert g['state'] == 'working' and ('was closed after' in g['note'] or 'restarted after' in g['note']) and 'cut off' in said()[n]; print('ok  after a restart it goes on from the last saved step:', g['note'])
    mode('limit'); until(lambda: any('goes on from here' in str(e.get('text')) for e in ev)); print('ok  a plan that runs out: the next one goes on')
    act('stop'); until(lambda: not get('/api/arena')['busy']); time.sleep(.5); mode('fast'); n = len(said()); act('start', goal='Something else', checks=['It works'], steps=0)
    g = until(lambda: (x := G()) and x['state'] == 'stopped' and x, 90); assert len(said()) == n and g['used'] == 0 and 'changed nothing' in g['why'], g; print('ok  "stay on this Mac" asks no cloud AI; steps that change nothing do not go on forever')
    until(lambda: not get('/api/arena')['busy']); post('/api/arena/remove', {'id': o['id']}); assert goal.get(o['id']) is None
finally: p.terminate(); p.wait(10)
