"""Shows the browser KARG's model is using, live, in a panel inside the window, and lets the person use it too.

KARG does not have a browser of its own. The Browser tool (Playwright MCP) already drives Chrome; this only watches it.
A small page hook, loaded by the Browser tool itself, sends pictures of the current page here, and ui/browser.js draws them.

Only the person's own clicks and typing in the panel come through here. The model has no way in: each of its browser steps still
goes through registry.call and needs_approval. In the Abliterated mode (safety.py) the panel only shows the page: server.py
refuses the person's clicks too, except closing or choosing a tab, so nothing reaches the browser there except steps they allowed.

  - no debugging port is opened; the hook connects to KARG, with a key that is good for this panel and nothing else
  - what the person types is passed on and never logged
  - only the latest picture is kept, in memory, never on disk; none are taken while the panel is closed"""
import base64, os, re, secrets, threading, time, urllib.parse

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
KEY = secrets.token_urlsafe(24)
VIEWPORT = '1024x1152'           # tall, to suit a side panel; wide enough that sites show their desktop page
FPS = 8

HOOK = r"""// Written by KARG at each start (backend/browserview.py). Sends pictures of the page to KARG's panel and passes on the person's own clicks and typing.
const http = require('http');
const target = process.env.KARG_VIEW_URL, key = process.env.KARG_VIEW_KEY;
const pages = [], sessions = new Map(), ids = new Map(), fronts = new Map();
let nextId = 1;
let active = null, live = null, turn = 0, listening = false, acted = 0, size = null, got = 0, tries = 0;
const agent = new http.Agent({ keepAlive: true });
function post(o) {
  return new Promise((done) => {
    const b = Buffer.from(JSON.stringify(o));
    const r = http.request(target, { method: 'POST', agent, headers: { 'Content-Type': 'application/json', 'Content-Length': b.length, 'X-KARG-View': key } }, (s) => {
      let t = ''; s.on('data', (d) => { t += d; }); s.on('end', () => { try { done(JSON.parse(t)); } catch { done(null); } });
    });
    r.on('error', () => done(null)); r.setTimeout(40000, () => r.destroy()); r.end(b);
  });
}
async function meta() {
  const p = active; if (!p) return;
  const url = p.url(), title = await p.title().catch(() => '');
  const list = await Promise.all(pages.map(async (q) => ({ id: ids.get(q), url: q.url(), title: q === p ? title : await q.title().catch(() => '') })));
  if (p === active) await post({ url, title, tabs: pages.length, id: ids.get(p), list });
}
async function session(p) {
  if (sessions.has(p)) return sessions.get(p);
  const s = await p.context().newCDPSession(p); sessions.set(p, s);
  s.on('Page.screencastFrame', async (f) => {
    if (p !== active) return;
    got = turn; const mine = turn, r = await post({ frame: f.data });          // KARG answers at the pace the panel can use
    if (mine !== turn) return;
    if (r && r.view) s.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
    else show();                                                   // panel closed: stop until somebody looks again
  });
  return s;
}
async function show() {
  const mine = ++turn, p = active;
  if (live) { const s = live; live = null; await s.send('Page.stopScreencast').catch(() => {}); }
  while (mine === turn) {
    const r = await post({ wait: true });
    if (r && r.view) break;
    if (!r) await new Promise((ok) => setTimeout(ok, 2000));
  }
  if (mine !== turn || !p) return;
  try {
    const s = await session(p); if (mine !== turn) return;
    live = s; await s.send('Page.startScreencast', { format: 'jpeg', quality: 72, maxWidth: 1600, maxHeight: 1800 });
    setTimeout(() => { if (mine === turn && got !== mine) show(); }, 2000);       // no picture came: ask again
    tries = 0;
  } catch (e) {                                                    // often only because the page is changing just now
    if (mine !== turn || p.isClosed()) return;
    if (++tries > 8) { tries = 0; return void post({ error: 'This browser cannot be shown here.' }); }
    setTimeout(() => { if (mine === turn) show(); }, 400);
  }
}
function focus(p) { if (p === active) return; active = p; if (p) { const f = fronts.get(p); if (f) f().catch(() => {}); if (size) p.setViewportSize(size).catch(() => {}); meta(); show(); } else { turn++; live = null; post({ closed: true }); } }
const BUTTON = { 0: 'left', 1: 'middle', 2: 'right' };
async function act(p, c) {
  const v = p.viewportSize() || { width: 1024, height: 1152 }, x = c.x * v.width, y = c.y * v.height, slow = { waitUntil: 'commit', timeout: 30000 };
  if (c.t !== 'move' && c.t !== 'wheel' && c.t !== 'size') acted = Date.now();
  if (c.t === 'size') { size = { width: c.w, height: c.h }; await p.setViewportSize(size); }
  else if (c.t === 'move') await p.mouse.move(x, y);
  else if (c.t === 'down') { await p.mouse.move(x, y); await p.mouse.down({ button: BUTTON[c.b] || 'left', clickCount: c.n || 1 }); }
  else if (c.t === 'up') { await p.mouse.move(x, y); await p.mouse.up({ button: BUTTON[c.b] || 'left', clickCount: c.n || 1 }); }
  else if (c.t === 'wheel') { await p.mouse.move(x, y); await p.mouse.wheel(c.dx, c.dy); }
  else if (c.t === 'key') await p.keyboard.press(c.key).catch(() => (c.key.length === 1 ? p.keyboard.insertText(c.key) : null));
  else if (c.t === 'text') await p.keyboard.insertText(c.text);
  else if (c.t === 'goto') p.goto(c.url, slow).catch(() => meta());        // not waited for, so Stop and clicks keep working
  else if (c.t === 'back') p.goBack(slow).catch(() => {});
  else if (c.t === 'forward') p.goForward(slow).catch(() => {});
  else if (c.t === 'reload') p.reload(slow).catch(() => {});
}
async function listen() {
  if (listening) return; listening = true;
  while (pages.length) {
    const r = await post({ hands: true });
    if (!r) { await new Promise((ok) => setTimeout(ok, 2000)); continue; }
    for (const c of r.do || []) {
      if (c.t === 'close') { const q = pages.find((x) => ids.get(x) === c.id); if (q) await q.close().catch(() => {}); continue; }     // the Browser tool moves on to the next tab by itself
      const p = active; if (p) await act(p, c).catch(() => {});
    }
  }
  listening = false;
}
async function track(p) {
  if (pages.includes(p)) return; pages.push(p); ids.set(p, nextId++);
  p.on('framenavigated', (f) => { if (f === p.mainFrame()) meta(); });
  p.on('load', () => meta());
  p.on('close', () => {
    const i = pages.indexOf(p); pages.splice(i, 1); sessions.delete(p); ids.delete(p); fronts.delete(p);
    if (p === active) { live = null; focus(pages[Math.min(i, pages.length - 1)] || null); } else meta();
  });
  const front = p.bringToFront.bind(p); fronts.set(p, front);                            // the Browser tool calls this when it changes tabs
  p.bringToFront = async (...a) => { const r = await front(...a); focus(p); return r; };
  const opener = await p.opener().catch(() => null);
  if (!active || !opener) focus(p);
  else if (opener === active && Date.now() - acted < 3000) {       // the person clicked a link that wants a new tab: open it in this one
    await p.waitForURL((u) => String(u) !== 'about:blank', { waitUntil: 'commit', timeout: 5000 }).catch(() => {});
    const url = p.url(); if (/^https?:/.test(url)) { await p.close().catch(() => {}); opener.goto(url).catch(() => {}); }
  } else meta();                                                   // a page a site opened by itself is not the current tab
  listen();
}
exports.default = async ({ page }) => { if (target && key) track(page).catch(() => {}); };   // a problem here never fails a browser step
"""

_url = None
_emit = lambda e: None
_c = threading.Condition()
_s = {'open': False, 'url': '', 'title': '', 'tabs': 0, 'id': 0, 'list': [], 'error': None}
_frame = None; _seq = 0; _sent = 0.0; _viewers = 0; _seen = 0.0; _todo = []


def start(base, emit):
    """called once the local server has its port"""
    global _url, _emit
    os.makedirs(SUPPORT, exist_ok=True)
    with open(hook_path(), 'w') as fh:
        fh.write(HOOK)
    _url = base.rstrip('/') + '/api/browser/push'; _emit = emit


def hook_path():
    return os.path.join(SUPPORT, 'browser-view.js')


def is_browser(c):
    """the Browser tool, unless it is set up to use a Chrome that is already open"""
    words = [str(a) for a in [c.get('command', '')] + list(c.get('args') or [])]
    return any(re.search(r'@playwright/mcp(@|$)|playwright-mcp', w) for w in words) and \
        not any(w.split('=')[0] in ('--extension', '--cdp-endpoint', '--endpoint', '--device', '--mobile') for w in words)


def in_panel(c):
    return is_browser(c) and c.get('panel', True)


def attach(entry, cfg):
    """the settings that make the Browser tool show in the panel instead of its own window. They are environment variables, not
    arguments, so a version that doesn't know one ignores it. What the person set themselves wins."""
    if not _url or not in_panel(entry):
        return cfg
    env = {'PLAYWRIGHT_MCP_HEADLESS': 'true', 'PLAYWRIGHT_MCP_INIT_PAGE': hook_path(), 'PLAYWRIGHT_MCP_VIEWPORT_SIZE': VIEWPORT}
    return {**cfg, 'env': {**env, **(cfg.get('env') or {}), 'KARG_VIEW_URL': _url, 'KARG_VIEW_KEY': KEY}}


def allowed(key):
    return secrets.compare_digest(key or '', KEY)


def _watched():
    return _viewers > 0 or time.time() - _seen < 2


def push(m):
    """a message from the page hook; the answer says whether anybody is looking"""
    global _frame, _seq, _sent
    if m.get('wait'):
        with _c:
            _c.wait_for(_watched, 20)
            return {'view': _watched()}
    if m.get('hands'):
        with _c:
            _c.wait_for(lambda: _todo, 20)
            out = _todo[:]; _todo.clear()
            return {'do': out}
    if 'frame' in m:
        jpg = base64.b64decode(m['frame'])
        if not jpg.startswith(b'\xff\xd8'):
            return {'view': False}
        with _c:
            _frame = jpg; _seq += 1; _c.notify_all()
            gap = _sent + 1 / FPS - time.time(); _sent = max(time.time(), _sent + 1 / FPS)
        if gap > 0:
            time.sleep(min(gap, 1 / FPS))
        return {'view': _watched()}
    with _c:
        if m.get('closed'):
            closed()
        elif m.get('error'):
            _s['error'] = str(m['error'])[:200]
        else:
            _s.update(open=True, url=str(m.get('url', ''))[:2000], title=str(m.get('title', ''))[:200], tabs=int(m.get('tabs') or 1), id=int(m.get('id') or 0), error=None,
                      list=[{'id': int(t.get('id') or 0), 'url': str(t.get('url', ''))[:2000], 'title': str(t.get('title', ''))[:200]} for t in (m.get('list') or [])[:40] if isinstance(t, dict)])
    _emit({'type': 'browser', **_s})
    return {'view': _watched()}


def closed():
    global _frame
    _frame = None; _todo.clear(); _s.update(open=False, url='', title='', tabs=0, id=0, list=[], error=None)


def stopped():
    """the Browser tool was turned off or restarted"""
    was = _s['open']; closed()
    if was:
        _emit({'type': 'browser', **_s})


KEYS = re.compile(r'^((Shift|Control|Alt|Meta)\+)*(.|Enter|Tab|Backspace|Delete|Escape|Arrow(Up|Down|Left|Right)|Home|End|PageUp|PageDown|Space)$', re.S)


def address(text):
    """what was typed in the address box -> a web address, or a search"""
    t = (text or '').strip()[:2000]
    if re.match(r'^https?://', t, re.I):
        return t
    if re.match(r'^(localhost|127\.0\.0\.1)(:\d+)?(/|$)', t):
        return 'http://' + t
    if re.match(r'^[^\s/:]+\.[^\s/:.]{2,}(:\d+)?([/?#]\S*)?$', t):
        return 'https://' + t
    return 'https://duckduckgo.com/?' + urllib.parse.urlencode({'q': t}) if t else None


# ---- "open gmail", "bring up example.com in the browser": understood here, so it doesn't hang on the model ----
SITES = {'gmail': 'https://mail.google.com/', 'google mail': 'https://mail.google.com/', 'google': 'https://www.google.com/', 'youtube': 'https://www.youtube.com/',
         'wikipedia': 'https://www.wikipedia.org/', 'reddit': 'https://www.reddit.com/', 'amazon': 'https://www.amazon.com/', 'ebay': 'https://www.ebay.com/',
         'facebook': 'https://www.facebook.com/', 'instagram': 'https://www.instagram.com/', 'linkedin': 'https://www.linkedin.com/', 'netflix': 'https://www.netflix.com/',
         'google maps': 'https://www.google.com/maps', 'google drive': 'https://drive.google.com/', 'google docs': 'https://docs.google.com/', 'google calendar': 'https://calendar.google.com/',
         'github': 'https://github.com/', 'hacker news': 'https://news.ycombinator.com/', 'yahoo': 'https://www.yahoo.com/', 'bing': 'https://www.bing.com/', 'duckduckgo': 'https://duckduckgo.com/',
         'cnn': 'https://www.cnn.com/', 'espn': 'https://www.espn.com/', 'twitter': 'https://x.com/', 'tiktok': 'https://www.tiktok.com/', 'craigslist': 'https://www.craigslist.org/'}
VERBS = r'(?:open(?: up)?|bring up|pull up|show(?: me)?|go(?: on)? to|navigate to|take me to|load(?: up)?|visit|launch|display)'
ASK = re.compile(r"^\W*(?:(?:hey|hi|ok(?:ay)?|now|then|so|karg|please|just|try to|can you|could you|will you|would you|i want you to|i want to|i'd like (?:you )?to|let'?s)[\s,]+)*" + VERBS + r'\s+(.+)', re.I | re.S)
IN_BROWSER = re.compile(r"\s*\b(?:in|on|with|using|inside)\s+(?:the\s+|your\s+|my\s+|a\s+|karg'?s\s+)*(?:in[- ]?app\s+|built[- ]?in\s+|side\s+)?browser(?:\s+(?:panel|window|tab))?\b", re.I)
THEN = re.compile(r'\s*(?:,|;|\.\s|\n|\band\b|\bthen\b|\bso (?:i|we|that)\b).*$', re.I | re.S)
PAGE = re.compile(r'\b(web ?site|web ?page|home ?page|(?:log|sign)[- ]?in(?: page| screen)?|site|page)\b', re.I)
FILLER = re.compile(r'\b(the|a|an|my|to|for|of|at|me|us|please|up|official|url|link|web ?site|web ?page|home ?page|(?:log|sign)[- ]?in|screen|site|page)\b', re.I)
TLD = r'(?:com|org|net|edu|gov|mil|io|ai|co|dev|info|biz|me|tv|us|uk|ca|au|de|fr|es|it|nl|eu|in|jp|br|ch|se|no|news|shop|store|xyz|example)'
HOST = re.compile(r"^(?:https?://\S+|(?:localhost|127\.0\.0\.1)(?::\d+)?(?:/\S*)?|(?:[a-z0-9-]+\.)+" + TLD + r"(?::\d+)?(?:[/?#]\S*)?)$", re.I)
LOCAL = re.compile(r'\b(file|folder|directory|document|doc|script|code|workspace|pdf|spreadsheet|terminal|app|settings)\b', re.I)


# a message that is nothing but an address: "example.com", "https://example.com/a". With https:// in front, endings not in TLD count too.
_NAME = r'(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+'; _TAIL = r'(?::\d+)?(?:/\S*|[?#]\S+)?$'
BARE = re.compile(r'^(?:' + _NAME + TLD + r'|https?://' + _NAME + r'(?!(?:local|localhost|internal|lan|home|corp|test|invalid)\b)[a-z][a-z0-9-]*[a-z0-9])' + _TAIL, re.I)


def wanted(text):
    """a message that asks to see a web page -> (address or '', is that all it asks), else None. '' means the model must work out which page."""
    t = (text or '').strip()
    if not t or len(t) > 400:
        return None
    if BARE.match(t):
        return address(t), True
    m = ASK.match(t); named = bool(IN_BROWSER.search(t))
    if not m:                                               # "I need the login page, open it in the in-app browser"
        return ('', False) if named and re.search(r'\b(?:' + VERBS + r'|(?:bring|pull|put|get) \w+ up)\b', t, re.I) and not re.match(r'\W*(how|why|what|when|does|do|is|are)\b', t, re.I) else None
    rest = IN_BROWSER.sub('', m.group(1)).strip(); first = THEN.sub('', rest).strip()
    only = len(rest.rstrip('.!? ')) <= len(first)
    if LOCAL.search(first) and not named and not HOST.match(first):
        return None
    for w in first.split():                                 # an address as written
        w = w.strip('<>()"\'`').rstrip('.,!?')
        if HOST.match(w) and (len(first.split()) == 1 or not FILLER.sub('', first.replace(w, '')).strip(' .,!?')):
            return address(w), only
    name = ' '.join(FILLER.sub(' ', first.lower()).split()).strip(' .,!?\'"')
    if name in SITES:
        return SITES[name], only
    how = re.match(r'\W*(how|why|what|where|that|if)\b', first, re.I)
    return ('', False) if named or (PAGE.search(first) and not how and not re.search(r'\b(this|that|these) (web)?(site|page)\b|\bpage \d', first, re.I)) else None


def show():
    """the model opens a page: the window brings the panel up"""
    _emit({'type': 'browser', **_s, 'show': True})


def hand(actions):
    """the person's own clicks, typing and navigation in the panel. Called by server.py only; for Abliterated only to close a tab."""
    out = []
    num = lambda v, lo, hi: max(lo, min(hi, float(v or 0)))
    for a in actions[:100]:
        t = a.get('t')
        if t in ('move', 'down', 'up', 'wheel'):
            c = {'t': t, 'x': num(a.get('x'), 0, 1), 'y': num(a.get('y'), 0, 1)}
            if t == 'wheel':
                c.update(dx=num(a.get('dx'), -3000, 3000), dy=num(a.get('dy'), -3000, 3000))
            elif t != 'move':
                c.update(b=int(num(a.get('b'), 0, 2)), n=int(num(a.get('n'), 1, 3)))
            out.append(c)
        elif t == 'size':                                   # the page takes the panel's shape
            out.append({'t': t, 'w': int(num(a.get('w'), 600, 1600)), 'h': int(num(a.get('h'), 400, 2400))})
        elif t == 'key' and KEYS.match(str(a.get('key', ''))):
            out.append({'t': t, 'key': a['key']})
        elif t == 'text':
            out.append({'t': t, 'text': str(a.get('text', ''))[:20000]})
        elif t in ('back', 'forward', 'reload'):
            out.append({'t': t})
        elif t == 'close':                                  # one tab, by its number
            out.append({'t': t, 'id': int(num(a.get('id'), 0, 1e9))})
        elif t == 'goto' and address(a.get('url')):
            out.append({'t': t, 'url': address(a['url'])})
    with _c:
        if _s['open']:
            _todo.extend(out); del _todo[:-400]; _c.notify_all()


def state():
    return dict(_s)


def frame(after, timeout=10):
    """(number, jpeg) of a picture newer than `after`, or None. Waiting here is what counts as looking at the panel."""
    global _viewers, _seen
    with _c:
        _viewers += 1; _c.notify_all()
        try:
            _c.wait_for(lambda: _frame is not None and _seq != after, timeout)
            return (_seq, _frame) if _frame is not None and _seq != after else None
        finally:
            _viewers -= 1; _seen = time.time()
