"""First-launch model download. KARG reads a small manifest (JSON) from MANIFEST_URL, then downloads each file it lists
into the model folder, resuming partial files, and checks every file's SHA-256 before using it.

Manifest format:
  {"name": "KARG 35B", "version": "1",
   "files": [{"path": "packed4.bin", "size": 18119393280, "sha256": "...", "url": "packed4.bin"}, ...]}
"url" may be absolute or relative to the manifest. Changing hosts = uploading the files elsewhere and pointing
MANIFEST_URL (or the "model_url" setting) at the new manifest."""
import os, json, time, shutil, hashlib, errno, http.client, urllib.request, urllib.error, urllib.parse

MANIFEST_URL = ''          # set when the files are hosted
MODEL_DIR = os.environ.get('KERN_MODEL_DIR') or os.path.expanduser('~/Library/Application Support/KARG/model')
MODELS_DIR = os.path.expanduser('~/Library/Application Support/KARG/models')
DEFAULT_MODEL = 'qwen36-35b'
PUBLIC_35B = os.environ.get('KARG_PUBLIC_35B', 'https://huggingface.co/Karglabs/KARG-35B/resolve/main/manifest.json')   # the free model, open to everyone


def model_dir(model_id=DEFAULT_MODEL):
    """where a model from the license server's list lives (the first model keeps the original folder)"""
    return MODEL_DIR if model_id == DEFAULT_MODEL else os.path.join(MODELS_DIR, model_id)
REQUIRED = ['resident.bin', 'resident.idx', 'tokenizer/tokenizer.json', 'tokenizer/tokenizer_config.json']
EXPERTS = [('experts.bin', 'experts.bin.json'), ('packed4.bin', 'packed4.bin.json')]   # either pair will do
UA = 'KARG/0.1'


def spec(model_dir):
    """kern.json in a model folder describes a model that needs a different engine build (e.g. the 80B): label, engine, presets"""
    try:
        return json.load(open(os.path.join(model_dir, 'kern.json')))
    except Exception:
        return None


def installed(model_dir=MODEL_DIR):
    has = lambda f: os.path.exists(os.path.join(model_dir, f))
    sp = spec(model_dir)
    if sp and sp.get('engine') == 'stream122':
        return (has('.complete') and all(map(has, REQUIRED)) and has('tokenizer/config.json')
                and (has('packed4.bin') or all(has(f'layers/{i:02}.bin') for i in range(48))))
    if sp and sp.get('engine') == 'next':
        return all(map(has, ('resident_next.bin', 'resident_next.idx', 'packed4.bin', 'tokenizer/tokenizer.json')))
    return has('.complete') and all(map(has, REQUIRED)) and any(has(a) and has(b) for a, b in EXPERTS)


def fetch_manifest(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    m = json.loads(urllib.request.urlopen(req, timeout=30).read())
    for f in m['files']:
        f['url'] = urllib.parse.urljoin(url, f.get('url') or f['path'])
        if '..' in f['path'].split('/') or f['path'].startswith('/'):
            raise ValueError('bad path in manifest')
    return m


def free_first(model_id, licensed):
    """the free 35B comes from its public page, so a rush of downloads never reaches KARG's license server; the license server
    is the way back when that page can't be read, and the only way for every other model"""
    if model_id == DEFAULT_MODEL and PUBLIC_35B:
        try:
            return fetch_manifest(PUBLIC_35B)
        except Exception:
            pass
    return licensed(model_id)


def download(source, emit, stop, model_dir=MODEL_DIR):
    """source: a manifest URL, or a function returning a manifest with fresh links (the license server's links expire
    after a few hours; KARG asks for new ones and resumes). emit({'type': 'download', ...}) as it goes; stop is a
    threading.Event. Raises on failure."""
    os.makedirs(model_dir, exist_ok=True)
    emit({'type': 'download', 'state': 'checking'})
    get = source if callable(source) else (lambda: fetch_manifest(source))
    m = get()
    for f in m['files']:
        if '..' in f['path'].split('/') or f['path'].startswith('/'):
            raise ValueError('bad path in manifest')
        if '/' in f.get('into', ''):
            raise ValueError('bad path in manifest')
    total = sum(f['size'] for f in m['files'])
    joined = {}                                        # files that arrive in pieces: {name: full size}; the pieces come in order
    for f in m['files']:
        if f.get('into'):
            if f['offset'] != joined.get(f['into'], 0):
                raise ValueError('bad piece in manifest')
            joined[f['into']] = f['offset'] + f['size']
    have = sum(min(max(os.path.getsize(p) - f.get('offset', 0), 0), f['size']) for f in m['files']
               for p in [os.path.join(model_dir, f.get('into') or f['path']) + x for x in ('.part', '')] if os.path.exists(p))
    free = shutil.disk_usage(model_dir).free
    if free < total - have + 3_000_000_000:          # room to spare
        raise RuntimeError(f'Not enough disk space: the model needs {(total - have + 3e9) / 1e9:.1f} GB free and this Mac has '
                           f'{free / 1e9:.1f} GB free. Free up some space and try again.')
    done = 0; t0 = time.time(); last = 0; base_done = None
    for f in m['files']:
        lo = f.get('offset', 0) if f.get('into') else 0; full = joined.get(f.get('into'), f['size'])   # where this piece goes, and the whole file's size
        dest = os.path.join(model_dir, f.get('into') or f['path']); part = dest + '.part'
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and os.path.getsize(dest) == full and _sha(dest, lo, f['size']) == f['sha256']:
            done += f['size']; continue
        if f.get('into') and os.path.exists(dest):     # a damaged piece in a finished file: go on from there, as a partial download
            os.replace(dest, part)
        h = hashlib.sha256(); pos = 0
        if os.path.exists(part):                       # resume: hash what is already there
            pos = min(max(os.path.getsize(part) - lo, 0), f['size'])
            _sha(part, lo, pos, h)
        if base_done is None:
            base_done = done + pos                      # speed counts only bytes fetched this session
        tries = 0
        while pos < f['size']:                         # a dropped or stalled connection goes on from the last byte, up to 8 times in a row without progress
            r = None; before = pos
            try:
                for attempt in range(2):
                    req = urllib.request.Request(f['url'], headers={'User-Agent': UA, **({'Range': f'bytes={pos}-'} if pos else {})})
                    try:
                        r = urllib.request.urlopen(req, timeout=60); break
                    except urllib.error.HTTPError as e:
                        if e.code in (429, 500, 502, 503, 504):      # busy: wait and try again
                            raise ConnectionError(f'the download server is busy ({e.code})')
                        if e.code in (401, 403, 410) and attempt == 0 and callable(source):   # link expired: get fresh ones
                            fresh = {x['path']: x['url'] for x in get()['files']}; f['url'] = fresh[f['path']]
                            for x in m['files']:
                                x['url'] = fresh.get(x['path'], x['url'])
                            continue
                        raise RuntimeError(f'The download server refused {f["path"]} ({e.code}). Press Download again to retry.')
                if pos and r.status != 206:            # server ignored the range: start this file over
                    pos = before = 0; h = hashlib.sha256()
                with open(part, 'ab') as out:
                    out.truncate(lo + pos)             # pieces already in the file stay
                    while pos < f['size']:
                        if stop.is_set():
                            emit({'type': 'download', 'state': 'paused', 'done': done + pos, 'total': total}); return False
                        b = r.read(min(1 << 20, f['size'] - pos))
                        if not b:
                            break
                        out.write(b); h.update(b); pos += len(b)
                        now = time.time()
                        if now - last > 0.25:
                            last = now; got = done + pos
                            rate = (got - base_done) / max(now - t0, 1e-3)
                            emit({'type': 'download', 'state': 'downloading', 'done': got, 'total': total, 'rate': rate,
                                  'eta': (total - got) / rate if rate > 0 else None})
            except (OSError, http.client.HTTPException) as e:
                if isinstance(e, OSError) and e.errno == errno.ENOSPC: raise
                why = e
            else:
                why = 'the connection closed early'
            finally:
                if r is not None: r.close()
            if pos < f['size']:
                tries = 1 if pos > before else tries + 1
                if tries > 8:
                    raise RuntimeError(f'The download stopped ({why}). What is already here is kept: press Download again to go on.')
                if stop.wait(min(2 ** tries, 30)):
                    emit({'type': 'download', 'state': 'paused', 'done': done + pos, 'total': total}); return False
        if pos != f['size'] or h.hexdigest() != f['sha256']:
            os.truncate(part, lo) if lo else os.remove(part)
            raise RuntimeError(f'{f["path"]} did not download correctly (checksum mismatch). Press Download again to retry.')
        done += f['size']
        if lo + f['size'] == full:                     # the last piece (or the only one)
            os.replace(part, dest)
    open(os.path.join(model_dir, '.complete'), 'w').write(json.dumps({'name': m.get('name'), 'version': m.get('version')}))
    emit({'type': 'download', 'state': 'done', 'done': total, 'total': total})
    return True


def _sha(p, start=0, size=None, h=None):
    h = h or hashlib.sha256(); left = os.path.getsize(p) - start if size is None else size
    with open(p, 'rb') as fh:
        fh.seek(start)
        while left > 0 and (b := fh.read(min(8 << 20, left))):
            h.update(b); left -= len(b)
    return h.hexdigest()
