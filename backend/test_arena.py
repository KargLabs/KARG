"""Objectives and the Arena with stand-ins: states worked out from saved events, then the real backend with the preview model and a made-up
Claude Code that asks before a command. No real AI, model or window. Run: python3 backend/test_arena.py"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
T = tempfile.mkdtemp(); SUP = T + '/sup'; B = T + '/bins'; W = T + '/work'; os.makedirs(B); os.makedirs(W); os.makedirs(SUP); os.environ['KERN_SUPPORT'] = SUP
import arena, library
u = {'type': 'user', 'text': 'x'}; sw = lambda a: {'type': 'switch', 'agent': a}; tx = {'type': 'text', 'delta': 'y'}; done = {'type': 'done', 'by': 'AI'}; st = lambda h: [(r['who'], r['state']) for r in arena.runs(h)]
assert st([]) == [] and st([u, sw('a'), tx, done, sw('b'), tx]) == [('a', 'done'), ('b', None)]
assert st([u, sw('a'), tx, done, {'type': 'switch'}, tx, done]) == [('a', 'done')]                       # its limit, then the next AI finished it
assert st([u, sw('a'), {'type': 'error'}, done]) == [('a', 'failed')] and st([u, sw('a'), tx, {**done, 'stopped': True}]) == [('a', 'stopped')]
assert st([u, sw('a'), tx, done, {'type': 'error', 'agent': 'b'}]) == [('a', 'done'), ('b', 'failed')] and st([u, {'type': 'error', 'agent': 'a'}]) == [('a', 'failed')]
assert st([u, sw('a'), {'type': 'error'}, done, u, sw('a'), tx, done]) == [('a', 'done')]; print('ok  states come from what happened')
import io; from tools import Tools
o = arena.save({'name': 'Strict'}); arena.add_doc(o['id'], 'a.md', io.BytesIO(b'hello'), 5); note = arena.stage(o, W); k = Tools(W, lambda *a: None); k.strict = True      # Abliterated: locked to its folder
assert 'hello' in k.call('read_file', {'path': '.karg/objective/a.md'}) and 'error' in k.call('write_file', {'path': '.karg/objective/a.md', 'content': 'x'}) and 'error' in k.call('write_file', {'path': '.karg/objective/b.md', 'content': 'x'})
assert 'error' in k.call('read_file', {'path': SUP + f'/objectives/{o["id"]}/a.md'}) and 'a.md (1 KB)' in note; print('ok  Abliterated reads the copy, not the original, and can change neither')
os.remove(arena.OUT); arena.stage(o, W); arena.unstage(); assert os.listdir(W) == []; arena.remove(o['id'])
CLAUDE = r'''#!%s
import sys, json, urllib.request
a = sys.argv
if 'auth' in a: print('{"loggedIn": true, "authMethod": "claude.ai"}'); sys.exit(0)
open(%r, 'a').write(json.dumps({'said': sys.stdin.read(), 'saw': {f: open('.karg/objective/' + f).read() for f in __import__('os').listdir('.karg/objective') if f[0] != '.'} if __import__('os').path.isdir('.karg/objective') else None}) + '\n'); p = lambda o: print(json.dumps(o), flush=True); c = json.load(open(a[a.index('--mcp-config') + 1]))['mcpServers']['karg']
p({'type': 'system', 'subtype': 'init', 'session_id': 's1'}); i = {'command': 'echo hi'}
p({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Bash', 'input': i}]}})
q = urllib.request.Request(c['url'], json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'ask', 'arguments': {'tool_name': 'Bash', 'input': i, 'tool_use_id': 't1'}}}).encode(), {'Content-Type': 'application/json', **c['headers']})
urllib.request.urlopen(q).read()
p({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 't1', 'content': 'ok'}]}})
p({'type': 'result', 'is_error': False, 'result': 'Done.', 'session_id': 's1'})
''' % (sys.executable, T + '/said.log')
open(B + '/claude', 'w').write(CLAUDE); os.chmod(B + '/claude', 0o755)
json.dump([{'id': 'a' * 10, 'name': 'Scout', 'role': 'Finds facts', 'model': 'kern'}, {'id': 'b' * 10, 'name': 'Robin', 'role': 'Writes the code', 'model': 'agent:claude'}], open(SUP + '/agents.json', 'w'))
json.dump({'cloud_ok': {'agent:claude': True}}, open(SUP + '/settings.json', 'w'))
PORT = os.environ.get('PORT', '8993'); U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server.py'), '--port', PORT, '--token', 't', '--workspace', W, '--mock'], env={**os.environ, 'KARG_AGENT_BINS': B}, stdout=subprocess.DEVNULL)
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
        assert time.time() < end, ('too long', get('/api/arena'), [e['type'] for e in ev][-20:]); time.sleep(.1)
def item(t): v = get('/api/arena'); return next((x for x in [i for o in v['objectives'] for i in o['items']] + v['loose'] if x['title'].startswith(t)), None)
S = lambda t: [(a['name'], a['state']) for a in (item(t) or {'agents': []})['agents']]
idle = lambda: until(lambda: not get('/api/arena')['busy'])
try:
    until(lambda: get('/api/arena')); threading.Thread(target=listen, daemon=True).start(); until(lambda: any(e['type'] in ('ready', 'hello') for e in ev)); time.sleep(2)
    o = post('/api/arena/objective', {'name': '  Make a video   game '})['objective']; assert o['name'] == 'Make a video game' and post('/api/arena/objective', {'name': ' '})['code'] == 400
    t = post('/api/lib/task/save', {'name': 'Draw the map', 'prompt': 'draw', 'every': 'hand', 'at': '09:00', 'model': ''})['task']; assert t['next_run'] is None and item('Draw')['agents'][0]['name'] == 'KARG'
    old = post('/api/lib/task/save', {'name': 'Old one', 'prompt': 'x', 'every': 'day', 'at': '09:00'})['task']; assert old['next_run'] and item('Old one')['state'] == 'idle'; print('ok  tasks without an objective or an agent are there as before')
    assert post('/api/arena/agents', {'kind': 'task', 'id': t['id'], 'ids': ['b' * 10]})['ok'] and S('Draw') == [('Robin', 'idle')]
    assert post('/api/arena/put', {'kind': 'task', 'id': t['id'], 'objective': o['id']})['ok'] and get('/api/arena')['objectives'][0]['items'][0]['id'] == t['id']; print('ok  an agent on a task, the task under the objective')
    def doc(name, data): return json.load(urllib.request.urlopen(urllib.request.Request(U + f'/api/arena/doc?objective={o["id"]}&name={urllib.parse.quote(name)}', data, {'X-KARG-Token': 't'})))
    assert doc('Rules.md', b'jump high')['name'] == 'Rules.md' and doc('Rules.md', b'second')['name'] == 'Rules 2.md' and doc('../../x.md', b'z')['name'] == 'x.md'
    D = f'{SUP}/objectives/{o["id"]}'; os.symlink('/etc/hosts', D + '/link.md'); assert [d['name'] for d in get('/api/arena')['objectives'][0]['docs']] == ['Rules 2.md', 'Rules.md', 'x.md']
    assert post('/api/arena/undoc', {'id': o['id'], 'name': '../../agents.json'})['code'] == 400 and post('/api/arena/undoc', {'id': o['id'], 'name': 'x.md'})['ok'] and len(os.listdir(SUP + '/objectives-trash')) == 2
    until(lambda: post('/api/lib/task/run', {'id': t['id']}).get('ok')); until(lambda: S('Draw')[0][1] in ('loading', 'working', 'waiting'), 3); until(lambda: S('Draw') == [('Robin', 'waiting')]); x = item('Draw'); assert x['state'] == 'waiting' and 'Claude' in x['agents'][0]['ai'], x
    assert post('/api/arena/agents', {'kind': 'task', 'id': t['id'], 'ids': ['a' * 10]})['code'] == 400
    a = next(e for e in ev if e['type'] == 'approval'); post('/api/approve', {'id': a['id'], 'allow': True}); until(lambda: S('Draw') == [('Robin', 'done')]); idle(); assert item('Draw')['state'] == 'done'; print('ok  waiting for the person, then finished')
    until(lambda: not os.path.exists(W + '/.karg/objective')); said = json.loads(open(T + '/said.log').readline())
    assert said['saw'] == {'Rules.md': 'jump high', 'Rules 2.md': 'second'} and '.karg/objective/Rules.md' in said['said'] and 'draw' in said['said'] and open(D + '/Rules.md').read() == 'jump high', said; print('ok  the agent was told of the documents, could open copies, and they are gone afterwards')
    time.sleep(1); post('/api/new', {}); time.sleep(1); idle(); post('/api/send', {'text': 'chess game'}); cid = until(lambda: next((c['id'] for c in get('/api/library')['chats'] if c['title'] == 'chess game'), None)); idle()
    post('/api/new', {}); time.sleep(1); idle(); before = library.get_chat(cid)['updated']
    assert post('/api/arena/agents', {'kind': 'chat', 'id': cid, 'ids': ['a' * 10, 'b' * 10]})['ok'] and library.get_chat(cid)['updated'] == before and S('chess') == [('Scout', 'idle'), ('Robin', 'idle')], S('chess')
    assert post('/api/arena/put', {'kind': 'chat', 'id': cid, 'objective': o['id']})['ok']; assert len(get('/api/arena')['objectives'][0]['items']) == 2; print('ok  agents on a chat that is not open; when it was last used stays')
    post('/api/arena/next', {'objective': o['id']}); post('/api/send', {'text': 'second chat'}); until(lambda: item('second')); idle(); assert any(x['title'] == 'second chat' for x in get('/api/arena')['objectives'][0]['items']); print('ok  a new chat starts under the objective')
    assert not os.path.exists(W + '/.karg/objective')
    post('/api/chat/open', {'id': cid}); time.sleep(1.5); idle(); assert get('/api/agents')['team']['ids'] == ['a' * 10, 'b' * 10]; ev.clear()
    post('/api/send', {'text': 'go'}); until(lambda: ('Robin', 'waiting') in S('chess')); assert S('chess')[0] == ('Scout', 'done'), S('chess')
    post('/api/stop', {}); until(lambda: S('chess') == [('Scout', 'done'), ('Robin', 'stopped')]); idle(); print('ok  two agents in turn, and Stop is shown as stopped')
    assert len(json.load(open(SUP + '/objectives.json'))[0]['items']) == 3 and post('/api/arena/put', {'kind': 'chat', 'id': '../x', 'objective': o['id']})['code'] == 400
    post('/api/lib/task/remove', {'id': t['id']}); assert len(get('/api/arena')['objectives'][0]['items']) == 2
    post('/api/arena/remove', {'id': o['id']}); assert item('chess') and library.get_chat(cid); print('ok  a deleted objective leaves its chats')
finally: p.terminate(); p.wait(10)
