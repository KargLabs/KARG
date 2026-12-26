"""The person's own background: kept on this Mac, checked, and gone when it is removed. Run: python3 backend/tests/test_look.py"""
import base64, http.client, json, os, socket, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); SUP = tempfile.mkdtemp(); WS = tempfile.mkdtemp()
s = socket.socket(); s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]; s.close()
p = subprocess.Popen([sys.executable, os.path.join(HERE, 'server.py'), '--port', str(PORT), '--token', 't', '--workspace', WS, '--mock'], env={**os.environ, 'KERN_SUPPORT': SUP}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def call(m, path, body=None, tok='t'):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=10); c.request(m, path, json.dumps(body) if body is not None else None, {'X-KARG-Token': tok, 'Content-Type': 'application/json'}); r = c.getresponse(); return r.status, r.read()


try:
    for _ in range(60):
        try: call('GET', '/'); break
        except OSError: time.sleep(.25)
    jpg = lambda n: 'data:image/jpeg;base64,' + base64.b64encode(b'\xff\xd8\xff' + b'x' * n).decode(); pics = {'': jpg(900), '-soft': jpg(50), '-dot': jpg(20)}
    files = lambda: sorted(os.listdir(os.path.join(SUP, 'look'))) if os.path.isdir(os.path.join(SUP, 'look')) else []; page = lambda: call('GET', '/')[1].decode()[:900]
    good = {'pictures': pics, 'light': .6, 'dark': .7, 'dim': .1}
    assert call('POST', '/api/look/own', good, 'no')[0] == 403 and not files(); print('ok  nobody else can set it')
    for bad in ({**good, 'pictures': {**pics, '': base64.b64encode(b'<svg onload=1>').decode()}}, {**good, 'light': 'red;x'}, {**good, 'pictures': {'': jpg(5)}}, {**good, 'pictures': {**pics, '-dot': jpg(300000)}}): assert call('POST', '/api/look/own', bad)[0] == 400 and not files(), bad.keys()
    print('ok  only pictures and numbers are kept')
    st, b = call('POST', '/api/look/own', good); one = files(); assert st == 200 and json.loads(b)['bg'] == 'own' and len(one) == 3 and 'data-bg="own"' in page() and one[0][:28] in page(); st, b = call('GET', '/look/' + [f for f in one if f.count('-') == 1][0]); assert st == 200 and len(b) == 903; print('ok  it is there when the page is first drawn')
    call('POST', '/api/look/own', {**good, 'light': 99}); two = files(); assert len(two) == 3 and not set(one) & set(two) and '--own-light:0.90' in page(); print('ok  a new picture takes the place of the old one')
    call('POST', '/api/look', {'bg': 'sky'}); assert 'data-bg="sky"' in page() and len(files()) == 3; call('POST', '/api/look', {'bg': 'own'}); assert 'data-bg="own"' in page(); print('ok  it waits while another background is picked')
    os.remove(os.path.join(SUP, 'look', two[0])); assert 'data-bg="silk"' in page() and call('GET', '/look/own-../../settings.json')[0] == 404; print('ok  a picture that went missing does no harm')
    call('POST', '/api/look/own', {}); assert not files() and 'data-bg="silk"' in page() and 'own-' not in page(); print('ok  removing it leaves nothing')
    for c in ('black', 'cream', 'navy'): call('POST', '/api/look', {'bg': c, 'theme': 'dark'}); assert f'data-bg="{c}"' in page()
    print('ok  the plain colors are kept')
finally: p.kill()
