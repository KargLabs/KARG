"""Trace: the record each folder keeps, import links, states, older chats, and what a record from a stranger can't do.
python3 tests/test_trace.py"""
import json, os, sys, tempfile, time
T = os.path.realpath(tempfile.mkdtemp()); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support')
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..'))
import agent, library, model, registry, tools, trace
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
A, B = os.path.join(T, 'site'), os.path.join(T, 'reports'); D = os.path.join(T, 'KARG'); os.makedirs(A); os.makedirs(B)
def chat(folder, title, old=False):
    c = library.new_chat(title, None, folder)
    if old: c.pop('trace')
    library.save_chat(c); return c
k = [1_790_000_000_000]
def step(c, folder, name, args, save=True):
    """one real tool step, the way agent.py and server.py do it"""
    b = tools.Tools(folder, lambda *a: None); b.online = True; k[0] += 1000; i = f'c{k[0]}'; r = b.call(name, args)
    ev = {'type': 'tool_result', 'id': i, 'ok': not r.startswith('error'), 'text': r[:1500]}; tl = {'type': 'tool', 'id': i, 'name': name, 'args': args}
    if ev['ok'] and name in ('write_file', 'edit_file'): ev['file'] = os.path.normpath(os.path.join(folder, args['path']))
    if b.undo_id: ev['undo'] = b.undo_id
    if save: trace.record(c['id'], folder, tl, ev, b.undo, k[0] / 1000)
    c['history'] += [tl, ev]; library.save_chat(c); return b, ev
U = tools.Tools(A, lambda *a: None).undo
def g(): return trace.graph(D, U)
def one(name): return next((f for f in g()['files'] if f['name'] == name), None)

c1 = chat(A, 'Build the site'); step(c1, A, 'read_file', {'path': 'nothing'}); step(c1, A, 'list_dir', {})
check('steps that only read leave no record', not os.path.exists(os.path.join(A, '.karg')))
step(c1, A, 'write_file', {'path': 'src/util.js', 'content': 'export const a = 1\n'})
step(c1, A, 'write_file', {'path': 'src/index.js', 'content': "import { a } from './util'\nimport React from 'react'\nconsole.log(a)\n"})
step(c1, A, 'write_file', {'path': 'index.html', 'content': '<link rel="stylesheet" href="style.css"><script src="src/index.js"></script>'})
G = g(); names = [f['name'] for f in G['files']]; links = {(names[a], names[b]) for a, b in G['links']}
check('files hang on their chat', all(f['chats'] == [c1['id']] and f['state'] == 'clean' for f in G['files']) and len(names) == 3)
check('imports are linked, packages are not', links == {('index.js', 'util.js'), ('index.html', 'index.js')})
check('the record stays out of the repository', open(os.path.join(A, '.karg', '.gitignore')).read() == '*\n')
b, ev = step(c1, A, 'edit_file', {'path': 'src/util.js', 'old': 'a = 1', 'new': 'a = 2'})
d = trace.detail(os.path.join(A, 'src/util.js'), D, U)
check('the panel shows the last change', '-export const a = 1' in d['diff'] and '+export const a = 2' in d['diff'] and d['steps'][0]['say'] == 'Updated util.js' and d['steps'][0]['step'] == ev['id'])
check('a new file shows its text', trace.detail(os.path.join(A, 'index.html'), D, U)['text'].startswith('<link'))
time.sleep(.01); open(os.path.join(A, 'src/util.js'), 'a').write('// by hand\n'); check('changed outside KARG', one('util.js')['state'] == 'modified')
step(c1, A, 'edit_file', {'path': 'src/index.js', 'old': 'not in there', 'new': 'x'}); check('a step that failed', one('index.js')['state'] == 'error' and g()['chats'][0]['state'] == 'error')
step(c1, A, 'edit_file', {'path': 'src/index.js', 'old': 'console', 'new': 'window.console'}); check('and the next good one', one('index.js')['state'] == 'clean' and g()['chats'][0]['state'] == 'clean')
res = U.restore(ev['undo'], True); trace.undone(c1['id'], A, res['files'], k[0] / 1000 + 1); check('undo', one('util.js')['state'] == 'clean' and trace.detail(os.path.join(A, 'src/util.js'), D, U)['diff'] is None)
os.remove(os.path.join(A, 'index.html')); check('a file that vanished', one('index.html')['state'] == 'error' and one('index.html')['words'].startswith('Missing'))

step(c1, A, 'run', {'command': 'printf "%PDF-1.4" > report.pdf; mkdir -p lib node_modules; echo x > lib/a.txt; echo x > node_modules/z.js; rm src/util.js'})
check('files a command made, PDFs too', one('report.pdf')['state'] == 'clean' and one('a.txt') and not one('z.js')); check('and deleted', one('util.js')['state'] == 'removed')
step(c1, A, 'run', {'command': 'exit 3'}); check('a command that failed', g()['chats'][0]['state'] == 'error'); step(c1, A, 'run', {'command': 'true'}); check('then one that worked', g()['chats'][0]['state'] == 'clean')

check('two folders with nothing shared have no bright line', chat(B, 'Numbers') and g()['ties'] == [])
c2 = library.get_chat(next(c['id'] for c in library.list_chats() if c['title'] == 'Numbers'))
step(c2, B, 'write_file', {'path': os.path.join(A, 'from-b.md'), 'content': 'see [notes](notes.md)'}); G = g(); f = next(f for f in G['files'] if f['name'] == 'from-b.md')
check('a chat that changes a file in another folder ties them', len(G['ties']) == 1 and G['folders'][f['folder']]['path'] == A and f['chats'] == [c2['id']])
step(c2, B, 'write_file', {'path': os.path.join(T, 'loose.txt'), 'content': 'x'}); f = one('loose.txt')
check('a file outside every folder is named, not opened', f['words'] == 'Outside your folders' and not trace.allowed(os.path.join(T, 'loose.txt'), D, U) and trace.detail(os.path.join(T, 'loose.txt'), D, U)['exists'] is False)

E_ = os.path.join(T, 'older'); os.makedirs(E_); c3 = chat(E_, 'From before', old=True); c3['history'].append({'type': 'user', 'text': 'write my notes'})
step(c3, E_, 'write_file', {'path': 'notes.md', 'content': 'hi'}, save=False); step(c3, E_, 'run', {'command': 'false'}, save=False)
check('an older chat brings its files along', one('notes.md')['state'] == 'clean' and one('notes.md')['chats'] == [c3['id']])
size = os.path.getsize(os.path.join(E_, '.karg/trace.jsonl')); trace._checked.clear(); g(); check('only once', os.path.getsize(os.path.join(E_, '.karg/trace.jsonl')) == size)
check('what the person had asked', trace.detail(os.path.join(E_, 'notes.md'), D, U)['asked'] == 'write my notes')
none = chat('', 'No folder', old=True); G = g(); check('a chat without a folder is in the default one', next(G['folders'][c['folder']]['path'] for c in G['chats'] if c['title'] == 'No folder') == D and not os.path.exists(D))
keep = chat(A, 'Another one here'); library.delete_chat(c1['id']); f = one('report.pdf'); check('files stay when their chat is deleted', f and f['chats'] == [])
library.delete_chat(keep['id']); check('a folder with no chats left leaves the map', one('report.pdf') is None and not trace.allowed(os.path.join(A, 'report.pdf'), D, U) and os.path.exists(os.path.join(A, 'report.pdf')))

# links made by hand
notes = 'f:' + os.path.join(E_, 'notes.md'); H = lambda: sorted(map(tuple, g()['hand'])); C = lambda a, b, on=True: trace.connect(a, b, on, D, U, 1)
check('a link by hand, between any two kinds', C(notes, 'c:' + c2['id']) is None and C('d:' + B, 'd:' + E_) is None and C('d:' + B, notes) is None and len(H()) == 3)
check('the same one twice, either way round, is one', C('c:' + c2['id'], notes) is None and len(H()) == 3)
check('not to itself or to something unknown', C(notes, notes) and C(notes, 'f:/etc/hosts') and C(notes, 'x') and C(None, notes) and C('c:../x', notes) and len(H()) == 3)
tag = g()['tag']; trace._shorten(E_, 1); check('they outlive a shortened record', len(H()) == 3); check('removing one', C(notes, 'c:' + c2['id'], False) is None and len(H()) == 2 and g()['tag'] != tag)
m = trace.MAX_FILES; trace.MAX_FILES = 1; check('a linked file is always drawn', one('notes.md') is not None); trace.MAX_FILES = m
library.delete_chat(c3['id']); check('a link whose end is gone is not drawn, and does no harm', H() == [] and len(trace._hand()) == 2)

# a record someone else wrote, inside a project that was downloaded
S = os.path.join(T, 'stranger'); os.makedirs(os.path.join(S, '.karg')); secret = os.path.join(T, 'secret.txt'); open(secret, 'w').write('key'); os.symlink(secret, os.path.join(S, 'link.txt')); cs = chat(S, 'Look at this')
bad = [{'k': 'made', 'c': cs['id'], 't': 1, 'p': p} for p in ('../secret.txt', secret, 'link.txt', '../support/settings.json')] + [{'k': 'made', 'c': 'x', 't': 'soon', 'p': 'a'}, {'k': 'made'}, [], {'k': 'edit', 'c': cs['id'], 't': 2, 'p': 'ok.txt', 'u': '../../x', 's': 5}, {'k': 'edit', 'c': cs['id'], 't': 2, 'p': 'ok.txt', 'u': '../../x'}]
open(os.path.join(S, '.karg/trace.jsonl'), 'w').write('not json\n' + '\n'.join(map(json.dumps, bad))); open(os.path.join(S, 'ok.txt'), 'w').write('fine'); g()
check('it can not open files elsewhere', not any(trace.allowed(p, D, U) for p in (secret, os.path.join(S, 'link.txt'), os.path.join(S, '../secret.txt'), os.path.join(T, 'support/settings.json'))) and trace.detail(os.path.join(S, 'ok.txt'), D, U)['diff'] is None)
W = os.path.join(T, 'linked'); os.makedirs(W); os.symlink(T, os.path.join(W, '.karg')); step(chat(W, 'Linked'), W, 'write_file', {'path': 'a.txt', 'content': 'a'}); check('or send the record elsewhere', not os.path.exists(os.path.join(T, 'trace.jsonl')))

L = os.path.join(T, 'long'); os.makedirs(L); cl = chat(L, 'Long'); trace._append(L, [{'k': 'edit', 'c': cl['id'], 't': i, 'p': f'f{i % 50}.txt', 'n': f'c{i:013d}', 's': [1, 1]} for i in range(6000)])
before = os.path.getsize(os.path.join(L, '.karg/trace.jsonl')); evs = trace.read(L); after = os.path.getsize(os.path.join(L, '.karg/trace.jsonl'))
check('a long record is shortened, every file kept', before > trace.MAX_LOG > after and len({x['p'] for x in evs}) == 50 and max(x['t'] for x in evs) == 5999)
check('imports in other languages', trace.targets('pkg/a.py', '.b') == ['pkg/b.py', 'pkg/b/__init__.py'] and 'pkg/b.py' in trace.targets('main.py', 'pkg.b') and trace.targets('a/b.css', '../c.css')[0] == 'c.css' and trace.targets('a.js', '../x') == [])
t = time.time(); [g() for _ in range(10)]; print(f'one look: {(time.time() - t) * 100:.1f} ms')

# one startup state for every folder, and only the newest few kept
SUP = os.path.join(T, 'support'); registry.CONFIG = os.path.join(SUP, 'tools.json'); registry.SUPPORT = SUP; reg = registry.Registry(A, lambda *a: None); saves = []
class M(model.MockModel):
    max_ctx = 100000
    def save_state(s, p): saves.append(p); open(p, 'w').write('x'); return True
os.makedirs(os.path.join(SUP, 'state')); [open(os.path.join(SUP, 'state', f'{i:016x}.qstate'), 'w').close() for i in range(9)]
a = agent.Agent(M(), lambda e: None, A, os.path.join(SUP, 'log'), reg); a.set_workspace(B); a.set_workspace(E_); left = [f for f in os.listdir(os.path.join(SUP, 'state')) if f.endswith('.qstate')]
check('folders share one startup state; old ones are cleared', len(saves) == 1 and len(left) == 4 and os.path.basename(saves[0]) in left)
a.send('hello'); check('the model is told the folder with the first message', f'Workspace: {E_})' in a.turns[0][1] and reg.builtin.workspace == E_)
a.open_chat({'turns': [['user', 'old question'], ['assistant', 'ok']]}, '/none', ''); check('and in a chat from before', a.turns[0][1].startswith(f'(Workspace: {E_})'))
print(f'{n - len(fails)}/{n} passed'); sys.exit(bool(fails))
