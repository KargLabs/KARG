"""Long files and answers, with made-up servers: a write_file call that is cut off (as DeepSeek's own marks in the text, and as a proper call), an
answer that is cut off, a server that says nothing while it writes, and the page that is shown at the end. No real model or window.
Run: python3 backend/tests/test_longfile.py"""
import http.server, json, os, sys, tempfile, threading, time, urllib.error, urllib.request
T = os.path.realpath(tempfile.mkdtemp()); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = T + '/support'; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent, apimodel, browserview, calls, guard, model, preview, registry
n = 0; fails = []
def check(label, cond, more=''):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label, str(more)[:600])
registry.SUPPORT = T + '/support'; registry.CONFIG = T + '/support/tools.json'; os.makedirs(T + '/support')
SAW, SAY = [], []                      # requests; what the server answers, one function each


class S(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({'data': [{'id': 'x', 'max_model_len': 40000}]}).encode())

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length']))); SAW.append(b); f = SAY.pop(0)
        if isinstance(f, bytes): self.send_response(400); self.end_headers(); self.wfile.write(f); return
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers(); self.wfile.flush()
        def say(end=None, **d): self.wfile.write(b'data: ' + json.dumps({'choices': [{'delta': d, 'finish_reason': end}]}).encode() + b'\n\n'); self.wfile.flush()
        try: f(say, self.wfile); self.wfile.write(b'data: [DONE]\n\n')
        except OSError: pass


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), S); srv.daemon_threads = True; threading.Thread(target=srv.serve_forever, daemon=True).start(); BASE = f'http://127.0.0.1:{srv.server_port}/v1'
def text(t, end='stop', step=7):
    def go(say, w):
        for i in range(0, len(t), step): say(content=t[i:i + step])
        say(end)
    return go
def call(name, args, end='tool_calls'):
    def go(say, w):
        say(tool_calls=[{'index': 0, 'id': 'c1', 'function': {'name': name, 'arguments': ''}}])
        for i in range(0, len(args), 50): say(tool_calls=[{'index': 0, 'function': {'arguments': args[i:i + 50]}}])
        say(end)
    return go
class Browser:
    info = {}; tools = [{'name': x, 'annotations': {'readOnlyHint': x == 'browser_navigate'}} for x in ('browser_navigate', 'browser_type', 'browser_press_key', 'browser_tabs', 'browser_run_code_unsafe')]
    def __init__(s): s.got = []
    def call(s, name, args): s.got.append((name, args)); return '### Result\n{"karg":"ok"}\n### Ran Playwright code'
def make(ctx=115000, native=True):
    ev = []; W = tempfile.mkdtemp(dir=T); r = registry.Registry(W, lambda *a: None, ev.append); r.cfg['servers'] = {'browser': {'command': 'npx', 'args': ['@playwright/mcp@latest']}}; r.servers['browser'] = Browser()
    a = apimodel.ApiAgent(apimodel.ApiModel(BASE, 'x', ctx), ev.append, W, T + '/log', r); a.native = native; a.max_tokens = 1024; a.ev = ev; a.W = W; SAW.clear(); return a
shown = lambda a: ''.join(e['delta'] for e in a.ev if e['type'] == 'text'); notes = lambda a: [e['text'] for e in a.ev if e['type'] in ('notice', 'error')]
sound = lambda a: all(json.loads(c['function']['arguments']) is not None for b in SAW for m in b['messages'] for c in m.get('tool_calls') or []) and all(
    len(m.get('tool_calls') or []) <= sum(x['role'] == 'tool' for x in b['messages'][i + 1:i + 1 + len(m.get('tool_calls') or [])]) for b in SAW for i, m in enumerate(b['messages']))

LINES = ['<!DOCTYPE html>', '<html><head><title>2048 "q" \\ é</title></head><body>'] + [f'<p id="p{i}">row {i}</p>' for i in range(300)] + ['</body></html>']; PAGE = '\n'.join(LINES) + '\n'
B = '｜DSML｜'
def dsml(path, content, more='', close=True):
    s = f'<{B}function_calls>\n<{B}invoke name="write_file">\n<{B}parameter name="path" string="true">{path}</{B}parameter>\n{more}<{B}parameter name="content" string="true">{content}'
    return s + (f'</{B}parameter>\n</{B}invoke>\n</{B}function_calls>' if close else '')
APP = f'<{B}parameter name="append" string="true">true</{B}parameter>\n'
half = '\n'.join(LINES[:150]) + '\n<p id="p1'; rest = '\n'.join(LINES[150:]) + '\n'

# 1. the case from the pictures: the call comes as text in DeepSeek's marks, cut off
a = make(); SAY[:] = [text(dsml('g/index.html', half, close=False), 'length'), text(dsml('g/index.html', rest, APP)), text('Your game is ready.')]; a.send('make a game')
check('cut off as text: the file is whole', open(a.W + '/g/index.html').read() == PAGE, notes(a))
check('and nothing of the call is shown', shown(a) == 'Your game is ready.', shown(a))
check('one file, no parts', os.listdir(a.W + '/g') == ['index.html'] and sum(e['type'] == 'tool' for e in a.ev) == 1)
check('the chat it sends stays readable for the server', sound(a) and SAW[1]['messages'][-1]['role'] == 'tool' and 'append=true' in SAW[1]['messages'][-1]['content'])
check('a long reply is asked for', SAW[0]['max_tokens'] == 28750, SAW[0]['max_tokens'])
b = a.reg.servers['browser']; url = next((x['url'] for t, x in b.got if t == 'browser_navigate'), ''); check('the page opens in the panel by itself, once', url.endswith('/index.html') and len(b.got) == 1, b.got)
got = urllib.request.urlopen(url).read().decode(); check('and is served', got == PAGE)
def code(u, **h):
    try: return urllib.request.urlopen(urllib.request.Request(u, headers=h)).status
    except urllib.error.HTTPError as e: return e.code
open(a.W + '/secret.html', 'w').write('x'); open(a.W + '/g/.env.html', 'w').write('x'); open(a.W + '/g/notes.txt', 'w').write('x'); os.symlink('/etc/hosts', a.W + '/g/l.json'); at = url.rsplit('/', 1)[0]
check('only the page\'s own folder is served, to nobody else', [code(at + p) for p in ('/../secret.html', '/%2e%2e/secret.html', '/.env.html', '/notes.txt', '/l.json')] == [404] * 5 and code(url, **{'Sec-Fetch-Site': 'cross-site'}) == 403 and code(url, Host='evil.example') == 403)

# 2. the same as a proper call; it repeats two lines, and is cut off twice
a = make(); j = json.dumps({'path': 'index.html', 'content': PAGE}); k = json.dumps({'path': 'index.html', 'append': 'true', 'content': '\n'.join(LINES[148:250]) + '\n<p id="'})[:-2]
SAY[:] = [call('write_file', j[:j.index('row 148') + 3], 'length'), call('write_file', k, 'length'), call('write_file', json.dumps({'path': 'index.html', 'append': True, 'content': '\n'.join(LINES[250:]) + '\n'})), text('Done.')]; a.send('make a page')
check('cut off twice as a call: the file is whole', open(a.W + '/index.html').read() == PAGE and sound(a), notes(a))
# 3. it starts again from the top, or never ends the file
a = make(); SAY[:] = [call('write_file', j[:900], 'length'), call('write_file', j), text('Done.')]; a.send('x'); check('starting again is fine too', open(a.W + '/index.html').read() == PAGE)
a = make(); SAY[:] = [call('write_file', j[:900], 'length'), text('Done!')]; a.send('x'); check('an unfinished file is not saved, and KARG says so', not os.path.exists(a.W + '/index.html') and any('was not finished' in t for t in notes(a)) and not a.reg.servers['browser'].got)
# 4. other cut-off steps
a = make(); SAY[:] = [call('run', '{"command": "cat > a.html <<EOF\\n<p>', 'length'), call('run', '{"command": "cat > a.html <<EOF\\n<p>', 'length')]; a.send('x'); check('a cut-off command never runs, and does not go on forever', not any(e['type'] == 'tool' for e in a.ev) and len(SAW) == 2 and 'finish' in notes(a)[-1])
SAY[:] = [text('Hello.')]; a.send('hi'); check('the chat goes on after it', shown(a) == 'Hello.' and sound(a))
# 5. an answer that is cut off goes on in the same message
a = make(); SAY[:] = [text('One two thr', 'length'), text('ee four.')]; a.send('count'); check('a cut-off answer is finished', shown(a) == 'One two three four.' and a.msgs[-1]['content'] == 'One two three four.' and len(a.msgs) == 2, a.msgs)
# 6. models without tools of their own, in Qwen's form
a = make(native=False); q = '<tool_call>\n<function=write_file>\n<parameter=path>\nindex.html\n</parameter>\n<parameter=content>\n'; SAY[:] = [text(q + half, 'length'), text(q.replace('<parameter=content>', '<parameter=append>\ntrue\n</parameter>\n<parameter=content>') + rest + '\n</parameter>\n</function>\n</tool_call>'), text('Done.')]; a.send('x')
check('the same for calls KARG reads itself', open(a.W + '/index.html').read() == PAGE and shown(a) == 'Done.', (notes(a), shown(a)))
J = 'Put this in the file:\n```json\n{"name": "John", "age": 3}\n```\nThat is all.'
for nat in (True, False): a = make(native=nat); SAY[:] = [text(J)]; a.send('x'); check('JSON in an answer is an answer', shown(a) == J, shown(a))
# 7. KARG's own engine
class Eng(model.MockModel):
    def __init__(s, says): super().__init__(); s.max_ctx = 100000; s.says = list(says); s.out = []; s.read_batch = 4096
    def forward(s, ids):
        r = super().forward(ids) if False else None; s._n = getattr(s, '_n', 0) + len(ids); t = s.decode([i for i in ids if i >= 0])
        if t.endswith('</think>\n\n'): s.out = s.encode(s.says.pop(0)) + [-1] if s.says else [-1]
        return s.out.pop(0) if s.out else -1
    pos = property(lambda s: getattr(s, '_n', 0))
    def reset(s): s._n = 0
    def snap(s, k): pass
    def restore(s, k): s._n = 0; s.out = []
ev = []; W = tempfile.mkdtemp(dir=T); r = registry.Registry(W, lambda *a: None, ev.append); agent.LONG_CALL = agent.MAX_NEW * 3
long = '\n'.join(f'line {i} of the file' for i in range(400)) + '\n'; cut = q.replace('index.html', 'a.txt') + long          # one token per letter: stops at the limit
class Rest(Eng):
    def forward(s, ids):
        t = s.decode([i for i in ids if i >= 0]); m = t.rfind('that was kept:\n')
        if m >= 0: last = t[m + 15:].split('\n')[0]; s.says.insert(0, q.replace('index.html', 'a.txt').replace('<parameter=content>', '<parameter=append>\ntrue\n</parameter>\n<parameter=content>') + long[long.index(last + '\n') + len(last) + 1:] + '\n</parameter>\n</function>\n</tool_call>')
        return super().forward(ids)
try:
    a = agent.Agent(Rest([cut]), ev.append, W, T + '/log', r); a.max_tokens = 1024; a.send('write it'); check('KARG\'s own engine: a file longer than the limit is whole', open(W + '/a.txt').read() == long, [e for e in ev if e['type'] in ('notice', 'error')])
except Exception as e: check('KARG\'s own engine: ' + repr(e), False)
# 8. a server that is silent while it writes; Stop; a refused limit; an error keeps the chat
def silent(say, w): say(content='x'); time.sleep(5); say('stop')
a = make(); SAY[:] = [silent]; a.send('x'); still = [e['label'] for e in a.ev if e.get('state') == 'still']; check('it says that it is still writing', still and still[0].startswith('Still writing'), still)
def slow(say, w): say(content='x'); time.sleep(20)
a = make(); SAY[:] = [slow]; t = threading.Thread(target=a.send, args=('x',)); t.start(); time.sleep(.8); a.stop.set(); t0 = time.time(); t.join(8); check('Stop does not wait for the server', time.time() - t0 < 2)
a = make(); SAY[:] = [b'max_tokens is too large', text('ok')]; a.send('x'); check('a server that refuses the long limit gets the short one', shown(a) == 'ok' and SAW[-1]['max_tokens'] == 1024)
SAY[:] = [b'broken', text('here')]; a.send('one more'); a.send('again'); check('a server error does not lose the chat', len(a.msgs) == 5 and shown(a) == 'okhere', a.msgs)
check('a server\'s own chat length counts', apimodel.context_of(BASE, 'x', [], 115000) == 40000 and apimodel.context_of(BASE, 'x', [{'base': BASE, 'context': 16384}], 115000) == 16384)
# 9. a long task keeps what the person asked, and fits
a = make(20000); a.msgs = [{'role': 'user', 'content': 'old'}, {'role': 'assistant', 'content': 'x'}, {'role': 'user', 'content': 'THE TASK'}]
for i in range(40): a.msgs += [{'role': 'assistant', 'content': '', 'tool_calls': [{'id': f'c{i}', 'type': 'function', 'function': {'name': 'write_file', 'arguments': json.dumps({'path': 'a', 'content': 'y' * 3000})}}]}, {'role': 'tool', 'tool_call_id': f'c{i}', 'content': 'z' * 3000}]
a._fit(); size = sum(len(json.dumps(m)) for m in a.msgs); check('a long task never forgets the task', a.msgs[0]['content'] == 'THE TASK' and len(a.msgs) > 6 and all(m['role'] == 'tool' or i % 2 == 1 or not i for i, m in enumerate(a.msgs)) and size + a.fixed() < 20000 * 3, (len(a.msgs), size))
# 10. steps
a = make(); r = a.reg; b = r.servers['browser']
out = [r.call('browser_press_key', {'key': k}) for k in '<h1>']; check('letter by letter is stopped, shortcuts are not', [o.startswith('error') for o in out] == [False, False, True, True] and not r.call('browser_press_key', {'key': 'Meta+a'}).startswith('error'), out)
check('browser_type needs no field', r.call('browser_type', {'text': 'a\n"b"'}).startswith('Wrote all 5') and b.got[-1][0] == 'browser_run_code_unsafe' and not r.call('browser_press_key', {'key': 'x'}).startswith('error'))
d = {t['function']['name']: t['function'] for t in r.openai_tools()}; check('models are told', 'browser_type' in d['browser_press_key']['description'] and d['browser_type']['parameters']['required'] == ['text'] and 'append' in d['write_file']['parameters']['properties'], d)
check('writing on a page still asks first', r.needs_approval('browser_type', {'text': 'x'}) and r.needs_approval('browser_press_key', {'key': 'a'}))
g = guard.Guard(); ok = True
for i in range(30): ok &= g.before('write_file', {'path': f'{i}'}) is None and 'STOP' not in g.after('write_file', {'path': f'{i}'}, 'ok')
g.after('read_file', {'path': 'o'}, 'x'); g.after('run', {'command': 'python3 x'}, 'x'); check('many files are not a circle, and a file can be read again after a command', ok and g.before('read_file', {'path': 'o'}) is None and g.before('run', {'command': 'python3 x'}) is not None)
r.set_strict(True); check('Abliterated: no page opens by itself', r.page_url(a.W + '/index.html') is None)
for name, t in (('Kimi', '<|tool_calls_section_begin|><|tool_call_begin|>functions.run:0<|tool_call_argument_begin|>{"command": "ls"}<|tool_call_end|>'), ('GLM', '<tool_call>run\n<arg_key>command</arg_key>\n<arg_value>ls</arg_value>\n</tool_call>'),
                ('MiniMax', '<minimax:tool_call>\n<invoke name="run">\n<parameter name="command">ls</parameter>\n</invoke>\n</minimax:tool_call>'), ('DeepSeek V3', '<｜tool▁calls▁begin｜><｜tool▁call▁begin｜>function<｜tool▁sep｜>run\n```json\n{"command": "ls"}\n```<｜tool▁call▁end｜>'),
                ('DeepSeek, spaced', '< ｜ DSML ｜ function_calls>\n< ｜ DSML ｜ invoke name="run">\n< ｜ DSML ｜ parameter name="command" string="true">ls</ ｜ DSML ｜ parameter>\n</ ｜ DSML ｜ invoke>'.replace('< ', '<').replace('</ ', '</'))):
    c = calls.extract(t, marks=True) or {}; check(f'{name}: read, and never shown', (c.get('name'), c.get('args')) == ('run', {'command': 'ls'}) and not c.get('broken') and all('<' not in calls.visible(t[:i], marks=True)[0][:-14] for i in range(len(t))), c)
# 11. a short web page is given whole, not only the note about it
import fastread, tools; note = tools.html_to_text('<title>Hi</title><p>The shop opens at nine.</p>'); keep = fastread.page; fastread.page = lambda *a: (note, '')
out = fastread.one_page('https://x', 'try everything'); fastread.page = keep; check('a short page keeps its text', 'opens at nine' in out and 'almost no readable text' in out, out)
print(f'{n} checks, {len(fails)} failed'); sys.stdout.flush(); os._exit(bool(fails))
