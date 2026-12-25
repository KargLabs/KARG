"""The Set up button: gets a company's own program onto this Mac and starts its own sign-in, so nobody has to open Terminal.

Install: the installer script the company publishes, fetched over https from the company's address and run unchanged, after the person
pressed the button on a screen that names the address. No administrator password. Sign-in: the program's own login command, which opens the
company's page in the browser. What the person types there goes to the company; KARG sees only whether the program says it is signed in.
One at a time: some installers write the same files, and two sign-in pages at once are confusing.

An agent can bring its own installer: AGENTS[...]['script'] = (address, arguments). Facts about plans were read on the companies' pages 2026-12-24."""
import fcntl, os, pty, re, signal, struct, subprocess, tempfile, termios, threading, time
from urllib.parse import urlparse
import cloud

SCRIPT = {'agent:claude': ('https://claude.ai/install.sh', []), 'agent:chatgpt': ('https://chatgpt.com/codex/install.sh', []),
          'agent:antigravity': ('https://antigravity.google/cli/install.sh', [])}
ABOUT = {'agent:claude': 'Needs Claude Pro or higher. Free Claude accounts do not include it.',
         'agent:chatgpt': 'Needs ChatGPT Plus or higher. Free accounts get Codex only in the ChatGPT app.',
         'agent:antigravity': 'Free Google accounts work, with a weekly limit.',
         'agent:copilot': 'Free GitHub accounts work, with a small monthly limit.',
         'agent:opencode': 'Has free models. Some of them keep what you send.',
         'agent:grok': 'Free accounts work, with a small limit.'}
MENU = {'agent:opencode'}                                # its sign-in is a list to pick from, which only works in Terminal
QUIET = {'CODEX_NON_INTERACTIVE': '1'}                   # Codex: no questions at the end of the installer
INSTALL_WAIT, SIGNIN_WAIT, SLOW = 1200, 900, 8           # SLOW: seconds until the window offers Terminal as well
CODE = re.compile(r'\b([A-Z0-9]{4}-[A-Z0-9]{4,5})\b')     # a one-time code to type on the company's page
ANSI = re.compile(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b.')

emit = lambda ev: None                                   # server.py sets these two
signed_in = lambda aid: None
_jobs, _turn, _lock = {}, threading.Lock(), threading.Lock()


class Refused(Exception):
    """signed in, but the company does not let this account use its AI: signing in again with it would not help"""


class Stopped(Exception): pass
class Problem(Exception): pass


def script(aid):
    return cloud.AGENTS[aid].get('script') or SCRIPT.get(aid)


def _env(aid):
    return {**(cloud.env(aid) if 'drop' in cloud.AGENTS[aid] else cloud.env()), **QUIET}


def _public(aid):
    j = _jobs.get(aid)
    return {k: j[k] for k in ('step', 'text', 'code', 'url')} if j else None


def refused(aid):
    a = cloud.AGENTS[aid]; return (a.get('account') or ('', f'You are signed in, but {a["company"]} says this account cannot use {a["label"]}. Sign in with another account.'))[1]


def listing():
    st = cloud.statuses(True)
    return [{'id': a, 'label': v['label'], 'company': v['company'], 'page': v['page'], 'about': v.get('about') or ABOUT.get(a, ''), **st[a],
             'from': urlparse(script(a)[0]).hostname if script(a) else '', 'refused': refused(a), 'fix': (v.get('account') or ('',))[0], 'job': _public(a)} for a, v in cloud.AGENTS.items()]


def _say(aid, step, text='', code='', url=''):
    _jobs[aid].update(step=step, text=text, code=code, url=url)
    emit({'type': 'agent_setup', 'id': aid, 'label': cloud.AGENTS[aid]['label'], **_public(aid)})


def start(aid):
    if aid not in cloud.AGENTS: raise ValueError('no such agent')
    with _lock:
        if (_jobs.get(aid) or {}).get('live'): return
        _jobs[aid] = {'live': True, 'stop': threading.Event(), 'term': threading.Event(), 'step': 'wait', 'text': '', 'code': '', 'url': ''}
    threading.Thread(target=_run, args=(aid, _jobs[aid]), daemon=True).start()


def stop(aid):
    j = _jobs.get(aid)
    if j: j['stop'].set()


def stop_all():
    for j in list(_jobs.values()): j['stop'].set()
    for p in list(_procs): _end(p)


def _run(aid, j):
    a = cloud.AGENTS[aid]; got = False
    try:
        _say(aid, 'wait')
        while not _turn.acquire(timeout=.2):
            if j['stop'].is_set(): raise Stopped()
        got = True
        if j['stop'].is_set(): raise Stopped()
        s = cloud.status(aid, True)['state']
        if s in ('missing', 'old'):
            _say(aid, 'install'); _install(aid, j)
            s = cloud.status(aid, True)['state']
            if s == 'missing': raise Problem(f'{a["company"]}\'s installer finished, but KARG cannot find {a["label"]}.')
            if s == 'old': raise Problem(f'{a["label"]} is still a version that is too old to use here.')
        if s == 'account': raise Refused()
        if s != 'ready':
            _say(aid, 'signin'); _signin(aid, j)
        signed_in(aid); _say(aid, 'ready')
    except Stopped: _say(aid, 'stopped')
    except Refused: _say(aid, 'refused', refused(aid))
    except Problem as e: _say(aid, 'failed', str(e))
    except Exception as e: _say(aid, 'failed', f'KARG could not set up {a["label"]}: {str(e)[:200]}')
    finally:
        j['live'] = False
        if got: _turn.release()


# ---------- programs ----------
_procs = set()


def _end(p):
    if p.poll() is None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for pid in cloud._children(p.pid):
                try: os.kill(pid, sig)
                except OSError: pass
            try: os.killpg(p.pid, sig)
            except OSError: pass
            try: p.wait(3); break
            except subprocess.TimeoutExpired: pass
    _procs.discard(p)


def _watch(p, j, wait, each=lambda: False):
    """until the program ends, `each` says it is enough, the person stops it, or time is up. Returns whether time was left"""
    end = time.time() + wait
    try:
        while p.poll() is None and not each():
            if j['stop'].wait(.2): raise Stopped()
            if time.time() > end: return False
        return True
    finally: _end(p)


def _last(text):
    lines = [l.strip() for l in ANSI.sub('', text).replace('\r', '\n').splitlines() if l.strip()]
    return lines[-1][:240] if lines else ''


def _install(aid, j):
    a = cloud.AGENTS[aid]; made = script(aid)
    if not made: raise Problem(f'{a["company"]} has no installer KARG can run. Its install page: {a["page"]}')
    url, args = made
    if urlparse(url).scheme != 'https': raise Problem('The installer address is not secure.')
    with tempfile.TemporaryDirectory(prefix='karg-setup-') as d:
        f = os.path.join(d, 'install.sh'); test = os.environ.get('KARG_SETUP_SCRIPT')      # tests: a made-up installer
        # the whole script first, then run: a connection that breaks halfway never leaves half a script running
        get = ['/bin/cp', test, f] if test else ['/usr/bin/curl', '-fsSL', '--proto', '=https', '--proto-redir', '=https', '--connect-timeout', '20', '--max-time', '90', '--max-filesize', '2000000', '-o', f, url]
        p = subprocess.Popen(get, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=_env(aid)); _procs.add(p)
        _watch(p, j, 100)
        body = open(f, 'rb').read(200) if os.path.exists(f) else b''
        if p.returncode or not body.startswith(b'#!'): raise Problem(f'KARG could not get the installer from {urlparse(url).hostname}. Check the internet connection and try again.')
        with open(os.path.join(d, 'out'), 'w+b') as out:
            p = subprocess.Popen(['/bin/bash', f, *args], cwd=d, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, env=_env(aid)); _procs.add(p)
            done = _watch(p, j, INSTALL_WAIT); out.seek(0); said = _last(out.read()[-6000:].decode('utf-8', 'replace'))
        if not done: raise Problem(f'{a["company"]}\'s installer took too long, so KARG stopped it.')
        if p.returncode: raise Problem(f'{a["company"]}\'s installer did not finish.' + (f' It said: {said}' if said else ''))


def _ready(aid, every):
    """a check that asks the program again at most every so many seconds"""
    last = [time.time()]
    def go():
        if time.time() - last[0] < every: return False
        last[0] = time.time(); return cloud.status(aid, True)['state'] == 'ready'
    return go


def _choices(t):
    """the lines of a menu the program shows (Grok Build asks which page to open), or []. Only while it waits: once chosen, a tick line follows"""
    i = t.rfind('\u25b6')
    if i < 0 or '\u2713' in t[i:] or 'Enter' not in t[i:]: return []
    i = t.rfind('\n', 0, i) + 1; head = t[:i].rstrip('\n').split('\n'); top = []
    while head and head[-1].startswith('  ') and head[-1].strip(): top.insert(0, head.pop())
    out = []
    for l in top + t[i:].split('\n'):
        if not l.strip(): break
        out.append((l.strip().lstrip('\u25b6').strip()[:60], '\u25b6' in l))
    return out


def _page(t):
    """the sign-in page's whole address, when the program printed one"""
    u = re.findall(r'https://[^\s"\'<>]+', t); return next((x for x in u if re.search(r'login|auth|device|oauth', x)), u[0] if u else '')[:4000]


def to_terminal(aid):
    j = _jobs.get(aid)
    if j and j.get('live'): j['term'].set()


def _in_terminal(aid, j):
    cloud.sign_in(aid); _say(aid, 'terminal'); check = _ready(aid, 15); end = time.time() + SIGNIN_WAIT
    while not check():
        if (cloud._seen.get(aid) or (0, {}))[1].get('state') == 'account': raise Refused()
        if j['stop'].wait(.5): raise Stopped()
        if time.time() > end: raise Problem('The sign-in took too long.')


def _signin(aid, j):
    a = cloud.AGENTS[aid]; getattr(cloud, '_needs', set()).discard(aid)
    if aid in MENU: return _in_terminal(aid, j)
    up, down = pty.openpty()                              # the login commands expect a terminal
    fcntl.ioctl(down, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 2000, 0, 0))      # wide, so that no address is broken over two lines
    p = subprocess.Popen([cloud.find(aid), *a['login'].split()], cwd=cloud.HOME, stdin=down, stdout=down, stderr=down, start_new_session=True, env={**_env(aid), 'TERM': 'xterm-256color'})
    _procs.add(p); os.close(down); said = ['']; t0 = time.time(); shown = [None]; pressed = [False]
    def read():
        while True:
            try: b = os.read(up, 4096)
            except OSError: break
            if not b: break
            said[0] = (said[0] + b.decode('utf-8', 'replace'))[-12000:]
    def press(b):
        try: os.write(up, b)
        except OSError: pass
    def look():
        """answers the program's menu with the line KARG knows (its page takes every kind of account), and tells the window its code, its page, or after a while that nothing came"""
        t = ANSI.sub('', said[0]).replace('\r', '')
        if not pressed[0] and re.search(r'press (enter|return|any key)', t, re.I): pressed[0] = True; press(b'\r')
        ch = _choices(t); n = next((i for i, c in enumerate(ch) if c[0] == a.get('choose')), None)
        if n is not None:
            now = next((i for i, c in enumerate(ch) if c[1]), 0); step = b'\x1b[B' if n > now else b'\x1b[A'
            for _ in range(abs(n - now)): press(step); time.sleep(.15)
            press(b'\r'); said[0] = ''; t = ''
        c = CODE.search(t); new = (c[1] if c else '', _page(t), time.time() - t0 > SLOW)
        if new != shown[0]:
            shown[0] = new; _say(aid, 'signin', 'slow' if new[2] else '', new[0], new[1])
        return j['term'].is_set()
    threading.Thread(target=read, daemon=True).start()
    try: done = _watch(p, j, SIGNIN_WAIT, look)
    finally:
        try: os.close(up)
        except OSError: pass
    if j['term'].is_set(): return _in_terminal(aid, j)
    s = cloud.status(aid, True)['state']
    if s == 'account': raise Refused()
    if s != 'ready':
        raise Problem('The sign-in took too long, so KARG stopped waiting.' if not done else f'{a["label"]} is still not signed in. Try again, or sign in through Terminal.')
