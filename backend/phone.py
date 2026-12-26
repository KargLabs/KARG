"""Phone control: see your agents, write to them, stop them and allow one command at a time from a phone, anywhere (Pro only). See PHONE.md.

  - this Mac calls out to KARG's relay and stays connected only while a phone is connected or being added; nothing listens for the internet
  - everything between the phone and this Mac is locked with keys only the two have (P-256 key agreement, HKDF, AES-256-GCM). The relay passes it on unread
  - a phone is added by scanning a code that works once for 2 minutes, and only when the person presses Allow on this Mac next to the same number
  - the phone gets a short list of things it may ask for (REQUESTS). There is no way to reach the window's own API, files, settings or tools
  - allowing a command needs Face ID or the like: the phone signs a one-time question made here for that very command, and this Mac checks it.
    "Always allow" can't be chosen from a phone, and nothing of an Abliterated model can be allowed from it"""
import base64, hashlib, hmac, json, os, random, secrets, struct, threading, time, urllib.parse, urllib.request, uuid

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
FILE = os.path.join(SUPPORT, 'phone.json')
ADDR = 'https://karg-phone.kernharness.workers.dev'                      # the relay's web address, like https://karg-phone.example.workers.dev. Empty: phone control is not offered
CODE_S, MOST, UNUSED, WAIT = 120, 5, 30 * 86400, 86400       # seconds a code works; phones; an unused phone is removed; how old a waiting message may be
MSGS, LONG, ALL = 60, 6000, 50000          # what the phone gets of a chat: messages, letters in each, letters in all
PUSH_HOSTS = ('fcm.googleapis.com', '.push.apple.com', '.push.services.mozilla.com', '.notify.windows.com')
REQUESTS = ('home', 'open', 'leave', 'output', 'send', 'stop', 'allow', 'deny', 'push', 'passkey', 'bye')


def b64(b): return base64.urlsafe_b64encode(b).decode().rstrip('=')
def unb64(s): return base64.urlsafe_b64decode(str(s) + '=' * (-len(str(s)) % 4))
def sha(*parts): return hashlib.sha256(b''.join(p if isinstance(p, bytes) else p.encode() for p in parts))


# ---------- locks ----------
def _crypto():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return hashes, serialization, ec, AESGCM, HKDF


def new_key():
    _, _, ec, _, _ = _crypto(); return ec.generate_private_key(ec.SECP256R1())


def raw_pub(key):
    _, ser, _, _, _ = _crypto(); k = key.public_key() if hasattr(key, 'public_key') else key
    return k.public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)


def load_pub(raw):
    _, _, ec, _, _ = _crypto()
    if len(raw) != 65: raise ValueError('bad key')
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)      # refuses a point that is not on the curve


def dh(key, pub):
    _, _, ec, _, _ = _crypto(); return key.exchange(ec.ECDH(), pub)


def hkdf(secret, salt, info, n):
    hashes, _, _, _, HKDF = _crypto(); return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(secret)


class Lock:
    """one direction of one connection: its own key, and a count that only goes up, so nothing can be repeated, dropped or swapped"""
    def __init__(self, key): self.a = _crypto()[3](key); self.n = 0
    def _next(self): n = struct.pack('>IQ', 0, self.n); self.n += 1; return n
    def close(self, obj): return b64(self.a.encrypt(self._next(), json.dumps(obj, ensure_ascii=False).encode('utf-8', 'replace'), None))
    def open(self, d): return json.loads(self.a.decrypt(self._next(), unb64(d), None))


def agree(kind, mac, eph, phone_eph, phone_pub, extra=b''):
    """the Mac's half of the key agreement. Returns (from phone, to phone, the number both screens show)"""
    e, s = load_pub(phone_eph), load_pub(phone_pub)
    salt = sha('karg-phone-1|' + kind + '|', raw_pub(mac), phone_eph, phone_pub, raw_pub(eph)).digest()
    out = hkdf(dh(eph, e) + dh(mac, e) + dh(eph, s) + extra, salt, b'karg-phone-1', 68)
    return Lock(out[:32]), Lock(out[32:64]), f'{int.from_bytes(out[64:], "big") % 1000000:06d}'


def open_late(mac, phone_pub, pid, d):
    """a message that waited while this Mac was away: locked to this Mac's key, by a phone this Mac knows"""
    d = json.loads(unb64(d)); e = unb64(d['e'])
    salt = sha('karg-late-1|', e, phone_pub, raw_pub(mac)).digest()
    key = hkdf(dh(mac, load_pub(e)) + dh(mac, load_pub(phone_pub)), salt, b'karg-late-1|' + pid.encode(), 32)
    return json.loads(_crypto()[3](key).decrypt(bytes(12), unb64(d['c']), None))


# ---------- Face ID and the like (passkeys) ----------
def _verify(pub, sig, data):
    from cryptography.exceptions import InvalidSignature
    hashes, _, ec, _, _ = _crypto()
    try: load_pub(pub).verify(sig, data, ec.ECDSA(hashes.SHA256())); return True
    except (InvalidSignature, ValueError): return False


def _said(kind, cd, chal, origin):
    c = json.loads(cd)
    return c.get('type') == kind and hmac.compare_digest(str(c.get('challenge')), chal) and c.get('origin') == origin and not c.get('crossOrigin')


def _flags(ad, origin):
    """the person was there and was recognised (face, finger or passcode), for our address"""
    return len(ad) >= 37 and ad[:32] == sha(urllib.parse.urlparse(origin).hostname).digest() and ad[32] & 5 == 5


def passkey_new(a, chal, origin):
    """a new passkey's {id, pub}, or ValueError"""
    cd, ad = unb64(a['cd']), unb64(a['ad'])
    if not _said('webauthn.create', cd, chal, origin) or not _flags(ad, origin) or not ad[32] & 64: raise ValueError('passkey')
    n = struct.unpack('>H', ad[53:55])[0]; cid, cose = ad[55:55 + n], ad[55 + n:]
    if len(cid) != n or cose[:10] != bytes.fromhex('a5010203262001215820') or cose[42:45] != bytes.fromhex('225820') or len(cose) < 77: raise ValueError('passkey kind')
    pub = b'\4' + cose[10:42] + cose[45:77]; load_pub(pub)
    return {'id': b64(cid), 'pub': b64(pub)}


def passkey_ok(cred, a, chal, origin):
    try:
        cd, ad = unb64(a['cd']), unb64(a['ad'])
        return a.get('id') == cred['id'] and _said('webauthn.get', cd, chal, origin) and _flags(ad, origin) and _verify(unb64(cred['pub']), unb64(a['sig']), ad + sha(cd).digest())
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


# ---------- alerts: "KARG needs you", sent straight to the phone maker's push service, locked for the phone ----------
def push_ok(sub):
    try:
        u = urllib.parse.urlparse(sub['endpoint']); h = u.hostname or ''; load_pub(unb64(sub['p256dh']))
        return u.scheme == 'https' and u.port in (None, 443) and len(sub['endpoint']) < 1000 and len(unb64(sub['auth'])) == 16 and any(h == x or x[0] == '.' and h.endswith(x) for x in PUSH_HOSTS)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def push_lock(sub, text):
    """RFC 8291"""
    them, auth, e, salt = unb64(sub['p256dh']), unb64(sub['auth']), new_key(), secrets.token_bytes(16)
    ikm = hkdf(dh(e, load_pub(them)), auth, b'WebPush: info\0' + them + raw_pub(e), 32)
    key, nonce = hkdf(ikm, salt, b'Content-Encoding: aes128gcm\0', 16), hkdf(ikm, salt, b'Content-Encoding: nonce\0', 12)
    return salt + struct.pack('>IB', 4096, 65) + raw_pub(e) + _crypto()[3](key).encrypt(nonce, text.encode() + b'\2', None)


def push_ticket(key, endpoint, site):
    """RFC 8292: a short-lived signature, so only this Mac can alert this phone"""
    hashes, _, ec, _, _ = _crypto()
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urllib.parse.urlparse(endpoint); j = lambda o: b64(json.dumps(o, separators=(',', ':')).encode())
    t = j({'typ': 'JWT', 'alg': 'ES256'}) + '.' + j({'aud': f'{u.scheme}://{u.netloc}', 'exp': int(time.time()) + 12 * 3600, 'sub': site})
    r, s = decode_dss_signature(key.sign(t.encode(), ec.ECDSA(hashes.SHA256())))
    return f'vapid t={t}.{b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}, k={b64(raw_pub(key))}'


# ---------- a chat, the way the phone shows it ----------
VERB = {'run': 'Ran a command', 'Bash': 'Ran a command', 'write_file': 'Wrote a file', 'edit_file': 'Changed a file', 'delete_file': 'Deleted a file', 'read_file': 'Read a file', 'web_search': 'Searched the web',
        'fetch_url': 'Read a web page', 'make_design': 'Made a design', 'make_picture': 'Made a picture'}


def clip(t, n=LONG): t = str(t or ''); return t if len(t) <= n else t[:n] + '… (the rest is on your Mac)'


def lines(events, who='KARG'):
    """[{w: 'you' | 'ai' | 'step' | 'note', t: text, n: name}] from a chat's saved events. Files, pictures and what tools gave back stay on the Mac"""
    out = []; n = who
    for e in events:
        k = e.get('type')
        if k == 'user': out.append({'w': 'you', 't': clip(e.get('text')) + (f' ({len(e.get("files") or []) + len(e.get("images") or [])} attached)' if e.get('files') or e.get('images') else '')}); n = who
        elif k == 'switch': n = str(e.get('to_label') or who)
        elif k == 'text':
            if out and out[-1]['w'] == 'ai' and out[-1]['n'] == n: out[-1]['t'] += str(e.get('delta') or '')
            elif str(e.get('delta') or '').strip(): out.append({'w': 'ai', 'n': n, 't': str(e['delta'])})
        elif k == 'tool': out.append({'w': 'step', 'id': e.get('id'), 't': VERB.get(e.get('name')) or f'Used {str(e.get("name") or "a tool").replace("_", " ")}'})
        elif k in ('approval', 'tool_result'):            # a step that waits for a yes, or got a no, does not read as done
            m = next((m for m in reversed(out) if m['w'] == 'step' and m.get('id') == e.get('id')), None)
            if m and k == 'approval': m['did'], m['t'] = m['t'], 'Waiting for your OK'
            elif m and 'did' in m: m['t'] = 'Not allowed' if e.get('text') == 'Denied' else m.pop('did')
        elif k in ('result', 'friend'): out.append({'w': 'ai', 'n': str(e.get('who') or 'Result'), 't': str(e.get('text') or '')})
        elif k == 'cover': out.append({'w': 'ai', 'n': n, 't': str(e.get('text') or '')})
        elif k in ('notice', 'error'): out.append({'w': 'note', 't': clip(e.get('text'), 600)})
        elif k == 'question': out.append({'w': 'note', 't': 'KARG asked for your OK and went on with something else.'})
        elif k == 'goal_step': n = str(e.get('who') or who); out.append({'w': 'note', 't': f'{n} started: {clip(e.get("text"), 200)}' if e.get('text') else f'{n} started the next step.'})
        elif k == 'goal_end': out.append({'w': 'note', 't': clip(e.get('text'), 600)})
        elif k == 'blocked': out.append({'w': 'note', 't': 'KARG removed this answer.'})
    for m in out: m['t'] = clip(m['t'].strip()); m.pop('id', None); m.pop('did', None)
    slim = []
    for m in out:                                        # ten steps in a row are one line
        if m['w'] == 'step' and slim and slim[-1]['w'] == 'step':
            slim[-1]['k'] = slim[-1].get('k', 1) + 1; slim[-1]['t'] = m['t']
        elif m['t']: slim.append(m)
    slim = slim[-MSGS:]; n = 0
    for i in range(len(slim) - 1, -1, -1):
        n += len(slim[i]['t'])
        if n > ALL: return slim[i + 1:]
    return slim


# ---------- this Mac's side ----------
class Remote:
    def __init__(self, host, addr, tell=lambda: None):
        """host: what KARG can do for a phone (see Host). tell: something the window shows has changed"""
        self.host = host; self.addr = (addr or '').rstrip('/'); self.tell = tell; self.lock = threading.RLock()
        self.ws = None; self.conns = {}; self.pair = None; self.ask = None; self.dirty = threading.Event(); self.wake = threading.Event()
        self.problem = ''; self.running = self.showing = False; self.chals = {}; self.late = []; self.alerted = set(); self.quit = False; self.hold = self.over = 0; self.passed = ''
        self.d = self._load()

    # ---- what is kept: this Mac's key, its phones, the stop code. Only this user can read the file ----
    def _load(self):
        try: d = json.load(open(FILE)); return d if isinstance(d.get('phones'), list) else {}
        except (OSError, ValueError, AttributeError): return {}

    def _save(self):
        os.makedirs(SUPPORT, exist_ok=True); tmp = FILE + '.tmp'
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as fh: json.dump(self.d, fh)
        os.replace(tmp, FILE)

    def _setup(self):
        if self.d.get('key'): return
        pem = lambda: (lambda s, k: k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode())(_crypto()[1], new_key())
        self.d = {'key': pem(), 'push': pem(), 'room': b64(secrets.token_bytes(16)), 'token': b64(secrets.token_bytes(32)), 'stop': self._words(), 'phones': [], 'seen': []}; self._save()

    def _words(self):
        from phonewords import WORDS
        return ' '.join(secrets.choice(WORDS) for _ in range(4))

    def _key(self, name='key'): return _crypto()[1].load_pem_private_key(self.d[name].encode(), None)
    def _phone(self, pid): return next((p for p in self.d.get('phones', []) if p['pid'] == pid), None)
    @property
    def phones(self): return self.d.get('phones', [])

    # ---- for KARG's window ----
    def status(self):
        with self.lock:
            on = {c['pid'] for c in self.conns.values() if c.get('ok') and c.get('pid')}
            p = self.pair and {'url': self.pair['url'] + self.passed, 'left': max(0, int(self.pair['exp'] - time.time())), 'ready': self.pair['ready']}
            return {'offered': bool(self.addr), 'pro': self.host.pro(), 'connected': bool(self.ws), 'problem': self.problem, 'note': self.d.get('note', ''), 'stop': f'{self.d["stop"]} {self.d["digits"]}' if self.phones and self.d.get('digits') else '', 'site': self.addr,
                    'phones': [{'pid': x['pid'], 'name': x['name'], 'added': x['added'], 'last': x['last'], 'on': x['pid'] in on, 'faceid': bool(x.get('cred'))} for x in self.phones],
                    'pair': p, 'ask': self.ask and {'number': self.ask['number'], 'name': self.ask['name']}}

    def start(self):
        """at launch, and when a phone is added: connects if there is a reason to"""
        with self.lock:
            self._tidy()
            if self.running or not self.addr or not (self.phones or self.pair) or not self.host.pro(): return
            self.running = True; threading.Thread(target=self._run, daemon=True).start()
            if not self.showing: self.showing = True; threading.Thread(target=self._show, daemon=True).start()

    def pair_start(self):
        if not self.addr: raise ValueError('Phone control is not available yet.')
        if not self.host.pro(): raise ValueError('Phone control is part of the paid plan.')
        if len(self.phones) >= MOST: raise ValueError(f'Up to {MOST} phones can be connected. Remove one first.')
        with self.lock:
            self._setup(); s = secrets.token_bytes(16); self.ask = None; self.d.pop('note', None)
            self.pair = {'s': s, 'exp': time.time() + CODE_S, 'ready': False, 'url': f'{self.addr}/#r={self.d["room"]}&k={b64(raw_pub(self._key()))}&s={b64(s)}&p='}
            self.hold = 0; self._ticket()
        self.wake.set(); self.start(); return self.status()

    def pair_stop(self):
        with self.lock:
            a, self.ask, self.pair = self.ask, None, None; self._out({'t': 'ticket'})
            if a: self._drop(a['c'], 'bye')
        self.tell()

    def allow(self, ok):
        """the person compared the numbers on both screens and pressed Allow on this Mac"""
        with self.lock:
            a, self.ask, self.pair = self.ask, None, None; c = a and self.conns.get(a['c'])
            if not c: raise ValueError('That phone is no longer waiting. Scan the code again.')
            if not ok: self._drop(a['c'], 'removed'); self.tell(); return
            pid, tok = b64(secrets.token_bytes(12)), b64(secrets.token_bytes(32)); now = time.time()
            self.d['phones'].append({'pid': pid, 'name': a['name'], 'pub': b64(c['pub']), 'h': sha(tok).hexdigest(), 'added': now, 'last': now, 'cred': None, 'push': None}); self._save()
            self._list(); c.update(pid=pid, chal=b64(secrets.token_bytes(32)), until=now + 600)
            self._tell(c, {'e': 'paired', 'pid': pid, 'k': tok, 'mac': self.host.name(), 'chal': c['chal'], 'push': b64(raw_pub(self._key('push')))})
        self.dirty.set(); self.tell()

    def remove(self, pid):
        with self.lock:
            self.d['phones'] = [p for p in self.phones if p['pid'] != pid]; self._save(); self._list()
            for c in [c for c in self.conns.values() if c.get('pid') == pid]: self._drop(c['c'], 'removed')
            self.chals = {k: v for k, v in self.chals.items() if k[0] != pid}
        self.wake.set(); self.tell()

    def asleep(self):
        """this Mac is about to sleep: phones see "asleep" at once instead of "offline" after a while"""
        if self.ws: self.hold = time.monotonic() + 15; self._out({'t': 'asleep'})

    def _stopped(self):
        """the stop code was typed somewhere: every phone is forgotten here too, and there is a new code"""
        with self.lock:
            self.d.update(phones=[], digits='', stop=self._words(), note='Phone control was turned off with your stop code. Every phone was removed.'); self._save()
            self.pair = self.ask = None; self.conns = {}; self.chals = {}; self.late = []; self._out({'t': 'started'})
        self.wake.set(); self.tell()

    def _tidy(self):
        old = [p for p in self.phones if p['last'] < time.time() - UNUSED]
        if old: self.d['phones'] = [p for p in self.phones if p not in old]; self._save(); self._list()

    # ---- the connection ----
    def _out(self, m):
        ws = self.ws
        try: ws and ws.send(json.dumps(m))
        except Exception: pass

    def _drop(self, c, why): self.conns.pop(c, None); self._out({'t': 'close', 'c': c, 'why': why})
    def _list(self): self._out({'t': 'phones', 'phones': [{'pid': p['pid'], 'h': p['h']} for p in self.phones]})

    def _ticket(self):
        if self.ws and self.pair and not self.pair['ready']:
            self._out({'t': 'ticket', 'h': sha('karg-ticket|', b64(self.pair['s'])).hexdigest(), 'ms': int(max(0, self.pair['exp'] - time.time()) * 1000)}); self.pair['ready'] = True; self.tell()

    def _tell(self, c, m):
        with c['w']:
            self._out({'t': 'msg', 'c': c['c'], 'd': c['to'].close(m)})

    def _needed(self): return self.addr and (self.phones or self.pair or self.ask) and not self.quit

    def _run(self):
        from websockets.sync.client import connect
        from websockets.exceptions import InvalidStatus
        pause = 1
        while True:
            with self.lock:
                if not self._needed(): self.running = False; self.dirty.set(); return
            self.wake.clear(); left = self.hold - time.monotonic()
            if left > 0: self.wake.wait(left); continue
            if not self.host.pro():
                self.problem = 'pro'; self.tell(); self.wake.wait(600); continue
            try:
                with connect('ws' + self.addr[4:] + '/mac?room=' + self.d['room'], additional_headers={'X-Room-Token': self.d['token'], 'X-License': self.host.license()}, ssl=self._tls(),
                             user_agent_header='KARG', max_size=1 << 20, ping_interval=None, open_timeout=15, close_timeout=3) as ws:
                    self.problem = ''; t = time.monotonic(); self._talk(ws)
                    if time.monotonic() - t > 300: pause = 1
            except InvalidStatus as e:
                n = e.response.status_code; self.problem = 'pro' if n == 402 else 'off'
                pause = 600 if n == 402 else 1800                              # switched off, or used up for today: a great many Macs asking again would only keep it that way
            except Exception as e:
                self.problem = 'offline'; self.host.log('phone', str(e)[:200])
            if self.over == 4012: pause = 1800; self.problem = 'off'
            if self.over in (4010, 4011):                                       # the license ended, or it is in use on another Mac
                self.host.renew(); pause = 5 if self.over == 4010 else 600; self.problem = 'pro' if self.over == 4010 else 'seat'
            self.over = 0
            with self.lock:
                self.ws = None; self.conns = {}; self.chals = {}
                if self.ask: self.ask = self.pair = None
                if self.pair: self.pair['ready'] = False
            self.tell(); self.wake.wait(pause * random.uniform(.8, 1.3)); pause = min(900, pause * 2)

    def _tls(self):
        if not self.addr.startswith('https'): return None
        import ssl
        c = ssl.create_default_context()                                       # KARG's Python may not find the system's certificates on another Mac
        if not c.cert_store_stats().get('x509_ca') and os.path.isfile('/etc/ssl/cert.pem'): c.load_verify_locations('/etc/ssl/cert.pem')
        return c

    def _talk(self, ws):
        from websockets.exceptions import ConnectionClosed
        with self.lock:
            self.ws = ws; self.late = []
        first = json.loads(ws.recv(timeout=20))
        self.passed = str(first.get('pass') or '')
        if first.get('stopped'): self._stopped(); return
        with self.lock:
            self._list(); self._out({'t': 'stopcode', 'h': self._stop_hash()}); self._ticket()
        self.tell(); asked = 0; beat = time.monotonic(); wall = time.time() - beat; first_late = 0
        while True:
            with self.lock:
                if not self._needed(): self.ws = None; return               # said under the lock, so a new code is never handed to a line that is closing
            try: raw = ws.recv(timeout=1 if self.late else 5)
            except TimeoutError: raw = None
            except ConnectionClosed as e: self.over = e.rcvd.code if e.rcvd else 0; return
            now = time.monotonic()
            if abs(time.time() - now - wall) > 20: return                       # this Mac slept: the old connection is dead, make a new one
            if raw and raw != 'pong':
                try: self._got(json.loads(raw))
                except Exception as e: self.host.log('phone', repr(e)[:200])
            if raw: beat = now; asked = 0
            if self.late:
                first_late = first_late or now
                if now - first_late > 1: self._read_late(); first_late = 0
            if now - beat > 55 and not asked: self._out_raw('ping'); asked = now
            if asked and now - asked > 15: return
            if self.pair and not self.ask and self.pair['exp'] < time.time() - 5: self.pair = None; self.tell()

    def _out_raw(self, t):
        try: self.ws.send(t)
        except Exception: pass

    def _stop_hash(self): return sha('karg-stop|', self.d['stop']).hexdigest()

    def _got(self, m):
        k, c = m.get('t'), m.get('c')
        if k == 'stopped': return self._stopped()
        if k == 'stopcode' and m.get('h') == self._stop_hash():
            if m.get('ok'):
                if self.d.get('digits') != m.get('n'): self.d['digits'] = str(m.get('n')); self._save(); self.tell()
                return
            self.d.update(stop=self._words(), digits=''); self._save(); self._out({'t': 'stopcode', 'h': self._stop_hash()}); return self.tell()
        if k == 'late': self.late.append(m); return
        with self.lock:
            if k == 'open':
                self.conns[c] = {'c': c, 'kind': m.get('kind'), 'pid': m.get('pid') if m.get('kind') == 'phone' else None, 'ok': False, 'w': threading.Lock(), 'chat': None, 'sent': {}, 'lines': None, 'n': 0, 't': time.monotonic()}; return
            if k == 'gone':
                self._left(self.conns.pop(c, None))
                return self.tell()
            x = self.conns.get(c)
        if k != 'msg' or not x: return
        try:
            if 'from' not in x: self._hello(x, json.loads(unb64(m['d'])))
            else:
                r = x['from'].open(m['d'])
                if not isinstance(r, dict): raise ValueError('not a message')
                self._heard(x, r)
        except Exception as e:                                                 # a wrong key, a repeated or changed message: that connection ends
            self.host.log('phone', repr(e)[:200])
            with self.lock:
                self._drop(c, 'bad'); self._left(x)
            self.tell()

    def _left(self, x):
        """a phone that was being added left: its code is used up, so the window makes a new one"""
        if x and x['kind'] == 'pair' and not x['pid']: self.ask = self.pair = None

    def _hello(self, x, h):
        eph, e = new_key(), unb64(h['e'])
        if x['kind'] == 'pair':
            if not self.pair or self.pair['exp'] < time.time(): return self._drop(x['c'], 'code')
            x['pub'] = unb64(h['s']); x['from'], x['to'], x['number'] = agree('pair', self._key(), eph, e, x['pub'], self.pair['s'])
        else:
            p = self._phone(x['pid'])
            if not p: return self._drop(x['c'], 'removed')
            x['pub'] = unb64(p['pub']); x['from'], x['to'], _ = agree('phone', self._key(), eph, e, x['pub'])
        self._out({'t': 'msg', 'c': x['c'], 'd': b64(json.dumps({'e': b64(raw_pub(eph))}).encode())})
        self._tell(x, {'e': 'hi', 'mac': self.host.name()})

    def _heard(self, x, r):
        a = r.get('a')
        if not x['ok']:                                                        # its first locked message: only now is it proven who this is
            if x['kind'] == 'pair':
                if a != 'pair' or not self.pair or self.ask: raise ValueError('pair')
                name = ''.join(ch for ch in str(r.get('name') or 'Phone') if ch.isprintable())[:24].strip() or 'Phone'
                with self.lock: x['ok'] = True; self.ask = {'c': x['c'], 'number': x['number'], 'name': name}
                return self.tell()
            p = self._phone(x['pid'])
            if not p: raise ValueError('gone')
            self._tell(x, {'e': 'pass', 'pass': self.passed}); x['ok'] = True; x['chat'] = r.get('chat') if isinstance(r.get('chat'), str) else None; p['last'] = time.time(); self._save(); self.dirty.set(); return self.tell()
        p = x['pid'] and self._phone(x['pid'])
        if not p or a not in REQUESTS: raise ValueError('not allowed')
        t = time.monotonic(); x['n'] = x['n'] * .5 ** ((t - x['t']) / 5) + 1; x['t'] = t
        if x['n'] > 60: raise ValueError('too many')
        try: out = getattr(self, '_do_' + a)(x, p, r)
        except ValueError as e: out = {'e': 'no', 'text': str(e)}
        if out: self._tell(x, {**out, **({'id': r['id']} if isinstance(r.get('id'), str) else {})})
        self.dirty.set()

    # ---- everything a phone can ask for ----
    def _do_home(self, x, p, r): x['sent'] = {}; x['lines'] = None
    def _do_open(self, x, p, r): x['chat'] = str(r.get('chat') or ''); x['lines'] = None
    def _do_leave(self, x, p, r): x['chat'] = None; x['lines'] = None
    def _do_output(self, x, p, r): return {'e': 'output', 'chat': self.host.output(str(r.get('objective') or ''))}
    def _do_stop(self, x, p, r): self.host.stop(p['name']); return {'e': 'done'}

    def _do_send(self, x, p, r):
        self._send(p, r); return {'e': 'sent'}

    def _send(self, p, r):
        text, mid = str(r.get('text') or '').strip()[:20000], str(r.get('id') or '')
        if not text or not 8 <= len(mid) <= 40: raise ValueError('That message could not be read.')
        with self.lock:                                                        # sent twice on a bad connection: once is enough
            if mid in self.d['seen']: return
            self.d['seen'] = (self.d['seen'] + [mid])[-300:]; self._save()
        try: self.host.send(str(r.get('chat') or ''), text)
        except ValueError:
            with self.lock: self.d['seen'].remove(mid); self._save()
            raise

    def _do_deny(self, x, p, r):
        k = self._asked(r)
        if not k: raise ValueError('That question is already closed.')
        self.chals = {q: v for q, v in self.chals.items() if q[1] != k['id']}
        if not self.host.answer(k['id'], False, p['name']): raise ValueError('That question is already closed.')
        return {'e': 'done'}

    def _asked(self, r): return next((k for k in self.host.asks() if k['id'] == r.get('ask')), None)

    def _do_allow(self, x, p, r):
        k = self._asked(r); want = k and self.chals.pop((p['pid'], k['id']), None)
        if not k: raise ValueError('That question is already closed.')
        self.dirty.set()
        if k['strict'] or self.host.strict(): raise ValueError('Abliterated models need your OK on the Mac.')
        if not p.get('cred'): raise ValueError('This phone has no Face ID approval. Answer on your Mac.')
        if not want or want[1] != self._mark(k) or not passkey_ok(p['cred'], r.get('as') or {}, want[0], self.addr): raise ValueError('That could not be checked. Try again, or answer on your Mac.')
        if not self.host.answer(k['id'], True, p['name']): raise ValueError('That question is already closed.')
        return {'e': 'done'}

    def _mark(self, k): return sha(json.dumps([k['id'], k['name'], k['preview'], k['folder']])).hexdigest()

    def _chal(self, p, k):
        """the one-time question the phone signs for this very command"""
        m = self._mark(k); q = self.chals.get((p['pid'], k['id']))
        if not q or q[1] != m: q = self.chals[(p['pid'], k['id'])] = (b64(sha(secrets.token_bytes(32), p['pid'], m).digest()), m)
        return q[0]

    def _do_passkey(self, x, p, r):
        chal, x['chal'] = x.get('chal'), None                                  # once, right after it was let in on this Mac
        if not chal or p.get('cred') or x.get('until', 0) < time.time(): raise ValueError('Connect this phone again on your Mac to use Face ID.')
        try: cred = passkey_new(r.get('as') or {}, chal, self.addr)
        except (ValueError, KeyError, TypeError, AttributeError, struct.error, IndexError): raise ValueError('Face ID could not be set up. You can still answer on your Mac.')
        with self.lock: p['cred'] = cred; self._save()
        self.tell(); return {'e': 'faceid'}

    def _do_push(self, x, p, r):
        s = r.get('sub')
        if s is not None and not (isinstance(s, dict) and push_ok(s)): raise ValueError('Alerts could not be set up.')
        with self.lock: p['push'] = s and {k: s[k] for k in ('endpoint', 'p256dh', 'auth')}; self._save()

    def _do_bye(self, x, p, r): self.remove(p['pid'])

    # ---- messages that waited while this Mac was away ----
    def _read_late(self):
        with self.lock: todo, self.late = self.late, []
        good = []
        for m in todo:
            self._out({'t': 'ack', 'n': m.get('n')})
            try:
                p = self._phone(m['pid']); r = open_late(self._key(), unb64(p['pub']), p['pid'], m['d'])
                if r.get('kind') not in ('send', 'stop') or not -300 < time.time() - float(r['at']) < WAIT or r['id'] in self.d['seen']: continue
                good.append((r, p))
            except Exception as e: self.host.log('phone', 'late ' + repr(e)[:200])
        stop = max((float(r['at']) for r, _ in good if r['kind'] == 'stop'), default=0)
        for r, p in sorted(good, key=lambda g: (g[0]['kind'] != 'stop', float(g[0]['at']))):
            try:
                if r['kind'] == 'send' and float(r['at']) > stop: self._send(p, r); continue
                with self.lock: self.d['seen'] = (self.d['seen'] + [r['id']])[-300:]; self._save()       # also what is dropped: it must not come back later
                if r['kind'] == 'stop': self.host.stop(p['name'])              # what was written before a Stop is not started after it
            except ValueError as e: self.host.log('phone', str(e))

    # ---- keeping phones up to date: only what changed, at most about once a second ----
    def changed(self, kind=''):
        if self.running: self.dirty.set()

    def _show(self):
        while True:
            self.dirty.wait(); self.dirty.clear()
            with self.lock:
                if not self.running: self.showing = False; return
            try: self._alert(); self._update()
            except Exception as e: self.host.log('phone', repr(e)[:300])
            time.sleep(.7)

    def _update(self):
        with self.lock: live = [c for c in self.conns.values() if c['ok'] and c['pid']]
        if not live: return
        home, asks, seen = self.host.home(), self.host.asks(), {}
        for c in live:
            p = self._phone(c['pid'])
            if not p: continue
            face = bool(p.get('cred')); part = {'home': home, 'asks': [{**{f: k[f] for f in ('id', 'name', 'who', 'title', 'chat', 'preview', 'folder', 'why')}, 'can': face and not k['strict'],
                    'no': 'Abliterated models need your OK on the Mac.' if k['strict'] else '' if face else 'Answer on your Mac, or set up Face ID by connecting this phone again.',
                    **({'chal': self._chal(p, k), 'cred': p['cred']['id']} if face and not k['strict'] else {})} for k in asks]}
            for k, v in part.items():
                if c['sent'].get(k) != v: c['sent'][k] = v; self._tell(c, {'e': k, 'v': v})
            if c['chat']:
                if c['chat'] not in seen: seen[c['chat']] = self.host.chat(c['chat'])
                t, new = seen[c['chat']] or ('', None); old = c['lines']
                if new is None: self._tell(c, {'e': 'chat', 'chat': c['chat'], 'gone': True}); c['chat'] = None; continue
                i = next((i for i, (a, b) in enumerate(zip(old or [], new)) if a != b), min(len(old or []), len(new)))
                if old is None or len(old) != len(new) or i < len(new): self._tell(c, {'e': 'chat', 'chat': c['chat'], 'title': t, 'from': i if old is not None else 0, 'v': new[i:] if old is not None else new}); c['lines'] = new

    def _alert(self):
        """a question is waiting and no phone is looking: the phones that want it get "KARG needs you", nothing about what it is"""
        ids = {k['id'] for k in self.host.asks()}; new = ids - self.alerted; self.alerted = ids
        if not new: return
        with self.lock: here = {c['pid'] for c in self.conns.values() if c['ok']}; to = [p for p in self.phones if p.get('push') and p['pid'] not in here]
        for p in to: threading.Thread(target=self._push, args=(p,), daemon=True).start()

    def _push(self, p):
        s = p['push']
        try:
            q = urllib.request.Request(s['endpoint'], push_lock(s, '{"t":"KARG needs you"}'), {'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream', 'TTL': '3600', 'Urgency': 'high',
                                       'Topic': 'karg', 'User-Agent': 'KARG', 'Authorization': push_ticket(self._key('push'), s['endpoint'], self.addr)})
            urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=self._tls())).open(q, timeout=15).read(100)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):                                           # the phone turned alerts off
                with self.lock: p['push'] = None; self._save()
        except Exception as e: self.host.log('phone', 'alert ' + repr(e)[:200])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None


# ---------- what KARG does for a phone ----------
class Host:
    """the few things of the backend a phone reaches. g: the server module's own names"""
    def __init__(self, g):
        self.g = g; self.box = []; self.box_lock = threading.Lock(); self.moving = False

    def log(self, what, text): self.g['log_action'](what, {}, text)
    def name(self):
        import license
        if not hasattr(self, '_name'): self._name = 'Mac' if self.g['A'].mock else license.device_name()
        return self._name

    def license(self):
        import license
        return license.load().get('token') or ''

    def pro(self):
        """a paid plan, or a key for every model. Only so the window can say it: the relay decides by itself, from the license's signature"""
        import license
        t = self.license(); now = time.time()
        if getattr(self, '_pro', (None,))[0] != t or now - self._pro[1] > 60:
            p = license.check_token(t) if t else None
            self._pro = (t, now, bool(p and not p.get('free') and (p.get('plan') is True or '*' in (p.get('models') or []))))
        return self._pro[2]

    def renew(self):
        """a plan that was paid again has a newer license: get it before trying the relay again"""
        import license
        try: license.refresh()
        except Exception as e: self.log('phone', repr(e)[:200])
        self._pro = (None,)

    def strict(self): return bool(self.g['state'].get('strict'))

    def home(self):
        import library
        g, s = self.g, self.g['state']; v = g['arena_view'](); c = g['current']['chat']
        def item(i): return {'title': i['title'], 'chat': i['chat'], 'state': i['state'], 'agents': [{'name': a['name'], 'state': a['state'], 'ai': a['ai']} for a in i['agents']]}
        return {'mac': self.name(), 'busy': bool(s['busy'] and s['phase'] == 'ready'), 'ready': s['phase'] == 'ready', 'chat': c['id'] if c else None, 'waiting': len(g['waiting']()) + len(self.box),
                'objectives': [{'id': o['id'], 'name': o['name'], 'items': [item(i) for i in o['items']], 'state': o['output']['state'], 'chat': o['output']['chat'], 'goal': (o.get('goal') or {}).get('state')} for o in v['objectives']],
                'loose': [item(i) for i in v['loose']], 'chats': [{'id': x['id'], 'title': x['title']} for x in library.list_chats(limit=12)]}

    def chat(self, cid):
        import library
        c = self.g['current']['chat']
        if c and c['id'] == cid: return c['title'], lines(list(self.g['history']))
        try: d = library.get_chat(cid)
        except ValueError: d = None
        return (d.get('title') or 'Chat', lines(d.get('history') or [])) if d else None

    def asks(self):
        g = self.g; a = g['agent']; c = g['current']['chat']; w = (g['now']['who'] or {}).get('name')
        if not a: return self.kept()
        ev = {e.get('id'): e for e in list(g['history']) if e.get('type') == 'approval'}; out = []
        for i, k in list(a.approvals.items()):
            e = ev.get(i)
            if not e or k[0].is_set(): continue
            args = e.get('args') if isinstance(e.get('args'), dict) else {}
            what = 'Run this command on your Mac?' if e['name'] in ('run', 'Bash') else f'Let it use {str(e["name"]).replace("_", " ")}?'
            out.append({'id': i, 'name': e['name'], 'who': w or 'KARG', 'title': what, 'chat': c['id'] if c else None, 'preview': str(e.get('preview') or args.get('command') or '')[:4000], 'folder': str(g['state']['workspace']).replace(os.path.expanduser('~'), '~', 1),
                        'why': str(e.get('why') or '')[:400], 'strict': bool(e.get('strict')) or self.strict()})
        return out + self.kept()

    def kept(self):
        """the questions a goal keeps for the person while it goes on with other parts (goal.py)"""
        import arena, goal
        chats = {o['id']: o.get('output') for o in arena.load()}; out = []
        for oid, g in goal.load().items():
            if oid not in chats or g['state'] == 'done': continue
            for a in goal.open_asks(g):
                out.append({'id': f'goal:{oid}:{a["id"]}', 'name': a['name'], 'who': a.get('who') or 'KARG', 'title': 'Run this command on your Mac?' if a['name'] in ('run', 'Bash') else f'Let it use {str(a["name"]).replace("_", " ")}?', 'chat': chats[oid],
                            'preview': a['preview'], 'folder': '', 'why': str(a.get('why') or '')[:400], 'strict': a.get('strict', True)})
        return out

    def answer(self, i, ok, who):
        if i.startswith('goal:'):
            _, oid, q = i.split(':', 2)
            try: self.g['goal_act']('answer', {'id': oid, 'q': q, 'allow': bool(ok)}); return True
            except ValueError: return False
        a = self.g['agent']; k = a and a.approvals.get(i)
        if not k or k[0].is_set(): return False
        a.approve(i, bool(ok), False)                                          # this one time, never "always"
        self.g['emit']({'type': 'phone_answer', 'id': i, 'allow': bool(ok)}); self.g['emit']({'type': 'notice', 'text': f'{"Allowed" if ok else "Denied"} from {who}.'}); return True

    def stop(self, who):
        g = self.g
        with self.box_lock: self.box = []
        if g['goal_now']['run']: g['goal_act']('stop', {'id': g['goal_now']['run']})      # a goal that works for hours stops too, also between two steps
        if g['state']['busy']:
            g['halt'].set(); g['agent'] and g['agent'].stop.set(); g['emit']({'type': 'status', 'state': 'stopping'}); g['emit']({'type': 'notice', 'text': f'Stopped from {who}.'})

    def output(self, oid):
        r = self.g['arena_do']('output', {'id': oid}); return r['chat']

    def send(self, cid, text):
        """the open chat gets it like a message typed in the window. Another chat is opened first, once KARG is free"""
        import library
        c = self.g['current']['chat']
        if not (c and c['id'] == cid):
            try: there = library.get_chat(cid)
            except ValueError: there = None
            if not there: raise ValueError('That chat is gone.')
        with self.box_lock:
            self.box.append((cid, text))
            if self.moving: return
            self.moving = True
        threading.Thread(target=self._move, daemon=True).start()

    def _move(self):
        g = self.g; s = g['state']
        while True:
            with self.box_lock:
                if not self.box: self.moving = False; return
                cid, text = self.box[0]
            c = g['current']['chat']; here = bool(c and c['id'] == cid)
            if s['phase'] != 'ready' or g['agent'] is None: time.sleep(.3); continue
            if not here: g['goal_room']()                                      # a goal at work makes room, as when the person opens a chat on the Mac
            if s['busy'] and not here: time.sleep(.3); continue
            if not here:
                g['shared']['next'] = None; g['switch_chat'](cid); c = g['current']['chat']
                if not (c and c['id'] == cid):
                    with self.box_lock: self.box = [b for b in self.box if b[0] != cid]
                    g['emit']({'type': 'notice', 'text': 'A message from your phone could not be delivered: its chat did not open.'}); continue
            with self.box_lock:
                if not self.box or self.box[0] != (cid, text): continue        # Stop came in between
                self.box.pop(0)
            g['used_at'][0] = time.time()
            if g['goal_now']['run']: import goal; goal.put(g['goal_now']['run'], idle=0)
            with g['inbox'].lock:
                g['inbox'].put({'id': next(g['msg_ids']), 'text': text, 'images': []})
                if s['busy']: g['emit']({'type': 'waiting', **g['waiting']()[-1]})
                else:
                    s['busy'] = True; g['agent'].stop.clear(); threading.Thread(target=g['run_send'], daemon=True).start()


SHOWS = {'question', 'answered', 'goal', 'goal_step', 'goal_end', 'text', 'tool', 'approval', 'notice', 'error', 'user', 'done', 'switch', 'result', 'friend', 'idle', 'chat', 'waiting', 'phone_answer', 'library', 'hello', 'status', 'ready', 'blocked', 'cover'}


def begin(g):
    """called once by the server when it starts"""
    import goal
    addr = os.environ.get('KARG_PHONE_ADDR') or ADDR; goal.STRICT = lambda: bool(g['state'].get('strict'))
    r = Remote(Host(g), addr, lambda: g['emit']({'type': 'phone'}))
    class Ear:                                                                  # stands among the windows that hear every event
        def put(self, ev):
            if ev.get('type') in SHOWS: r.changed()
    with g['L']: g['listeners'].append(Ear())
    r.start(); return r


def api(r, what, b):
    """the window's own buttons (local, with the window's token)"""
    if what == 'connect': return r.pair_start()
    if what == 'cancel': r.pair_stop()
    elif what == 'allow': r.allow(b.get('ok') is True)
    elif what == 'remove': r.remove(str(b.get('pid')))
    elif what == 'sleep': r.asleep()
    elif what == 'noted': r.d.pop('note', None); r._save()
    else: raise ValueError('KARG could not do that.')
    return r.status()
