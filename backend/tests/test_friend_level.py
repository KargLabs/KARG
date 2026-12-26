"""The permission level of an objective shared with a friend: its own, for this Mac only. No network, no model. Run: python3 backend/tests/test_friend_level.py"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
BACK = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, BACK)
T = os.path.realpath(tempfile.mkdtemp()); S = T + '/support'; W = T + '/work'; os.environ['KERN_SUPPORT'] = S; os.environ['HOME'] = T; os.makedirs(S); os.makedirs(W)      # HOME too: registry.py and license.py look there, and this must not see the person's own KARG
import agent, arena, cloud, friends, goal, registry
good = [0, 0]
def check(what, ok): good[0] += bool(ok); good[1] += 1; print(('ok  ' if ok else 'BAD ') + what)

# ---- one shared objective, one of the person's own ----
o = arena.save({'name': 'A game'}); own = arena.save({'name': 'Mine'}); may = lambda a: True
cid = arena.share(o['id'], 'share1', T + '/shared', may); at = [cid]; os.makedirs(T + '/shared', exist_ok=True)
reg = registry.Registry(T + '/shared', lambda *a: None, lambda e: None); reg.set_shared(lambda: friends.locked(at[0]), lambda: friends.level(at[0]))
asks = lambda t, **a: reg.needs_approval(t, a)
reg.level = 'full'; check('a new share asks, although the other chats have Full access', friends.level(cid) == 'ask' and asks('run', command='ls'))
arena.share_level(o['id'], 'free'); check('Hands-free there: the web goes, a command asks', not asks('fetch_url', url='https://a.example') and asks('run', command='ls'))
arena.share_level(o['id'], 'full'); reg.level = 'ask'; check('Full access there: a command goes', not asks('run', command='ls'))
at[0] = 'another chat'; check('and nowhere else', asks('run', command='ls') and friends.level('another chat') == 'ask'); at[0] = cid
check('installed tools, skills and pictures stay off', not [e for e in reg.entries() if e['kind'] != 'builtin' or e['id'] in ('use_tools', 'use_skill', 'make_picture')])
def out(p):
    try: reg.builtin.path(p); return False
    except Exception: return True
check('file tools still keep to the shared folder', reg.builtin.locked and out(T + '/work/x.txt') and out('~/.zshrc') and not out('x.txt'))
reg.set_strict(True); reg.cfg['strict_on'] = ['run']; check('an Abliterated model still asks', asks('run', command='ls')); reg.set_strict(False)
try: arena.share_level(own['id'], 'full'); bad = False
except ValueError: bad = True
check('an objective that is not shared has no such level', bad)

# ---- steps ----
ev = []; b = agent.Base(ev.append, reg, '/dev/null'); b.workspace = T + '/shared'; ran = []; reg.builtin.t_run = lambda command: ran.append(command) or 'exit code 0'
b.tool_step('run', {'command': 'make a'}); check('Full access: it runs without a question', ran == ['make a'] and 'approval' not in [e['type'] for e in ev])
arena.share_level(o['id'], 'ask'); ev.clear(); threading.Thread(target=lambda: (time.sleep(.6), arena.share_level(o['id'], 'full')), daemon=True).start()
b.tool_step('run', {'command': 'make b'}); check('raising the level answers the open question', ran[-1] == 'make b' and [e['type'] for e in ev if e['type'] in ('approval', 'level_answer')] == ['approval', 'level_answer'])
c = cloud.ClaudeAgent.__new__(cloud.ClaudeAgent) if hasattr(cloud, 'ClaudeAgent') else cloud.AcpAgent.__new__(cloud.AcpAgent)
c.open = {}; c.emit = ev.append; c.reg = reg; c.workspace = T + '/shared'; c.already = set(); c.asking = threading.Lock(); c.stop = threading.Event(); c.info = {'label': 'Claude Code'}; c.log_path = '/dev/null'; c._ask = lambda s, note: False; c._log = lambda *a: None
def step(level, name, **a): arena.share_level(o['id'], level); k = f'k{time.time()}'; r = c.allow(k, name, a); c.open.pop(k); return r
check('cloud: a command asks, asks, goes', [step(l, 'run', command='ls') for l in ('ask', 'free', 'full')] == [False, False, True])
check('cloud, Full access: a file outside the folder and KARG\'s own files stay closed', not step('full', 'read_file', path=T + '/work/x') and not step('full', 'write_file', path=S + '/arena.json'))

# ---- a friend has no way to it ----
check('no message from a friend is about it', not any('level' in k or 'perm' in k for v in friends.TAKES.values() for k in v))
arena.share_level(o['id'], 'full'); arena.share(o['id'], 'share2', T + '/shared2', may); check('sharing again starts on Ask me first', friends.level(next(x for x in arena.load() if x['id'] == o['id'])['output']) == 'ask')

# ---- the real server ----
port = 8961; p = subprocess.Popen([sys.executable, os.path.join(BACK, 'server.py'), '--port', str(port), '--token', 't', '--workspace', W, '--mock'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def call(path, d=None, token='t'):
    r = urllib.request.Request(f'http://127.0.0.1:{port}{path}', json.dumps(d).encode() if d is not None else None, {'Content-Type': 'application/json', 'X-KARG-Token': token})
    try: return json.load(urllib.request.urlopen(r, timeout=5))
    except urllib.error.HTTPError as e: return {'status': e.code, **(json.loads(e.read() or b'{}'))}
try:
    for _ in range(100):
        try: call('/api/friends'); break
        except OSError: time.sleep(.1)
    cid = next(x for x in arena.load() if x['id'] == o['id'])['output']; now = lambda: call('/api/friends')['levels'][cid]['level']; say = lambda **k: call('/api/permission', {'friend': o['id'], **k})
    check('it needs the window\'s token', call('/api/permission', {'friend': o['id'], 'level': 'free'}, 'x').get('status') == 403 and now() == 'ask')
    check('Full access is explained first, also when it was explained for the other chats', call('/api/permission', {'level': 'full', 'understood': True})['level'] == 'full' and say(level='full').get('explain') and now() == 'ask')
    check('then it is on, for this objective', say(level='full', understood=True)['level'] == 'full' and now() == 'full' and call('/api/friends')['full_known'])
    check('lowering the other chats leaves it, and the other way round', call('/api/permission', {'level': 'ask'})['level'] == 'ask' and now() == 'full' and say(level='free')['level'] == 'free' and call('/api/permission', {'level': 'root'}).get('status') == 400 and json.load(open(S + '/settings.json'))['permission'] == 'ask')
    json.dump({o['id']: {'goal': 'g', 'state': 'stopped', 'idle': 0, 'asks': [{'id': i, 'key': json.dumps(['run', {'command': 'ls ' + i}]), 'name': 'run', 'why': '', 'preview': '', 'who': 'K', 'at': 1, 'answer': None, 'strict': i == 'c'} for i in 'bc']}}, open(goal.FILE, 'w')); an = lambda: [a['answer'] for a in goal.load()[o['id']]['asks']]
    say(level='free'); one = an(); say(level='full'); check('a shared goal\'s open questions follow it, an Abliterated one stays', one == [None, None] and an() == ['yes', None])
    check('odd ones are refused', say(level='root').get('status') == 400 and call('/api/permission', {'friend': own['id'], 'level': 'full', 'understood': True}).get('status') == 400)
finally: p.terminate(); p.wait()
print(f'{good[0]}/{good[1]} passed'); sys.exit(good[0] != good[1])
