"""Several agents on one goal, as a team: goal.py and the loop in server.py. The real backend, a made-up Claude Code. No real AI or window.
Run: python3 backend/test_team.py"""
import json, os, signal, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); SUP = T + '/sup'; B = T + '/bins'; W = T + '/work'
for d in (B, W, SUP): os.makedirs(d)
os.environ['KERN_SUPPORT'] = SUP; os.environ['KARG_TRACE_HOME'] = T + '/trace'
import goal, library, longjob
# ---- the rules, without a server
assert goal.verdicts('**PASS 1:** ran it\n2. FAIL: no sound\nPASS 9: x\nPASS 3 - fine', 3) == {1: (True, 'ran it'), 2: (False, 'no sound'), 3: (True, 'fine')}
assert goal.lines('**CHECK:** It opens\n- CHECK: It has sound\nNEXT: [Robin] The map', 'CHECK') == ['It opens', 'It has sound']
g = goal.save('o', {'goal': 'g', 'checks': ['a', 'a', ' b ']}); assert [c['text'] for c in g['checks']] == ['a', 'b'] and (g['hours'], g['steps'], g['ask'], g['more']) == (8, 40, 'risky', False)
for bad in ({'goal': ''}, {'goal': 'x', 'hours': 9}, {'goal': 'x', 'steps': 7}, {'goal': 'x', 'ask': 'never'}):
    try: goal.save('o', bad); assert 0, bad
    except ValueError: pass
P = lambda c: goal.ask('o', 'run', {'command': c}, '', c, 'B')
ok, q = P('git push'); assert not ok and q and P('git push') == (False, None); goal.answer('o', q['id'], True); assert P('git push --force')[0] is False and P('git push') == (True, None) and P('git push')[0] is False; print('ok  "Allow once" lets exactly that command run, one time')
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
has = os.path.exists
if 'only the plan' in said:
    tool('Glob', {'pattern': '*'}, False)
    say('Rules first, then the drawing.\nCHECK: The rules are there\nCHECK: The hero is there\nCHECK: The game starts\nPART: [Robin] Write the rules into rules.txt\nPART: [Penny] Draw the hero into hero.txt, 32 pixels wide\nPART: [Scout] Say nothing')
if 'only the test' in said:
    tool('Read', {'file_path': 'x'}, False); f = lambda i, n: ('PASS' if has(n) else 'FAIL') + f' {i}: looked at {n}'
    say('\n'.join(f(i, n) for i, n in ((1, 'rules.txt'), (2, 'hero.txt'), (3, 'game.txt'))))
if 'put the work together now' in said:
    if mode == 'stuck': say('It looks fine to me.')
    if 'It is only half a game' in said or 'Last test: looked at game.txt' in said: open('game.txt', 'w').write('g'); tool('Bash', {'command': 'echo g > game.txt'}); say('DID: Made it start')
    open('joined.txt', 'w').write('j'); tool('Bash', {'command': 'echo j > joined.txt'}); say('DID: Joined rules and hero' + ('' if has('sound.txt') else '\nPART: [Penny] Make the sound in sound.txt'))
if 'Write the final result' in said: tool('Read', {'file_path': 'x'}, False); say('Your game is ready. Open game.txt.')
if 'Do your part now' in said:
    if 'only that: Say nothing' in said: say('Hm.')
    made = next(n for n in ('rules.txt', 'hero.txt', 'sound.txt') if n in said.split('only that:')[1].split('\n')[0])
    open(made, 'w').write(made); tool('Bash', {'command': f'echo x > {made}'}); say(f'DID: Made {made}')
say('Hello.')
''' % (sys.executable, T + '/said.log', T + '/mode')); os.chmod(B + '/claude', 0o755)
def mode(m): open(T + '/mode', 'w').write(m)
mode('fast'); open(T + '/said.log', 'w')
json.dump([{'id': 'a' * 10, 'name': 'Robin', 'role': 'Writes the code', 'model': 'agent:claude'}, {'id': 'b' * 10, 'name': 'Penny', 'role': 'Draws', 'model': 'agent:claude'}, {'id': 'c' * 10, 'name': 'Scout', 'role': 'Finds facts', 'model': 'agent:claude'}], open(SUP + '/agents.json', 'w'))
json.dump({'cloud_ok': {'agent:claude': True}}, open(SUP + '/settings.json', 'w'))
PORT = os.environ.get('PORT', '8998'); U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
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
    up(); A3 = ['a' * 10, 'b' * 10, 'c' * 10]; o = post('/api/arena/objective', {'name': 'Game', 'ais': A3})['objective']; assert act('info')['info']['who'] == ['Robin', 'Penny', 'Scout']; F = act('info')['info']['folder']
    open(F + '/old.txt', 'w').write('old'); os.utime(F + '/old.txt', (1e9, 1e9)); act('start', goal='Make a game', steps=100)
    g = until(lambda: (x := G()) and x['state'] == 'done' and x, 90); h = [e for e in ev if e['type'] in ('goal_step', 'goal_end')]; got = [(e['kind'], e['who']) for e in h if e['type'] == 'goal_step']
    assert got == [('plan', 'Robin'), ('do', 'Robin'), ('do', 'Penny'), ('do', 'Scout'), ('do', 'Scout'), ('join', 'Robin'), ('do', 'Penny'), ('join', 'Robin'), ('check', got[8][1]), ('join', 'Robin'), ('check', got[10][1]), ('final', 'Robin')] and got[8][1] != 'Robin' != got[10][1], got
    assert [(x['who'], x['state'], x['did']) for x in g['parts']] == [('Robin', 'done', 'Made rules.txt'), ('Penny', 'done', 'Made hero.txt'), ('Scout', 'done', None), ('Penny', 'done', 'Made sound.txt')], g['parts']; print('ok  the lead splits the work, everyone does their part, the lead joins it and hands out more, another one tests, the lead finishes')
    s = [str(x) for x in said()]; do = [x for x in s if 'Do your part now' in x]; assert 'finished. Made rules.txt' in do[1] and '[Penny] Draw the hero into hero.txt, 32 pixels wide: not started' in do[0] and 'could not be finished' in next(x for x in s if 'put the work together' in x); print('ok  each one knows what the others did and will do')
    assert h[-1]['state'] == 'done' and {os.path.basename(f) for f in h[-1]['files']} == {'rules.txt', 'hero.txt', 'sound.txt', 'joined.txt', 'game.txt'}, h[-1]; hist = library.get_chat(chat())['history']; k = max(n for n, e in enumerate(hist) if e['type'] == 'goal_step'); assert 'Your game is ready' in ''.join(e.get('delta') or '' for e in hist[k:]) and hist[-1]['type'] == 'goal_end' and all(e in [x['type'] for x in hist] for e in ('goal_step', 'goal_end')); print('ok  the final result and its files end the output chat, and stay there')
    until(lambda: not get('/api/arena')['busy']); act('improve'); until(lambda: any(e['type'] == 'goal_step' and e['kind'] == 'do' for e in ev[ev.index(h[-1]):])); act('stop'); until(lambda: not get('/api/arena')['busy']); print('ok  "Keep improving" works after a team goal')
    for f in os.listdir(F): f.endswith('.txt') and os.remove(F + '/' + f)
    mode('stuck'); act('start', goal='Another game', steps=100); g = until(lambda: (x := G()) and x['state'] == 'stopped' and x, 90); assert 'changed nothing' in g['why'] and g['used'] < 30, g; print('ok  a team that gets nowhere stops')
    # the plan was made on this Mac only: a company is not told its parts
    x = goal._part('[Penny] secret part', True); y = {**goal._part('[Robin] mine', False)}; gg = {**json.load(open(goal.FILE))[o['id']], 'plan': {'text': 'p', 'home': True}, 'parts': [y, x], 'improving': False, 'final': False}; ms = library._read(SUP + '/agents.json', []); w = goal.words(gg, 'do', ms, ms[0], True); assert 'secret part' not in w and 'mine' in w and 'secret part' in goal.words(gg, 'do', ms, ms[0], False); print('ok  parts written only on this Mac are not told to a company')
finally: p.terminate(); p.wait(10)
