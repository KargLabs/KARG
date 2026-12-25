"""What counts as "open this page", and turning tools on for Abliterated. python3 tests/test_browser.py"""
import os, sys, tempfile
T = tempfile.mkdtemp(); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import browserview, registry, agent
from model import MockModel
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
w = browserview.wanted
for t, url in (('can you bring up the login to gmail in the in app browser', 'https://mail.google.com/'), ('open example.com', 'https://example.com'),
               ('Please open https://en.wikipedia.org/wiki/Popcorn.', 'https://en.wikipedia.org/wiki/Popcorn'), ('pull up youtube', 'https://www.youtube.com/'),
               ('okay, show me the reddit home page', 'https://www.reddit.com/'), ('go to github.com and find the trending repos', 'https://github.com'),
               ('open localhost:3000 in the browser', 'http://localhost:3000'), ('open the website example.org for me please', 'https://example.org')):
    check(t, (w(t) or (None,))[0] == url)
check('only and more', w('open example.com')[1] and not w('go to github.com and find the trending repos')[1])
for t in ('bring it up in the in app browser', 'show me the Duke Energy login page', 'bring up the menu for Sam Jones BBQ in the browser', 'open the delta website'):
    check(t, w(t) == ('', False))
for t in ('open notes.txt', 'open main.py', 'show me how to make a youtube channel', 'best restaurants in denver', 'open the folder', 'show me my files', 'how do I open a page in the browser?',
          'show me page 3', 'write a login page', 'open the terminal app', 'show me the latest news', 'fix this page', '', None):
    check(f'not a page: {t}', w(t) is None)

for t, url in (('example.com', 'https://example.com'), ('https://example.com', 'https://example.com'), ('www.example.com', 'https://www.example.com'), ('  example.com/menu?x=1 \n', 'https://example.com/menu?x=1'), ('https://example.agency/', 'https://example.agency/')):
    check(f'just an address: {t!r}', w(t) == (url, True))
for t in ('is example.com down?', 'what does example.com sell', 'example.com reviews', 'example.com?', 'me@example.com', 'main.py', 'notes.txt', 'localhost:3000', 'http://192.168.1.1/', 'https://printer.local/', 'https://google.com@evil.example/', 'example'):
    check(f'not just an address: {t}', w(t) is None)

W = os.path.join(T, 'work'); os.makedirs(W); registry.SUPPORT = os.path.join(T, 'support'); registry.CONFIG = os.path.join(T, 'support', 'tools.json')
ev = []; browserview._emit = ev.append
class S:
    info = {}; got = []
    tools = [{'name': x, 'inputSchema': {'type': 'object', 'properties': {'url': {'type': 'string'}}} if x == 'browser_navigate' else {}} for x in ('browser_navigate', 'browser_click', 'browser_evaluate', 'browser_file_upload')]
    def call(self, name, args): self.got.append((name, args)); return '- Page URL: ' + args.get('url', '')
def fresh(strict):
    r = registry.Registry(W, lambda *a: None, ev.append); r.cfg = {'servers': {'browser': {'command': 'npx', 'args': ['-y', '@playwright/mcp@latest']}}, 'always': ['browser_navigate'], 'tools_off': [], 'strict_on': [], 'strict_off': []}
    r.servers['browser'] = S(); r.set_strict(strict); return r
r = fresh(False); a = agent.Agent(MockModel(), ev.append, W, os.path.join(T, 'log'), r)
check('the prompt names the in-app browser', 'in-app browser' in a.prompt)
check('capitalised argument names are matched to the tool', r.fix_keys('browser_navigate', {'URL': 'https://x'}) == {'url': 'https://x'} and r.fix_keys('web_search', {'QUERY': 'hi'}) == {'query': 'hi'} and r.fix_keys('read_file', {'Path': 'f', 'start': '2'}) == {'path': 'f', 'start': '2'})
a.send('open example.com', w('open example.com'))
check('the page opened, and the panel is asked to show', S.got == [('browser_navigate', {'url': 'https://example.com'})] and any(e.get('show') for e in ev))
check('the model is told it is open', 'just opened https://example.com' in a.turns[0][1])
a.send('bring up the delta website', ('', False)); check('or told how to open it', 'call browser_navigate' in a.turns[-2][1])
import safety, socket
real_dns = socket.getaddrinfo
def dns(h, *_):
    ip = {'example.com': '93.184.216.34', 'inside.example.com': '192.168.1.1'}.get(h) or (h if h[:1].isdigit() else '127.0.0.1' if h == 'localhost' else None)
    if not ip: raise OSError
    return [(2, 1, 6, '', (ip, 0))]
socket.getaddrinfo = dns
S.tools = S.tools + [{'name': x} for x in ('browser_snapshot', 'browser_press_key', 'browser_type', 'browser_tabs')]
r = fresh(True); a = agent.Agent(MockModel(), ev.append, W, os.path.join(T, 'log'), r); S.got.clear()
asked = []; a.ask_approval = lambda c, name, args: asked.append(name) or False
check('Abliterated: only reading the web is on', {e['id'] for e in r.entries()} == {'web_search', 'fetch_url', 'quick', 'browser_navigate', 'browser_snapshot', 'browser_press_key', 'browser_tabs'})
a.send('open example.com', w('open example.com'))
check('it opens and reads pages without asking', asked == [] and S.got[:1] == [('browser_navigate', {'url': 'https://example.com'})] and not r.needs_approval('browser_snapshot', {}) and not r.needs_approval('web_search', {'query': 'popcorn'}))
check('page text is still marked as outside text', '[Text from outside' in a.turns[0][1] and '[End of outside text]' in a.turns[0][1] and r.outside)
check('scrolling is free, other keys ask', not r.needs_approval('browser_press_key', {'key': 'PageDown'}) and all(r.needs_approval('browser_press_key', {'key': k}) for k in ('Enter', 'a', 'Tab', None)))
for u in ('http://localhost:3000', 'localhost:3000', '192.168.1.1', 'http://inside.example.com/', 'file:///etc/passwd', 'data:text/html,x', 'http://127.0.0.1\\@example.com/', 'javascript:1', ''):
    check('asks before ' + u, r.needs_approval('browser_navigate', {'url': u}) and r.needs_approval('browser_tabs', {'action': 'new', 'url': u or 'http://localhost'}))
S.call = lambda self, name, args: self.got.append((name, args)) or '- Page URL: http://192.168.1.1/ secret router page'
check('a page that leads to the local network is closed unread', 'secret' not in r.call('browser_navigate', {'url': 'https://example.com'}) and S.got[-1][1]['url'] == 'about:blank')
r.out.person('my card is 4111 1111 1111 1111')
check('private data in an address or search asks', r.needs_approval('browser_navigate', {'url': 'https://example.com/?c=4111111111111111'}) and r.needs_approval('web_search', {'query': '4111 1111 1111 1111'}))
r.private = True; check('after reading files, going online asks', all(r.needs_approval(t, {'url': 'https://example.com', 'query': 'x'}) for t in ('web_search', 'fetch_url', 'browser_navigate'))); r.private = False
check('clicking is off until turned on', r.call('browser_click', {}).startswith('error'))
r.strict_web(); check('Turn on adds clicking and typing, not code or uploads', {e['id'] for e in r.entries()} - {'web_search', 'fetch_url', 'quick', 'browser_navigate', 'browser_snapshot', 'browser_press_key', 'browser_tabs'} == {'browser_click', 'browser_type'})
check('and both ask', r.needs_approval('browser_click', {}) and r.needs_approval('browser_type', {}))
a.send('hi'); check('the same chat goes on, with the new tools', 'browser_click' in a.prompt and any('changed which tools' in t for _, t in a.turns))
r.set_tool_on('web_search', False); check('reading can be switched off too', not r.find('web_search')); r.set_tool_on('web_search', True); check('and on', r.find('web_search') and not r.needs_approval('web_search', {'query': 'x'}))
socket.getaddrinfo = real_dns
r2 = fresh(False); r2.strict_web(); check('the button does nothing on other models', r2.cfg['strict_on'] == [])
# ---- closing tabs ----
browserview._todo.clear(); browserview.push({'url': 'https://a.example', 'title': 'A', 'tabs': 2, 'id': 1, 'list': [{'id': 1, 'url': 'https://a.example', 'title': 'A'}, {'id': 2, 'url': 'https://b.example', 'title': 'B'}]})
browserview.hand([{'t': 'close', 'id': 2, 'x': 'junk'}]); check('closing a tab is passed on', browserview.push({'hands': True}) == {'do': [{'t': 'close', 'id': 2}]})
r = fresh(True); S.got.clear(); r.show_tab(2); check('choosing a tab moves the model too', S.got == [('browser_tabs', {'action': 'select', 'index': 1})])
browserview.push({'closed': True}); check('after the last one closes nothing is open', not browserview.state()['open'] and browserview.state()['list'] == [])
print(f'{n} checks, {len(fails)} failed'); sys.exit(bool(fails))
