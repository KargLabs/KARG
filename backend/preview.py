"""Shows a web page the model saved, in KARG's browser panel. A page opened as a file can't load its own scripts and data, so this serves it
at an address on this Mac: http://127.0.0.1:<port>/...

  - reading only, and only the files a page is made of, in the page's own folder (the first folder below the workspace)
  - its own address, apart from KARG's window, so a page can't reach KARG
  - no hidden files, nothing outside the folder, and no answer to other websites"""
import hashlib, http.server, os, re, threading, urllib.parse

TYPES = {'html': 'text/html; charset=utf-8', 'htm': 'text/html; charset=utf-8', 'css': 'text/css; charset=utf-8', 'js': 'text/javascript; charset=utf-8', 'mjs': 'text/javascript; charset=utf-8',
         'json': 'application/json', 'map': 'application/json', 'webmanifest': 'application/manifest+json', 'csv': 'text/csv; charset=utf-8', 'svg': 'image/svg+xml', 'png': 'image/png', 'jpg': 'image/jpeg',
         'jpeg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'avif': 'image/avif', 'ico': 'image/x-icon', 'woff': 'font/woff', 'woff2': 'font/woff2', 'ttf': 'font/ttf', 'otf': 'font/otf',
         'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'ogg': 'audio/ogg', 'm4a': 'audio/mp4', 'mp4': 'video/mp4', 'webm': 'video/webm', 'wasm': 'application/wasm', 'glb': 'model/gltf-binary', 'gltf': 'model/gltf+json'}
_lock = threading.Lock(); _servers = {}


class Page(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        s = self.server; host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        if host not in ('127.0.0.1', 'localhost') or self.headers.get('Sec-Fetch-Site', 'none') not in ('none', 'same-origin'):
            return self.send_error(403)
        parts = [x for x in urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).split('/') if x]
        p = os.path.realpath(os.path.join(s.root, *parts))
        if os.path.isdir(p): p = os.path.join(p, 'index.html')
        kind = TYPES.get(p.rsplit('.', 1)[-1].lower())
        if any(x.startswith('.') or '\0' in x for x in parts) or not p.startswith(s.root + os.sep) or not kind or not os.path.isfile(p):
            return self.send_error(404)
        with open(p, 'rb') as fh: b = fh.read()
        self.send_response(200); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store'); self.end_headers()
        if self.command == 'GET': self.wfile.write(b)

    do_HEAD = do_GET


def _serve(root):
    want = 21000 + int(hashlib.sha256(root.encode()).hexdigest(), 16) % 20000          # the same address each time, so a game keeps its best score
    for port in (want, want + 1, 0):
        try:
            s = http.server.ThreadingHTTPServer(('127.0.0.1', port), Page); break
        except OSError:
            continue
    s.root = root; s.daemon_threads = True; threading.Thread(target=s.serve_forever, daemon=True).start(); return s


def address(path, workspace):
    """the address of a saved page, or None when it is not a page in the workspace"""
    ws, p = os.path.realpath(workspace), os.path.realpath(path); rel = os.path.relpath(p, ws).split(os.sep)
    if rel[0] == '..' or any(x.startswith('.') for x in rel) or not re.search(r'\.html?$', p, re.I) or not os.path.isfile(p):
        return None
    root = os.path.join(ws, rel[0]) if len(rel) > 1 else ws
    with _lock:
        s = _servers.get(root)
        if s is None: s = _servers[root] = _serve(root)
    return f'http://127.0.0.1:{s.server_port}/' + urllib.parse.quote('/'.join(rel[1:] if len(rel) > 1 else rel))
