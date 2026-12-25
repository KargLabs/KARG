"""The make_design tool: finished websites and graphics from plain words, with any model.

The model only writes words in simple Markdown (designtext.py). KARG picks the layout and colors (designlook.py), builds the site
(designsite.py) or the graphics (designart.py), draws the pictures with macOS's own web view (app/render.swift, bin/kern-render) and saves
everything in the chat's folder. Nothing is downloaded and nothing keeps running afterwards.

Each design is a folder: content.md (the words), and index.html + style.css + fonts, or the PNG and PDF files. Changing content.md with
edit_file draws it again. The person's own look is saved once in brand.json and used for every design."""
import random, hashlib, json, os, re, shutil, subprocess, tempfile
import designart, designlook as look, designsite, designtext as words
from docs import _bin

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEWS = os.path.join(look.SUPPORT, 'previews')          # small pictures for the chat, the newest 40
KINDS = {'website': 'website site webpage page landing landingpage homepage web', 'carousel': 'carousel carosel carousels instagram swipe', 'post': 'post square social graphic image quote announcement ad advert instagrampost',
         'story': 'story stories reel cover tiktok', 'flyer': 'flyer flier leaflet menu handout invitation invite pricelist certificate', 'poster': 'poster sign', 'banner': 'banner header twitter linkedin facebook',
         'thumbnail': 'thumbnail youtube thumb', 'slides': 'slides presentation deck slide slideshow', 'card': 'card businesscard', 'logo': 'logo logos wordmark icon', 'brand': 'brand branding brandkit'}
HEAD = re.compile(r'^<!-- KARG design: (\w+)(?: (\d+x\d+))?(?: \| ?(.*?))? ?-->\s*\n?')
PICS = ('.jpg', '.jpeg', '.png', '.webp', '.heic', '.gif', '.svg', '.tif', '.tiff')
RULES = ('Use only facts the person gave. Never make up prices, reviews, numbers, names, years, staff, guarantees or contact details: leave them out. Say plainly what is offered; no puns, no "premium" or "experienced" talk, no emoji.')
WEB = '''name: The Business Name
# Headline that says what it is and where
One or two plain sentences.
button: What people should do next
## A section title
- Thing: one full sentence about it
- Another thing: one full sentence
## Another section title
A short paragraph.
## Questions
### A question?
Its answer.
## Contact
address: ... (also phone:, email:, hours:, instagram:, only if given)'''
SLIDES = '''# What this is about, as a short headline
One short line.
---
# One idea per picture
One or two short sentences, or up to 4 "- point: detail" lines.
---
# Save this for later
button: Follow for more'''
ONE = '''# Short headline
One short line.
- Thing: short detail (optional, or "- Thing | $5" if the price was given)
date: ... (also time:, place:, price:, phone:, only if given)
button: What to do'''
GUIDE = {'website': (WEB, 'Write 5 to 7 sections. For several pages, start each page with a line "page: Menu". "1." lines make steps, "- Item | $4" lines make a price list, "> words" makes a quote.'),
         'carousel': (SLIDES, 'Write 5 to 8 pictures with --- between them, under 30 words each.'), 'slides': (SLIDES, 'Write one slide per idea with --- between them, under 45 words each.'),
         'card': ('name: Business name\n# Person\'s name\nrole: ...\nphone: ...\nemail: ...\nwebsite: ...', ''), 'logo': ('name: The Name', 'Only the name is needed.'),
         'brand': ('name: ...\ncolors: #112233 #445566\nfont: modern, bold, elegant, classic or code\nstyle: ' + ', '.join(look.LOOKS) + '\nlogo: path of a picture in the folder\nhandle: @name', 'Write only the lines the person told you. It is saved and used for every design from now on.')}


def kind_of(s):
    s = (s or '').lower().strip(); k = re.sub(r'[^a-z]', '', s)
    if k in KINDS: return k
    for a, b in KINDS.items():
        if k in b.split(): return a
    for w in re.findall(r'[a-z]+', s)[::-1]:
        for a, b in KINDS.items():
            if w == a or w in b.split() or w.rstrip('s') in b.split(): return a
    return None


def size_of(s, kind):
    m = re.search(r'(\d{3,4})\s*[x×]\s*(\d{3,4})', s or '')
    if m and kind not in ('website', 'brand', 'logo', 'card') and 200 <= int(m[1]) <= 3000 and 200 <= int(m[2]) <= 3000: return int(m[1]), int(m[2])
    if kind in ('post', 'carousel') and re.search(r'\bsquare\b|1:1', (s or '').lower()): return 1080, 1080
    return None


def own_pictures(ws):
    """pictures the person has in the folder, newest first, so the model can name real files"""
    out = []
    for d, sub, fs in os.walk(ws):
        rel = os.path.relpath(d, ws); depth = 0 if rel == '.' else rel.count(os.sep) + 1
        sub[:] = [x for x in sub if (not x.startswith('.') or x == '.kern') and x not in ('node_modules', 'venv', '__pycache__') and depth < 3 and not os.path.exists(os.path.join(d, x, 'content.md'))]
        out += [os.path.join(d, f) for f in fs if f.lower().endswith(PICS) and '.thumb.' not in f and '.small.' not in f and not f.startswith('.')]
        if len(out) > 400: break
    def age(p):
        try: return -os.path.getmtime(p)
        except OSError: return 0
    return [os.path.relpath(p, ws) for p in sorted(out, key=age)][:8]


def guide(kind, ws):
    form, extra = GUIDE.get(kind, (ONE, 'One picture: under 40 words in all, unless it is a menu or price list.'))
    if kind == 'brand': return f'Nothing is saved yet. Call make_design again with kind=brand and content in this form, only the lines the person told you:\n{form}\nReply now with only that make_design call. It is used for every design from now on.'
    b = look.load_brand(); pics = own_pictures(ws)
    saved = ('The person\'s saved brand (' + ', '.join(b[k] for k in ('name', 'colors', 'style', 'font') if b.get(k)) + ') is used by itself.') if b else ''
    return (f'Nothing is made yet. Next, call make_design again with kind={kind}, a short name, and the finished words as content. Write content in this form (KARG does all layout, colors and code, so no HTML):\n{form}\n{extra} {RULES}\n'
            + (f'Pictures in the folder, usable as "photo: file" lines: {", ".join(pics)}\n' if pics and kind != 'logo' else '')
            + f'look (optional): {", ".join(look.LOOKS)}, or colors like "#E5202B #111517", plus "dark". Leave it out unless the person said how it should look. {saved}').strip() + '\nReply now with only the make_design call: kind, name, content.'


def unsaid(content, said):
    """hours, prices, phone numbers and the like that the person never wrote: a model may have made them up, so the window points them out"""
    if not said.strip(): return []
    flat = re.sub(r'\D', '', said); nums = set(re.findall(r'\d+', said)); low = said.lower(); out = []
    for l in content.split('\n'):
        l = words.plain(re.sub(r'^\s*(?:#+|[-*•]|\d+[.)]|(?:slide|picture)\s*\d+:?)\s*', '', l, flags=re.I))
        for m in re.finditer(r'[\w.+-]+@[\w-]+\.[\w.]+|(?<![\w.@/])(?:\w[\w-]*\.)+(?:com|net|org|co|shop|io)\b|\+?\(?\d[\d\s().-]{6,}\d|[$€£]\s?\d[\d.,]*|\d{1,2}(?::\d\d)?\s?(?:am|pm)\b|\b\d[\d,.]*\s?(?:%|\+|years?|customers?|clients?|reviews?|stars?)|\b(?:19|20)\d\d\b', l, re.I):
            t = m[0].strip(); d = re.sub(r'\D', '', t)
            if ('@' in t or not d) and t.lower() in low or d and (d in flat if len(d) > 6 else all(int(x) in {int(n) for n in nums} for x in re.findall(r'\d+', t))): continue
            if l not in out: out.append(l)
            break
    return [x[:90] for x in out[:6]]


SINGLE = ('logo', 'post', 'flyer', 'poster', 'banner', 'thumbnail', 'story', 'card')      # kinds that can come as several options
NUM = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten'.split())}
NTH = {'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'fifth': 5, 'sixth': 6, '1st': 1, '2nd': 2, '3rd': 3, '4th': 4, '5th': 5, '6th': 6}
PICKED = re.compile(r'\boption (\d) of (\d) from ([\w-]+):? ?(.*)$')


def vague(kind):
    """no kind, one KARG doesn't know, or only "image" """
    return not kind_of(kind) or all(w in ('image', 'images', 'graphic', 'graphics', 'picture', 'design', 'social', 'media', 'web', 'a', 'an') for w in re.findall(r'[a-z]+', kind.lower()))


def guess_kind(kind, name, content, question, last):
    """the kind when the model left it out, or sent something KARG doesn't know: never a reason to fail"""
    if not vague(kind): return kind_of(kind)
    q = re.sub(r'\b(?:use|using|with|add|include|put|and)\b[^.,;]{0,20}\blogos?\b(?! (?:options|ideas|versions))', ' ', question or '', flags=re.I)
    for t in (kind, name, q):
        for k, w in (('logo', r'logos?|wordmark|monogram|emblem'), ('flyer', r'flyers?|fliers?|leaflets?'), ('poster', r'posters?'), ('carousel', r'carousels?'), ('banner', r'banners?'), ('thumbnail', r'thumbnails?'),
                     ('slides', r'slides?|slide ?show|presentation|pitch deck'), ('card', r'(?:business|visiting|name) cards?'), ('website', r'web ?sites?|web ?pages?|home ?page|landing page'), ('story', r'(?:instagram|ig|facebook) story|stories'), ('post', r'posts?')):
            if re.search(r'\b(?:' + w + r')\b', re.sub(r'[-_]+', ' ', t or ''), re.I): return k
    if not kind_of(kind) and last: return last
    if re.search(r'^colors?: ', content, re.M | re.I) and re.search(r'\bbrand\b|\bcolou?rs\b', q, re.I): return 'brand'
    return kind_of(kind) or ('website' if len(re.findall(r'^## ', content, re.M)) > 1 else 'carousel' if re.search(r'^---', content, re.M) else 'post')


def how_many(k, text):
    """how many different options were asked for; 0 for one design. "Menu options" on a flyer is not such a request"""
    if k not in SINGLE: return 0
    t = re.sub(r'[-_]+', ' ', (text or '').lower()); num = r'\d|' + '|'.join(NUM); some = r'some|(?:a )?few|several|multiple|more|other|different|alternative|alternate|various'
    noun = r'(?:options|versions|variations|alternatives|concepts|choices' + ('|ideas|looks' if k == 'logo' else '') + ')'; kw = {'flyer': 'fl[iy]ers?', 'card': 'cards?', 'story': 'stor(?:y|ies)'}.get(k, k + 's?')
    hit = (re.search(rf'\b(?:({num}|{some}) )?(?:[a-z]+ ){{0,2}}(?:{kw}|image|design) {noun}\b', t) or re.search(rf'\b(?:{num}|{some})? ?(?:different |alternative |new )?{noun} (?:of|for|to) (?:(?!with|about)[a-z]+ ){{0,4}}{kw}\b', t)
           or re.search(rf'\b(?:give|show|make|create|design|do|want|see|need|get|try)(?: me| us)? (?:{num}|{some})(?: (?:different|new|more|other))* (?:{noun}|designs)\b', t) or re.search(rf'\b(?:{num}|{some}) (?:different|alternative|alternate) {kw}\b', t)
           or k == 'logo' and re.search(rf'\b(?:{num}|{some}) (?:[a-z]+ ){{0,2}}logos\b|\blogos\b', t))
    if not hit: return 0
    m = re.search(rf'\b({num})\b', hit[0]); n = (int(m[1]) if m[1].isdigit() else NUM[m[1]]) if m else 6 if k == 'logo' else 4
    return min(6, n) if n > 1 else 0


def which(text):
    """the option the person picked: "option 2", "number 2", "the second one"; 0 for none"""
    t = (text or '').lower(); m = re.search(r'\b(?:option|number|no\.?|logo|version|design)\s*#?(\d)\b(?! (?:options|logos|ideas))|#(\d)\b(?![0-9a-f])', t)
    if m: return int(m[1] or m[2])
    m = re.search(r'\b(' + '|'.join(NTH) + r')\b(?: (?:one|option|logo|design|version|idea|flyer|post))?', t); return NTH[m[1]] if m and re.search(r'\b' + m[1] + r' (?:one|option|logo|design|version|idea|flyer|post)\b|\bthe ' + m[1] + r'\b', t) else 0


def logo_name(name, question):
    """the business in "KARG Logo Options", or in "alternative logos for KARG"; "" when nobody named it"""
    n = re.sub(r'\b(?:logos?|options?|ideas?|alternatives?|alternate|new|modern|minimal|simple|concepts?|variations?|versions?|designs?|wordmarks?|icons?|for|some|set|brand|my|our|image|\d+)\b', ' ', re.sub(r'[-_]+', ' ', name or ''), flags=re.I); n = re.sub(r'\s+', ' ', words.plain(n)).strip()
    if n: return n.title() if n.islower() else n
    m = re.search(r'\b(?:for|called|named)\s+(.+)', question or ''); m = re.search(r"[A-Z0-9][\w'’&]*(?:\s(?:&|and|of|the|[A-Z0-9][\w'’&]*)(?=\s|$|[.,!?]))*", m[1]) if m else None
    return re.sub(r'\s(?:&|and|of|the)$', '', m[0]) if m else ''


def option_looks(k, n, ask, brand, text, folder, new=''):
    """n clearly different looks for one design, and a logo idea for each. The same folder always gets the same ones; new: colors or a style for the picked one"""
    r = random.Random(look.seed_of(folder)); first = look.make(ask, brand, text, folder)['style']; rest = [s for s in look.LOOKS if s != first]; r.shuffle(rest); ideas = list(range(6)); r.shuffle(ideas); out = []; fonts = []
    for s in [first] + rest:                             # different lettering first
        if len(out) < n and fonts.count(look.LOOKS[s][4]) < (2 if n > 4 else 1): out.append(s); fonts.append(look.LOOKS[s][4])
    out += [s for s in rest if s not in out][:n - len(out)]; want = look.colors(new) or look.colors(ask); style = next((s for s in look.LOOKS if re.search(rf'\b{s}\b', new.lower())), ''); ls = []
    for i, s in enumerate(out):
        L = look.make(f'{style or s} {" ".join(want)}', brand, text, f'{folder}{i}'); L['font'] = look.LOOKS[style or s][4]; ls.append(L)
    return ls, ideas[:n]


def fill_in(doc, k, name, content):
    """what the smallest models leave out: a list of tips is a picture for each, and a site's first words and phone number get their places"""
    ps = doc['parts']
    if k in ('carousel', 'slides') and len(ps) == 1 and len(ps[0]['steps'] or ps[0]['items']) >= 3 and (ps[0]['title'] or business(name)):
        p = ps[0]; rows = p['steps'] or p['items']; p['steps' if p['steps'] else 'items'] = []; p['title'] = p['title'] or business(name)
        last = [words.part(p['title'])] if p['buttons'] else []
        if last: last[0]['title'] = 'Save this for later'; last[0]['buttons'], p['buttons'] = p['buttons'], []
        ps[1:] = [{**words.part(x['t'].rstrip('.')), 'paras': [x['d']] if x['d'] else []} for x in rows] + last
    if k == 'website' and ps:
        m = re.match(r'(.{8,70}?)[.!]?(?:\s*$|(?<=[.!])\s+(.+)$)', words.plain(ps[0]['paras'][0])) if not ps[0]['title'] and ps[0]['paras'] else None
        if m: ps[0]['title'] = m[1].rstrip('.'); ps[0]['paras'][:1] = [m[2]] if m[2] else []
        if not any(p['facts'] for p in ps):
            tel = re.search(r'(?<![\d$])(?:\+\d{1,3}[\s.-]?)?\(?\d{3,4}\)?[\s.-]\d{3}[\s.-]\d{3,4}\b', content); mail = re.search(r'[\w.+-]+@[\w-]+(?:\.\w+)+', content); c = words.part('Contact')
            c['facts'] = [(a, b[0]) for a, b in (('Phone', tel), ('Email', mail)) if b]
            if c['facts']: ps.append(c)


def business(name):
    """the business in a name the model gave the design: "muddy-paws" is Muddy Paws; "bakery-website" or a path is no name"""
    name = words.plain(re.sub(r'[-_]+', ' ', name or ''))
    return '' if re.search(r'\b(web)?(site|page)\b|[/.]', name, re.I) else name.title() if name.islower() else name


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', words.plain(s).lower()).strip('-')[:40].strip('-')


def render(*a):
    exe = _bin('kern-render')
    if not exe: return {'error': 'the picture maker is missing from this build'}
    try:
        r = subprocess.run([exe, *map(str, a)], capture_output=True, text=True, timeout=90)
        return json.loads(r.stdout.strip().split('\n')[-1] or '{}')
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        return {'error': f'the picture maker stopped ({type(e).__name__})'}


def preview(page):
    """a picture of the site's first page for the chat, and a check that it fits a phone"""
    os.makedirs(PREVIEWS, exist_ok=True); p = os.path.join(PREVIEWS, hashlib.md5(page.encode()).hexdigest()[:12] + '.png')
    r = render('page', page, p, 1360, 2000); ph = render('page', page, p + '.phone.png', 390, 1200)
    if os.path.exists(p + '.phone.png'): os.remove(p + '.phone.png')
    try:
        fs = sorted((os.path.join(PREVIEWS, f) for f in os.listdir(PREVIEWS)), key=os.path.getmtime, reverse=True)
        for f in fs[40:]: os.remove(f)
    except OSError: pass
    return (None if r.get('error') else p), r, ph


class Designer:
    """said: the person's own words, short: whether too few words may pass (they were asked for once already). path(p): the checked full path of a file the model named; keep(folder, what): a context that keeps an undo copy"""
    def __init__(self, workspace, path, keep):
        self.question = ''; self.last = None; self.of = ''; self.options = ''; self.done = None; self.made_kind = ''; self.concept = None; self.fresh = None; self.said = ''; self.short = True; self.asked = False; self.ws = workspace; self.path = path; self.keep = keep; self.files = []; self.preview = None; self.check = []

    def brand(self, content):
        d = words.read(content); m = d['meta']; b = look.load_brand(); new = {}
        for k in ('name', 'colors', 'background', 'text', 'accent', 'style', 'font', 'tagline'):
            if m.get(k): new[k] = m[k]
        said = self.said.lower()                         # small models fill in lines nobody gave them
        if said and new.get('colors') and not re.search(r'colou?r|#[0-9a-f]{3}|palette', said) and not look.colors(said): new.pop('colors')
        elif not new.get('colors') and look.colors(content): new['colors'] = ' '.join(look.colors(content))
        if new.get('style') and new['style'].lower() not in look.LOOKS: new.pop('style')
        if new.get('font'): new['font'] = look.font_of(new['font']) or ''
        for p in d['parts']:
            for k, v in p['facts']:
                if k in ('Handle', 'Instagram') and (not said or v.lower().lstrip('@') in said and re.search(r'@|handle|instagram', said)): new['handle'] = v
        if m.get('logo'):
            src = self.path(m['logo'].strip('"\'` '))
            if not os.path.isfile(src) or not src.lower().endswith(PICS): return f'error: there is no picture at {m["logo"]}'
            new['logo'], found = keep_logo(src)
            if found and not new.get('colors') and not b.get('colors'): new['colors'] = ' '.join(found)
        if not new: return 'error: nothing to save. ' + guide('brand', self.ws)
        b = look.save_brand({**b, **new}); return 'Saved. Every design from now on uses: ' + ', '.join(f'{k} {os.path.basename(v)}' for k, v in b.items())

    def photos(self, doc, out, sub):
        """copies the pictures the words name into the design, smaller and without location data"""
        got, miss = {}, []; want = [p['photo'] for p in doc['parts'] if p['photo']] + [doc['meta'].get('photo') or '']
        for w in dict.fromkeys(x for x in want if x):
            try: src = self.path(w)
            except Exception: src = ''
            if not os.path.isfile(src):
                near = [f for f in own_pictures(self.ws) if os.path.basename(f).lower() == os.path.basename(w).lower()]; src = self.path(near[0]) if near else ''
            if not src or not src.lower().endswith(PICS) or src.lower().endswith('.svg'): miss.append(w); continue
            os.makedirs(os.path.join(out, sub), exist_ok=True); png = src.lower().endswith('.png') and os.path.getsize(src) < 1_500_000
            f = f'{sub}/{slug(os.path.splitext(os.path.basename(src))[0]) or "photo"}.{"png" if png else "jpg"}'
            if render('photo', src, os.path.join(out, f), 2200).get('error'): miss.append(w); continue
            got[w] = f
        for p in doc['parts']:
            if p['photo'] in miss: p['photo'] = ''
        return got, miss

    def make(self, kind='', content='', name='', ask=''):
        kind = str(kind or ''); name = str(name or ''); ask = str(ask or ''); self.files = []; self.preview = None; k = guess_kind(kind, name, content or '', self.question, self.last); ws = self.ws; content = words.clean(content); size = size_of(f'{kind} {ask}', k)
        pick = which(ask) or which(name) or which(content if len(content) < 80 else '') or which(self.question); src = self.of if pick else ''
        folder = slug(os.path.basename((name or '').strip().rstrip('/').removesuffix('/content.md').removesuffix('.html').removesuffix('.png')))
        if pick and not PICKED.search(ask) and k in SINGLE:                      # "I like the second one, in green": that option on its own, in its own folder
            was = next((x for x in (folder, src) if x and os.path.isfile(self.path(os.path.join(x, 'content.md')))), '')
            old = open(self.path(os.path.join(was, 'content.md')), errors='replace').read() if was else ''; h = HEAD.match(old); m = re.match(r'(\d) options\b ?,?(.*)$', h[3] or '') if h else None
            if m and pick <= int(m[1]):
                new = re.sub(r'(?i)\b(?:the )?(?:option|number|no\.?|logo|version|design)\s*#?\d\b|\b(?:the )?(?:' + '|'.join(NTH) + r')\b(?: one| option| logo)?', '', ask).strip(' ,.:;')
                new = new or ' '.join(look.colors(self.question)); k = h[1]; content = old[h.end():]; folder = f'{was}-option-{pick}'; ask = f'option {pick} of {m[1]} from {was}: {m[2].strip()} ~ {new}'; kind = k
        if k == 'logo' and not re.sub(r'(?m)^<!--.*$', '', content).strip() and not (folder and os.path.isfile(self.path(os.path.join(folder, 'content.md'))) and not how_many(k, f'{name} {self.question}')):
            n = logo_name(name, self.question) or look.load_brand().get('name', ''); content = f'name: {n}' if n else ''             # a logo needs no form, only the name
        if not content.strip() and folder and os.path.isfile(self.path(os.path.join(folder, 'content.md'))):       # draw an existing design again, maybe with a new look
            content = open(self.path(os.path.join(folder, 'content.md')), errors='replace').read()
        elif not content.strip():
            return guide(k, ws)
        h = HEAD.match(content)
        if h:
            k = h[1] if vague(kind) else kind_of(kind); ask = ask or h[3] or ''; content = content[h.end():]
            if not size and h[2] and k == h[1]: size = tuple(map(int, h[2].split('x')))
        if k == 'brand': return self.brand(content + (f'\nlook: {ask}' if ask else ''))
        if words.is_code(content): return 'error: content must be plain words, not HTML. KARG writes the code. ' + guide(k, ws)
        if k == 'website' and not h and not re.search(r'^#', content, re.M):           # no headings at all: the first plain line is the headline
            content = re.sub(r'\A((?:\s*\w+: .*\n)*\s*)(?=[^\n:.]{4,70}(?:\n|$))', r'\1# ', content, count=1)
            content = re.sub(r'^([A-Z][\w ]{2,20}): ((?:[^,\n]{2,40}, ){2,}[^,\n]{2,40})$', lambda m: f'## {m[1]}\n' + '\n'.join('- ' + re.sub(r'^and ', '', x) for x in m[2].split(', ')) + '\n## Contact', content, count=1, flags=re.M)     # "Services: baths, haircuts, nail trims" is a section
        doc = words.read(content, slides=k not in ('website', 'card')); meta = doc['meta']; b = look.load_brand()
        fill_in(doc, k, name, content)
        if not h and not self.short and k in ('website', 'carousel', 'slides') and len(doc['parts']) < 3:
            self.asked = True; return f'Nothing is made yet: a {k} needs more than {len(doc["parts"])} part{"" if len(doc["parts"]) == 1 else "s"}. ' + guide(k, ws).removeprefix('Nothing is made yet. ')
        if not doc['parts'] and k == 'logo' and (meta.get('name') or name): doc['parts'] = [words.part(meta.get('name') or words.plain(name))]
        if not doc['parts']: return 'error: there are no words to design. ' + guide(k, ws)
        ask = ask or ' '.join(x for x in (meta.get('style'), meta.get('colors'), 'font ' + meta['font'] if meta.get('font') else '') if x)
        title = words.plain(doc['parts'][0]['title']); biz = meta.get('name') or b.get('name') or (business(name) if k == 'website' else '') or (title if k in ('website', 'card', 'logo') and len(title) < 28 else '')
        who = biz if k in ('website', 'card', 'logo') else meta.get('name') or b.get('handle') or b.get('name') or ''
        if k == 'logo':                                  # the name in the words wins over the saved brand; a sentence is no name
            biz = meta.get('name') or (title if 0 < len(title) < 28 else '') or logo_name(name, self.question) or b.get('name') or title[:28]; doc['parts'][0]['title'] = biz; who = title = biz
        picked = PICKED.search(ask); many = 0 if picked or k not in SINGLE else (int(ask[0]) if re.match(r'\d options\b', ask) else 0) if h else how_many(k, ask) or how_many(k, name) or how_many(k, self.question)
        if many and not h:
            if self.done and self.done[:2] == (self.question, k) and os.path.isdir(self.path(self.done[2])): return f'The {k} options are already made in {self.done[2]}/ and shown to the person, so make nothing more. Tell them in one or two sentences and ask which number they like.'
        folder = folder or slug(f'{biz or title} {k}') or k; out = self.path(folder)
        if many and not h and os.path.exists(os.path.join(out, 'content.md')):           # more options: new ones, and the first ones stay
            n = 2
            while os.path.exists(f'{out}-{n}'): n += 1
            out = f'{out}-{n}'; folder = f'{folder}-{n}'
        if os.path.isdir(out) and os.listdir(out) and not os.path.exists(os.path.join(out, 'content.md')):       # never write into a folder of the person's own
            n = 2
            while os.path.exists(f'{out}-{n}'): n += 1
            out = f'{out}-{n}'; folder = f'{folder}-{n}'
        elif os.path.isdir(out) and not h:                # the same name for another kind (a carousel for the business whose site is here) gets its own folder
            with open(os.path.join(out, 'content.md'), errors='replace') as fh: was = HEAD.match(fh.read(600))
            if was and was[1] != k: folder = f'{folder}-{k}'; out = self.path(folder)
        text = f'{biz} {title} {content[:1500]}'; concept = None
        if picked:
            base, _, new = picked[4].partition(' ~ '); Ls, ideas = option_looks(k, int(picked[2]), base, b, text, picked[3], new); at = min(int(picked[1]), len(Ls)) - 1; L, concept = Ls[at], ideas[at]
        elif many:
            base = re.sub(r'^\d options\b ?,?', '', ask); L, concept = option_looks(k, many, base, b, text, folder); ask = f'{many} options, {L[0]["style"]} {" ".join(look.colors(base))}'.strip()       # the exact looks, so a picked one stays the same
        else: L = look.make(ask, b, text, folder); concept = L['seed'] % 6 if k == 'logo' else None
        self.concept = concept
        logo = b.get('logo', '') if b.get('logo') and os.path.isfile(b['logo']) and (not biz or biz == b.get('name')) else ''; note = []
        if k == 'website' and biz and not meta.get('name') and biz != b.get('name'): content = f'name: {biz}\n{content}'       # so the name stays when it is drawn again
        with self.keep(out, 'make_design'):
            os.makedirs(out, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix='karg-design-')
            try:
                made, bad = (self.site if k == 'website' else self.art)(k, doc, L, biz or title or 'My site', who, out, tmp, folder, logo, size, note)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if bad:
                if not os.listdir(out): os.rmdir(out)
                return f'error: {bad}'
            with open(os.path.join(out, 'content.md'), 'w') as fh:
                fh.write(f'<!-- KARG design: {k}{" %dx%d" % size if size else ""}{" | " + re.sub(r"[-<>]{2,}|[<>]", "", ask).strip() if ask else ""} -->\n{content.strip()}\n')
        self.files = [os.path.join(out, f) for f in made] + [os.path.join(out, 'content.md')]
        left = words.leftovers(content); self.check = unsaid(content if self.fresh is None else self.fresh, self.said)       # after an edit, only the new words
        if self.check: note.append('The person never gave these, so tell them to check or remove them: ' + '; '.join(self.check) + '.')
        if left: note.append('These placeholders are still in it, so replace or remove them: ' + ', '.join(left) + '.')
        if k == 'website' and not any(p['facts'] for p in doc['parts']): note.append('It has no contact details yet: ask the person for the ones they want shown.')
        shown = [f for f in made if f.endswith(('.html', '.png', '.pdf'))]; self.made_kind = k
        honest = (' It is one logo, shown three ways: on white, on dark, and the mark alone.' if k == 'logo' and not many else '') + (' These logos are simple: the name, letters and basic shapes. KARG can\'t draw custom symbols such as an animal or a helmet, so say that if they asked for one.' if k == 'logo' else '')
        if many:
            self.options = folder; self.done = (self.question, k, folder); ls = '; '.join(f'Option {i + 1}: ' + (f'{designart.CONCEPTS[concept[i]]}, ' if k == 'logo' else '') + f'{x["style"]} style' for i, x in enumerate(L))
            return (f'created {folder}/ with {len(made)} different {k} options, all made and already shown to the person in the chat, numbered. {ls}.{honest} {" ".join(note)}\n'
                    f'Do not describe the options: the person sees them. Reply only with something like: "Here are {len(made)} {k} options.{" They are simple ones, made from letters and basic shapes." if k == "logo" else ""} Which number do you like?" Later, to work on one, call make_design with kind={k}, name={folder} and look="option 2" plus any colors.')
        style = f'{L["style"]} style' if not look.colors(ask) else 'the colors asked for'
        return (f'created {folder}/ with {", ".join(shown[:12])} ({"the saved brand" if b and not ask else style}). The person already sees a preview in the chat.{honest} {" ".join(note)}\n'
                f'To change words, use edit_file on {folder}/content.md: it is drawn again by itself. For another look, call make_design with name={folder} and a new look. Tell the person in one or two sentences what was made and what is missing, and nothing that is not in this result.')

    def site(self, k, doc, L, name, who, out, tmp, folder, logo, size, note):
        for old in ('images',):
            shutil.rmtree(os.path.join(out, old), ignore_errors=True)
        pics, miss = self.photos(doc, out, 'images')
        if miss: note.append('Not found, so left out: ' + ', '.join(miss) + '.')
        lf = ''
        if logo:
            os.makedirs(os.path.join(out, 'images'), exist_ok=True); lf = 'images/logo' + os.path.splitext(logo)[1]; shutil.copyfile(logo, os.path.join(out, lf))
        loose = set(); pages = designsite.build(doc, L, name, pics, lf, loose); src = fonts(); _, files = look.font_css(L, '')
        os.makedirs(os.path.join(out, 'fonts'), exist_ok=True)
        for f in os.listdir(os.path.join(out, 'fonts')):
            if f not in files and f in ALL_FONTS: os.remove(os.path.join(out, 'fonts', f))
        for f in files + ['OFL-' + dict(modern='inter', bold='montserrat', elegant='fraunces', classic='lora', code='jetbrains-mono')[x] + '.txt' for x in dict.fromkeys([L['font'], 'modern'])]:
            shutil.copyfile(os.path.join(src, f), os.path.join(out, 'fonts', f))
        for f, t in pages.items():
            with open(os.path.join(out, f), 'w') as fh: fh.write(t)
        self.preview, r, ph = preview(os.path.join(out, 'index.html'))
        if r.get('error'): note.append(f'(No preview picture: {r["error"]}.)')
        if loose: note.append('The button ' + ', '.join(f'"{x}"' for x in sorted(loose)) + ' has nowhere to go yet: ask the person for the link and add it as "button: words -> https://...".')
        return list(pages) + list(pics.values()), ''

    def art(self, k, doc, L, name, who, out, tmp, folder, logo, size, note):
        pics, miss = self.photos(doc, tmp, 'images')
        if miss: note.append('Not found, so left out: ' + ', '.join(miss) + '.')
        page, n = designart.build(k, doc, L, who, pics, 'file://' + logo if logo else '', 'file://' + fonts().replace(' ', '%20') + '/', size, self.concept); f = os.path.join(tmp, 'page.html')
        with open(f, 'w') as fh: fh.write(page)
        os.makedirs(os.path.join(tmp, 'o')); r = render('cards', f, os.path.join(tmp, 'o'), folder, *(['pdf'] if k in ('flyer', 'poster', 'slides', 'card') and isinstance(L, dict) else []))
        if r.get('error'): return [], 'KARG could not draw the pictures: ' + r['error']
        for x in os.listdir(out):                        # pictures from the last time this design was drawn
            if re.fullmatch(re.escape(folder) + r'(-\d+)?\.(png|pdf)', x): os.remove(os.path.join(out, x))
        made = []
        for x in r['files']:
            b = os.path.basename(x); b = f'{folder}.png' if len([y for y in r['files'] if y.endswith('.png')]) == 1 and b.endswith('.png') else b
            shutil.move(x, os.path.join(out, b)); made.append(b)
        tight = sorted({abs(x) for x in r.get('bad') or []})
        if tight: note.append(f'Picture {", ".join(map(str, tight))} has too many words, so the text is small: shorten it in content.md.')
        self.preview = os.path.join(out, made[0]); return made, ''


ALL_FONTS = {f'{k}.{v[2]}' for k, v in look.FACES.items()}


def fonts():
    for d in (os.path.join(os.environ.get('KERN_UI_DIR') or '', 'design-fonts'), os.path.join(os.path.dirname(HERE), 'ui', 'design-fonts')):
        if os.path.isdir(d): return os.path.abspath(d)
    raise RuntimeError('the design fonts are missing from this build')


def keep_logo(src):
    """the person's logo, copied into KARG's data so it works in every folder. Gives (its path, its main colors)"""
    os.makedirs(look.SUPPORT, exist_ok=True); ext = os.path.splitext(src)[1].lower()
    if ext == '.svg' and re.search(rb'<script|\bon\w+\s*=|<foreignObject|href\s*=\s*["\'](?!#|data:image)', open(src, 'rb').read(), re.I): raise ValueError('that SVG holds scripts or outside links, so KARG can\'t use it. A PNG works.')
    dst = os.path.join(look.SUPPORT, 'brand-logo' + ('.svg' if ext == '.svg' else '.png'))
    if ext == '.svg': shutil.copyfile(src, dst); found = look.colors(' '.join(re.findall(r'#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b', open(src, errors='replace').read())))[:3]
    else:
        r = render('photo', src, dst, 900)
        if r.get('error'): raise ValueError(r['error'])
        found = r.get('colors') or []
    return dst, found


def set_brand(b):
    """the person's own form in the window. logo_data: a new logo (data: address); clear: forget everything"""
    import base64
    if b.get('clear'):
        for f in ('brand.json', 'brand-logo.png', 'brand-logo.svg'):
            if os.path.exists(os.path.join(look.SUPPORT, f)): os.remove(os.path.join(look.SUPPORT, f))
        return {}
    old = look.load_brand(); new = {k: str(b.get(k) or '').strip()[:200] for k in ('name', 'colors', 'style', 'font', 'handle')}
    new = {**{k: v for k, v in old.items() if k not in new}, **new}
    if b.get('logo_data'):
        raw = base64.b64decode(b['logo_data'].split(',', 1)[-1])
        if len(raw) > 10_000_000: raise ValueError('That logo is over 10 MB.')
        d = tempfile.mkdtemp(prefix='karg-logo-')
        try:
            p = os.path.join(d, 'logo.svg' if 'svg' in b['logo_data'][:40] else 'logo.png')
            with open(p, 'wb') as fh: fh.write(raw)
            new['logo'], found = keep_logo(p)
            if found and not new.get('colors'): new['colors'] = ' '.join(found)
        finally: shutil.rmtree(d, ignore_errors=True)
    return look.save_brand(new)


def is_content(path):
    """is this the words file of a design KARG made?"""
    if os.path.basename(path) != 'content.md': return False
    try:
        with open(path, errors='replace') as fh: return bool(HEAD.match(fh.read(600)))
    except OSError: return False
