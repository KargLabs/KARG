"""The actual model of each AI: made-up Claude Code and Antigravity with a list, a built agent with its own model, the ranking's model, a task
given to an agent that reaches its limit. Run: python3 backend/test_models.py   No real program, account or model is used."""
import json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
T = tempfile.mkdtemp(); B = T + '/bins'; W = T + '/work'; os.makedirs(B); os.makedirs(W); PORT = '8972'; U = 'http://127.0.0.1:' + PORT; H = {'X-KARG-Token': 't', 'Content-Type': 'application/json'}
CLAUDE = r'''#!%s
import sys, json, os
a = sys.argv; p = lambda o: print(json.dumps(o), flush=True)
if 'auth' in a: print('{"loggedIn": true, "authMethod": "claude.ai"}'); sys.exit(0)
if '--input-format' in a:
    json.loads(sys.stdin.readline()); m = lambda v, r, n, **k: {'value': v, 'resolvedModel': r, 'displayName': n, 'description': '', **k}
    p({'type': 'control_response', 'response': {'response': {'models': [m('default', 'claude-opus-5-5', 'Default'), m('opus', 'claude-opus-5-5', 'Opus 5.5'), m('sonnet', 'claude-sonnet-5-5', 'Sonnet 5.5'), m('haiku', 'claude-haiku-5-5', 'Haiku 5.5')]}}}); sys.exit(0)
want = a[a.index('--model') + 1] if '--model' in a else 'none'; t = sys.stdin.read(); open(%r, 'a').write(json.dumps([want, t]) + '\n')
p({'type': 'system', 'subtype': 'init', 'session_id': 's1', 'model': {'haiku': 'claude-haiku-5-5', 'sonnet': 'claude-sonnet-5-5'}.get(want, 'claude-opus-5-5')})
if 'LIMIT' in t: p({'type': 'result', 'is_error': True, 'result': "You've hit your limit", 'session_id': 's1'}); sys.exit(0)
p({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Claude part.'}]}}); p({'type': 'result', 'is_error': False, 'session_id': 's1', 'usage': {}})
''' % (sys.executable, T + '/claude.log')
AGY = r'''#!%s
import json, sys
if 'login' in sys.argv: print('Signed in'); sys.exit(0)
def out(**m): print(json.dumps({'jsonrpc': '2.0', **m}), flush=True)
log = lambda x: open(%r, 'a').write(json.dumps(x) + '\n')
for line in sys.stdin:
    m = json.loads(line); k = m.get('method'); i = m.get('id')
    if k == 'initialize': out(id=i, result={'protocolVersion': 1})
    elif k == 'session/new': out(id=i, result={'sessionId': 's', 'configOptions': [{'id': 'model', 'category': 'model', 'currentValue': 'big', 'options': [{'value': 'big', 'name': 'Big'}, {'value': 'small', 'name': 'Small'}]}]})
    elif k == 'session/set_config_option': log(['set', m['params']['value']]); out(id=i, result={})
    elif k == 'session/prompt':
        log(['prompt', m['params']['prompt'][0]['text']])
        if 'AGYOUT' in m['params']['prompt'][0]['text']: out(id=i, error={'code': -32603, 'message': 'usage limit reached'}); continue
        out(method='session/update', params={'sessionId': 's', 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Agy part.'}}}); out(id=i, result={'stopReason': 'end_turn'})
''' % (sys.executable, T + '/agy.log')
for n, s in (('claude', CLAUDE), ('agy', AGY)): open(f'{B}/{n}', 'w').write(s); os.chmod(f'{B}/{n}', 0o755)
p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server.py'), '--port', PORT, '--token', 't', '--workspace', W, '--mock'], env={**os.environ, 'KERN_SUPPORT': T + '/sup', 'KARG_AGENT_BINS': B})
ev = []
def post(u, b):
    try: return json.load(urllib.request.urlopen(urllib.request.Request(U + u, json.dumps(b).encode(), H)))
    except urllib.error.HTTPError as e: return {'code': e.code, **json.loads(e.read())}
def get(u): return json.load(urllib.request.urlopen(urllib.request.Request(U + u, headers=H)))
def listen():
    for l in urllib.request.urlopen(U + '/api/events?token=t'):
        if l.startswith(b'data:'): ev.append(json.loads(l[5:]))
def until(f, n=40):
    end = time.time() + n
    while not f():
        assert time.time() < end, ('too long', [(e['type'], e.get('text') or e.get('delta')) for e in ev][-30:]); time.sleep(.1)
def send(t): ev.clear(); assert post('/api/send', {'text': t}).get('ok'); until(lambda: any(e['type'] == 'idle' for e in ev)); time.sleep(.3)
log = lambda n: [json.loads(l) for l in open(f'{T}/{n}.log')] if os.path.exists(f'{T}/{n}.log') else []
by = lambda: [e.get('by') for e in ev if e['type'] == 'done']
try:
    time.sleep(2); threading.Thread(target=listen, daemon=True).start(); until(lambda: any(e['type'] in ('ready', 'hello') for e in ev)); time.sleep(1.5)
    d = get('/api/cloud/models?id=agent:claude'); assert [m['name'] for m in d['models']] == ['Opus 5.5', 'Sonnet 5.5', 'Haiku 5.5'] and d['default'] == 'Opus 5.5' and d['middle'] == 'Sonnet 5.5', d; print('ok  the list comes from the program')
    for a in ('agent:claude', 'agent:antigravity'): post('/api/cloud/consent', {'id': a})
    save = lambda **k: post('/api/agents/save', {'role': 'part', **k})
    assert save(name='X', model='agent:claude', pick='gpt').get('code') == 400 and save(name='X', model='agent:claude', pick='--help').get('code') == 400; print('ok  a model it does not offer is refused')
    a = save(name='Quick', model='agent:claude', pick='haiku')['agent']; b = save(name='Plain', model='agent:claude')['agent']; assert a['pick_name'] == 'Haiku 5.5'
    until(lambda: post('/api/team', {'ids': [a['id'], b['id']]}).get('ok'))
    send('one'); assert [x[0] for x in log('claude')] == ['haiku', 'default'], log('claude')
    assert by() == ['Claude Code, Haiku 5.5', 'Claude Code, Opus 5.5'], by(); assert any('Quick is working, with Claude Code, Haiku 5.5' in str(e.get('text')) for e in ev), [e.get('text') for e in ev if e['type'] == 'switch']; print('ok  two agents on one AI, each with its own model:', by())
    post('/api/team', {'ids': []}); off = [x['id'] for x in get('/api/models')['cloud']['agents'] if x['id'] not in ('agent:claude', 'agent:antigravity')]
    assert post('/api/cloud/pick', {'picks': {'agent:antigravity': 'small', 'agent:claude': 'haiku'}}).get('ok'); assert post('/api/cloud/pick', {'picks': {'agent:claude': 'nope'}}).get('code') == 400
    assert post('/api/cloud/ranking', {'order': ['agent:claude', 'agent:antigravity'], 'off': off, 'backup': 'kern'}).get('ok'); post('/api/model', {'id': 'rank'}); time.sleep(2); post('/api/new', {}); time.sleep(1)
    n = len(log('claude')); send('two LIMIT'); assert log('claude')[n][0] == 'haiku' and log('agy')[0] == ['set', 'small'] and by()[-1] == 'Antigravity, Small', (log('agy'), by()); print('ok  the ranking uses the models picked for it')
    lim = get('/api/models')['cloud']['agents'][0]['until']; assert lim; assert post('/api/cloud/pick', {'picks': {'agent:claude': ''}}).get('ok') and not get('/api/models')['cloud']['agents'][0]['until']; print('ok  another model can be tried at once')
    n = len(log('agy')); t = post('/api/lib/task/save', {'name': 'T', 'prompt': 'long LIMIT thing', 'every': 'day', 'at': '03:00', 'model': 'team:' + a['id']})['task']
    ev.clear(); until(lambda: post('/api/lib/task/run', {'id': t['id']}).get('ok')); until(lambda: any(e['type'] == 'idle' for e in ev)); time.sleep(1); texts = ' '.join(str(e.get('text') or '') for e in ev)
    assert log('claude')[-1][0] == 'haiku' and 'You are Quick' in log('claude')[-1][1] and 'You are Quick' in log('agy')[-1][1] and 'in the role of Quick' in texts and 'It can go to Anthropic, Google' in texts, (texts, log('agy')[-1]); print('ok  a task given to an agent goes on down the ranking in its role')
    assert log('agy')[-1][1].count('You are Quick') == 1 and get('/api/models')['current'] == 'rank'
    ev.clear(); until(lambda: post('/api/new', {}).get('ok')); time.sleep(2); t2 = [e for e in ev if e['type'] == 'chat'][-1]; assert t2['team'] == {'ids': [], 'names': [], 'companies': []}, t2; print('ok  a new chat after a task does not keep the agent of the task')
    post('/api/cloud/pick', {'picks': {'agent:claude': 'opus'}}); post('/api/new', {}); time.sleep(1)
    def last(ids): post('/api/cloud/pick', {'picks': {'agent:antigravity': 'small' if get('/api/models')['cloud']['agents'][2]['pick'] == '' else ''}}); until(lambda: post('/api/team', {'ids': ids}).get('ok'))
    c = save(name='Agy', model='agent:antigravity')['agent']; assert get('/api/agents')['agents'][-1]['cloud'] == ['Google', 'Anthropic']
    last([c['id']]); send('AGYOUT please'); assert log('claude')[-1][0] == 'sonnet' and by()[-1] == 'Claude Code, Sonnet 5.5', (log('claude')[-1], by()); print('ok  the next company takes over on its middle model, not the biggest')
    n = len(log('agy')); send('again'); assert len(log('agy')) == n and by() == ['Claude Code, Sonnet 5.5']; print('ok  an AI that is out is not asked again before it is back')
    assert save(id=c['id'], name='Agy', model='agent:antigravity', backup='agent:antigravity').get('code') == 400 and save(id=c['id'], name='Agy', model='agent:antigravity', backup='agent:grok').get('code') == 400
    assert save(id=c['id'], name='Agy', model='agent:antigravity', backup='agent:claude', backup_pick='haiku')['agent']['backup_name'] == 'Haiku 5.5'
    last([c['id']]); send('AGYOUT please'); assert log('claude')[-1][0] == 'haiku', log('claude')[-1]; print('ok  a backup model the person picked is used')
    save(id=c['id'], name='Agy', model='agent:antigravity', backup='mac'); assert get('/api/agents')['agents'][-1]['cloud'] == ['Google']; n = len(log('claude'))
    last([c['id']]); send('AGYOUT please'); assert len(log('claude')) == n and by()[-1] == 'Preview model', by(); print('ok  with only this Mac as the backup, no other company gets the chat')
    post('/api/team', {'ids': []})
    post('/api/agents/remove', {'id': a['id']}); ev.clear(); until(lambda: post('/api/lib/task/run', {'id': t['id']}).get('ok')); until(lambda: any('is gone' in str(e.get('text')) for e in ev)); print('ok  a task whose agent was deleted says so and sends nothing')
finally: p.terminate(); p.wait(10)
