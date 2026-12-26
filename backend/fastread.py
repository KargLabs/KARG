"""Hands the model only the few lines that matter. Reading is the slow part of a local model, so KARG does the reading:
it opens the top results at the same time, scores every short window against the question, and keeps the best ~900 characters."""
import html, math, re, time, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from docs import _tokens

WEB_CHARS = 1000        # evidence per search (~250 tokens)
DOC_CHARS = 1300        # evidence per document question (~330 tokens)
DEADLINE = 2.0          # seconds the pages get; whatever has not arrived is skipped
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'
HEAD = {'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml', 'Accept-Language': 'en-US,en;q=0.9'}
NUM_Q = re.compile(r'\b(how (many|much|tall|long|big|old|far|fast|high)|when|price|cost|date|score|number|percent|rate|speed|size|year)\b', re.I)


TEASER = re.compile(r"everything you need to know|here'?s (what|everything|how)|we'?ve rounded up|read (on|more)|find out|learn (how|more|about)|discover|explore|"
                    r"compare the best|in this (article|guide)|sign up|subscribe|cookie|newsletter|affiliate|commission|\\.\\.\\.$", re.I)
LISTY = re.compile(r'\b(best|top|symptoms?|signs|causes|types|list|examples|ways|alternatives|features|side effects|ingredients|steps|benefits)\b', re.I)
WANT = [(re.compile(r'\b(price|cost|how much)\b', re.I), re.compile(r'[$€£]\s?\d')),
        (re.compile(r'\b(when|date|year)\b', re.I), re.compile(r'\b(19|20)\d\d\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d', re.I)),
        (re.compile(r'\bscore\b', re.I), re.compile(r'\b\d{1,3}\s?[-–]\s?\d{1,3}\b')),
        (NUM_Q, re.compile(r'\d'))]


def stem(w):
    w = w.strip(".'-_")
    for s in ('ing', 'ies', 'es', 'ed', 's'):
        if len(w) > len(s) + 3 and w.endswith(s):
            return w[:-len(s)]
    return w


def terms(s):
    return [stem(w) for w in _tokens(s)]


def windows(text, size=300):
    """short overlapping-free pieces that end on a line or sentence end: [(position, heading, text)]"""
    out, buf, head, pos = [], '', '', 0
    for part in re.split(r'\n|(?<=[.!?])\s+(?=[A-Z0-9"])', text):
        part = re.sub(r'\s+', ' ', part).strip()
        if not part:
            continue
        if len(part) < 70 and part[:1].isupper() and part[-1] not in '.,;:!?' and not re.search(r'\d{2}', part):
            if buf: out.append((pos, head, buf)); pos += 1; buf = ''
            head = part
        while len(part) > size * 1.6:
            cut = part.rfind(' ', 0, size); cut = cut if cut > 80 else size
            out.append((pos, head, (buf + ' ' + part[:cut]).strip())); pos += 1; buf = ''; part = part[cut:].strip()
        if buf and len(buf) + len(part) > size:
            out.append((pos, head, buf)); pos += 1; buf = ''
        buf = (buf + ' ' + part).strip()
    if buf: out.append((pos, head, buf))
    return out


def rank(items, question, bonus=None):
    """items: [(source, pos, heading, text)] -> [(score, item)], best first (BM25, whole-question coverage, numbers)"""
    q = set(terms(question)); want = [a for qr, a in WANT if qr.search(question)]
    tf = [Counter(terms(h + ' ' + t)) for _, _, h, t in items]
    n = len(items) or 1; avg = sum(sum(c.values()) for c in tf) / n or 1
    df = Counter(w for c in tf for w in q if w in c)
    idf = {w: math.log(1 + (n - df[w] + .5) / (df[w] + .5)) for w in q}
    out = []
    for it, c in zip(items, tf):
        L = sum(c.values()) or 1; hit = [w for w in q if c[w]]
        if not hit: continue
        s = sum(idf[w] * c[w] * 2.2 / (c[w] + 1.2 * (.4 + .6 * L / avg)) for w in hit)
        s *= .5 + len(hit) / len(q)
        for a in want:
            if a.search(it[3]): s *= 1.25
        own = [w for w in c if w not in q]                    # a line that only repeats the question answers nothing
        s *= min(1, .35 + len(own) / 18)
        if it[3].rstrip().endswith('?'): s *= .4
        if TEASER.search(it[3]): s *= .5
        out.append((s * (bonus(it) if bonus else 1), it))
    return sorted(out, key=lambda x: -x[0])


def _near(a, seen):
    a = set(terms(a))
    return any(len(a & b) > .7 * min(len(a), len(b) or 1) for b in seen)


def search_links(query):
    data = urllib.parse.urlencode({'q': query}).encode()
    page = urllib.request.urlopen(urllib.request.Request('https://lite.duckduckgo.com/lite/', data=data, headers=HEAD), timeout=6).read().decode('utf-8', 'replace')
    strip = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', s))).strip()
    out = []
    for row in re.split(r"(?=<a[^>]*class='result-link')", page)[1:]:       # link and snippet stay paired
        m = re.match(r"<a[^>]*?href=\"([^\"]+)\"[^>]*>(.*?)</a>", row, re.S)
        if not m: continue
        u = html.unescape(m.group(1))
        if 'duckduckgo.com/y.js' in u or 'ad_domain=' in u: continue         # an ad: 300+ tokens of tracking link
        if 'uddg=' in u: u = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get('uddg', [u])[0]
        s = re.search(r"class='result-snippet'>(.*?)</td>", row, re.S)
        out.append((u, strip(m.group(2)), strip(s.group(1)) if s else ''))
    return out


def names(raw, q):
    """'best ...', 'symptoms of ...': the answer is a list, so take the page's list items or section names, not its sentences"""
    raw = re.sub(r'(?is)<(script|style|noscript|svg|nav|footer|header|form|aside)\b.*?</\1>', ' ', raw)
    clean = lambda x: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', x))).strip(' :.-\u2013')
    want = set(terms(q)); best = (0, '')
    heads = [(m.start(), clean(m.group(2))) for m in re.finditer(r'(?is)<h([1-4])\b[^>]*>(.*?)</h\1>', raw)]
    for m in re.finditer(r'(?is)<[uo]l\b[^>]*>(.*?)</[uo]l>', raw):
        li = [clean(x) for x in re.findall(r'(?is)<li\b[^>]*>(.*?)(?=<li\b|</li>|$)', m.group(1))]
        li = [x for x in li if 2 < len(x) < 160]
        if len(li) < 3 or len(re.findall(r'<a\b', m.group(1))) > len(li) * .7: continue
        h = next((t for p, t in reversed(heads) if p < m.start()), ''); before = clean(raw[max(0, m.start() - 400):m.start()].rsplit('>', 2)[-2] if '>' in raw[max(0, m.start() - 400):m.start()] else '')
        s = len(want & set(terms(h + ' ' + before + ' ' + clean(raw[max(0, m.start() - 250):m.start()]))))
        if s > best[0]: best = (s, (h + ': ' if h else '') + '; '.join(x[:70] for x in li[:9]))
    num = [re.sub(r'^\d+[.)]\s*', '', t) for _, t in heads if re.match(r'\d+[.)]\s*\S', t)]
    if len(num) >= 3: return 'Listed: ' + '; '.join(x[:50] for x in num[:9])
    return best[1] if best[0] >= max(1, len(want) // 2) else ''


def page(url, timeout=DEADLINE, listy=''):
    from tools import html_to_text
    r = urllib.request.urlopen(urllib.request.Request(url, headers=HEAD), timeout=timeout)
    if 'html' not in r.headers.get('Content-Type', 'text/html'): return '', ''
    raw = r.read(900_000).decode('utf-8', 'replace')
    return html_to_text(raw), (names(raw, listy) if listy else '')


def site(u):
    return urllib.parse.urlparse(u).netloc.replace('www.', '')


def web(query, question='', budget=WEB_CHARS, stats=None):
    """search, open the top pages side by side, return the best lines with their sites"""
    t0 = time.time(); res = search_links(query)[:6]; t1 = time.time()
    if not res: return 'no results'
    ex = ThreadPoolExecutor(6); listy = (question or query) if LISTY.search(question or query) else ''; fs = {ex.submit(page, r[0], DEADLINE, listy): i for i, r in enumerate(res[:5])}
    done, _ = wait(fs, timeout=DEADLINE); ex.shutdown(wait=False, cancel_futures=True)
    items = [(i, -1, t, s) for i, (_, t, s) in enumerate(res) if s]
    got = 0; lists = []
    for f in done:
        try: txt, ls = f.result()
        except Exception: continue
        if ls: lists.append((fs[f], ls[:420]))
        if len(txt) < 400: continue
        got += 1; items += [(fs[f], p, h, t) for p, h, t in windows(txt)[:400]]
    lead = 1.5 if re.match(r'\s*(who|what|where)\b', question or query, re.I) else 1.1     # a page's opening says what the thing is
    r = rank(items, question or query, lambda it: (1.3 if it[1] < 0 else lead if it[1] < 3 else 1) * (1.15 - .05 * it[0]))
    out, used, seen, per = [], 0, [], Counter()
    for i, ls in sorted(lists)[:2]: out.append(f'[{site(res[i][0])}] {ls}'); used += len(out[-1])
    for s, (i, p, h, t) in r:
        if per[i] >= 2 or _near(t, seen): continue
        line = f'[{site(res[i][0])}{": " + res[i][1][:45] if not per[i] else ""}] {t[:340]}'
        if used + len(line) > budget: 
            if budget - used < 150: break
            line = line[:budget - used]
        out.append(line); used += len(line); seen.append(set(terms(t))); per[i] += 1
    if stats is not None: stats.update(search_s=t1 - t0, pages_s=time.time() - t1, pages=got)
    return '\n'.join(out) or '\n'.join(f'[{site(u)}] {t}: {s[:200]}' for u, t, s in res[:4])


def doc(path, question, budget=DOC_CHARS):
    import docs
    d = docs.load(path)
    if 'win' not in d:
        pp = d['text'].split('\f'); key = lambda l: ' '.join(re.sub(r'\d+', '', l).split()[:2]).lower()
        seenp = Counter(k for x in pp for k in {key(l) for l in x.strip().split('\n')[:2] + x.strip().split('\n')[-2:]})
        rep = {k for k, c in seenp.items() if len(pp) > 3 and c > len(pp) * .5}                 # running headers and footers
        d['win'] = [(pg + 1, p, h, t) for pg, x in enumerate(pp) for p, h, t in windows('\n'.join(l for l in x.split('\n') if key(l) not in rep), 380)]
    r = rank(d['win'], question)
    if not r: return ''
    pick, used, seen = [], 0, []
    for s, it in r:
        if used + len(it[3]) > budget: break
        if s < r[0][0] * .3: break
        if _near(it[3], seen): continue
        pick.append(it); used += len(it[3]) + 12; seen.append(set(terms(it[3])))
    pick.sort(key=lambda x: (x[0], x[1])); out, last = [], None
    for pg, p, h, t in pick:
        out.append(t if last == (pg, p - 1) else f'[p.{pg}{" " + h if h and h not in t else ""}] {t}'); last = (pg, p)
    return '\n'.join(out)


def one_page(url, question):
    txt, ls = page(url, 6, question if LISTY.search(question) else '')
    if len(txt) <= DOC_CHARS: return (ls + '\n' if ls else '') + txt   # a page that fits is given whole: picking lines could drop the text and keep a note
    r = rank([(0, p, h, t) for p, h, t in windows(txt)[:600]], question)
    pick, used, seen = [], 0, []
    for s, it in r:
        if used + len(it[3]) > DOC_CHARS: break
        if _near(it[3], seen): continue
        pick.append(it); used += len(it[3]); seen.append(set(terms(it[3])))
    body = '\n'.join(t for _, p, h, t in sorted(pick, key=lambda x: x[1]))
    return (ls + '\n' if ls else '') + (body or txt[:DOC_CHARS])


AHEAD = re.compile(r"^\s*(please )?(can you |could you )?(search|look up|google|find out|browse)\b|\b(latest|newest|news|today'?s|right now|currently|this (week|month|year)|"
                   r"release date|who won|stock price|price of|how much (is|does|do|are))\b|\b20(2[5-9]|3\d)\b", re.I)
LOCAL = re.compile(r"\b(history|chats?|did (i|we)|(i|we) (was|were|did|asked|worked|made)|file|folder|code|script|workspace|my|this (doc|document|pdf|page|text)|write|rewrite|fix|weather|time in)\b|```|https?://", re.I)


def ahead(text):
    """a message that plainly needs the web is searched before the model starts, so it answers in one go instead of two"""
    if not text or len(text) > 240 or not AHEAD.search(text) or LOCAL.search(text): return ''
    q = re.sub(r"^\s*(please )?(can you |could you )?(search|look up|google|find out|browse)( the (web|internet)| online)?( for| about)?\s*", '', text, flags=re.I).strip(' ?.')
    try: r = web(q, text)
    except Exception: return ''
    return '' if r == 'no results' else f'Web results for the question below, just fetched. Answer from them; search only if they do not hold the answer.\n{r}\n\n'


def digest(path, budget=4000):
    """a long document for 'summarize this': the most central lines, spread over all pages, in order"""
    import docs
    d = docs.load(path); doc(path, 'x')
    W = [w for w in d['win'] if len(w[3]) > 80]
    tf = [Counter(terms(w[3])) for w in W]; df = Counter(w for c in tf for w in c); n = len(W)
    cen = [sum(min(c[w], 2) * math.log(1 + df[w]) * math.log(1 + n / df[w]) for w in c) / (sum(c.values()) + 12) for c in tf]
    pages = sorted({w[0] for w in W}); order = sorted(range(n), key=lambda i: -cen[i] * (1.3 if W[i][1] <= 1 else 1))
    per = Counter(); cap = max(1, math.ceil(budget / 380 / len(pages))); pick = []; used = 0
    for i in order:
        if per[W[i][0]] >= cap or used + len(W[i][3]) > budget: continue
        pick.append(i); per[W[i][0]] += 1; used += len(W[i][3]) + 8
    out = []; last = 0
    for i in sorted(pick):
        out.append((f'[p.{W[i][0]}] ' if W[i][0] != last else '') + W[i][3]); last = W[i][0]
    return '\n'.join(out)
