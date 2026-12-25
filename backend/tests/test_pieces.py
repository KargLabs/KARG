"""download.py: a big file that arrives in checked pieces, with pause, resume, a corrupted piece, a server without ranges, and plain files"""
import hashlib, http.server, os, shutil, sys, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import download as D
src = tempfile.mkdtemp(); blob = os.urandom(5_000_000); small = os.urandom(3000); P = 2_000_000; ranges = True; bad = False; drops = [0]
class S(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_GET(s):
        n = s.path[1:]; b = small if n == 'kern.json' else blob[int(n) * P:(int(n) + 1) * P]
        if bad and n == '1': b = b[:-1] + bytes([b[-1] ^ 1])
        r = s.headers.get('Range'); k = int(r[6:-1]) if r and ranges else 0
        s.send_response(206 if r and ranges else 200); s.send_header('Content-Length', str(len(b) - k)); s.end_headers()
        if drops[0] and n != 'kern.json': drops[0] -= 1; s.wfile.write(b[k:k + 700_000]); s.wfile.flush(); s.connection.close(); return       # the connection breaks off
        try: s.wfile.write(b[k:])
        except OSError: pass
sv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), S); threading.Thread(target=sv.serve_forever, daemon=True).start()
sha = lambda b: hashlib.sha256(b).hexdigest(); u = f'http://127.0.0.1:{sv.server_port}/'
man = lambda: {'name': 't', 'version': '1', 'files': [dict(path=f'layers/{i:02}.bin', into='packed4.bin', offset=i * P, size=len(blob[i*P:(i+1)*P]), sha256=sha(blob[i*P:(i+1)*P]), url=u + str(i)) for i in range(3)]
               + [dict(path='kern.json', size=len(small), sha256=sha(small), url=u + 'kern.json')]}
def run(d, stop=None): return D.download(man, lambda e: None, stop or threading.Event(), d)
def ok(d): return open(d + '/packed4.bin', 'rb').read() == blob and open(d + '/kern.json', 'rb').read() == small and not os.path.exists(d + '/packed4.bin.part') and not os.path.exists(d + '/layers')
d = tempfile.mkdtemp(); assert run(d) and ok(d); assert run(d) and ok(d); print('fresh and repeat: ok')
for cut in (1, P - 1, P, P + 5, 2 * P + 7, len(blob)):
    for ranges in (True, False):
        d = tempfile.mkdtemp(); open(d + '/packed4.bin.part', 'wb').write(blob[:cut]); assert run(d) and ok(d), cut
print('resume at every boundary, with and without ranges: ok'); ranges = True
d = tempfile.mkdtemp(); bad = True
try: run(d); assert False
except RuntimeError as e: assert 'checksum' in str(e)
assert open(d + '/packed4.bin.part', 'rb').read() == blob[:P]; bad = False; assert run(d) and ok(d); print('corrupted piece thrown away, earlier pieces kept: ok')
d = tempfile.mkdtemp(); assert run(d); x = bytearray(blob); x[P + 9] ^= 1; open(d + '/packed4.bin', 'wb').write(x)
try: run(d); assert False
except RuntimeError: pass
assert run(d) and ok(d); print('damage in a finished file is repaired: ok')
class After(threading.Event):
    n = 0
    def is_set(s): s.n += 1; return s.n > 3
d = tempfile.mkdtemp(); assert run(d, After()) is False; assert run(d) and ok(d); print('pause and resume: ok')
D.time = type('T', (), {'time': __import__('time').time}); quick = threading.Event(); quick.wait = lambda t=None: False
d = tempfile.mkdtemp(); drops[0] = 5; assert run(d, quick) and ok(d) and drops[0] == 0; print('five dropped connections, no byte lost: ok')
real = D.urllib.request.urlopen; calls = [0]
def dead(*a, **k): calls[0] += 1; raise TimeoutError('timed out')
d = tempfile.mkdtemp(); open(d + '/packed4.bin.part', 'wb').write(blob[:P + 5]); D.urllib.request.urlopen = dead
try: run(d, quick); assert False
except RuntimeError as e: assert 'kept' in str(e) and calls[0] == 9, (e, calls)
D.urllib.request.urlopen = real; assert open(d + '/packed4.bin.part', 'rb').read() == blob[:P + 5]; assert run(d) and ok(d); print('no internet: gives up, keeps what is there, goes on later: ok')
print('all passed')
