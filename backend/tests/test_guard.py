"""Loops and wrong-tool picks: the Iowa State Fair case (nine identical GitHub searches, no answer). Run before every install:
python3 tests/test_guard.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import guard as G
from guard import Guard
fails = []; n = 0
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)

Q = 'Research and give me some new competition ideas for the Iowa State Fair'
S = {'query': 'Iowa State Fair new competition ideas 2026'}

# 1. the screenshot: the same GitHub search again and again
g = Guard(); g.reset(Q)
name, args = g.steer('search_repositories', S, 'github')
check('github search for a world question becomes web_search', name == 'web_search' and args['query'] == S['query'])
check('first call runs', g.before(name, args) is None)
g.after(name, args, 'State Fair ideas\nhttps://x.example', True)
r = g.before(name, args)
check('identical second call is not run', r is not None and 'already ran' in r)
check('and the model is told to answer', 'Write your answer' in r and g.final)
check('not given up yet after one more try', g.before(name, args) is not None and not g.give_up)
g.before(name, args)
check('gives up after it keeps calling', g.give_up)
fb = g.fallback()
check('fallback starts "Here\'s what I found"', fb.startswith("Here's what I found") and 'State Fair ideas' in fb)

# 2. GitHub search stays GitHub when asked about GitHub
for q in ('find a github repo for a markdown parser', 'search the code for the login bug', 'is there an open-source library for pdf'):
    g = Guard(); g.reset(q)
    check('stays github: ' + q, g.steer('search_repositories', {'query': 'markdown parser'}, 'github')[0] == 'search_repositories')
g = Guard(); g.reset(Q)
check('other servers are left alone', g.steer('search_notes', {'query': 'x'}, 'notes')[0] == 'search_notes')
check('non-search github tools are left alone', g.steer('list_commits', {'owner': 'a'}, 'github')[0] == 'list_commits')

# 3. near-identical searches
g = Guard(); g.reset(Q)
g.after('web_search', {'query': 'Iowa State Fair new competition ideas 2026'}, 'r1', True)
check('reworded search is a repeat', g.before('web_search', {'query': 'Iowa State Fair competition ideas'}) is not None)
g = Guard(); g.reset(Q)
g.after('web_search', {'query': 'Iowa State Fair new competition ideas 2026'}, 'r1', True)
check('a different search runs', g.before('web_search', {'query': 'county fair pie contest rules'}) is None)

# 4. things that legitimately repeat
g = Guard(); g.reset('edit it')
g.after('read_file', {'path': 'a.txt'}, 'old', True)
g.after('edit_file', {'path': 'a.txt', 'old': 'x', 'new': 'y'}, 'ok', True)
check('read again after an edit is allowed', g.before('read_file', {'path': 'a.txt'}) is None)
g = Guard(); g.reset('browse')
for i in range(6):
    check('browser click repeat is allowed', g.before('browser_click', {'ref': 'next'}) is None)
    g.after('browser_click', {'ref': 'next'}, 'ok', True)
g = Guard(); g.reset('x')
g.after('run_command', {'command': 'ls'}, 'a', True)
check('running a command twice is allowed', g.before('run_command', {'command': 'ls'}) is None)

# 5. a failing call is tried once more, then stopped
g = Guard(); g.reset('x')
g.after('fetch', {'url': 'http://a.example'}, 'error: timeout', False)
check('one retry after a failure', g.before('fetch', {'url': 'http://a.example'}) is None)
g.after('fetch', {'url': 'http://a.example'}, 'error: timeout', False)
check('then stopped', g.before('fetch', {'url': 'http://a.example'}) is not None)

# 6. the cap, with a different search every time
g = Guard(); g.reset(Q); shown = 0; wrapped = False
for i in range(30):
    a = {'query': f'topic{i} alpha{i} beta{i}'}
    if g.before('web_search', a) is not None: break
    r = g.after('web_search', a, f'result {i}', True); shown += 1
    wrapped = wrapped or 'Write your answer' in r
check('the last allowed result carries "answer now"', wrapped)
check('then no more runs: capped at %d' % G.WRAP_AT, shown == G.WRAP_AT)

# 7. plain use is untouched
g = Guard(); g.reset('what is the weather')
check('first quick call runs', g.before('quick', {'q': 'weather denver'}) is None)
g.after('quick', {'q': 'weather denver'}, '61F', True)
check('then a search runs', g.before('web_search', {'query': 'denver forecast'}) is None)
check('nothing stopped', not g.final and not g.give_up)

# 8. through the real tool_step (fake registry), with the call text a looping model writes
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import agent
class Reg:
    strict = False
    class builtin: undo_id = None; undo_note = ''
    def __init__(s): s.ran = []
    def find(s, n): return {'server': 'github' if n.startswith('search_') else None}
    def fix_keys(s, n, a): return a
    def needs_approval(s, n, a): return False
    def goes(s, n, a): return False
    def call(s, n, a): s.ran.append((n, a)); return 'Iowa State Fair\nhttps://iowastatefair.example\nnew contests'
ev = []
b = agent.Base(ev.append, Reg(), '/dev/null'); b.guard.reset(Q)
outs = [b.tool_step('search_repositories', dict(S)) for _ in range(9)]
check('only one real search ran', len(b.reg.ran) == 1 and b.reg.ran[0][0] == 'web_search')
check('only one tool card shown', sum(1 for e in ev if e['type'] == 'tool') == 1)
check('the loop is cut off', b.guard.give_up)
b.turns = []; txt = b.give_up_text()
check('the person gets text', any(e['type'] == 'text' and 'Here' in e['delta'] for e in ev))
print(f'{n} checks, {len(fails)} failed'); sys.exit(1 if fails else 0)
