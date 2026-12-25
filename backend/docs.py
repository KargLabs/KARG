"""Long documents without reading them all: KARG finds the parts that answer the question and hands only those to the model.
Reading is the slow part of a local model (about 25 words a second), so a 40-page PDF read whole would take half an hour,
while the 4 best sections take seconds. The text and its index are cached per file, so follow-up questions are instant.
Formats: PDF (macOS PDFKit), Word .docx, Markdown, text, code, HTML, CSV."""
import hashlib, html as _html, math, os, re, subprocess, zipfile
from collections import Counter

CHUNK = 1100           # characters per section the model gets (~275 tokens)
TOP = 4
_cache = {}            # (path, mtime, size) -> {'chunks': [...], 'idf': {...}, 'pages': n}
STOP = set('the a an and or of to in on for with is are was were be been it this that as at by from not no do does did how what when where who why which can could should would will you your i we they he she them his her our their my me there here about into over than then so if but also any all'.split())


def _bin(name):
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, 'bin'), os.path.join(os.path.dirname(here), 'build')):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p


def extract(path):
    """the document's text; pages are separated by a form feed"""
    ext = os.path.splitext(path)[1].lower()
    if ext == '.pdf':
        exe = _bin('kern-pdf')
        if not exe:
            raise RuntimeError('PDF reading is not available in this build')
        r = subprocess.run([exe, path], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError('could not open that PDF (it may be locked or damaged)')
        return r.stdout
    if ext == '.docx':
        with zipfile.ZipFile(path) as z:
            x = z.read('word/document.xml').decode('utf8', 'replace')
        x = re.sub(r'</w:p>', '\n', x); x = re.sub(r'<w:tab/>', '\t', x); x = re.sub(r'<w:br[^>]*/>', '\n', x)
        # a Heading style becomes a markdown heading so sections have names
        x = re.sub(r'<w:p\b[^>]*>(?:(?!</w:p>).)*?<w:pStyle w:val="Heading(\d)"/>((?:(?!</w:p>).)*)</w:p>',
                   lambda m: '#' * int(m.group(1)) + ' ' + re.sub(r'<[^>]+>', '', m.group(2)) + '\n', x, flags=re.S)
        return _html.unescape(re.sub(r'<[^>]+>', '', x))
    raw = open(path, 'rb').read(30_000_000).decode('utf8', 'replace')
    if ext in ('.html', '.htm'):
        import tools
        return tools.html_to_text(raw)
    return raw


def _tokens(s):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.'-]*", s.lower()) if w not in STOP and len(w) > 1]


def _chunks(text):
    """sections split on headings and paragraph breaks, about CHUNK characters each, each labelled with its page and heading"""
    out, page, heading = [], 1, ''
    for pg_i, pg in enumerate(text.split('\f')):
        page = pg_i + 1
        buf = ''
        for para in re.split(r'\n\s*\n|\n(?=#{1,4} )', pg):
            para = para.strip()
            if not para:
                continue
            m = re.match(r'#{1,4} (.+)', para)
            if m:
                heading = m.group(1).strip()[:80]
            elif len(para) < 70 and para[:1].isupper() and not para.endswith(('.', ',', ';')) and '\n' not in para:
                heading = para                                   # a short title-like line in a PDF
            if buf and len(buf) + len(para) > CHUNK:
                out.append({'page': page, 'head': heading, 'text': buf.strip()}); buf = ''
            while len(para) > CHUNK * 1.5:                       # a huge paragraph or table
                out.append({'page': page, 'head': heading, 'text': para[:CHUNK]}); para = para[CHUNK:]
            buf += para + '\n\n'
        if buf.strip():
            out.append({'page': page, 'head': heading, 'text': buf.strip()})
    return out


def load(path):
    st = os.stat(path); key = (path, st.st_mtime_ns, st.st_size)
    d = _cache.get(key)
    if d:
        return d
    text = extract(path)
    if not text.strip():
        raise RuntimeError('no text found in that file (a scanned document needs reading with the picture reader first)')
    ch = _chunks(text)
    df = Counter()
    for c in ch:
        c['tf'] = Counter(_tokens(c['head'] + ' ' + c['head'] + ' ' + c['text']))      # words in a heading count double
        c['len'] = sum(c['tf'].values()) or 1
        df.update(c['tf'].keys())
    n = len(ch)
    d = {'chunks': ch, 'idf': {w: math.log(1 + (n - f + .5) / (f + .5)) for w, f in df.items()},
         'avg': sum(c['len'] for c in ch) / n, 'text': text, 'pages': text.count('\f') + 1, 'chars': len(text)}
    _cache.clear(); _cache[key] = d                              # one document at a time keeps memory small
    return d


def search(path, query, limit=2400):
    d = load(path); ch = d['chunks']
    head = f"{os.path.basename(path)}: {d['pages']} page(s), {len(ch)} sections, {d['chars']:,} characters."
    q = _tokens(query)
    if not q:                                                    # no question: the outline
        seen, lines = set(), []
        for c in ch:
            if c['head'] and c['head'] not in seen:
                seen.add(c['head']); lines.append(f"p.{c['page']} {c['head']}")
        return head + '\nOutline:\n' + '\n'.join(lines[:60])
    scored = []
    for i, c in enumerate(ch):
        s = 0.0
        for w in set(q):
            f = c['tf'].get(w, 0)
            if f:
                s += d['idf'].get(w, 0) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * c['len'] / d['avg']))
        if s:
            scored.append((s, i))
    scored.sort(reverse=True)
    if not scored:
        return head + '\nNothing in the document matches those words. Try other words from the question, or call again with an empty query to see the outline.'
    out, used = [head, f'Best {min(TOP, len(scored))} sections for "{query}":'], len(head) + 60
    for s, i in sorted(scored[:TOP], key=lambda t: t[1]):        # in document order
        c = ch[i]; block = f"\n[p.{c['page']}{' · ' + c['head'] if c['head'] else ''}]\n{c['text']}"
        room = limit - used - 120
        if room < 200:
            break
        block = block[:room]; used += len(block); out.append(block)
    out.append('\n(Sections shown in document order. Search again with other words for more.)')
    return '\n'.join(out)
