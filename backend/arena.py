"""Objectives, and what the Arena view of Agent Tasks shows: which agent works on which chat or task, and how that went.

An objective is a larger goal the person names. It holds chats and tasks; each of those has its own agents. What belongs to an objective is
kept only here, so chats and tasks are the same files as before and work without one. File: objectives.json [{id, name, created, items: ['chat:<id>', 'task:<id>'],
output: id of its output chat, made the first time it is opened, ais: ids of who works on it (team.py), which its new chats and tasks start with}]

States come from what happened in the chat (its saved events), never from a guess: loading (its model is being started), working, waiting (KARG asked something), next, done, failed,
stopped, idle. "done" means the agent ended its reply without an error; it does not say the work is good."""
import collections, hashlib, json, os, re, shutil, subprocess, threading, time, uuid
import handoff, library, safety, team

FILE = os.path.join(library.SUPPORT, 'objectives.json')
NAME, LOOSE = 80, 8            # letters in a name; chats with agents but no objective that are shown
_lock = threading.RLock()
_seen = {}                     # chat id: (when its file changed, its agents, how the last run went, its result, the results in it), so looking does not read every chat again


def load():
    try:
        return [o for o in json.load(open(FILE)) if isinstance(o, dict) and isinstance(o.get('id'), str) and isinstance(o.get('name'), str) and isinstance(o.get('items'), list)]
    except (OSError, ValueError, TypeError):
        return []


def save(d):
    """a new objective, or a new name for the one with this id"""
    name = re.sub(r'\s+', ' ', safety.clean(str(d.get('name') or ''))).strip()[:NAME].strip()
    if not name: raise ValueError('Give your objective a name.')
    with _lock:
        os_ = load(); o = next((x for x in os_ if x['id'] == d.get('id')), None)
        if d.get('id') and not o: raise ValueError('That objective is gone.')
        if o: o['name'] = name
        else: o = {'id': uuid.uuid4().hex[:10], 'name': name, 'created': time.time(), 'items': []}; os_.append(o)
        library._write(FILE, os_)
    return o


def choose(oid, ids):
    """who works on this objective: its new chats and tasks, its output chat and its goal. [] leaves that to each chat and task"""
    with _lock:
        os_ = load(); o = next((x for x in os_ if x['id'] == oid), None)
        if not o: raise ValueError('That objective is gone.')
        o['ais'] = list(ids); library._write(FILE, os_); return o


def remove(oid):
    """its chats and tasks stay; its documents are kept a month, see bin_it"""
    with _lock:
        if any(o['id'] == oid for o in load()):
            library._write(FILE, [o for o in load() if o['id'] != oid])
            if os.path.isdir(os.path.join(DOCS, oid)): bin_it(os.path.join(DOCS, oid))


# ---------- the documents of an objective ----------
# They live in KARG's own folder. While one of its chats or tasks works, read-only copies (APFS clones, no extra space) stand in the folder that
# chat works in, so every agent reads them under the rules it already has: Abliterated stays locked to its folder, cloud agents to theirs, and
# nobody can change the person's documents. The copies go away when the work ends.
DOCS = os.path.join(library.SUPPORT, 'objectives')
BIN = os.path.join(library.SUPPORT, 'objectives-trash')
OUT = os.path.join(library.SUPPORT, 'objective-copies.json')      # where copies stand now, so a crash leaves none behind
SPOT, MINE = os.path.join('.karg', 'objective'), '.gitignore'     # the copies' place in a folder; the file that says KARG made it
BIGGEST = 200_000_000


def docs_folder(oid):
    if not any(o['id'] == oid for o in load()): raise ValueError('That objective is gone.')
    d = os.path.join(DOCS, oid); os.makedirs(d, exist_ok=True); return d


def docs(oid):
    """[{name, size}] of an objective's documents. Links are left out: they could lead anywhere"""
    try: es = [e for e in os.scandir(os.path.join(DOCS, oid)) if e.is_file(follow_symlinks=False) and not e.name.startswith('.')]
    except OSError: return []
    return [{'name': e.name, 'size': e.stat().st_size} for e in sorted(es, key=lambda e: e.name.lower())]


def add_doc(oid, name, src, size):
    """keeps a document (src: a stream). One with the same name stays; the new one gets a number"""
    if size > BIGGEST: raise ValueError('That document is over 200 MB.')
    d = docs_folder(oid); name = re.sub(r'[\x00-\x1f/:\\]', ' ', os.path.basename(name or '')).strip().lstrip('.')[-120:] or 'Document'
    stem, ext = os.path.splitext(name); n = 1; tmp = os.path.join(d, '.' + uuid.uuid4().hex)
    try:
        with open(tmp, 'wb') as fh:
            while size > 0:
                b = src.read(min(size, 1 << 20))
                if not b: raise ValueError('The document did not arrive whole. Try again.')
                fh.write(b); size -= len(b)
        with _lock:
            while os.path.lexists(os.path.join(d, name)): n += 1; name = f'{stem} {n}{ext}'
            os.rename(tmp, os.path.join(d, name))
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    return name


def bin_it(p):
    """what is taken out is kept 30 days, in case it was the person's only copy"""
    os.makedirs(BIN, exist_ok=True); now = time.time()
    for n in os.listdir(BIN):
        if n.split('-')[0].isdigit() and now - int(n.split('-')[0]) > 30 * 86400:
            q = os.path.join(BIN, n); shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) and not os.path.islink(q) else os.remove(q)
    shutil.move(p, os.path.join(BIN, f'{int(now)}-{uuid.uuid4().hex[:4]}-{os.path.basename(p)}'))


def remove_doc(oid, name):
    if name not in [f['name'] for f in docs(oid)]: raise ValueError('That document is gone.')
    bin_it(os.path.join(docs_folder(oid), name))


def under(kind, tid):
    """the objective a chat or task is under, or None. Its output chat is under it too"""
    return next((o for o in load() if f'{kind}:{tid}' in o['items'] or kind == 'chat' and tid and o.get('output') == tid), None)


# ---------- the output chat of an objective ----------
# One ordinary chat per objective, where the results of its other chats and tasks come together. Each result is a saved event in that chat:
# {type: 'result', k, kind, chat, title, who, ai, text, files, when, home, looked}. They are collected when the chat is opened and before each
# message, from the saved chats, so nothing has to run when a task ends and nothing is lost when KARG closes.
# home: made only on this Mac, so it is never handed to a company. looked: that chat used the person's history from other AI tools.
RESULT = 20000            # letters kept of one result


def result(c):
    """the last finished answer of a saved chat, or None"""
    h = c.get('history') or []; rs = runs(h)
    if not rs or rs[-1]['state'] != 'done': return None
    at = max(n for n, e in enumerate(h) if e.get('type') == 'user'); parts, files, name = [''], [], ''
    for e in h[at + 1:]:
        k = e.get('type')
        if k == 'switch' and e.get('agent'): parts, name = [''], e.get('to_label') or ''
        elif k == 'text': parts[-1] += e.get('delta') or ''
        elif k == 'tool': parts.append('')
        elif k == 'tool_result' and e.get('ok'): files += [f for f in (e.get('files') or [e.get('file')]) if isinstance(f, str)]
    text = next((p.strip() for p in reversed(parts) if p.strip()), ''); files = list(dict.fromkeys(files))[-12:]
    if not text and not files: return None
    return {'type': 'result', 'k': hashlib.sha1(f'{c["id"]} {at} {text}'.encode()).hexdigest()[:16], 'chat': c['id'], 'who': name, 'ai': rs[-1]['ai'], 'text': text[:RESULT] + (' [shortened]' if len(text) > RESULT else ''),
            'files': files, 'when': c.get('updated'), 'home': not c.get('cloud'), 'looked': any(handoff.keep_home(d, h)[1] for d in (c.get('data') or {}, {'turns': [('user', 'x')]}))}


def friends_posts(o):
    """what a friend's side sent for this objective (friends.py), as results"""
    import friends
    return [{**p, 'title': p.get('part') or p.get('text', '')[:80], 'ai': ''} for p in friends.HUB.posts(o['share'])] if o.get('share') and friends.HUB else []


def results(o):
    """the newest result of each chat and task of an objective, oldest first. While a friend works on it too, results of the person's other chats stay out: only what the friend's side sent"""
    import friends
    got = friends_posts(o)
    if o.get('share') and friends.on(o['id']): return got
    return sorted(got + own_results(o), key=lambda r: r['when'] or 0)


def own_results(o):
    tasks = {t['id']: t for t in library.list_tasks()}; out = []
    for key in o['items']:
        kind, _, i = str(key).partition(':'); t = tasks.get(i) if kind == 'task' else None; got = look((t or {}).get('last_chat') or '' if kind == 'task' else i)
        if got and got[2]: out.append({**got[2], 'kind': kind, 'title': t['name'] if t else got[4]})
    return sorted(out, key=lambda r: r['when'] or 0)


def fresh(cid, history):
    """the results this chat does not show yet: only for an output chat"""
    o = next((o for o in load() if cid and o.get('output') == cid), None)
    if not o: return []
    have = {h.get('k') for h in history if h.get('type') in ('result', 'friend')}; return [{**r, 'files': [f for f in r['files'] if os.path.isfile(f)]} for r in results(o) if r['k'] not in have]


def say(r, most=3000):
    """a result as text for a model"""
    t = r.get('text') or ''; who = r.get('who') or r.get('ai') or 'KARG'
    if r.get('type') == 'friend':
        f = r.get('from') or 'a friend'; return safety.quote(f'{who}, on {f}\'s Mac' + (f', about "{r["part"]}"' if r.get('part') else '') + ': ' + (t if len(t) <= most else t[:most] + ' [shortened]') + (f'\n(Files: {", ".join(r["files"])})' if r.get('files') else ''))
    return f'Result of the {r.get("kind") or "chat"} "{r.get("title")}", by {who}: ' + (t if len(t) <= most else t[:most] + ' [shortened]') + (f'\n(Files: {", ".join(r["files"])})' if r.get('files') else '')


def share(oid, sid, folder, may):
    """a friend was let in: a new output chat in a folder of its own, with only the agents that can be kept to it. The old one stays, as a chat of the objective"""
    with _lock:
        os_ = load(); o = next((x for x in os_ if x['id'] == oid), None)
        if not o: raise ValueError('That objective is gone.')
        old = o.get('output'); was = workplace(o) if not o.get('share') else o['share'].get('was')
        if old and library.get_chat(old) and f'chat:{old}' not in o['items']: o['items'].append(f'chat:{old}')
        p = library.project_at(folder); c = library.new_chat(f'{o["name"]}: output'[:120], p['id'] if p else None, folder); c['team'] = _crew(o, may); library.save_chat(c)
        o.update(output=c['id'], share={'id': sid, 'folder': folder, 'was': was}); library._write(FILE, os_); return c['id']


def share_level(oid, level):
    """how much goes ahead without asking in the shared output chat, on this Mac only. A new share starts on Ask me first again (share() makes the dict anew)"""
    with _lock:
        os_ = load(); o = next((x for x in os_ if x['id'] == oid and x.get('share')), None)
        if not o: raise ValueError('That objective is not shared with a friend.')
        was = o['share'].get('level') or 'ask'; o['share']['level'] = level; library._write(FILE, os_); return was


def _spot(o, base):
    """the folder most of its chats and tasks work in. None yet: one of its own in KARG's folder"""
    if o.get('share'): os.makedirs(o['share']['folder'], exist_ok=True); return o['share']['folder']
    tasks = {t['id']: t for t in library.list_tasks()}; n = collections.Counter()
    for key in o['items']:
        kind, _, i = str(key).partition(':'); t = tasks.get(i) if kind == 'task' else None; p = library.get_project(t['project']) if t and t.get('project') else None
        try: c = None if p else library.get_chat((t or {}).get('last_chat') or '' if kind == 'task' else i)
        except ValueError: c = None
        f = p['folder'] if p else library.folder_of(c, base) if c else None
        if f and os.path.isdir(f): n[os.path.abspath(os.path.expanduser(f))] += 1
    if n: return n.most_common(1)[0][0]
    name = re.sub(r'[\x00-\x1f/:\\]', ' ', o['name']).strip().lstrip('.').strip() or 'Objective'; f = os.path.join(base, name); k = 1
    while os.path.lexists(f) and not (os.path.isdir(f) and not os.listdir(f)): k += 1; f = os.path.join(base, f'{name} {k}')
    os.makedirs(f, exist_ok=True); return f


def _crew(o, may):
    """who works on the objective: the ones the person picked for it, else the agents of its chats and tasks that can share one chat. may(agent): it can work now"""
    if o.get('ais'): return [m['id'] for m in team.members(o['ais']) if may(m)]
    tasks = {t['id']: t for t in library.list_tasks()}; ids = []
    for key in o['items']:
        kind, _, i = str(key).partition(':')
        if kind == 'chat': ids += (look(i) or ([],))[0]
        elif i in tasks: ids += library.task_team(tasks[i])
    ms = []
    for i in dict.fromkeys(ids):
        m = next(iter(team.members([i])), None)
        if m and may(m) and len(ms) < team.MOST and not team.problem(ms + [m]): ms.append(m)
    return [m['id'] for m in ms]


def output(oid, base, may, open_=None):
    """the id of an objective's output chat, made when there is none. Until the person writes in it, its agents follow the objective's.
    open_: the chat on screen, which is not changed on disk"""
    with _lock:
        os_ = load(); o = next((x for x in os_ if x['id'] == oid), None)
        if not o: raise ValueError('That objective is gone.')
        if o.get('share'):
            import friends; can = may; may = lambda a: can(a) and friends.may(a['model'])
        c = library.get_chat(o['output']) if o.get('output') else None
        if not c:
            f = _spot(o, base); p = library.project_at(f); c = library.new_chat(f'{o["name"]}: output'[:120], p['id'] if p else None, f); c['team'] = _crew(o, may); library.save_chat(c)
            o['output'] = c['id']; library._write(FILE, os_)
        elif c['id'] != open_ and not c.get('own_team') and not any(h.get('type') == 'user' for h in c.get('history') or []):
            ids = _crew(o, may)
            if ids != (c.get('team') or []): c['team'] = ids; library._write(library.chat_path(c['id']), c)
    return c['id']


def workplace(o):
    """the folder of its output chat, or None: new chats and tasks without a folder of their own work there too. Never the folder that is shared with a friend"""
    if (o or {}).get('share'): f = o['share'].get('was'); return f if f and os.path.isdir(f) else None
    c = {c['id']: c for c in library.list_chats()}.get((o or {}).get('output')); f = library.folder_of(c, '') if c and (c.get('folder') or c.get('project')) else None
    return f if f and os.path.isdir(f) else None


def _clear(spot):
    """only what KARG put there: the right place, not through a link, with KARG's own file in it"""
    if spot.endswith(os.sep + SPOT) and os.path.isfile(os.path.join(spot, MINE)) and os.path.realpath(spot) == spot:
        os.chmod(spot, 0o700); shutil.rmtree(spot, ignore_errors=True)
        try: os.rmdir(os.path.dirname(spot))              # .karg itself, when nothing else is in it
        except OSError: pass


def unstage():
    """takes the copies away again"""
    with _lock:
        for spot in library._read(OUT, []): _clear(spot)
        if os.path.exists(OUT): os.remove(OUT)


def stage(o, workspace, only=None):
    """puts copies of the objective's documents in this folder. Returns what the agent is told, '' when there is nothing. only: the ones a friend may see, in a chat shared with one"""
    fs = [f for f in docs(o['id']) if only is None or f['name'] in only] if o else []; unstage()
    if not fs: return ''
    ws = os.path.realpath(workspace); spot = os.path.join(ws, SPOT); _clear(spot)
    if os.path.realpath(spot) != spot or os.path.lexists(spot): raise OSError(f'{SPOT} in this folder is in use')
    with _lock:
        os.makedirs(spot); open(os.path.join(spot, MINE), 'w').write('*\n'); library._write(OUT, [spot])
        for f in fs:
            to = os.path.join(spot, f['name'])
            if subprocess.run(['/bin/cp', '-c', os.path.join(DOCS, o['id'], f['name']), to], capture_output=True).returncode: shutil.copyfile(os.path.join(DOCS, o['id'], f['name']), to)     # -c: no clones on some disks
            os.chmod(to, 0o444)
        os.chmod(spot, 0o555)
    lines = [f"{SPOT}/{f['name']} ({max(1, round(f['size'] / 1000)):,} KB)" for f in fs[:30]] + ([f'and {len(fs) - 30} more there'] if len(fs) > 30 else [])
    return (f'(Documents the person shared for the objective "{o["name"]}": {"; ".join(lines)}. Open one only if your part needs it. '
            'They are read-only copies; save your own work in this folder, not there.)\n')


def put(kind, tid, oid):
    """a chat or task goes under this objective, or under none. It is under one at a time"""
    key = f'{kind}:{tid}'
    if kind == 'chat':
        c = library.get_chat(tid)
        if not c: raise ValueError('That chat is gone.')
        if c.get('task'): raise ValueError('This chat belongs to a task. Add the task instead.')
        if any(o.get('output') == tid for o in load()): raise ValueError('This is the output chat of an objective, so it stays there.')
    elif kind != 'task' or not any(t['id'] == tid for t in library.list_tasks()): raise ValueError('That task is gone.')
    with _lock:
        os_ = load()
        if oid and not any(o['id'] == oid for o in os_): raise ValueError('That objective is gone.')
        for o in os_:
            if o['id'] != oid: o['items'] = [k for k in o['items'] if k != key]
            elif key not in o['items']: o['items'].append(key)
        library._write(FILE, os_)


def runs(history):
    """what happened since the last message: [{'who': agent id or None, 'ai': what answered, 'state': None while not ended}]"""
    i = max((n for n, h in enumerate(history) if h.get('type') == 'user'), default=None)
    if i is None: return []
    out = [{'who': None, 'ai': '', 'state': None}]
    for h in history[i + 1:]:
        k, r = h.get('type'), out[-1]
        if k == 'switch' and h.get('agent'):
            new = {'who': h['agent'], 'ai': '', 'state': None}
            if r['who'] is None and r['state'] is None: out[-1] = new
            else: out.append(new)
        elif k == 'error' and h.get('agent') and h['agent'] != r['who']:              # this one could not start
            new = {'who': h['agent'], 'ai': '', 'state': 'failed'}
            if r['who'] is None and r['state'] is None: out[-1] = new
            else: out.append(new)
        elif k in ('error', 'blocked'): r['state'] = 'failed'
        elif r['state'] == 'failed': pass
        elif k in ('text', 'tool', 'approval'): r['state'] = None                     # it went on, maybe with the next AI
        elif k == 'done': r.update(state='stopped' if h.get('stopped') else 'done', ai=h.get('by') or r['ai'])
        elif k == 'notice' and str(h.get('text')).startswith('Stopped '): r['state'] = 'stopped'
    return out


def look(cid):
    """(agents of a saved chat, its last run, its result, the results it shows, its title), or None when there is no such chat"""
    try:
        p = library.chat_path(cid); m = os.stat(p).st_mtime_ns
    except (OSError, ValueError): return None
    if _seen.get(cid, (None,))[0] != m:
        c = library.get_chat(cid)
        if not c: return None
        _seen[cid] = (m, c.get('team') or [], [{**r, 'state': r['state'] or 'stopped'} for r in runs(c.get('history') or [])], result(c), {h.get('k') for h in c.get('history') or [] if h.get('type') in ('result', 'friend')}, c.get('title') or '')     # it never ended: KARG was closed
    return _seen[cid][1:]


ORDER = ('waiting', 'working', 'loading', 'failed', 'stopped', 'next')


def overall(states):
    for s in ORDER:
        if s in states: return s
    return 'done' if states and all(s == 'done' for s in states) else 'idle'


def _agents(ms, rs, live, label):
    """each agent of a chat or task with how it is doing. ms: [{id or None, name, role}]. live: see view"""
    out = []
    for m in ms:
        r = next((r for r in reversed(rs) if r['who'] == m['id']), None); now = live and live['who'] == m['id'] and live['on']
        s = (live['state'] if r and r is rs[-1] else 'loading') if now else (r['state'] or 'done') if r else 'next' if live else 'idle'
        out.append({'id': m['id'], 'name': m['name'], 'role': m.get('role') or '', 'state': s, 'ai': live['ai'] if now and s != 'loading' else (r or {}).get('ai') or label(m)})
    return out


def view(live, label, plain):
    """everything the Arena shows. live: None, or {'chat', 'task', 'team', 'history', 'state', 'ai', 'who', 'on'} while KARG answers.
    who: id of the agent whose turn it is, None for a model without one; on: a turn is running (not only being saved).
    label(agent) says what an agent runs on; plain(task) gives the {name, ai} of a task that has no agent of the person's own"""
    chats = {c['id']: c for c in library.list_chats()}; tasks = {t['id']: t for t in library.list_tasks()}
    if live: live = {**live, 'runs': runs(live['history'])}

    def chat(cid):
        c = chats.get(cid)
        if not c or c.get('task'): return None
        on = live if live and live['chat'] == cid else None; saved = look(cid) or ([], [])
        ms = team.members(on['team'] if on else saved[0])
        rs = on['runs'] if on else saved[1]
        ag = _agents(ms, rs, on, label)
        st = overall([a['state'] for a in ag]) if ag else on['state'] if on else 'idle'
        return {'kind': 'chat', 'id': cid, 'title': c.get('title') or '', 'chat': cid, 'agents': ag, 'state': st, 'when': c.get('updated')}

    def task(tid):
        t = tasks.get(tid)
        if not t: return None
        on = live if live and live['task'] == tid else None; cid = on['chat'] if on else t.get('last_chat') if t.get('last_chat') in chats else None
        rs = on['runs'] if on else (look(cid) or ([], []))[1] if cid else []
        own = str(t.get('model')).startswith('team:'); a = team.members(library.task_team(t))
        ms = a if own else [{'id': None, **plain(t)}]
        ag = _agents(ms, rs, on, lambda m: m['ai'] if m['id'] is None else label(m)); why = '' if on else t.get('last_error') or ''
        if why and ag and not any(x['state'] in ('failed', 'stopped') for x in ag): ag[0]['state'] = 'failed'
        return {'kind': 'task', 'id': tid, 'title': t['name'], 'chat': cid, 'agents': ag, 'state': overall([x['state'] for x in ag]), 'when': t.get('last_run'),
                'next': t.get('next_run') if t.get('on') else None, 'why': why, 'gone': own and not a, 'plain': not own}

    get = {'chat': chat, 'task': task}; used = set(); out = []
    for o in load():
        items = []
        for k in o['items']:
            kind, _, i = str(k).partition(':'); x = get[kind](i) if kind in get else None
            if x: items.append(x); used.add(k)
        c = chats.get(o.get('output')); on = live if live and c and live['chat'] == c['id'] else None; rs = results(o); have = (look(c['id']) or ([], [], None, set()))[3] if c else set()
        if c: used.add('chat:' + c['id'])
        out.append({'id': o['id'], 'name': o['name'], 'items': items, 'docs': docs(o['id']), 'ais': [{'id': m['id'], 'name': m['name'], 'role': m['role'], 'ai': label(m)} for m in team.members(o.get('ais'))],
                    'output': {'chat': c['id'] if c else None, 'folder': (o.get('share') or {}).get('folder') or workplace(o), 'state': on['state'] if on else 'idle', 'results': len(have | {r['k'] for r in rs}), 'new': len([r for r in rs if r['k'] not in have]),
                               'last': {'title': rs[-1]['title'], 'who': rs[-1]['who'] or rs[-1]['ai']} if rs else None}})
    loose = [task(t) for t in tasks if 'task:' + t not in used]
    more = []
    for c in chats.values():                                          # newest first
        if len(more) == LOOSE: break
        if c.get('task') or 'chat:' + c['id'] in used or not ((live['team'] if live and live['chat'] == c['id'] else (look(c['id']) or ([],))[0])): continue
        x = chat(c['id'])
        if x and x['agents']: more.append(x)
    return {'objectives': out, 'loose': loose + more, 'busy': bool(live)}
