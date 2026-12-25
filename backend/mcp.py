"""A small MCP (Model Context Protocol) client for KARG, no dependencies.

Two transports:
- stdio: KARG starts the server as a child process (e.g. `npx -y @playwright/mcp@latest`) and speaks newline-delimited
  JSON-RPC over its stdin/stdout.
- Streamable HTTP: a remote server at a URL. Each JSON-RPC message is POSTed; the reply is JSON or an SSE stream. The
  server's Mcp-Session-Id header is sent back on later requests.

Only what KARG needs: initialize, tools/list (with paging), tools/call. Results are turned into plain text."""
import os, json, time, shutil, threading, subprocess, urllib.request, urllib.error

PROTOCOL = '2025-06-18'
CLIENT = {'name': 'KARG', 'version': '0.6.0'}


class MCPError(Exception):
    pass


def login_path():
    """PATH from the user's login shell, so servers started with npx / uvx / node work when KARG is opened from Finder
    (apps launched from Finder get a minimal PATH)."""
    try:
        p = subprocess.run(['/bin/zsh', '-lc', 'printf %s "$PATH"'], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        p = ''
    extra = ['/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin', os.path.expanduser('~/.local/bin')]
    parts = [x for x in (p.split(':') if p else []) + extra if x]
    return ':'.join(dict.fromkeys(parts))


_PATH = None


def env_path():
    global _PATH
    if _PATH is None:
        _PATH = login_path()
    return _PATH


class Server:
    """one connected MCP server; subclasses implement _send(msg) -> response for requests"""
    def __init__(self, name):
        self.name = name; self.tools = []; self.info = {}; self.error = None; self._id = 0; self._lock = threading.Lock()

    def _next_id(self):
        self._id += 1; return self._id

    def request(self, method, params=None, timeout=60):
        msg = {'jsonrpc': '2.0', 'id': self._next_id(), 'method': method}
        if params is not None:
            msg['params'] = params
        r = self._send(msg, timeout)
        if 'error' in r:
            e = r['error']; raise MCPError(f"{e.get('message', 'error')} ({e.get('code')})")
        return r.get('result', {})

    def notify(self, method, params=None):
        msg = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            msg['params'] = params
        self._post_only(msg)

    def start(self):
        r = self.request('initialize', {'protocolVersion': PROTOCOL, 'capabilities': {}, 'clientInfo': CLIENT}, timeout=120)
        self.info = r.get('serverInfo', {}); self.instructions = r.get('instructions') or ''
        self.notify('notifications/initialized')
        self.tools = []; cursor = None
        while True:
            r = self.request('tools/list', {'cursor': cursor} if cursor else {}, timeout=60)
            self.tools += r.get('tools', [])
            cursor = r.get('nextCursor')
            if not cursor:
                break
        return self.tools

    def call(self, tool, args, timeout=180):
        r = self.request('tools/call', {'name': tool, 'arguments': args}, timeout=timeout)
        return result_text(r)

    def close(self):
        pass


def result_text(r):
    """MCP tool result -> text for the model (images and binary data are described, not inlined)"""
    out = []
    for c in r.get('content', []) or []:
        t = c.get('type')
        if t == 'text':
            out.append(c.get('text', ''))
        elif t == 'image':
            out.append(f'[image: {c.get("mimeType", "image")}, {len(c.get("data", "")) * 3 // 4 // 1024} KB, not shown]')
        elif t == 'resource':
            res = c.get('resource', {})
            out.append(res.get('text') or f'[resource {res.get("uri", "")}]')
        elif t == 'resource_link':
            out.append(f'[link {c.get("name", "")}: {c.get("uri", "")}]')
        else:
            out.append(json.dumps(c)[:500])
    if not out and r.get('structuredContent') is not None:
        out.append(json.dumps(r['structuredContent']))
    text = '\n'.join(out).strip() or '(no output)'
    return ('error: ' + text) if r.get('isError') else text


class StdioServer(Server):
    def __init__(self, name, command, args=(), env=None, cwd=None):
        super().__init__(name)
        self.command, self.args, self.env, self.cwd = command, list(args), dict(env or {}), cwd
        self.proc = None; self.pending = {}; self.stderr_tail = []

    def start(self):
        env = dict(os.environ); env['PATH'] = env_path(); env.update(self.env)
        cmd = shutil.which(self.command, path=env['PATH']) or self.command
        self.proc = subprocess.Popen([cmd] + self.args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env, cwd=self.cwd or os.path.expanduser('~'), bufsize=0, start_new_session=True)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()
        return super().start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                m = json.loads(line)
            except Exception:
                continue
            if 'id' in m and ('result' in m or 'error' in m):
                slot = self.pending.get(m['id'])
                if slot:
                    slot[1] = m; slot[0].set()
            elif 'id' in m and 'method' in m:       # a request from the server (ping, roots, sampling): answer simply
                reply = {'jsonrpc': '2.0', 'id': m['id']}
                if m['method'] == 'roots/list':
                    reply['result'] = {'roots': []}
                elif m['method'] == 'ping':
                    reply['result'] = {}
                else:
                    reply['error'] = {'code': -32601, 'message': 'not supported by KARG'}
                self._post_only(reply)
        for slot in list(self.pending.values()):    # process ended: wake anyone waiting
            slot[1] = {'error': {'message': 'server stopped: ' + ' '.join(self.stderr_tail[-3:])[:300]}}; slot[0].set()

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr_tail = (self.stderr_tail + [line.decode('utf-8', 'replace').strip()])[-20:]

    def _post_only(self, msg):
        with self._lock:
            self.proc.stdin.write((json.dumps(msg) + '\n').encode()); self.proc.stdin.flush()

    def _send(self, msg, timeout):
        if not self.proc or self.proc.poll() is not None:
            raise MCPError('server is not running: ' + ' '.join(self.stderr_tail[-3:])[:300])
        ev = threading.Event(); self.pending[msg['id']] = [ev, None]
        try:
            self._post_only(msg)
            if not ev.wait(timeout):
                raise MCPError(f'no answer within {timeout}s')
            return self.pending[msg['id']][1]
        finally:
            self.pending.pop(msg['id'], None)

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 15)
            except Exception:
                self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                try:
                    os.killpg(self.proc.pid, 9)
                except Exception:
                    pass


class HttpServer(Server):
    def __init__(self, name, url, headers=None):
        super().__init__(name)
        self.url = url; self.headers = dict(headers or {}); self.session = None

    def _post(self, msg, timeout):
        h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
             'MCP-Protocol-Version': PROTOCOL, 'User-Agent': 'KARG/0.2', **self.headers}
        if self.session:
            h['Mcp-Session-Id'] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(msg).encode(), headers=h, method='POST')
        try:
            r = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', 'replace')[:300]
            if e.code in (401, 403):
                raise MCPError(f'the server refused access ({e.code}); check the token or sign-in. {body}')
            raise MCPError(f'HTTP {e.code}: {body}')
        sid = r.headers.get('Mcp-Session-Id')
        if sid:
            self.session = sid
        return r

    def _post_only(self, msg):
        try:
            self._post(msg, 30).read()
        except MCPError:
            pass

    def _send(self, msg, timeout):
        r = self._post(msg, timeout)
        ctype = r.headers.get('Content-Type', '')
        if 'text/event-stream' in ctype:            # read events until the one answering our id
            data = []
            for raw in r:
                line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                if line.startswith('data:'):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    try:
                        m = json.loads('\n'.join(data))
                    except Exception:
                        m = {}
                    data = []
                    if m.get('id') == msg['id'] and ('result' in m or 'error' in m):
                        r.close(); return m
            raise MCPError('the server closed the stream without an answer')
        body = r.read()
        m = json.loads(body) if body.strip() else {}
        if isinstance(m, list):
            m = next((x for x in m if x.get('id') == msg['id']), {})
        return m

    def close(self):
        if self.session:
            try:
                h = {'Mcp-Session-Id': self.session, **self.headers}
                urllib.request.urlopen(urllib.request.Request(self.url, headers=h, method='DELETE'), timeout=5)
            except Exception:
                pass


def connect(name, cfg):
    """cfg in the Claude Desktop "mcpServers" format: {"command", "args", "env", "cwd"} or {"url", "headers"}"""
    if cfg.get('url'):
        s = HttpServer(name, cfg['url'], cfg.get('headers'))
    else:
        s = StdioServer(name, cfg['command'], cfg.get('args', []), cfg.get('env'), cfg.get('cwd'))
    s.start()
    return s
