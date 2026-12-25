"""With Web search off, KARG never searches by itself, on any model. python3 tests/test_web_switch.py"""
import os, sys, tempfile
T = tempfile.mkdtemp(); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.argv = ['server.py', '--mock', '--workspace', T]
import fastread, quick, registry, server
from model import MockModel
registry.CONFIG = os.path.join(T, 'support', 'tools.json'); registry.SUPPORT = os.path.join(T, 'support')
went = []
fastread.web = lambda *a, **k: went.append('web') or 'result'
quick._get = lambda url, **k: went.append(url) or {}
real = fastread.ahead; fastread.ahead = lambda t: went.append('ahead') or 'found: '
r = registry.Registry(T, lambda *a: None); server.reg = r
import agent
server.agent = agent.Agent(MockModel(), lambda e: None, T, os.path.join(T, 'log'), r)
bad = 0
def check(label, ok):
    global bad
    if not ok: bad += 1; print('FAIL', label)
def say(t):
    went.clear(); item = {'text': t, 'images': [], 'id': 1}; server.prepare(item); return list(went)
MSG = 'price of a Mac mini, latest'
for strict in (False, True):
    r.set_strict(strict); name = 'Abliterated' if strict else 'regular'
    r.set_tool_on('web_search', True); r.new_chat()
    check(f'{name}: searches by itself when on', say(MSG) == ['ahead'])
    r.set_tool_on('web_search', False); r.new_chat()
    check(f'{name}: nothing when off', say(MSG) == [])
    went.clear(); out = r.call('web_search', {'query': 'x'}); check(f'{name}: the model cannot search either', not went and out.startswith('error'))
    if r.find('quick'):
        went.clear(); r.call('quick', {'q': 'who is Ada Lovelace'}); check(f'{name}: quick facts stay offline', not went)
    r.set_tool_on('web_search', True)
print('web switch: all passed' if not bad else f'{bad} failed'); sys.exit(bool(bad))
