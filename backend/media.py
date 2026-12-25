"""Pictures for every model, even ones that cannot see: a tiny vision model describes the picture and macOS reads any text in
it, and that description goes to the chat model with your message. Nothing stays in memory: the vision model (SmolVLM-256M,
Apache-2.0, ~280 MB on disk, ~0.5 GB of RAM while it runs) loads for one picture and exits.

Voice input is in the app itself (macOS speech recognition, on this Mac), so it needs nothing here."""
import base64, os, re, shutil, subprocess, time, urllib.request, uuid

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
VISION_DIR = os.path.join(SUPPORT, 'vision')
HERE = os.path.dirname(os.path.abspath(__file__))
# open-source (Apache-2.0) model from the ggml-org copy of HuggingFaceTB/SmolVLM-256M-Instruct
REPO = 'https://huggingface.co/ggml-org/SmolVLM-256M-Instruct-GGUF/resolve/main/'
FILES = {'model': ('SmolVLM-256M-Instruct-Q8_0.gguf', 175054528), 'mmproj': ('mmproj-SmolVLM-256M-Instruct-Q8_0.gguf', 103769856)}
MAX_BYTES = 20_000_000
DOC_EXT = ('.pdf', '.docx', '.md', '.txt', '.csv', '.html', '.htm', '.json', '.py', '.js', '.ts', '.swift', '.c', '.h', '.rtf')
PROMPT = 'Describe this image in two or three short sentences: what it is, the main things in it, and their colors.'


def _bin(name):
    """the helper programs ship inside KARG.app (Resources/kern-backend/bin); in development they come from the build folder"""
    for d in (os.path.join(HERE, 'bin'), os.path.join(os.path.dirname(HERE), 'build'), '/opt/homebrew/bin'):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return shutil.which(name)


def ready():
    return all(os.path.exists(os.path.join(VISION_DIR, f)) and os.path.getsize(os.path.join(VISION_DIR, f)) == n for f, n in FILES.values())


def fetch(progress=lambda s: None):
    """downloads the vision model the first time a picture is used (~280 MB)"""
    os.makedirs(VISION_DIR, exist_ok=True)
    total = sum(n for _, n in FILES.values()); base = 0
    for f, size in FILES.values():
        dst = os.path.join(VISION_DIR, f)
        if os.path.exists(dst) and os.path.getsize(dst) == size:
            base += size; continue
        tmp = dst + '.part'
        r = urllib.request.urlopen(urllib.request.Request(REPO + f, headers={'User-Agent': 'KARG/0.1'}), timeout=60)
        got = 0
        with open(tmp, 'wb') as fh:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                fh.write(b); got += len(b); progress(f'Getting the picture reader ({(base + got) * 100 // total}%)')
        if os.path.getsize(tmp) != size:
            raise RuntimeError('the picture reader did not download completely')
        os.replace(tmp, dst); base += size


def save_upload(workspace, name, data_b64):
    """stores a picture the person attached, in the workspace's .kern/uploads folder; returns its path"""
    raw = base64.b64decode(data_b64.split(',', 1)[-1])
    if len(raw) > MAX_BYTES:
        raise ValueError('That picture is over 20 MB.')
    ext = (os.path.splitext(name or '')[1] or '.png').lower()
    if ext in DOC_EXT:
        d = os.path.join(workspace, '.kern', 'uploads'); os.makedirs(d, exist_ok=True)
        safe = re.sub(r'[^A-Za-z0-9._-]+', '_', os.path.basename(name))[:60]
        p = os.path.join(d, time.strftime('%Y%m%d-%H%M%S-') + safe)
        with open(p, 'wb') as fh:
            fh.write(raw)
        return p
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.tif', '.tiff', '.bmp'):
        raise ValueError('KARG can read PNG, JPEG, GIF, WebP, HEIC, TIFF and BMP pictures.')
    d = os.path.join(workspace, '.kern', 'uploads'); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:4] + ext)
    with open(p, 'wb') as fh:
        fh.write(raw)
    if ext in ('.heic', '.webp', '.tif', '.tiff', '.bmp', '.gif'):          # the vision model reads PNG and JPEG
        png = p.rsplit('.', 1)[0] + '.png'
        if subprocess.run(['sips', '-s', 'format', 'png', p, '--out', png], capture_output=True).returncode == 0:
            p = png
    return p


def is_doc(p):
    return p.lower().endswith(DOC_EXT)


def thumb(p):
    """a small preview for the chat window (kept in the chat's history, so it stays small)"""
    if is_doc(p):
        return ''
    out = p.rsplit('.', 1)[0] + '.thumb.jpg'
    subprocess.run(['sips', '-Z', '360', '-s', 'format', 'jpeg', '-s', 'formatOptions', '70', p, '--out', out], capture_output=True)
    try:
        with open(out, 'rb') as fh:
            return 'data:image/jpeg;base64,' + base64.b64encode(fh.read()).decode()
    except OSError:
        return ''


def _shrink(p):
    """a big photo gains nothing for a 256M model and costs time: send it at most 1024 px wide"""
    out = p.rsplit('.', 1)[0] + '.small.png'
    if subprocess.run(['sips', '-Z', '1024', '-s', 'format', 'png', p, '--out', out], capture_output=True).returncode == 0:
        return out
    return p


def read_text(p):
    ocr = _bin('kern-ocr')
    if not ocr:
        return ''
    try:
        return subprocess.run([ocr, p], capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception:
        return ''


def describe(p):
    cli = _bin('llama-mtmd-cli')
    if not cli or not ready():
        return ''
    m, mm = (os.path.join(VISION_DIR, FILES[k][0]) for k in ('model', 'mmproj'))
    try:
        r = subprocess.run([cli, '-m', m, '--mmproj', mm, '--image', _shrink(p), '-p', PROMPT, '-n', '110', '--temp', '0',
                            '-c', '4096', '--no-warmup'], capture_output=True, text=True, timeout=180)
        out = r.stdout.strip()
        out = re.sub(r'\s+', ' ', out).strip()
        return out
    except Exception:
        return ''


def look(paths, status=lambda s: None):
    """what the chat model gets for the attached pictures: a description plus any text in each one"""
    if not ready():
        status('Getting the picture reader (one time, 280 MB)')
        try:
            fetch(status)
        except Exception as e:
            status(f'Could not get the picture reader: {e}')
    parts = []
    for i, p in enumerate(paths):
        status('Looking at the picture' + (f' {i + 1} of {len(paths)}' if len(paths) > 1 else ''))
        d, t = describe(p), read_text(p)
        rel = os.path.basename(p)
        block = f'[Picture {i + 1}: {rel}]'
        block += f'\nWhat it shows: {d}' if d else '\nWhat it shows: (the picture reader could not describe it)'
        if t:
            block += '\nText in the picture:\n' + t[:3000]
        parts.append(block)
    return ('The user attached pictures. You cannot see them, so here is what a picture reader found. Use it to answer.\n\n'
            + '\n\n'.join(parts)) if parts else ''
