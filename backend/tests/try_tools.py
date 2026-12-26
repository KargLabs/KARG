"""Tries every built-in tool once, for real, in a folder that is thrown away: the way a model on another server calls them, through KARG's agent loop.
The model is made up; files, commands, web pages and the hidden browser are real. Nothing opens on the screen and nothing of the person's is touched.
Run on a Mac: python3 backend/tests/try_tools.py
With a real model instead, one short game:  KARG_TRY=<address>|<model> python3 backend/tests/try_tools.py"""
import http.server, json, os, re, sys, tempfile, threading, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import mcp
mcp.env_path(); os.environ.setdefault('npm_config_cache', os.path.expanduser('~/.npm'))
T = os.path.realpath(tempfile.mkdtemp()); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = T + '/support'; W = T + '/work'; os.makedirs(W); os.makedirs(T + '/support')
import apimodel, browserview, installer, registry, skills
registry.SUPPORT = T + '/support'; registry.CONFIG = T + '/support/tools.json'
os.makedirs(T + '/skills/tea'); open(T + '/skills/tea/SKILL.md', 'w').write('---\nname: tea\ndescription: How to make tea\n---\nBoil water. Wait four minutes.')
open(W + '/notes.md', 'w').write('# Trip\n\nThe train leaves at 9:40 from platform 7.\n\n' + 'Other words about nothing much.\n\n' * 300)
class Page(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_GET(s):
        s.send_response(200); s.send_header('Content-Type', 'text/html'); s.end_headers()
        s.wfile.write(b'<title>Two</title><h1>Second page</h1>' if 'two' in s.path else b'<title>Test page</title><h1>Hello</h1><label>Name <input id=a></label><label>City <input id=b></label><label>Size <select id=c><option>Small<option>Large</select></label>'
                      b'<button onclick="this.textContent=\'Pressed\'">Press me</button><a href="/two">Next</a><p id=k></p><script>onkeydown=e=>k.textContent="key "+e.key;setTimeout(()=>k.textContent="late words",300)</script>')
site = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Page); site.daemon_threads = True; threading.Thread(target=site.serve_forever, daemon=True).start(); U = f'http://127.0.0.1:{site.server_port}'
ref = lambda what: (lambda s: (re.findall(r'\[(\w+)\] ' + what, s) or ['e0'])[-1])(' '.join(RES))
RES = []
STEPS = [('write_file', {'path': 'a/hello.txt', 'content': 'one\ntwo\n'}, 'created'), ('write_file', {'path': 'a/hello.txt', 'content': 'three\n', 'append': 'true'}, 'added to'), ('edit_file', {'path': 'a/hello.txt', 'old': 'two', 'new': '2'}, 'edited'),
         ('read_file', {'path': 'a/hello.txt'}, '3\tthree'), ('list_dir', {'path': '.'}, 'a/'), ('search_doc', {'path': 'notes.md', 'query': 'when does the train leave'}, '9:40'), ('run', {'command': 'echo made > b.txt; cat a/hello.txt | wc -l; touch "' + T + '/x"'}, 'exit code 0'),
         ('make_design', {'kind': 'flyer'}, 'Nothing is made yet'), ('make_design', {'kind': 'flyer', 'name': 'sale', 'content': '# Yard sale\nSaturday 8 to 2'}, 'sale'), ('use_skill', {'name': 'tea'}, 'four minutes'),
         ('quick', {'q': '17 * 23'}, '391'), ('quick', {'q': 'weather in Boston'}, 'Boston'), ('web_search', {'query': 'tallest lighthouse in the United States'}, 'atteras'), ('fetch_url', {'url': 'https://example.com'}, 'xample'),
         ('browser_navigate', {'url': U}, 'Hello'), ('browser_snapshot', {}, 'Press me'), ('browser_type', lambda: {'target': ref('textbox "Name'), 'text': 'Ada'}, 'Wrote all 3'), ('browser_fill_form', lambda: {'fields': json.dumps([{'name': 'City', 'type': 'textbox', 'target': ref('textbox "City'), 'value': 'Rome'}])}, ''),
         ('browser_select_option', lambda: {'target': ref('combobox "Size'), 'values': '["Large"]'}, ''), ('browser_click', lambda: {'target': ref('button "Press me')}, 'Pressed'), ('browser_press_key', {'key': 'ArrowDown'}, ''), ('browser_hover', lambda: {'target': ref('link "Next')}, ''),
         ('browser_wait_for', {'text': 'key ArrowDown'}, ''), ('browser_find', {'text': 'Next'}, 'Next'), ('browser_tabs', {'action': 'list'}, ''), ('browser_navigate', {'url': U + '/two'}, 'Second page'), ('browser_navigate_back', {}, 'Hello'), ('browser_close', {}, ''),
         ('write_file', {'path': 'game/index.html', 'content': '<!DOCTYPE html><html><head><title>Game</title><script src="g.js"></script></head><body><h1>Play</h1></body></html>'}, 'http://127.0.0.1')]
class Model(http.server.BaseHTTPRequestHandler):
    i = 0
    def log_message(s, *a): pass
    def do_POST(s):
        b = json.loads(s.rfile.read(int(s.headers['Content-Length']))); m = b['messages'][-1]
        if m['role'] == 'tool': RES.append(m['content'])
        s.send_response(200); s.end_headers(); say = lambda d, e=None: s.wfile.write(b'data: ' + json.dumps({'choices': [{'delta': d, 'finish_reason': e}]}).encode() + b'\n\n')
        if Model.i < len(STEPS): n, a, _ = STEPS[Model.i]; Model.i += 1; say({'tool_calls': [{'index': 0, 'id': f'c{Model.i}', 'function': {'name': n, 'arguments': json.dumps(a() if callable(a) else a)}}]}, 'tool_calls')
        else: say({'content': 'Done.'}, 'stop')
        s.wfile.write(b'data: [DONE]\n\n')
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Model); srv.daemon_threads = True; threading.Thread(target=srv.serve_forever, daemon=True).start()
ev = []; asked = []; t0 = time.time(); seen = lambda *e: ev.append((round(time.time() - t0, 1), *e))
class View(http.server.BaseHTTPRequestHandler):                 # what the panel's page hook talks to
    def log_message(s, *a): pass
    def do_POST(s):
        b = json.loads(s.rfile.read(int(s.headers['Content-Length']))); r = json.dumps(browserview.push(b)).encode(); s.send_response(200); s.send_header('Content-Length', str(len(r))); s.end_headers(); s.wfile.write(r)
view = http.server.ThreadingHTTPServer(('127.0.0.1', 0), View); view.daemon_threads = True; threading.Thread(target=view.serve_forever, daemon=True).start(); browserview.start(f'http://127.0.0.1:{view.server_port}', seen)
r = registry.Registry(W, lambda *a: None, lambda e: None); r.skills = skills.Skills(T + '/skills'); c = json.loads(json.dumps(installer.CATALOG[0]['config'])); c['args'][c['args'].index('--output-dir') + 1] = T + '/browser'; c['args'] += os.environ.get('KARG_CHROME_ARGS', '').split()
r.add_server('browser', c, 'Browser', installer.BROWSER_TOOLS); r.cfg['always'] = installer.CATALOG[0]['always']; print('browser:', r.status['browser'])
real = os.environ.get('KARG_TRY'); base, name = real.split('|', 1) if real else (f'http://127.0.0.1:{srv.server_port}/v1', 'x')
a = apimodel.ApiAgent(apimodel.ApiModel(base, name, 115000), seen, W, T + '/log', r); a.max_tokens = 1024
a.ask_approval = lambda cid, n, args, again=False: (asked.append(n), not real or n != 'run')[1]
if real:
    a.send(os.environ.get('KARG_ASK') or 'make me a 2048 game called KARG 2048, with a score, a best score and touch control')
    words = ''.join(e[1]['delta'] for e in ev if e[1]['type'] == 'text')
    for t, e in ev:
        if e['type'] in ('tool', 'tool_result', 'notice', 'error'): print(t, e['type'], str(e.get('name') or e.get('text'))[:200], str((e.get('args') or {}).get('path', '')))
    print('said:', words[:600]); print('longest wait shown:', [e[1]['label'] for e in ev if e[1].get('state') == 'still'][-1:]); print('files:', [(os.path.relpath(os.path.join(d, f), W), os.path.getsize(os.path.join(d, f))) for d, _, fs in os.walk(W) for f in fs])
    print('panel:', browserview.state()['title'], browserview.state()['url'][:60]); print('marks shown:', bool(re.search('DSML|tool_call|invoke', words)), 'seconds:', round(time.time() - t0))
else:
    a.guard.room = 10; a.send('try everything'); bad = 0
    for (n, _, want), got in zip(STEPS, RES):
        ok = not got.startswith('error') and want in got; bad += not ok; print('ok  ' if ok else 'FAIL', n, '' if ok else got[:300].replace('\n', ' | '))
    if len(RES) < len(STEPS): bad += 1; print('FAIL stopped early', [e[1] for e in ev if e[1]['type'] in ('notice', 'error')])
    time.sleep(1.5); s = browserview.state(); ok = s['title'] == 'Game'; bad += not ok; print('ok  ' if ok else 'FAIL', 'the saved page is in the panel', '' if ok else s)
    print('asked before:', sorted(set(asked))); print(f'{len(STEPS) + 1} steps, {bad} failed')
r.close(); sys.stdout.flush(); os._exit(0)
