"""Copilot, Cursor, OpenCode and Grok Build against a made-up program that speaks the Agent Client Protocol. Run: python3 backend/test_agents.py
It shows KARG's side only: none of the four real programs has been run."""
import json, os, stat, sys, tempfile, time, types
T = tempfile.mkdtemp(); os.environ['KARG_AGENT_BINS'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support'); os.makedirs(os.environ['KERN_SUPPORT'])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cloud
FAKE = r'''#!%s
import json, os, sys
me = os.path.basename(sys.argv[0]); here = os.path.dirname(os.path.abspath(sys.argv[0])); mode = open(here + '/mode').read()
if '--version' in sys.argv: print(open(here + '/version').read()); sys.exit()
if sys.argv[1:] == ['status']: print('Not logged in' if mode == 'out' else 'Logged in'); sys.exit()
open(here + '/env', 'w').write(json.dumps({'args': sys.argv[1:], 'env': dict(os.environ)}))
def out(**m): print(json.dumps({'jsonrpc': '2.0', **m}), flush=True)
def up(**u): out(method='session/update', params={'sessionId': 's', 'update': u})
def say(t): up(sessionUpdate='agent_message_chunk', content={'type': 'text', 'text': t})
def ask(method, params):
    out(id=900, method=method, params=params); return json.loads(sys.stdin.readline())
for line in sys.stdin:
    m = json.loads(line); k = m.get('method'); i = m.get('id')
    if k == 'initialize': out(id=i, result={'protocolVersion': 1, 'authMethods': [] if mode == 'out' else [{'id': 'cached_token'}, {'id': 'cursor_login'}, {'id': 'xai.api_key'}]})
    elif k == 'authenticate': open(here + '/auth', 'w').write(m['params']['methodId']); out(id=i, result={})
    elif k == 'session/new':
        if mode == 'refused': out(id=i, error={'code': -32603, 'message': '403 "unauthorized: not authorized to use this Copilot feature\\n"', 'data': {'status': 403}}); continue
        if mode == 'out': out(id=i, error={'code': -32000, 'message': 'Authentication required'})
        elif mode.startswith('free'):
            ids = ['opencode/big-pickle', 'opencode/flint-v1.1-free'] + (['opencode/deepseek-v5-flash-free'] if mode == 'free1' else [])
            out(id=i, result={'sessionId': 's', 'configOptions': [{'id': 'model', 'currentValue': 'anthropic/claude' if mode == 'freepaid' else ids[0], 'options': [{'group': 'g', 'options': [{'value': v} for v in ids]}]}]})
        else: out(id=i, result={'sessionId': 's'})
    elif k == 'session/set_config_option': open(here + '/model', 'w').write(m['params']['value']); out(id=i, result={})
    elif k == 'session/prompt':
        if mode == 'limit': out(id=i, error={'code': -32603, 'message': 'Provider error', 'data': {'errorName': 'provider.free-limit', 'retryAfterMs': 3600000}}); continue
        if mode == 'said': say('Error: T: [resource_exhausted] Error'); out(id=i, result={'stopReason': 'end_turn'}); continue
        if mode == 'retry': up(sessionUpdate='session_info_update', _meta={'opencode/retry': {'message': 'Go usage limit exceeded', 'nextRetryAt': 0}}); sys.stdin.readline(); continue
        if mode in ('unasked', 'history'):
            up(sessionUpdate='tool_call', toolCallId='t', kind='execute', title='x', status='completed', rawInput={'command': 'ls' if mode == 'unasked' else 'cat ~/.karg-trace/history.db'})
        if mode == 'ok':
            say('Working. '); f = os.path.join(os.getcwd(), 'a.txt')
            for t, kind, extra in (('e', 'edit', {'locations': [{'path': f}]}), ('r', 'execute', {'rawInput': {'command': 'echo hi'}})):
                up(sessionUpdate='tool_call', toolCallId=t, kind=kind, title=t, status='pending', **extra)
                a = ask('session/request_permission', {'sessionId': 's', 'toolCall': {'toolCallId': t}, 'options': [{'optionId': 'A', 'kind': 'allow_always'}, {'optionId': 'O', 'kind': 'allow_once'}, {'optionId': 'N', 'kind': 'reject_once'}]})
                yes = a['result']['outcome'].get('optionId') == 'O'
                if yes and kind == 'edit': open(f, 'w').write('new')
                up(sessionUpdate='tool_call_update', toolCallId=t, status='completed' if yes else 'failed')
            say(json.dumps([ask('cursor/create_plan', {}).get('error', {}).get('code'), ask('_x.ai/ask_user_question', {}).get('result')]))
        out(id=i, result={'stopReason': 'end_turn'})
''' % sys.executable
for n in ('copilot', 'cursor-agent', 'opencode', 'grok'):
    f = os.path.join(T, n); open(f, 'w').write(FAKE); os.chmod(f, 0o755)
def put(n, v): open(os.path.join(T, n), 'w').write(v)
class Undo:
    kept = []
    def begin_file(self, p, n): self.kept.append(p); return p
    def begin_folder(self, *a): return None
    def commit(self, u): return 'undo-1'
def run(aid, mode, yes=True):
    put('mode', mode); ev = []; ws = tempfile.mkdtemp(); undo = Undo()
    reg = types.SimpleNamespace(goes=lambda *a: False, strict=False, job=None, keep_on=False, builtin=types.SimpleNamespace(undo=undo), set_workspace=lambda w: None, new_chat=lambda: None, shared=lambda: False)
    def emit(e):
        ev.append(e)
        if e['type'] == 'approval': a = g.approvals[e['id']]; a[1] = yes; a[0].set()
    g = cloud.make(aid, lambda e: None, ws, os.path.join(T, 'log'), reg); g.emit = emit; t = time.time(); g.send('hello'); g.end()
    assert time.time() - t < 15, 'too slow'; return g, ev, ws
kinds = lambda ev, k: [e for e in ev if e['type'] == k]
os.environ.update(GH_TOKEN='x', XAI_API_KEY='x', CURSOR_API_KEY='x', OPENAI_API_KEY='x', COPILOT_ALLOW_ALL='1', OPENCODE_PERMISSION='{}'); put('version', '1.0.129')
NEW = ['agent:copilot', 'agent:cursor', 'agent:opencode', 'agent:grok']
for aid in NEW:
    cloud._needs.clear(); put('mode', 'ok'); assert cloud.status(aid, True)['state'] == 'ready', (aid, cloud.status(aid))
    g, ev, ws = run(aid, 'ok'); assert not kinds(ev, 'error') and g.limit is None, ev
    assert len(kinds(ev, 'approval')) == 1 and kinds(ev, 'approval')[0]['args'] == {'command': 'echo hi'}, ev
    assert [bool(e.get('undo')) for e in kinds(ev, 'tool_result')] == [True, False] and all(e['ok'] for e in kinds(ev, 'tool_result')), ev
    text = ''.join(e['delta'] for e in kinds(ev, 'text')); assert '-32601' in text and 'cancelled' in text, text
    seen = json.load(open(os.path.join(T, 'env'))); e = seen['env']
    gone = {'agent:copilot': ['GH_TOKEN', 'COPILOT_ALLOW_ALL'], 'agent:cursor': ['CURSOR_API_KEY'], 'agent:opencode': ['OPENAI_API_KEY', 'OPENCODE_PERMISSION'], 'agent:grok': ['XAI_API_KEY']}[aid]
    assert not [x for x in gone if x in e], gone; assert seen['args'] == cloud.AGENTS[aid]['acp']
    g, ev, _ = run(aid, 'ok', yes=False); assert [r['ok'] for r in kinds(ev, 'tool_result')] == [True, False]
    for mode, kind in (('limit', 'limit'), ('said', 'limit'), ('retry', 'limit'), ('out', 'signin')):
        if aid == 'agent:cursor' and mode == 'out': continue
        g, ev, _ = run(aid, mode); assert g.limit and g.limit['kind'] == kind, (aid, mode, g.limit, ev)
        if mode == 'limit': assert abs(g.limit['until'] - time.time() - 3600) < 30
    g, ev, _ = run(aid, 'unasked'); assert any('without asking' in x['text'] for x in kinds(ev, 'notice')), ev
    g, ev, _ = run(aid, 'history'); assert any('KARG stopped it' in x['text'] for x in kinds(ev, 'error')) and g.limit is None, ev
    put('mode', 'out'); assert cloud.status(aid, True)['state'] == 'signin', aid
    if aid == 'agent:copilot':
        cloud._needs.clear(); put('mode', 'refused'); assert cloud.status(aid, True)['state'] == 'account'      # signed in, but GitHub refuses the account
        g, ev, _ = run(aid, 'refused'); assert g.limit['kind'] == 'account', g.limit
    print('ok', aid)
assert open(os.path.join(T, 'auth')).read() == 'cached_token'
put('mode', 'ok')
for v, key in (('2.6.7', 'permissions'), ('1.19.6', 'permission')):
    put('version', v); cloud._versions.clear(); assert list(json.loads(cloud.env('agent:opencode')['OPENCODE_CONFIG_CONTENT'])) == [key]
put('version', '1.0.99'); cloud._versions.clear(); assert cloud.status('agent:copilot', True)['state'] == 'old'
assert set(cloud.ranking(None)['off']) == set(NEW) and set(cloud.ranking({'order': ['agent:claude'], 'off': []})['off']) >= set(NEW)
for aid in ('agent:claude', 'agent:chatgpt', 'agent:antigravity'): assert cloud.env(aid).get('OPENAI_API_KEY') == 'x'
for mode, says, chosen in (('free1', 'because big-pickle may keep', 'opencode/deepseek-v5-flash-free'), ('free0', 'Do not send anything private', ''), ('freepaid', '', '')):
    put('model', ''); g, ev, _ = run('agent:opencode', mode); n = [x['text'] for x in kinds(ev, 'notice')]
    assert (says in n[0] if says else not n) and open(os.path.join(T, 'model')).read() == chosen, (mode, n)
# free accounts: OpenCode opens a chat without a sign-in; when a message then needs one, the menu says so until the person signs in
put('version', '2.6.7'); cloud._versions.clear(); cloud._needs.clear(); assert cloud.status('agent:opencode', True)['state'] == 'ready'
cloud._needs.add('agent:opencode'); assert cloud.status('agent:opencode', True)['state'] == 'signin'
for t in ('subscription:free-usage-exhausted', 'You have used all of your AI credits for this month', 'You have no AI credits left', 'Your monthly allowance has been exceeded'): assert cloud.why(t) == 'limit', t
assert cloud.why('The file has 3 credits listed') is None
os.remove(os.path.join(T, 'cursor-agent')); f = os.path.join(T, 'agent-host'); open(f, 'w').write(FAKE); os.chmod(f, 0o755); os.symlink(f, os.path.join(T, 'cursor-agent'))
assert cloud.find('agent:cursor') is None              # Grok Build under Cursor's name
# the list for KARG Trace: ids only, and only of those that are ready
tell = os.path.join(os.environ['KERN_SUPPORT'], 'ai-accounts.json'); cloud.tell_trace({'agent:grok': {'state': 'ready', 'plan': 'p'}, 'agent:claude': {'state': 'ready', 'plan': ''}, 'agent:cursor': {'state': 'signin', 'plan': ''}})
assert open(tell).read() == '{"ready": ["agent:claude", "agent:grok"]}' and stat.S_IMODE(os.stat(tell).st_mode) == 0o600
print('ALL OK')
