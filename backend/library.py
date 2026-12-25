"""KARG's library: saved chats, projects and agent tasks.

RAM stays flat however many chats there are: the engine holds one chat at a time. When you leave a chat, its engine memory
is written to the SSD (qe_save_state, a fraction of a second) and loaded back when you return. If that file is missing or
was made for a different tool list or model, KARG re-reads the chat's text instead (slower, same result).

Files (all under ~/Library/Application Support/KARG):
  chats/<id>/chat.json      title, project, folder, the conversation, what the window shows
  chats/<id>/memory.qstate  the engine's memory for that chat (KARG's own engine only)
  projects.json             [{id, name, folder}]
  tasks.json                [{id, name, prompt, every, at, weekday, project, on, last_run, next_run, last_chat}]
"""
import datetime, json, os, re, shutil, threading, time, uuid

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
CHATS = os.path.join(SUPPORT, 'chats')
PROJECTS = os.path.join(SUPPORT, 'projects.json')
TASKS = os.path.join(SUPPORT, 'tasks.json')
KEEP_STATES = 30            # engine memory files kept for the most recent chats; older chats re-read their text instead
_lock = threading.RLock()


def _new_id():
    return datetime.datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{uuid.uuid4().hex}.tmp'                  # its own file: two saves at once don't collide
    with open(tmp, 'w') as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def _read(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def title_from(text):
    t = re.sub(r'\s+', ' ', text).strip()
    return (t[:60].rsplit(' ', 1)[0] + '…') if len(t) > 60 else (t or 'New chat')


# ---------- chats ----------
def chat_path(cid, name='chat.json'):
    if not re.fullmatch(r'[\w-]+', cid or ''):
        raise ValueError('bad chat id')
    return os.path.join(CHATS, cid, name)


def get_chat(cid):
    return _read(chat_path(cid), None)


def save_chat(chat):
    chat['updated'] = time.time()
    with _lock:
        _write(chat_path(chat['id']), chat)


def new_chat(title='New chat', project=None, folder='', task=None):
    return {'id': _new_id(), 'title': title, 'project': project, 'folder': folder, 'task': task,
            'created': time.time(), 'updated': time.time(), 'data': {}, 'history': [], 'state_key': '', 'trace': 1}


_meta = {}                 # chat id: (when its file changed, the few fields the lists show), so listing does not read every chat again


def list_chats(project=None, limit=None, query=''):
    out = []
    if os.path.isdir(CHATS):
        ids = os.listdir(CHATS)
        for cid in set(_meta) - set(ids):
            _meta.pop(cid, None)
        for cid in ids:
            p = os.path.join(CHATS, cid, 'chat.json')
            try:
                m = os.stat(p).st_mtime_ns
            except OSError:
                continue
            if _meta.get(cid, (None,))[0] != m:
                c = _read(p, None)
                if not c:
                    continue
                _meta[cid] = (m, {k: c.get(k) for k in ('id', 'title', 'project', 'task', 'updated', 'created', 'folder', 'trace')})
            c = _meta[cid][1]
            if project is not None and c.get('project') != project:
                continue
            if query and query.lower() not in (c.get('title') or '').lower():
                continue
            out.append(dict(c))
    out.sort(key=lambda c: c['updated'] or 0, reverse=True)
    return out[:limit] if limit else out


TRASH = os.path.join(SUPPORT, 'chats-trash')


def delete_chat(cid):
    """the chat's engine memory (tens to hundreds of MB) goes at once; the words are kept a day so Undo can bring the chat back"""
    with _lock:
        d = os.path.dirname(chat_path(cid))
        shutil.rmtree(os.path.join(TRASH, cid), ignore_errors=True)
        try: os.remove(os.path.join(d, 'memory.qstate'))
        except OSError: pass
        os.makedirs(TRASH, exist_ok=True)
        try: shutil.move(d, os.path.join(TRASH, cid))
        except OSError: shutil.rmtree(d, ignore_errors=True)
        now = time.time()
        for n in os.listdir(TRASH):
            if now - os.path.getmtime(os.path.join(TRASH, n)) > 86400: shutil.rmtree(os.path.join(TRASH, n), ignore_errors=True)


def restore_chat(cid):
    with _lock:
        t = os.path.join(TRASH, cid); d = os.path.dirname(chat_path(cid))
        if os.path.isdir(t) and not os.path.exists(d): shutil.move(t, d); return True
    return False


def rename_chat(cid, title):
    c = get_chat(cid)
    if c:
        c['title'] = title.strip()[:120] or c['title']; save_chat(c)


def prune_states(keep_id=None):
    """keeps engine memory files only for the most recent chats (each is tens to hundreds of MB)"""
    files = []
    for c in list_chats():
        p = chat_path(c['id'], 'memory.qstate')
        if os.path.exists(p):
            files.append((c['id'], p))
    for cid, p in files[KEEP_STATES:]:
        if cid != keep_id:
            try:
                os.remove(p)
            except OSError:
                pass


# ---------- projects ----------
def list_projects():
    ps = _read(PROJECTS, [])
    for p in ps:
        p['chats'] = len(list_chats(project=p['id']))
    return ps


def get_project(pid):
    return next((p for p in _read(PROJECTS, []) if p['id'] == pid), None)


def add_project(name, folder):
    folder = os.path.abspath(os.path.expanduser(folder))
    os.makedirs(folder, exist_ok=True)
    with _lock:
        ps = _read(PROJECTS, [])
        p = {'id': uuid.uuid4().hex[:10], 'name': (name or os.path.basename(folder) or 'Project').strip()[:80], 'folder': folder,
             'created': time.time()}
        ps.append(p); _write(PROJECTS, ps)
    return p


def remove_project(pid):
    """removes the project from KARG (its folder and files stay); its chats move to Chats"""
    with _lock:
        _write(PROJECTS, [p for p in _read(PROJECTS, []) if p['id'] != pid])
        for c in list_chats(project=pid):
            ch = get_chat(c['id']); ch['project'] = None; _write(chat_path(ch['id']), ch)


# ---------- folders: every chat works in one ----------
def folder_of(chat, default):
    p = get_project(chat['project']) if chat.get('project') else None
    return os.path.abspath(os.path.expanduser((p or {}).get('folder') or chat.get('folder') or default))


def folder_name(path):
    return 'Home' if os.path.realpath(path) == os.path.realpath(os.path.expanduser('~')) else os.path.basename(path.rstrip('/')) or path


def list_folders(default, *also):
    """the folders of all chats and projects, the one used last first. also: folders to list even without a chat"""
    out = {}
    def add(path, name=None, project=None):
        path = os.path.abspath(os.path.expanduser(path)); key = os.path.realpath(path)
        f = out.setdefault(key, {'path': path, 'name': name or folder_name(path), 'project': project, 'chats': 0, 'updated': 0})
        if project and not f['project']:
            f.update(project=project, name=name)
        return f
    for p in _read(PROJECTS, []):
        add(p['folder'], p['name'], p['id'])['updated'] = p.get('created') or 0
    for c in list_chats():
        f = add(folder_of(c, default)); f['chats'] += 1; f['updated'] = max(f['updated'], c['updated'] or 0)
    for p in also:
        add(p)
    fs = sorted(out.values(), key=lambda f: -f['updated'])
    for f in fs:
        f['exists'] = os.path.isdir(f['path'])
    return fs


def project_at(folder):
    """the project that uses this folder, if there is one"""
    return next((p for p in _read(PROJECTS, []) if os.path.realpath(p['folder']) == os.path.realpath(folder)), None)


# ---------- agent tasks ----------
EVERY = ('hour', 'day', 'weekday', 'week', 'hand')      # hand: only when the person presses Run now
WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def next_run(t, after=None):
    """the next time a task is due, from its schedule: every hour (at :MM), day, weekday (Mon-Fri) or week, at HH:MM"""
    if t['every'] == 'hand': return None
    now = after or datetime.datetime.now()
    hh, mm = (int(x) for x in (t.get('at') or '09:00').split(':'))
    if t['every'] == 'hour':
        n = now.replace(minute=mm, second=0, microsecond=0)
        return (n if n > now else n + datetime.timedelta(hours=1)).timestamp()
    n = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if n <= now:
        n += datetime.timedelta(days=1)
    for _ in range(8):
        if t['every'] == 'day' or (t['every'] == 'weekday' and n.weekday() < 5) or \
                (t['every'] == 'week' and n.weekday() == int(t.get('weekday', 0))):
            return n.timestamp()
        n += datetime.timedelta(days=1)
    return n.timestamp()


def list_tasks():
    return _read(TASKS, [])


def save_task(t):
    t = dict(t)
    if t.get('every') not in EVERY:
        raise ValueError('every must be one of ' + ', '.join(EVERY))
    if not (t.get('prompt') or '').strip():
        raise ValueError('a task needs instructions')
    if not re.fullmatch(r'\d{1,2}:\d{2}', t.get('at') or '09:00'):
        raise ValueError('time must look like 09:00')
    if t.get('model', '') not in ('', 'rank', 'mac') and not re.fullmatch(r'team:([0-9a-f]{10}|ai:\S.{0,290})', str(t.get('model'))):       # team: one of the person's own agents, or an AI by itself (team.py)
        raise ValueError('pick what the task runs on')
    t['allow'] = t.get('allow') is True
    with _lock:
        ts = _read(TASKS, [])
        old = next((x for x in ts if x['id'] == t.get('id')), None)
        if t.get('model', '').startswith('team:'):                   # several agents take turns; the first one is also in model
            ids = [i for i in (t if isinstance(t.get('team'), list) else old or {}).get('team') or [] if isinstance(i, str)]; t['team'] = ids if ids[:1] == [t['model'][5:]] else [t['model'][5:]]
        else: t['team'] = []
        if old is None:
            t['id'] = uuid.uuid4().hex[:10]; t.setdefault('on', True); t['last_run'] = None; t['last_chat'] = None
            ts.append(t); old = t
        else:
            old.update({k: t[k] for k in ('name', 'prompt', 'every', 'at', 'weekday', 'project', 'on', 'model', 'team', 'allow') if k in t})
        old['name'] = (old.get('name') or title_from(old['prompt'])).strip()[:80]
        old['next_run'] = next_run(old)
        _write(TASKS, ts)
    return old


def task_team(t):
    """the ids of the agents a task is given to, in the order they take turns"""
    return (t.get('team') or [t['model'][5:]]) if str(t.get('model')).startswith('team:') else []


def update_task(tid, **kw):
    with _lock:
        ts = _read(TASKS, [])
        for t in ts:
            if t['id'] == tid:
                t.update(kw)
                if 'on' in kw or 'last_run' in kw:
                    t['next_run'] = next_run(t)
        _write(TASKS, ts)


def remove_task(tid):
    with _lock:
        _write(TASKS, [t for t in _read(TASKS, []) if t['id'] != tid])


def due_tasks():
    now = time.time()
    return [t for t in list_tasks() if t.get('on') and t.get('next_run') and t['next_run'] <= now]


def describe(t):
    at = t.get('at') or '09:00'
    return {'hand': 'Only when you run it', 'hour': f'Every hour at :{at.split(":")[1]}', 'day': f'Every day at {at}', 'weekday': f'Weekdays at {at}',
            'week': f'Every {WEEKDAYS[int(t.get("weekday", 0))]} at {at}'}.get(t.get('every'), '')
