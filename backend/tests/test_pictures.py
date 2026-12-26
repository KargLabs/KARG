"""make_picture (pictures.py) against a stand-in picture server on this Mac: python3 tests/test_pictures.py"""
import base64, http.server, json, os, struct, sys, tempfile, threading, time, zlib
os.environ['HOME'] = tempfile.mkdtemp(); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import agent, calls, pictures, registry
bad = 0


def check(what, ok):
    global bad; bad += not ok; print('ok ' if ok else 'BAD', what)


def png(w=8, h=8):
    c = lambda k, d: struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d))
    return b'\x89PNG\r\n\x1a\n' + c(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + c(b'IDAT', zlib.compress((b'\0' + b'\xc8\x20\x20' * w) * h)) + c(b'IEND', b'')


mode = 'ok'; got = []; gone = []


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        got.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length']))))); code, out = 200, {'data': [{'b64_json': base64.b64encode(png()).decode()}]}
        if mode == 'slow':
            time.sleep(.8); self.connection.settimeout(.1)
            try: gone.append(self.connection.recv(1) == b'')
            except OSError: gone.append(False)
        if mode == 'busy': code, out = 429, {}
        if mode == 'fail': code, out = 500, {'error': {'message': 'The prompt is\ntoo long.'}}
        if mode == 'junk': out = {'data': [{'b64_json': base64.b64encode(b'<html>hello</html>').decode()}]}
        if mode == 'link': out = {'data': [{'url': 'http://example.com/a.png'}]}
        self.send_response(302 if mode == 'moved' else code); b = json.dumps(out).encode()
        if mode == 'moved': self.send_header('Location', '/elsewhere')
        self.send_header('Content-Length', str(len(b))); self.end_headers()
        try: self.wfile.write(b)
        except OSError: pass


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_port}/v1'; W = tempfile.mkdtemp()
reg = registry.Registry(W, lambda *a: None); b = reg.builtin
check('no picture server: no tool', reg.find('make_picture') is None and 'make_picture' not in agent.intro(W, reg) and "say you can't" in agent.intro(W, reg))
check('odd settings are ignored', all(pictures.server({'picture_server': x}) is None for x in (None, 'x', {}, {'base': 5}, {'base': 'file:///etc'})))
b.pictures = pictures.server({'picture_server': {'base': base + '/'}})
i = agent.intro(W, reg); check('with one: the tool is there and the prompt says which tool is for what', reg.find('make_picture') and 'make_picture' in i and "say you can't" not in i and 'make_design' in i)

ev = []


class A(agent.Base):
    def __init__(self):
        self.reg = reg; self.emit = ev.append; self.stop = threading.Event(); self.approvals = {}; self.always = set(); self.guard = __import__('guard').Guard(); self.workspace = W; self.draft = None; self.parts = 0; self.design = ['', 0]; self.page = None


a = A(); step = lambda n, x: a.tool_step(n, x)
r = step('make_picture', {'prompt': 'A small red helmet in a sunny garden', 'shape': 'landscape'}); e = ev[-1]
check('the picture is saved in the folder', r.startswith('Saved pictures/a-small-red-helmet-in-a.png') and open(os.path.join(W, 'pictures', 'a-small-red-helmet-in-a.png'), 'rb').read() == png())
check('the chat gets it, with Undo', e['ok'] and e['painted'] and e['files'][0].endswith('.png') and e.get('undo'))
check('it asked in the usual format', got[-1] == ('/v1/images/generations', {'prompt': 'A small red helmet in a sunny garden', 'size': '1216x832', 'n': 1, 'response_format': 'b64_json'}))
check('nothing asked first', not any(x['type'] == 'ask' for x in ev))
a.guard.reset('again'); r = step('make_picture', {'prompt': 'Another helmet', 'name': 'a small red helmet in a'}); check('an earlier picture is never written over', 'a-small-red-helmet-in-a-2.png' in r)
a.guard.reset('x'); r = step('make_picture', {'prompt': 'A cat', 'name': '../../../cat'}); check('the name cannot leave the folder', r.startswith('Saved pictures/cat.png'))
c = calls.extract('<tool_call>\n{"name": "generate_image", "arguments": {"prompt": "a dog on a beach"}}\n</tool_call>'); a.guard.reset('x'); r = step(c['name'], c['args']); check('generate_image with a prompt paints', r.startswith('Saved pictures/a-dog-on-a-beach.png'))
b.question = 'Make me a picture of a dragon over a lake'; r = b.call('make_design', {'kind': 'post'}); check('make_design sends a photo request to make_picture', 'call make_picture' in r)
n = len(os.listdir(os.path.join(W, 'pictures')))
for mode, say in (('busy', 'busy'), ('fail', 'The prompt is too long.'), ('junk', 'not a picture'), ('link', 'not a picture'), ('moved', 'code 302')):
    a.guard.reset(mode); r = step('make_picture', {'prompt': 'try ' + mode}); check(f'{mode}: says so, saves nothing', r.startswith('error') and say in r and not ev[-1]['ok'])
mode = 'slow'; a.guard.reset('s'); threading.Timer(0.3, a.stop.set).start(); t = time.time(); r = step('make_picture', {'prompt': 'slow one'}); check('Stop works at once', 'stopped' in r and time.time() - t < 1)
time.sleep(1.2); check('Stop closes the connection, so the server stops too', gone == [True]); a.stop.clear(); mode = 'ok'; check('a stopped or failed picture is not saved', len(os.listdir(os.path.join(W, 'pictures'))) == n)
b.pictures = {'base': 'http://127.0.0.1:9/v1', 'model': ''}; a.guard.reset('o'); r = step('make_picture', {'prompt': 'nobody there'}); check('server off: a plain sentence', 'does not answer' in r)
b.pictures = pictures.server({'picture_server': {'base': base}}); out = tempfile.mkdtemp(); W2 = tempfile.mkdtemp(); os.symlink(out, os.path.join(W2, 'pictures')); b.workspace = W2
r = b.call('make_picture', {'prompt': 'a tree'}); check('a pictures link that leads outside is refused', r.startswith('error') and not os.listdir(out)); b.workspace = W
reg.set_strict(True); check('Abliterated: off until turned on, and asks', reg.find('make_picture') is None and (reg.set_tool_on('make_picture', True) or reg.needs_approval('make_picture', {'prompt': 'x'}))); reg.set_strict(False)
reg.set_tool_on('make_picture', False); check('it can be switched off under Tools', reg.find('make_picture') is None and "say you can't" in agent.intro(W, reg))
reg.set_tool_on('make_picture', True); n = len(got); reg.set_shared(lambda: True); check('a chat shared with a friend never has it', reg.find('make_picture') is None and all(e['id'] != 'make_picture' for e in reg.entries(True)) and reg.call('make_picture', {'prompt': 'x y z'}).startswith('error') and len(got) == n); reg.set_shared(lambda: False)
print('all good' if not bad else f'{bad} failed'); sys.exit(bool(bad))
