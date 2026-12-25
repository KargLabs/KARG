"""Undo for every model: before KARG changes files, it keeps a copy; Undo puts them back.

  - write_file and edit_file: the one file, wherever it is
  - run (terminal): every file in the workspace, compared after the command, so deletes, moves and overwrites are all covered.
    Changes a command makes outside the workspace are not covered. Folders of downloaded packages (SKIP) are left out.

Copies are APFS clones, which take no extra space until the file changes. Undo first saves what is there now, so an undo can be
undone too. Copies are kept KEEP_DAYS days, in ~/Library/Application Support/KARG/undo."""
import ctypes, json, os, re, shutil, stat, sys, time, uuid

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
KEEP_DAYS = 14
MAX_FILES = 20000               # a workspace with more files than this gets no undo for terminal commands (and KARG says so)
MAX_COPY = 300_000_000          # bytes that may be really copied when cloning is not possible (another disk)
SKIP = {'node_modules', '.venv', 'venv', '__pycache__', '.karg'}


class TooBig(Exception):
    pass


def _clone(src, dst, budget):
    """clones a file (or link) at no cost in space; copies it when the disk can't clone, within the budget"""
    st = os.lstat(src)
    if stat.S_ISLNK(st.st_mode):
        os.symlink(os.readlink(src), dst); return
    if not stat.S_ISREG(st.st_mode):
        raise OSError('not a normal file')
    if sys.platform == 'darwin':
        lib = ctypes.CDLL(None, use_errno=True)
        if lib.clonefile(os.fsencode(src), os.fsencode(dst), 1) == 0:        # 1 = do not follow links
            return
    budget[0] -= st.st_size
    if budget[0] < 0:
        raise TooBig()
    shutil.copy2(src, dst, follow_symlinks=False)


def _sig(p):
    try:
        s = os.lstat(p)
    except OSError:
        return None
    return [s.st_size, s.st_mtime_ns, s.st_ino, stat.S_IFMT(s.st_mode), stat.S_IMODE(s.st_mode)]


def _scan(root):
    """({file: signature}, {folders}) under root"""
    files, dirs = {}, set()
    for d, subs, names in os.walk(root):
        for x in list(subs):
            p = os.path.join(d, x)
            if x in SKIP:
                subs.remove(x)
            elif os.path.islink(p):
                subs.remove(x); names.append(x)
            else:
                dirs.add(p)
        for n in names:
            p = os.path.join(d, n); s = _sig(p)
            if s and s[3] in (stat.S_IFREG, stat.S_IFLNK):
                files[p] = s
        if len(files) + len(dirs) > MAX_FILES:
            raise TooBig()
    return files, dirs


class Undo:
    def __init__(self, root=None):
        self.root = root or os.path.join(SUPPORT, 'undo')

    def _dir(self, uid):
        if not re.fullmatch(r'[\w-]+', uid or ''):
            raise ValueError('bad undo id')
        return os.path.join(self.root, uid)

    def _new(self, what):
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        uid = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
        os.makedirs(self._dir(uid), mode=0o700)
        return {'id': uid, 'time': time.time(), 'what': what, 'files': [], 'new_dirs': [], 'gone_dirs': []}

    def _keep(self, rec, path, budget):
        f = {'path': path, 'had': os.path.lexists(path), 'before': _sig(path)}
        if f['had']:
            f['store'] = str(len(rec['files'])); _clone(path, os.path.join(self._dir(rec['id']), f['store']), budget)
        rec['files'].append(f)

    # ---- before and after a change ----
    def begin_file(self, path, what):
        self.prune(); rec = self._new(what)
        try:
            self._keep(rec, path, [MAX_COPY])
        except BaseException:
            self.discard(rec); raise
        d = os.path.dirname(path)
        while d and not os.path.isdir(d):
            rec['new_dirs'].append(d); d = os.path.dirname(d)
        return rec

    def begin_folder(self, root, what):
        """None when the folder is too large to keep a copy of"""
        self.prune(); root = os.path.realpath(root); rec = None
        try:
            files, dirs = _scan(root)
            rec = self._new(what); rec['root'] = root; rec['dirs'] = dirs; budget = [MAX_COPY]
            for p in files:
                try:
                    self._keep(rec, p, budget)
                except FileNotFoundError:
                    pass
            return rec
        except (TooBig, OSError):
            if rec:
                self.discard(rec)
            return None

    def commit(self, rec):
        """keeps only what really changed; returns the undo id, or None when nothing did"""
        root = rec.pop('root', None); root_new = rec.pop('root_new', False); kept = []; d = self._dir(rec['id'])
        for f in rec['files']:
            now = _sig(f['path'])
            if now != f['before'] or (now and f['had'] and root is None and not self._same(f, d)):
                f['after'] = now; kept.append(f)
            elif f.get('store'):
                os.remove(os.path.join(d, f['store']))
        if root:
            before = {f['path'] for f in rec['files']}; dirs = rec.pop('dirs')
            try:
                files, now_dirs = _scan(root)
            except TooBig:
                files, now_dirs = {}, dirs
                rec['partial'] = True                    # the command made a huge number of files: new ones are not tracked
            for p, s in files.items():
                if p not in before:
                    kept.append({'path': p, 'had': False, 'before': None, 'after': s})
            rec['new_dirs'] = sorted(now_dirs - dirs, key=len, reverse=True) + ([root] if root_new and os.path.isdir(root) else [])
            rec['gone_dirs'] = sorted(x for x in dirs if not os.path.isdir(x))
        rec['files'] = kept
        if not kept and not rec['gone_dirs'] and not (root and rec['new_dirs']):
            self.discard(rec); return None
        self._save(rec); return rec['id']

    def join(self, first, second):
        """two changes made by one step become one undo; returns its id"""
        a, b = self.load(first), self.load(second); had = {f['path']: f for f in b['files']}
        for f in a['files']:
            g = had.pop(f['path'], None)
            if g: f['after'] = g['after']                 # changed twice: the first copy is the one to go back to
        for f in had.values():
            if f.get('store'):
                n = str(len(a['files']) + 1000); os.rename(os.path.join(self._dir(second), f['store']), os.path.join(self._dir(first), n)); f['store'] = n
            a['files'].append(f)
        a['new_dirs'] += [d for d in b['new_dirs'] if d not in a['new_dirs']]; a['gone_dirs'] += b['gone_dirs']
        self._save(a); self.discard(b); return first

    def _same(self, f, d):
        try:
            with open(f['path'], 'rb') as a, open(os.path.join(d, f['store']), 'rb') as b:
                return a.read() == b.read()
        except OSError:
            return False

    def _save(self, rec):
        p = os.path.join(self._dir(rec['id']), 'meta.json')
        with open(p + '.tmp', 'w') as fh:
            json.dump(rec, fh)
        os.replace(p + '.tmp', p)

    def discard(self, rec):
        shutil.rmtree(self._dir(rec['id']), ignore_errors=True)

    # ---- putting it back ----
    def load(self, uid):
        try:
            with open(os.path.join(self._dir(uid), 'meta.json')) as fh:
                return json.load(fh)
        except OSError:
            raise ValueError('That change is too old to undo.')

    def changed_since(self, rec):
        """files someone changed after KARG did"""
        return [f['path'] for f in rec['files'] if _sig(f['path']) != f['after']]

    def restore(self, uid, force=False):
        """{'changed': [...]} when files were edited since (nothing done unless force), else {'redo': id, 'files': [...]}"""
        rec = self.load(uid); later = self.changed_since(rec)
        if later and not force:
            return {'changed': later}
        back = self._new('undo'); budget = [MAX_COPY]
        try:
            for f in rec['files']:                       # what is there now is saved first, so nothing can be lost
                self._keep(back, f['path'], budget)
        except (TooBig, OSError) as e:
            self.discard(back); raise ValueError(f'Could not undo safely, so nothing was changed. {e}'.strip())
        back['new_dirs'] = [d for d in rec['gone_dirs'] if not os.path.isdir(d)][::-1]
        back['gone_dirs'] = [d for d in rec['new_dirs'] if os.path.isdir(d)][::-1]
        failed = []; src = self._dir(uid)
        for d in rec['gone_dirs']:
            os.makedirs(d, exist_ok=True)
        for f in rec['files']:
            p = f['path']
            try:
                if f['had']:
                    os.makedirs(os.path.dirname(p), exist_ok=True); tmp = p + '.karg-undo'
                    if os.path.lexists(tmp):
                        os.remove(tmp)
                    _clone(os.path.join(src, f['store']), tmp, [1 << 62]); os.replace(tmp, p)
                elif os.path.lexists(p):
                    os.remove(p)
            except OSError as e:
                failed.append(f'{os.path.basename(p)}: {e.strerror or e}')
        for d in rec['new_dirs']:
            try:
                os.rmdir(d)                              # only when it is empty
            except OSError:
                pass
        for f in back['files']:
            f['after'] = _sig(f['path'])
        self._save(back)
        return {'redo': back['id'], 'files': [f['path'] for f in rec['files']], 'failed': failed}

    def prune(self):
        try:
            for n in os.listdir(self.root):
                p = os.path.join(self.root, n)
                if time.time() - os.path.getmtime(p) > KEEP_DAYS * 86400:
                    shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass
