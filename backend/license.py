"""KARG's license: a key the user types once; KARG trades it with the license server for a signed token, and the server
gives that token short-lived links to the model files. Users never see where the files are stored.

- LICENSE_URL: the license server. Empty = licensing off.
- PUBLIC_KEY: the server's Ed25519 public key. KARG checks every token with it,
  so a token can't be forged or edited, and it names this Mac, so a copied token is useless elsewhere.
- The token lasts TOKEN_DAYS (set on the server, 14 by default): KARG works offline that long, and renews it at each
  launch when online. A revoked or expired key stops working at the next renewal.
- The 35B is free: start_free() trades nothing but this Mac's id for a signed token that covers only that model.
- Plans ($ a month or a year): this Mac pays on a Stripe page in the browser and unlocks by itself, no key. Every check asks
  the server again (plan_check): paid gives a token of up to 7 days, never past the paid time; anything else goes back to the
  free 35B. license.json keeps `plan` (a secret only this Mac has, the last answer) and `free_token`, so the 35B still
  works offline the moment a plan ends. The engine reads `token` only."""
import os, re, json, time, base64, hashlib, platform, secrets, subprocess, threading, urllib.request, urllib.error

LICENSE_URL = 'https://kern-license.kernharness.workers.dev'
PUBLIC_KEY = '6aNTbtYJ6uEchrjzOpru3_d_3YsJVDgHsbkZHeCW05w'                                          # base64url Ed25519 public key
SUPPORT = os.path.expanduser('~/Library/Application Support/KARG')
TESTING = '__compiled__' not in globals()      # the shipped app takes no server, key or file from outside
FILE = TESTING and os.environ.get('KERN_LICENSE_FILE') or os.path.join(SUPPORT, 'license.json')
FREE_MODEL = 'qwen36-35b'
APP_VERSION = '0.7.6'
UA = f'KARG/{APP_VERSION}'


class LicenseError(Exception):
    def __init__(self, text, code=''):
        super().__init__(text); self.code = code


def server():
    return (TESTING and os.environ.get('KERN_LICENSE_URL') or LICENSE_URL).rstrip('/')


def public_key():
    return TESTING and os.environ.get('KERN_LICENSE_PUBKEY') or PUBLIC_KEY


def enabled():
    return bool(server() and public_key())


# ---------- Ed25519 signature check (RFC 8032), pure Python: one check per launch, ~10 ms ----------
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _xrecover(y):
    xx = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p)
    x = pow(xx, (_p + 3) // 8, _p)
    if (x * x - xx) % _p:
        x = x * _I % _p
    if x % 2:
        x = _p - x
    return x


_By = 4 * pow(5, _p - 2, _p) % _p
_B = (_xrecover(_By), _By, 1, _xrecover(_By) * _By % _p)


def _add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p; B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p; D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P); s >>= 1
    return Q


def _eq(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _decode(s):
    y = int.from_bytes(s, 'little'); sign = y >> 255; y &= (1 << 255) - 1
    if y >= _p:
        return None
    x = _xrecover(y)
    if (y * y - x * x - 1 - _d * x * x * y * y) % _p:      # not on the curve
        return None
    if x == 0 and sign:
        return None
    if x & 1 != sign:
        x = _p - x
    return (x, y, 1, x * y % _p)


def ed25519_verify(pub, msg, sig):
    if len(pub) != 32 or len(sig) != 64:
        return False
    A = _decode(pub); R = _decode(sig[:32]); S = int.from_bytes(sig[32:], 'little')
    if A is None or R is None or S >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(sig[:32] + pub + msg).digest(), 'little') % _L
    return _eq(_mul(S, _B), _add(R, _mul(h, A)))


def _b64u(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


# ---------- this Mac ----------
def device_id():
    """a stable id for this Mac, without sending its hardware serial: sha256 of the hardware UUID"""
    uid = ''
    try:
        out = subprocess.run(['/usr/sbin/ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'], capture_output=True, text=True, timeout=5).stdout
        uid = next((l.split('"')[-2] for l in out.splitlines() if 'IOPlatformUUID' in l), '')
    except Exception:
        pass
    return hashlib.sha256(('kern-device|' + (uid or platform.node())).encode()).hexdigest()


def device_name():
    try:
        return subprocess.run(['/usr/sbin/scutil', '--get', 'ComputerName'], capture_output=True, text=True, timeout=5).stdout.strip() or 'Mac'
    except Exception:
        return 'Mac'


# ---------- token ----------
def check_token(token, dev=None):
    """the token's payload if its signature is good, it is for this Mac and not expired; else None"""
    try:
        body, sig = token.split('.')
        if not ed25519_verify(_b64u(public_key()), body.encode(), _b64u(sig)):
            return None
        p = json.loads(_b64u(body))
    except Exception:
        return None
    if p.get('dev') != (dev or device_id()) or p.get('exp', 0) < time.time():
        return None
    return p


def load():
    try:
        return json.load(open(FILE))
    except Exception:
        return {}


LOCK = threading.RLock()                     # the plan watcher and the window's requests both write license.json
KEEP = ('plan', 'free_token', 'free_got')


def save(d):
    os.makedirs(SUPPORT, exist_ok=True)
    tmp = FILE + '.tmp'
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as fh:
        json.dump(d, fh)
    os.replace(tmp, FILE)


def _call(method, path, body=None, token=None, timeout=20):
    h = {'Content-Type': 'application/json', 'User-Agent': UA}
    if token:
        h['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(server() + path, method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read())
        except Exception:
            j = {}
        raise LicenseError(j.get('error') or f'The license server answered {e.code}.', j.get('code', str(e.code)))
    except (urllib.error.URLError, TimeoutError, OSError):
        raise LicenseError('KARG could not reach its license server. Check the internet connection and try again.', 'offline')


def _kept():
    d = load(); return {k: d[k] for k in KEEP if k in d}


def activate(key):
    key = ''.join(key.upper().split())
    r = _call('POST', '/v1/activate', {'key': key, 'device': device_id(), 'device_name': device_name(), 'app': APP_VERSION})
    p = check_token(r['token'])
    if not p:
        raise LicenseError('The license server sent a token KARG could not check. Update KARG and try again.', 'token')
    with LOCK:
        save({**_kept(), 'key': key, 'token': r['token'], 'license': r.get('license', {}), 'checked': time.time()})
    return status()


def start_free():
    """the free 35B: sends this Mac's id and the app version, no key, name or Mac name"""
    try:
        r = _call('POST', '/v1/free', {'device': device_id(), 'app': APP_VERSION})
    except LicenseError as e:
        if e.code == 'route':                   # a license server from before the free version
            raise LicenseError('The free version is not open yet. If you have a license key, enter it below.', 'free_off')
        raise
    if not check_token(r['token']):
        raise LicenseError('The license server sent a token KARG could not check. Update KARG and try again.', 'token')
    with LOCK:
        save({**_kept(), 'free': True, 'token': r['token'], 'got': time.time(), 'checked': time.time(), 'free_token': r['token'], 'free_got': time.time()})
    return status()


def refresh():
    """renews the token (at launch, when online). Returns status(); a revoked/expired key is cleared here."""
    d = load()
    if (d.get('plan') or {}).get('state') in PAID:
        if not on_plan():
            try:
                plan_check()
            except LicenseError:
                _settle()
        return status()
    if not d.get('key'):
        p = check_token(d['token']) if d.get('free') and d.get('token') else None
        if d.get('free') and (not p or p['exp'] - time.time() < (p['exp'] - d.get('got', 0)) / 2):    # past half its life: no contact before that
            try:
                return start_free()
            except LicenseError as e:
                if not p:
                    d['problem'] = str(e); save(d)
        return status()
    try:
        return activate(d['key'])
    except LicenseError as e:
        if e.code in ('revoked', 'expired', 'not_found', 'seats'):
            d['token'] = ''; d['problem'] = str(e); save(d)
        return status()


def deactivate():
    d = load()
    if d.get('key'):
        try:
            _call('POST', '/v1/deactivate', {'key': d['key'], 'device': device_id()}, timeout=10)
        except LicenseError:
            pass
    with LOCK:
        k = _kept()
        if k:
            save(k); _settle(); return
        try:
            os.remove(FILE)
        except OSError:
            pass


# ---------- plans ----------
PAID = ('active', 'ending', 'past_due')          # the server's answers that unlock the models
WHY = {'ended': 'Your plan ended, so this Mac is back on the free KARG 35B. Your chats are still here.',
       'moved': 'Your plan moved to another Mac, so this one is back on the free KARG 35B.',
       'unpaid': "Your last payment didn't go through, so the paid models are locked. Update your card to unlock them again.",
       'none': 'KARG could not find a plan for this Mac.'}


def _payload(d):
    return check_token(d['token']) if d.get('token') else None


def on_plan():
    p = _payload(load()); return bool(p and p.get('plan'))


def _settle():
    """when the token in use has ended: back to the free pass kept beside it, so the 35B keeps working offline"""
    with LOCK:
        d = load()
        if not _payload(d) and d.get('free_token') and check_token(d['free_token']):
            d.update(token=d['free_token'], free=True, got=d.get('free_got', 0)); save(d)
        return d


def _plan_body(**more):
    """this Mac's id and its own secret: only the KARG that paid can open the page with the card and receipts"""
    with LOCK:
        d = load(); pl = d.setdefault('plan', {})
        if not pl.get('proof'):
            pl['proof'] = secrets.token_urlsafe(32); save(d)
    return {'device': device_id(), 'proof': pl['proof'], **({'session': pl['session']} if pl.get('session') else {}), **more}


def _note(**kv):
    with LOCK:
        d = load(); d.setdefault('plan', {}).update(kv); save(d)


def plans():
    """{'on', 'prices': {'month': {'cents'}, 'year': {'cents'}}, 'move'}; off with a license server from before plans"""
    try:
        return _call('GET', '/v1/plans', timeout=10)
    except LicenseError as e:
        if e.code == 'route':
            return {'on': False}
        raise


def _page(url, host):
    """only ever open the payment service's own pages (or the test server's)"""
    if re.match(r'https://(' + host + r')\.stripe\.com/', url or '') or (TESTING and str(url).startswith('http://127.0.0.1:')):
        return url
    raise LicenseError('KARG got a payment link it does not recognize, so it did not open it.', 'link')


def plan_start(plan, agreed):
    r = _call('POST', '/v1/plan/start', _plan_body(plan=plan, agreed=agreed is True), timeout=40)
    url = _page(r.get('url'), 'checkout')
    _note(session=r['session'], waiting=time.time() + 3900)
    return url


def plan_manage(cancel=False):
    url = _page(_call('POST', '/v1/plan/manage', _plan_body(cancel=bool(cancel)), timeout=40).get('url'), 'billing')
    _note(looked=time.time())                      # they may cancel or fix a card there: check more often for a while
    return url


def plan_move(email, invoice):
    """moves a running plan to this Mac: the email and an invoice number from Stripe's receipt prove whose it is"""
    _call('POST', '/v1/plan/move', _plan_body(email=str(email).strip(), invoice=str(invoice).strip()), timeout=40)
    _note(waiting=time.time() + 120)               # plan_watch checks at once and tells the window


def plan_stop_waiting():
    _note(waiting=0)


def plan_waiting():
    """True while a payment page is open"""
    return enabled() and (load().get('plan') or {}).get('waiting', 0) > time.time()


def plan_check():
    """asks the server about this Mac's plan and keeps what it says. Raises LicenseError when it can't be asked"""
    if not (load().get('plan') or {}).get('proof'):
        return status()
    r = _call('POST', '/v1/plan', _plan_body(), timeout=40)
    paid = r.get('state') in PAID and check_token(r.get('token') or '')
    if r.get('state') in PAID and not paid:
        raise LicenseError("KARG could not check the plan's pass. Set this Mac's date and time, then try again.", 'token')
    with LOCK:
        d = load(); pl = d.setdefault('plan', {}); pl['checked'] = time.time()
        old = _payload(d)
        if paid:
            if old and old.get('free'):
                d.update(free_token=d['token'], free_got=d.get('got', 0))
            d['token'] = r['token']; d.pop('free', None); d.pop('problem', None)
            pl.update(state=r['state'], info=r.get('plan') or {}, waiting=0)
        elif r.get('state') != 'pending':
            had = pl.get('state') in PAID
            if had or r['state'] in ('unpaid', 'ended', 'moved'):
                if had: pl['session'] = ''
                pl.update(state=r['state'], info=r.get('plan') or pl.get('info') or {})
            if old and old.get('plan'):
                d['token'] = ''
        save(d)
    if paid:
        _spare(); return status()
    if not _payload(load()):
        if load().get('key'):
            try:
                return activate(load()['key'])
            except LicenseError:
                pass
        _settle()
        if not _payload(load()):
            try:
                start_free()
            except LicenseError:
                pass
    return status()


def _spare():
    """keeps a fresh free pass beside the plan's"""
    d = load(); p = check_token(d['free_token']) if d.get('free_token') else None
    if p and p['exp'] - time.time() > (p['exp'] - d.get('free_got', 0)) / 2:
        return
    try:
        t = _call('POST', '/v1/free', {'device': device_id(), 'app': APP_VERSION})['token']
        if check_token(t):
            with LOCK:
                d = load(); d.update(free_token=t, free_got=time.time()); save(d)
    except LicenseError:
        pass


def plan_status(d):
    """for the window: {'state', 'text', 'interval', 'cents', 'renews', 'ends', 'until', 'waiting'}; None if never used"""
    pl = d.get('plan') or {}
    if not pl.get('state') and not plan_waiting():
        return None
    st = pl.get('state', ''); live = on_plan()
    if st in PAID and not live:
        st, text = 'unchecked', "KARG couldn't check your plan for a while, so the paid models are locked. Connect to the internet and KARG checks by itself."
    else:
        text = WHY.get(st, '')
    return {**(pl.get('info') or {}), 'state': st, 'text': text, 'waiting': plan_waiting()}


def status():
    """{'on': licensing is used, 'ok': licensed now, 'owner', 'expires', 'key_hint', 'problem'}"""
    if not enabled():
        return {'on': False, 'ok': True}
    d = _settle(); p = _payload(d)
    return {'on': True, 'ok': bool(p), 'owner': (p or {}).get('owner') or d.get('license', {}).get('owner', ''),
            'expires': d.get('license', {}).get('expires'), 'token_exp': (p or {}).get('exp'),
            'plan': 'none' if not p else 'free' if p.get('free') else 'paid' if p.get('plan') else 'key', 'sub': plan_status(d),
            'key_hint': ('…' + d['key'][-5:]) if d.get('key') else '', 'problem': d.get('problem', '') if not p else ''}


def token():
    d = _settle(); t = d.get('token', '')
    return t if t and check_token(t) else ''


def model_of(choice):
    """the license's id for a choice in the model menu; None for the person's own Ollama or LM Studio models"""
    return FREE_MODEL if choice == 'kern' else choice[5:] if choice.startswith('kern:') else None


def allows(model_id):
    """may this Mac run that model? Any good token covers the 35B; the engine checks the same thing again itself"""
    if model_id is None or not enabled():
        return True
    p = check_token(token())
    return bool(p) and (model_id == FREE_MODEL or any(m in ('*', model_id) for m in p.get('models', [])))


def models():
    return [m for m in _call('GET', '/v1/models', token=token())['models'] if m['id'] == FREE_MODEL]     # the engine here runs only this one


def manifest(model_id):
    """the model's manifest with fresh signed links (they expire after a few hours; ask again to resume)"""
    return _call('POST', '/v1/download', {'model': model_id}, token=token(), timeout=30)
