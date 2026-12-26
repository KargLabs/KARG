"""The three permission levels. python3 tests/test_permissions.py  (add --sandbox on a Mac: a command can't write KARG's settings)"""
import json, os, subprocess, sys, tempfile, threading, time, types, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); os.environ['HOME'] = T; S = os.path.join(T, 'Library', 'Application Support', 'KARG'); os.environ['KERN_SUPPORT'] = S; os.makedirs(S)
BACK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); sys.path.insert(0, BACK)
import agent, cloud, goal, library, permissions, phone, registry, safety
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
W = os.path.join(T, 'work'); os.makedirs(W); registry.CONFIG = os.path.join(S, 'tools.json'); registry.SUPPORT = S
have = os.path.exists(safety.SANDBOX)
reg = registry.Registry(W, lambda *a: None)
tool = lambda name, ro=False: {'name': name, 'annotations': {'readOnlyHint': ro}, 'inputSchema': {'properties': {'url': {}, 'text': {}, 'path': {}, 'command': {}}}}
reg.servers['browser'] = types.SimpleNamespace(tools=[tool(x) for x in ('browser_navigate', 'browser_click', 'browser_type', 'browser_file_upload', 'browser_evaluate', 'browser_run_code', 'browser_run_code_unsafe')], call=lambda n, a: 'ok ' + n)
reg.servers['x'] = types.SimpleNamespace(tools=[tool(x) for x in ('send_email', 'create_issue', 'execute_command', 'runShell', 'start_process', 'save_file', 'view_file', 'execute_sql')], call=lambda n, a: 'ok ' + n)
reg.cfg['servers'] = {'browser': {'command': 'npx', 'args': ['@playwright/mcp']}, 'x': {'command': 'x'}}
def asks(level, t, **a): reg.level = level; return reg.needs_approval(t, a)

# ---- what each level asks about ----
secret = {'url': 'https://x.example/?password=Tr0ub4dor'}
go = [('browser_navigate', {'url': 'https://a.example'}), ('browser_navigate', secret), ('browser_click', {'element': 'Send'}), ('browser_type', {'text': 'x' * 300, 'submit': 'true'}), ('browser_file_upload', {'paths': ['/a']}), ('browser_evaluate', {'function': '1'}),
      ('send_email', {'text': 'hi'}), ('create_issue', {'text': 'hi'}), ('execute_sql', {'text': 'select 1'}), ('save_file', {'path': T + '/Documents/a.txt'}), ('fetch_url', secret), ('web_search', {'query': 'password: Tr0ub4dor'}),
      ('write_file', {'path': T + '/Documents/a.txt', 'content': 'x'}), ('edit_file', {'path': '~/Desktop/b.md', 'old': 'a', 'new': 'b'}), ('write_file', {'path': '~/Library/Mobile Documents/n.txt', 'content': 'x'})]
stay = [('run', {'command': 'ls'}), ('run', {'command': 'curl https://x.example'}), ('execute_command', {'command': 'ls'}), ('runShell', {'text': 'ls'}), ('start_process', {'text': 'ls'}), ('browser_run_code', {'code': '1'}), ('browser_run_code_unsafe', {'code': '1'}),
        ('write_file', {'path': '~/.zshrc', 'content': 'x'}), ('write_file', {'path': '~/Library/LaunchAgents/a.plist', 'content': 'x'}), ('write_file', {'path': '~/LIBRARY/launchagents/a.plist', 'content': 'x'}), ('edit_file', {'path': S + '/settings.json', 'old': 'ask', 'new': 'full'}),
        ('write_file', {'path': T + '/other/.git/hooks/pre-commit', 'content': 'x'}), ('write_file', {'path': '/etc/hosts', 'content': 'x'}), ('save_file', {'path': S + '/settings.json'}), ('save_file', {'path': '~/.ssh/authorized_keys'})]
for t, a in go:
    check(f'Ask me first asks: {t} {a}', asks('ask', t, **a)); check(f'Hands-free goes: {t} {a}', not asks('free', t, **a))
for t, a in stay: check(f'Ask me first asks: {t}', asks('ask', t, **a)); check(f'Hands-free asks: {t} {a}', asks('free', t, **a))
for t, a in go + stay: check(f'Full access goes: {t}', not asks('full', t, **a))
os.symlink(S, W + '/link'); check('a link in the folder does not hide KARG\'s settings', asks('free', 'write_file', path='link/settings.json', content='x'))
for lv in permissions.LEVELS: check('reading never asks: ' + lv, not asks(lv, 'read_file', path='~/.ssh/id') and not asks(lv, 'list_dir', path='/'))
for t, a in (('write_file', {'path': 'a.txt', 'content': 'x'}),): check('files in the folder never ask', not any(asks(lv, t, **a) for lv in permissions.LEVELS))

for a in ({'text': 'hi'}, {'text': 'x' * 5000}, {'text': 'x', 'target': 'e3', 'replace': True, 'submit': True}):
    check('writing on a page asks at Ask me first, and only there', asks('ask', 'browser_type', **a) and not asks('free', 'browser_type', **a) and not asks('full', 'browser_type', **a))

# ---- Abliterated: its own rules at every level ----
was = {}
for lv in permissions.LEVELS:
    reg.level = lv; reg.set_strict(True); reg.cfg['strict_on'] = ['run', 'browser_click', 'send_email', 'write_file']; was[lv] = [reg.needs_approval(t, a) for t, a in go + stay]
check('Abliterated is the same at every level', was['ask'] == was['free'] == was['full'] and reg.needs_approval('run', {'command': 'ls'}) and reg.needs_approval('browser_click', {})); reg.set_strict(False)

# ---- a step from start to end ----
ev = []; b = agent.Base(ev.append, reg, '/dev/null'); b.workspace = W; ran = []
def fake(command): ran.append((command, reg.builtin.online)); return 'exit code 0'
reg.builtin.t_run = fake; kinds = lambda: [e['type'] for e in ev]
reg.level = 'full'; b.tool_step('run', {'command': 'curl https://a.example'}); check('Full access: runs, with the internet, no question', ran[-1] == ('curl https://a.example', True) and 'approval' not in kinds())
b.already = {'make x'}; b.tool_step('run', {'command': 'make x'}); check('Full access: no question after a hand-over', 'approval' not in kinds() and ran[-1][0] == 'make x')
reg.builtin.undo_id = None; r = b.tool_step('write_file', {'path': T + '/out.txt', 'content': 'hello'}); check('Undo is still offered at Full access', ev[-1].get('undo') and os.path.exists(T + '/out.txt'))
if ev[-1].get('undo'): reg.builtin.undo.restore(ev[-1]['undo'], False); check('and works', not os.path.exists(T + '/out.txt'))
def later(f): threading.Thread(target=lambda: (time.sleep(.5), f()), daemon=True).start()
def step(level, then, name='run', args=None):
    ev.clear(); ran.clear(); reg.level = level; later(then); return b.tool_step(name, args or {'command': f'echo {time.time()}'})
step('ask', lambda: setattr(reg, 'level', 'full')); check('raising the level answers the open question', 'approval' in kinds() and 'level_answer' in kinds() and ran and ran[0][1] and not b.approvals)
def half(): reg.level = 'free'; time.sleep(.8); check('Hands-free leaves a command open', bool(b.approvals)); b.approve(next(iter(b.approvals)), False)
check('and no still means no', 'denied' in step('ask', half) and not ran)
step('free', lambda: b.approve(next(iter(b.approvals)), True)); check('Hands-free: a command asks, and runs after a yes', 'approval' in kinds() and ran and ran[0][1])
step('free', lambda: b.approve(next(iter(b.approvals)), False), 'write_file', {'path': '~/.zshrc', 'content': 'x'}); a = next(e for e in ev if e['type'] == 'approval'); check('the card says why', 'counts as the terminal' in a['why'] and not a.get('once') and not os.path.exists(T + '/.zshrc'))

# ---- cloud AIs ----
c = cloud.ClaudeAgent.__new__(cloud.ClaudeAgent) if hasattr(cloud, 'ClaudeAgent') else cloud.AcpAgent.__new__(cloud.AcpAgent)
c.open = {}; c.emit = ev.append; c.reg = reg; c.workspace = W; c.already = set(); c.asking = threading.Lock(); c.stop = threading.Event(); c.info = {'label': 'Claude Code'}; c.log_path = '/dev/null'; asked = []
c._ask = lambda s, note: asked.append(s['name']) or False; c._log = lambda *a: None
def may(level, name, args): reg.level = level; k = f'k{time.time()}{name}'; ok = c.allow(k, name, args); s = c.open.pop(k); return ok, s
open(T + '/Notes.txt', 'w').write('one')
check('cloud, Ask me first: outside the folder asks', not may('ask', 'write_file', {'path': T + '/Notes.txt'})[0]); ok, s = may('free', 'write_file', {'path': T + '/Notes.txt'}); check('cloud, Hands-free: it goes, with a copy for Undo', ok and s['undo'])
check('cloud, Hands-free: web and reading go', may('free', 'fetch_url', {'url': 'https://a.example'})[0] and may('free', 'read_file', {'path': '/etc/hosts'})[0]); check('cloud, Hands-free: a command asks', not may('free', 'run', {'command': 'ls'})[0] and not may('free', 'mcp__x__shell', {})[0])
check('cloud, Full access: a command goes', may('full', 'run', {'command': 'ls'})[0]); check('cloud: KARG\'s own files stay closed at Full access', not may('full', 'read_file', {'path': S + '/settings.json'})[0])

# ---- what the settings say ----
sv = permissions.saved
check('a new install asks', sv({})['level'] == 'ask' and sv({'permission': 'root'})['level'] == 'ask' and sv({'permission': ['full']})['level'] == 'ask'); check('Full access needs the explanation', sv({'permission': 'full'})['level'] == 'ask' and sv({'permission': 'full', 'full_ok': 'x'})['level'] == 'full')
check('a phone has no request for it', not any('perm' in r or 'level' in r for r in phone.REQUESTS))

# ---- the real server ----
class Server:
    def __init__(s, port):
        s.u = f'http://127.0.0.1:{port}'; s.p = subprocess.Popen([sys.executable, os.path.join(BACK, 'server.py'), '--port', str(port), '--token', 't', '--workspace', W, '--mock'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try: s.state(); break
            except OSError: time.sleep(.1)
    def state(s):
        with urllib.request.urlopen(s.u + '/api/events?token=t', timeout=5) as r: return json.loads(r.readline()[5:])['state']
    def post(s, b, token='t', path='/api/permission'):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(s.u + path, json.dumps(b).encode(), {'X-KARG-Token': token}), timeout=10))
        except urllib.error.HTTPError as e: return e.code
    def end(s): s.p.terminate(); s.p.wait(10)
# ---- a chat shared with a friend ----
tid = next(e['id'] for e in reg.entries() if e['server'] == 'browser' and e['name'] == 'browser_click'); reg.set_shared(lambda: True)
check('a chat shared with a friend: commands ask at every level of the other chats', all(asks(l, 'run', command='touch x') for l in permissions.LEVELS))
check('... and nothing goes ahead because of it', not any(reg.goes(n, {}) for n in ('write_file', 'run', 'browser_click', 'execute_command')))
check('... and installed tools are not there at all', not reg.find(tid) and all(e['kind'] == 'builtin' for e in reg.entries()))
reg.set_shared(lambda: False)

P = 8973; s = Server(P)
try:
    check('starts on Ask me first', s.state()['permission'] == {'level': 'ask', 'known': False})
    check('no token, no change', s.post({'level': 'free'}, token='') == 403 and s.post({'level': 'free'}, token='dev') == 403 and s.state()['permission']['level'] == 'ask'); check('an unknown level is refused', s.post({'level': 'root'}) == 400 and s.post({}) == 400)
    check('Full access explains itself first', s.post({'level': 'full'}).get('explain') and s.state()['permission']['level'] == 'ask')
    check('Hands-free', s.post({'level': 'free'})['level'] == 'free')
    json.dump([{'id': 'o1', 'name': 'O', 'items': []}], open(library.SUPPORT + '/objectives.json', 'w'))
    q = lambda i, nm, a, strict=False: {'id': i, 'key': json.dumps([nm, a]), 'name': nm, 'why': '', 'preview': '', 'who': 'K', 'at': 1, 'answer': None, 'strict': strict}
    json.dump({'o1': {'goal': 'g', 'state': 'stopped', 'idle': 0, 'asks': [q('a', 'browser_click', {}), q('b', 'run', {'command': 'ls'}), q('c', 'run', {'command': 'ls -a'}, True)]}}, open(goal.FILE, 'w'))
    s.post({'level': 'free'}); an = lambda: {a['id']: a['answer'] for a in goal.load()['o1']['asks']}; one = an(); s.post({'level': 'full', 'understood': True}); two = an()
    check('a goal\'s questions the level covers are answered, an Abliterated one is not', one == {'a': 'yes', 'b': None, 'c': None} and two == {'a': 'yes', 'b': 'yes', 'c': None})
    s.post({'level': 'ask'}); json.dump([{'id': 'o1', 'name': 'O', 'items': [], 'output': 'c1', 'share': {'id': 'x', 'folder': '/tmp/x'}}], open(library.SUPPORT + '/objectives.json', 'w'))
    json.dump({'o1': {'goal': 'g', 'state': 'stopped', 'idle': 0, 'asks': [q('d', 'run', {'command': 'ls'}), q('e', 'browser_click', {})]}}, open(goal.FILE, 'w')); s.post({'level': 'full', 'understood': True})
    check('a goal shared with a friend: its questions stay open at Full access of the other chats', an() == {'d': None, 'e': None})
    check('written down', 'permission level' in open(S + '/actions.log').read())
finally: s.end()
s = Server(P + 1)
try: check('kept after a restart', s.state()['permission'] == {'level': 'full', 'known': True}); check('explained only once', s.post({'level': 'ask'})['level'] == 'ask' and s.post({'level': 'full'})['level'] == 'full')
finally: s.end()

if '--sandbox' in sys.argv and have:
    def sh(cmd): return subprocess.run(safety.offline(cmd), cwd=W, capture_output=True, text=True)
    before = open(S + '/settings.json').read(); q = lambda p: "'" + p + "'"
    for cmd in (f'echo x > {q(S + "/settings.json")}', f'echo x > {q(S + "/tools.json")}', f'rm {q(S + "/settings.json")}', f'mv {q(S)} {q(S + "2")}', f'echo x > /tmp/kp$$ && mv /tmp/kp$$ {q(S + "/settings.json")}'):
        sh(cmd); check('sandbox: ' + cmd[:20], os.path.isdir(S) and open(S + '/settings.json').read() == before)
    check('sandbox: ordinary files still work', sh('echo hi > ok.txt && cat ok.txt').stdout.strip() == 'hi')
print(f'{n - len(fails)}/{n} passed'); sys.exit(bool(fails))
