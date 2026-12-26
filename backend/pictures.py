"""The make_picture tool: photos, illustrations and scenes from a picture model the person runs on a server of their own.

KARG draws nothing here and comes with no picture model. The tool exists only when settings.json names a server:
    "picture_server": {"base": "http://address:port/v1", "model": "optional"}
The server speaks the usual OpenAI format (POST images/generations, one picture as base64). The description goes to that address and nowhere else;
no proxy and no redirects, and the picture comes back in the same answer, so KARG never opens a link the server names."""
import base64, binascii, http.client, json, os, re, socket, urllib.parse

SHAPES = {'square': '1024x1024', 'wide': '1216x832', 'tall': '832x1216'}
WAIT = 250                      # seconds for one picture
MAX_BYTES = 40 << 20
FOLDER = 'pictures'
KINDS = ((b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpg'))


def server(settings):
    """the person's picture server as {'base', 'model'}, or None"""
    s = settings.get('picture_server'); base = s.get('base') if isinstance(s, dict) else None
    if not isinstance(base, str) or not re.match(r'https?://[^\s/]+', base): return None
    return {'base': base.rstrip('/'), 'model': str(s.get('model') or '')}


def shape_of(shape):
    t = str(shape or '').lower()
    if re.search(r'wide|landscape|horizontal|banner|16[:x]9|3[:x]2', t): return 'wide'
    return 'tall' if re.search(r'tall|portrait|vertical|phone|9[:x]16|2[:x]3', t) else 'square'


class Job:
    """one picture being made. stop() closes the connection, so the server can stop too instead of finishing a picture nobody wants"""
    def __init__(self): self.con = None; self.stopped = False

    def stop(self):
        self.stopped = True; s = self.con and self.con.sock
        if s:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass


def draw(srv, prompt, shape, job=None):
    """(bytes, 'png' or 'jpg'). Raises ValueError with a sentence for the person."""
    body = {'prompt': prompt, 'size': SHAPES[shape], 'n': 1, 'response_format': 'b64_json', **({'model': srv['model']} if srv['model'] else {})}
    u = urllib.parse.urlsplit(srv['base']); job = job or Job()
    try:
        con = job.con = (http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection)(u.netloc, timeout=WAIT)
        con.sock = None; con.connect()
        if job.stopped: raise ValueError('stopped by the person')
        con.request('POST', u.path + '/images/generations', json.dumps(body).encode(), {'Content-Type': 'application/json'})
        r = con.getresponse(); raw = r.read(MAX_BYTES * 4 // 3 + 4096)
    except TimeoutError: raise ValueError('the picture model took too long')
    except (OSError, http.client.HTTPException): raise ValueError('stopped by the person' if job.stopped else 'the picture model does not answer. The machine it runs on may be off or asleep')
    finally:
        if job.con: job.con.close()
    if r.status == 429: raise ValueError('the picture model is busy with another picture. Try again in a minute')
    if r.status != 200:
        try: said = json.loads(raw)['error']; said = said.get('message') if isinstance(said, dict) else said
        except Exception: said = ''
        raise ValueError('the picture model could not make this one' + (f': {" ".join(str(said).split())[:200]}' if said else f' (code {r.status})'))
    try: data = base64.b64decode(json.loads(raw)['data'][0]['b64_json'], validate=True)
    except (ValueError, KeyError, IndexError, TypeError, binascii.Error): raise ValueError('the picture model sent something that is not a picture')
    kind = next((k for head, k in KINDS if data.startswith(head)), None)
    if not kind or len(data) > MAX_BYTES: raise ValueError('the picture model sent something that is not a picture')
    return data, kind


def free_path(folder, name, prompt, kind):
    """a new file name each time, so an earlier picture is never written over"""
    words = re.findall(r'[a-z0-9]+', re.sub(r'\.(?:png|jpe?g|webp)$', '', str(name or '').lower())) or re.findall(r'[a-z0-9]+', prompt.lower())
    stem = '-'.join(words[:6])[:48].strip('-') or 'picture'; n = 1
    while os.path.lexists(p := os.path.join(folder, f'{stem}{f"-{n}" if n > 1 else ""}.{kind}')): n += 1
    return p
