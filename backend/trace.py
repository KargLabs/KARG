"""KARG Trace: which chat made which file, for the Trace tab.

Each folder keeps one small text file, <folder>/.karg/trace.jsonl, one line per event. A step only adds lines to it; it is read
when the Trace tab is open and never kept in memory. No background process, no file copies: the changes shown in the panel come
from the copies Undo already keeps (undo.py), and titles come from the chats themselves.

  k   made | edit | gone | undo   what happened to file p
      fail | ok                   a step stopped with an error (p: the file it was about, if any) / the chat went on fine after that
      chat                        an older chat whose saved steps have been read in
  c chat   t time   p path, relative to the folder (absolute when outside it)   s [size, change time in ms] right after the step
  n the step's id in the chat   u its undo copy   i imports, as written in the file

The file sits in the person's folder, so anyone can have written it: paths from it are only followed inside folders that KARG's
own chats and projects use."""
import difflib, hashlib, json, os, posixpath, re, stat, threading
import library

HAND = os.path.join(library.SUPPORT, 'trace-links.json')
MAX_LOG = 400_000           # bytes: a longer record is shortened to the first and last event of each chat and file
MAX_READ = 4_000_000        # never read more than this of a record someone else made
MAX_CODE = 256_000          # bytes of a code file searched for imports
MAX_RUN = 200               # files noted for one command
MAX_FILES = 1500            # files drawn; the newest win
MAX_TEXT = 300_000          # bytes of a file compared or previewed
HIDDEN = {'.karg', '.git', '.DS_Store', 'node_modules', '__pycache__', '.venv', 'venv'}
_lock = threading.RLock()
_failed = set()             # chats whose last step failed, so the next good one is noted
_checked = set()            # older chats looked at since KARG started


# ---------- imports ----------
_JS = [re.compile(r'''(?:\bfrom|\bimport|\brequire\s*\(|\bimport\s*\()\s*['"]([^'"\n]{1,200})['"]''')]
_CSS = [re.compile(r'''@import\s+(?:url\()?\s*['"]?([^'")\s;]{1,200})''')]
_PAT = {
    'js': _JS, 'css': _CSS,
    'html': [re.compile(r'''<(?:script|link|img|iframe|source|a)\b[^>]{0,400}?\b(?:src|href)\s*=\s*['"]([^'"\n]{1,200})['"]''', re.I)] + _JS,
    'py': [re.compile(r'^[ \t]*from[ \t]+([.\w]+)[ \t]+import[ \t]+\(?([\w, \t]*)', re.M), re.compile(r'^[ \t]*import[ \t]+([\w., \t]+)', re.M)],
    'c': [re.compile(r'^[ \t]*#[ \t]*(?:include|import)[ \t]*"([^"\n]{1,200})"', re.M)],
    'rs': [re.compile(r'^[ \t]*(?:pub[ \t]+)?mod[ \t]+(\w+)[ \t]*;', re.M)],
    'sh': [re.compile(r'''^[ \t]*(?:source|\.)[ \t]+['"]?([^\s'";]{1,200})''', re.M)],
    'md': [re.compile(r'\]\(([^)\s]{1,200})\)')],
}
_KIND = {**dict.fromkeys(('js', 'mjs', 'cjs', 'jsx', 'ts', 'mts', 'tsx'), 'js'), **dict.fromkeys(('css', 'scss', 'less'), 'css'),
         **dict.fromkeys(('html', 'htm', 'vue', 'svelte'), 'html'), 'py': 'py', **dict.fromkeys(('c', 'h', 'cc', 'cpp', 'hpp', 'm', 'mm'), 'c'),
         'rs': 'rs', **dict.fromkeys(('sh', 'zsh', 'bash'), 'sh'), **dict.fromkeys(('md', 'markdown'), 'md')}


def kind(path):
    return _KIND.get(os.path.splitext(path)[1][1:].lower())


def imports(path):
    """what a code file imports, as written; only names that could be a file in the folder"""
    k = kind(path)
    if not k:
        return []
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return []
        with open(path, 'rb') as fh:
            text = fh.read(MAX_CODE).decode('utf-8', 'replace')
    except OSError:
        return []
    out = []
    for pat in _PAT[k]:
        for m in pat.finditer(text):
            if k != 'py':
                found = [m.group(1)]
            elif m.re.groups == 2:                       # from a.b import c: a/b.py, or a/b/c.py
                base = m.group(1); found = [base] + [base + ('' if base.endswith('.') else '.') + n.split()[0] for n in m.group(2).split(',') if n.split()]
            else:
                found = [n.split()[0] for n in m.group(1).split(',') if n.split()]
            for s in found:
                if s not in out and not re.match(r'[a-z][\w+.-]*:|//|#', s, re.I):
                    out.append(s)
        if len(out) >= 60:
            break
    return out[:60]


def targets(rel, spec):
    """the paths (relative to the folder) an import in file rel could mean"""
    k = kind(rel); here = posixpath.dirname(rel)
    if k == 'py':
        dots = len(spec) - len(spec.lstrip('.')); rest = spec.lstrip('.').replace('.', '/')
        if dots:
            for _ in range(dots - 1):
                here = posixpath.dirname(here)
            bases = [posixpath.join(here, rest)]
        else:
            bases = [posixpath.join(here, rest), rest]
        out = [b + e for b in bases for e in ('.py', '/__init__.py')]
    else:
        s = re.split(r'[?#]', spec)[0]
        if k == 'js' and not s.startswith(('.', '/')):
            return []                                    # a package, not a file
        base = s.lstrip('/') if s.startswith('/') else posixpath.join(here, s)
        if k == 'rs':
            out = [base + '.rs', base + '/mod.rs']
        else:
            out = [base]
            if k in ('js', 'html'):
                stem = re.sub(r'\.js$', '', base)        # TypeScript imports ./x.js for x.ts
                out += [b + e for b in dict.fromkeys((base, stem)) for e in ('.js', '.ts', '.tsx', '.jsx', '.mjs', '.json', '/index.js', '/index.ts', '/index.tsx')]
            elif k == 'css':
                out += [base + '.css', base + '.scss']
            elif k == 'md':
                out += [base + '.md']
    return [p for p in map(posixpath.normpath, out) if not p.startswith('..')]


# ---------- the record ----------
def _sig(path):
    try:
        s = os.stat(path); return [s.st_size, s.st_mtime_ns // 1_000_000]
    except OSError:
        return None


def _file(folder):
    return os.path.join(folder, '.karg', 'trace.jsonl')


def _safe(folder):
    """the record must be a normal file in a normal .karg folder, never a link to somewhere else"""
    return not os.path.islink(os.path.join(folder, '.karg')) and not os.path.islink(_file(folder))


def _append(folder, lines):
    if not lines or not os.path.isdir(folder) or not _safe(folder):
        return
    with _lock:
        d = os.path.join(folder, '.karg'); f = _file(folder); os.makedirs(d, exist_ok=True); new = not os.path.exists(f)
        ig = os.path.join(d, '.gitignore')
        if not os.path.lexists(ig):
            with open(ig, 'w') as fh:
                fh.write('*\n')                          # never part of the person's repository
        with open(f, 'a') as fh:
            fh.write(''.join(json.dumps(x, separators=(',', ':')) + '\n' for x in ([{'v': 1}] if new else []) + lines))


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _valid(x):
    return (isinstance(x, dict) and x.get('k') in ('made', 'edit', 'gone', 'undo', 'fail', 'ok', 'chat') and isinstance(x.get('c'), str) and _num(x.get('t'))
            and (isinstance(x.get('p'), str) and 0 < len(x['p']) < 1024 and '\0' not in x['p'] if x['k'] in ('made', 'edit', 'gone', 'undo') else isinstance(x.get('p', ''), str))
            and all(isinstance(x.get(a, ''), str) for a in ('n', 'u')) and (x.get('s') is None or isinstance(x['s'], list) and len(x['s']) == 2 and all(map(_num, x['s'])))
            and isinstance(x.get('i', []), list) and all(isinstance(s, str) for s in x.get('i', [])))


def read(folder):
    """the events of one folder, oldest first"""
    f = _file(folder); out = []
    if not _safe(folder):
        return out
    try:
        if not stat.S_ISREG(os.stat(f).st_mode):
            return out
        size = os.path.getsize(f)
        with open(f, 'rb') as fh:
            if size > MAX_READ:
                fh.seek(size - MAX_READ); fh.readline()
            for line in fh:
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                if _valid(x):
                    out.append(x)
    except OSError:
        return out
    if size > MAX_LOG:
        out = _shorten(folder, size) or out
    return out


def _shorten(folder, size):
    with _lock:
        try:
            with open(_file(folder), 'rb') as fh:
                if size > MAX_READ:
                    fh.seek(-MAX_READ, 2); fh.readline()
                evs = []
                for line in fh:
                    try: x = json.loads(line)
                    except ValueError: continue
                    if _valid(x): evs.append(x)
            first, last = {}, {}
            for n, x in enumerate(evs):
                key = (x['c'], x.get('p') or ('chat' if x['k'] == 'chat' else 'state')); first.setdefault(key, n); last[key] = n
            keep = sorted(set(first.values()) | set(last.values()))
            while keep and sum(len(json.dumps(evs[n])) for n in keep) > MAX_LOG * .8:
                keep = keep[len(keep) // 5 + 1:]         # still too long: the oldest go
            evs = [evs[n] for n in keep]; tmp = _file(folder) + '.tmp'
            if os.path.lexists(tmp): os.remove(tmp)
            with open(tmp, 'x') as fh:
                fh.write('{"v":1}\n' + ''.join(json.dumps(x, separators=(',', ':')) + '\n' for x in evs))
            os.replace(tmp, _file(folder)); return evs
        except OSError:
            return None


def _rel(path, folder):
    """relative to the folder, or absolute when outside it"""
    p, f = os.path.realpath(path), os.path.realpath(folder)
    return os.path.relpath(p, f) if p.startswith(f.rstrip(os.sep) + os.sep) else p


def _events(chat, folder, tool, res, undo, t, now=True):
    """the lines for one finished step. now: False when read from an older chat, so today's file may not be the one it left"""
    name = tool.get('name'); args = tool.get('args') or {}; ok = bool(res.get('ok')); text = str(res.get('text') or ''); base = {'c': chat, 't': int(t), 'n': str(res.get('id') or '')}
    if text == 'Denied' or name not in ('write_file', 'edit_file', 'run', 'make_design', 'make_picture'):
        return []
    def line(k, path):
        x = {'k': k, **base, 'p': _rel(path, folder)}
        if k != 'gone' and now:
            x['s'] = _sig(path); im = imports(path)
            if im: x['i'] = im
        if res.get('undo'): x['u'] = res['undo']
        return x
    if name == 'run':
        out = []; code = re.match(r'exit code (-?\d+)', text)
        if res.get('undo'):
            try:
                files = undo.load(res['undo'])['files']
            except (ValueError, OSError, KeyError):
                files = []
            for f in files:
                rel = _rel(f['path'], folder)
                if not HIDDEN & set(rel.split(os.sep)):
                    out.append(line('gone' if not f.get('after') else 'edit' if f.get('had') else 'made', f['path']))
                if len(out) >= MAX_RUN:
                    break
        if not ok or (code and code[1] != '0'):
            out.append({'k': 'fail', **base})
        return out
    if res.get('files'):                                 # a design: every file it saved, except the fonts
        had = set()
        try: had = {os.path.realpath(f['path']) for f in undo.load(res['undo'])['files'] if f.get('had')} if res.get('undo') else set()
        except (ValueError, OSError, KeyError): pass
        return [line('edit' if os.path.realpath(p) in had else 'made', p) for p in res['files'] if os.path.exists(p)] if ok else [{'k': 'fail', **base}]
    path = args.get('path')
    if not isinstance(path, str) or not path.strip():
        return []
    path = res.get('file') or os.path.join(folder, os.path.expanduser(path.strip()))
    return [line('made' if text.startswith('created') else 'edit', path)] if ok else [{'k': 'fail', **base, 'p': _rel(path, folder)}]


def record(chat, folder, tool, res, undo, t):
    """called after every step; adds nothing for steps that only read"""
    lines = _events(chat, folder, tool, res, undo, t)
    if any(x['k'] == 'fail' for x in lines):
        _failed.add(chat)
    elif res.get('ok') and chat in _failed:
        _failed.discard(chat); lines.append({'k': 'ok', 'c': chat, 't': int(t)})
    _append(folder, lines)


def undone(chat, folder, paths, t):
    """the person pressed Undo or Redo"""
    out = []
    for p in paths[:MAX_RUN]:
        if not HIDDEN & set(_rel(p, folder).split(os.sep)):
            s = _sig(p); out.append({'k': 'undo' if s else 'gone', 'c': chat, 't': int(t), 'p': _rel(p, folder), **({'s': s, 'i': imports(p)} if s else {})})
    _append(folder, out)


def _older(meta, folder, evs, undo):
    """a chat from before Trace: its saved steps are read once and added to the record"""
    if meta.get('trace') or meta['id'] in _checked or any(x['k'] == 'chat' and x['c'] == meta['id'] for x in evs):
        return []
    c = library.get_chat(meta['id']) or {}; have = {x.get('n') for x in evs if x['c'] == meta['id']}; tools, new = {}, []
    for h in c.get('history', []):
        if h.get('type') == 'tool':
            tools[h.get('id')] = h
        elif h.get('type') == 'tool_result' and h.get('id') in tools and h['id'] not in have:
            t = int(h['id'][1:]) / 1000 if re.fullmatch(r'c\d{13}', h['id']) else c.get('updated') or 0
            for x in _events(meta['id'], folder, tools[h['id']], h, undo, t, now=False):
                if x.get('p') and x['k'] != 'gone':
                    full = os.path.join(folder, x['p']); s = _sig(full); same = s and s[1] / 1000 <= (c.get('updated') or 0) + 5
                    x['s'] = s if same else [-1, 0]; im = imports(full)
                    if im: x['i'] = im
                new.append(x)
    _checked.add(meta['id'])
    if new:
        new.append({'k': 'chat', 'c': meta['id'], 't': int(c.get('updated') or 0)}); new.sort(key=lambda x: x['t']); _append(folder, new)
    return new


# ---------- the map ----------
def _home(path, roots):
    """the deepest known folder that holds this path"""
    best = None
    for r, f in roots.items():
        if path.startswith(r.rstrip(os.sep) + os.sep) and (best is None or len(r) > len(best)):
            best = r
    return best


def gather(default, undo):
    """(folders, chats, files): everything Trace knows. files: {real path: {'events': [...], 'home': folder or None, 'out': bool}}"""
    folders = library.list_folders(default); roots = {}
    for f in folders:
        roots.setdefault(os.path.realpath(f['path']), f)
    chats, files, known = {}, {}, {}
    for c in library.list_chats():
        c = dict(c); c['home'] = os.path.realpath(library.folder_of(c, default)); c['state'] = 'clean'
        if c['home'] not in roots: continue              # made this very moment: the next look has it
        chats[c['id']] = c; known.setdefault(c['home'], []).append(c)
    for r in roots:
        if not os.path.isdir(r):
            continue
        evs = read(r)
        for c in known.get(r, []):
            evs += _older(c, r, evs, undo)
        evs.sort(key=lambda x: x['t'])
        for x in evs:
            if x['k'] in ('fail', 'ok') and x['c'] in chats and chats[x['c']]['home'] == r:
                chats[x['c']]['state'] = 'error' if x['k'] == 'fail' else 'clean'
            elif x['k'] in ('made', 'edit', 'undo') and x['c'] in chats and chats[x['c']]['home'] == r:
                chats[x['c']]['state'] = 'clean'
            if not x.get('p'):
                continue
            out = os.path.isabs(x['p']); full = os.path.realpath(os.path.join(r, x['p'])); home = _home(full, roots)
            if home is None and not (out and x['c'] in chats):
                continue                                 # a made-up path, or a link that leaves the folder
            files.setdefault(full, {'home': home or r, 'out': home is None, 'events': []})['events'].append(x)
    return folders, chats, files, roots


def _state(full, f):
    """(state, words) of a file"""
    last = f['events'][-1]
    if f['out']:
        return ('error', 'KARG could not change it') if last['k'] == 'fail' else ('clean', 'Outside your folders')
    now = _sig(full)
    if last['k'] == 'gone':
        return ('clean', 'Back again') if now else ('removed', 'Deleted')
    if last['k'] == 'fail':
        return 'error', 'KARG could not change it'
    if now is None:
        return 'error', 'Missing from its folder'
    return ('clean', 'As KARG left it') if now == last.get('s') else ('modified', 'Changed since KARG last saved it')


def graph(default, undo):
    folders, chats, files, roots = gather(default, undo)
    order = {r: i for i, r in enumerate(roots)}; ties = set()
    for a in roots:                                      # a folder inside another
        b = _home(a, roots)
        if b: ties.add(tuple(sorted((order[a], order[b]))))
    hand = _hand(); mine = {e[2:] for x in hand for e in x[:2] if e[:2] == 'f:'}      # a file the person linked is always drawn
    picked = sorted(files.items(), key=lambda kv: (kv[0] not in mine, -kv[1]['events'][-1]['t'])); more = max(0, len(picked) - MAX_FILES); picked = picked[:MAX_FILES]
    at = {}; out = []
    for full, f in picked:
        st, words = _state(full, f); last = f['events'][-1]; cs = list(dict.fromkeys(x['c'] for x in f['events'] if x['c'] in chats))
        for c in cs:
            if chats[c]['home'] in order and chats[c]['home'] != f['home']:       # a chat in one folder changed a file in another
                ties.add(tuple(sorted((order[chats[c]['home']], order[f['home']]))))
        at[full] = len(out)
        out.append({'id': full, 'name': os.path.basename(full), 'folder': order[f['home']], 'state': st, 'words': words, 'chats': cs, 't': last['t']})
    links = set()
    for full, f in picked:
        im = next((x['i'] for x in reversed(f['events']) if x.get('i')), None)
        if not im or f['out']: continue
        rel = os.path.relpath(full, f['home']).replace(os.sep, '/')
        for s in im:
            for t in targets(rel, s):
                j = at.get(os.path.join(f['home'], t))
                if j is not None and j != at[full]:
                    links.add((at[full], j)); break
    here = {**{'d:' + r: 'd:' + f['path'] for r, f in roots.items()}, **{'c:' + c: 'c:' + c for c in chats}, **{'f:' + p: 'f:' + p for p in at}}
    g = {'folders': [{'path': f['path'], 'name': f['name'], 'state': 'clean' if os.path.isdir(r) else 'error'} for r, f in roots.items()],
         'chats': [{'id': c['id'], 'title': c['title'], 'folder': order[c['home']], 'state': c['state'], 'updated': c['updated'], 'task': bool(c.get('task'))} for c in chats.values()],
         'files': out, 'links': sorted(links), 'ties': sorted(ties), 'more': more,
         'hand': [[here[a], here[b]] for a, b, _ in hand if a in here and b in here]}         # an end that is gone for now just isn't drawn
    g['tag'] = hashlib.md5(json.dumps(g).encode()).hexdigest()[:12]
    return g


def allowed(path, default, undo):
    """True for a file in the map that sits in one of the person's folders: the window may show it"""
    f = gather(default, undo)[2].get(os.path.realpath(path)); return bool(f and not f['out'])


# ---------- links the person made ----------
# kept in KARG's own data, not in a folder's record: a link can join two folders, and shortening a record must never lose one.
# [[a, b, time]]; an end is 'd:<folder>', 'c:<chat>' or 'f:<file>' with real paths
MAX_HAND = 2000


def _hand():
    ls = library._read(HAND, [])
    return [x for x in ls if isinstance(x, list) and len(x) == 3 and all(isinstance(e, str) and e[:2] in ('d:', 'c:', 'f:') for e in x[:2])] if isinstance(ls, list) else []


def _end(e):
    return e if e[:2] == 'c:' else e[:2] + os.path.realpath(e[2:])


def connect(a, b, on, default, undo, t):
    """add or remove a link between two dots; returns an error text, or None"""
    if not all(isinstance(e, str) and e[:2] in ('d:', 'c:', 'f:') and len(e) < 2048 and '\0' not in e for e in (a, b)):
        return 'KARG does not know one of these.'
    a, b = sorted((_end(a), _end(b)))
    if a == b:
        return 'Pick two different dots.'
    if on:
        _, chats, files, roots = gather(default, undo); known = {'d:': roots, 'c:': chats, 'f:': files}
        if not all(e[2:] in known[e[:2]] for e in (a, b)):
            return 'One of these is not on the map any more.'
    with _lock:
        ls = _hand(); rest = [x for x in ls if x[:2] != [a, b]]
        if on and len(rest) >= MAX_HAND:
            return f'You already have {MAX_HAND} links of your own. Remove one first.'
        if on and len(rest) < len(ls):
            return None
        library._write(HAND, rest + ([[a, b, int(t)]] if on else []))
    return None


# ---------- the panel ----------
SAY = {'made': 'Created', 'edit': 'Updated', 'gone': 'Deleted', 'undo': 'Undo or redo on', 'fail': 'Could not change'}


def _text(path, limit=MAX_TEXT):
    """a file's text; None when it is too large or not text"""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode) or os.path.getsize(path) > limit:
            return None
        with open(path, 'rb') as fh:
            b = fh.read()
        return None if b'\0' in b[:4096] else b.decode('utf-8', 'replace')
    except OSError:
        return None


def _asked(chat, step):
    """what the person had asked for when a step ran"""
    said = ''
    for h in (library.get_chat(chat) or {}).get('history', []):
        if h.get('type') == 'user':
            said = h.get('text') or ''
        elif h.get('id') == step:
            return re.sub(r'\s+', ' ', said).strip()[:240]
    return ''


def _diff(full, events, undo):
    """(rows, note): the last change KARG made to a file, from the copy Undo kept"""
    x = next((x for x in reversed(events) if x['k'] in ('made', 'edit', 'undo')), None)
    if not x or not x.get('u') or x['k'] == 'undo':
        return None
    try:
        rec = undo.load(x['u']); f = next(f for f in rec['files'] if os.path.realpath(f['path']) == full)
        if not f['had'] or not re.fullmatch(r'\d+', f['store']):
            return None
        a, b = _text(os.path.join(undo._dir(x['u']), f['store'])), _text(full)
    except (ValueError, OSError, StopIteration, KeyError, TypeError):
        return None
    if a is None or b is None or max(a.count('\n'), b.count('\n')) > 4000:
        return None
    rows = list(difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm='', n=2))[2:]
    return rows[:400] + (['@@ more changes are not shown @@'] if len(rows) > 400 else [])


def detail(path, default, undo):
    """everything the panel shows about one file"""
    _, chats, files, _ = gather(default, undo); full = os.path.realpath(path); f = files.get(full)
    if not f:
        return None
    st, words = _state(full, f); name = os.path.basename(full); steps = []
    for x in reversed(f['events']):
        steps.append({'say': f"{SAY[x['k']]} {name}", 't': x['t'], 'chat': x['c'] if x['c'] in chats else None, 'step': x.get('n', '')})
    last = next((s for s in steps if s['chat'] and s['step']), None)
    d = {'id': full, 'name': name, 'state': st, 'words': words, 'steps': steps[:20], 'asked': _asked(last['chat'], last['step']) if last else '', 'outside': f['out'],
         'exists': not f['out'] and os.path.isfile(full)}
    if d['exists']:
        d['diff'] = _diff(full, f['events'], undo)
        if d['diff'] is None:
            t = _text(full); d['text'] = None if t is None else t[:12000]; d['cut'] = bool(t and len(t) > 12000)
    return d
