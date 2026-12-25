"""Reads the words a model wrote for a design. Any model can write this: ordinary Markdown with a few "name: value" lines.
It forgives what small models get wrong (code fences, JSON instead of Markdown, "Slide 1:" labels, bold headings, emoji).

read(text, slides) -> {'meta': {...}, 'parts': [part, ...]}; a part is one section of a website or one slide:
  {'title', 'level', 'paras': [...], 'items': [{'t','d','p'}], 'steps': [{'t','d'}], 'quote', 'by', 'faq': [{'q','a'}],
   'buttons': [(label, target)], 'photo', 'facts': [(name, value)], 'plans': [...], 'page'}"""
import html, json, re

FACTS = {'phone': 'Phone', 'tel': 'Phone', 'telephone': 'Phone', 'call': 'Phone', 'email': 'Email', 'mail': 'Email', 'address': 'Address', 'location': 'Address',
         'where': 'Where', 'place': 'Where', 'venue': 'Where', 'hours': 'Hours', 'open': 'Hours', 'opening hours': 'Hours', 'when': 'When', 'date': 'Date', 'time': 'Time',
         'instagram': 'Instagram', 'facebook': 'Facebook', 'tiktok': 'TikTok', 'youtube': 'YouTube', 'linkedin': 'LinkedIn', 'x': 'X', 'website': 'Website', 'web': 'Website',
         'price': 'Price', 'tickets': 'Tickets', 'entry': 'Entry', 'admission': 'Entry', 'rsvp': 'RSVP', 'role': 'Role', 'job': 'Role', 'handle': 'Handle', 'whatsapp': 'WhatsApp'}
META = {'name', 'brand', 'business', 'tagline', 'look', 'style', 'colors', 'colours', 'color', 'colour', 'font', 'logo', 'background', 'text', 'accent', 'size'}
BUTTON = {'button', 'cta', 'link', 'call to action'}
PHOTO = {'photo', 'image', 'picture', 'img', 'background photo', 'background image'}
SMALL = {'headline': 'title', 'title': 'title', 'heading': 'title', 'subheadline': 'para', 'subtitle': 'para', 'subheading': 'para', 'sub': 'para', 'body': 'para', 'caption': 'para', 'description': 'para', 'text': 'para', 'copy': 'para'}
EMOJI = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3\U000E0020-\U000E007F]+')
PRICE = r'(?:from\s+)?(?:[$€£¥₹]\s?\d[\d.,]*|\d[\d.,]*\s?(?:[$€£]|USD|EUR|GBP|kr))(?:\s?(?:/|per|a|an)\s?[\w ]{1,16})?|[Ff]ree'
SLIDE = re.compile(r'^(?:slide|card|page|frame|panel|post|picture|tip|step|reason)\s*\d+\s*(?:of\s*\d+)?\s*(?:\([^)]*\))?\s*(?:[:.\-–—]\s*(.*))?$', re.I)
BRACKET = re.compile(r'\[(?:your|insert|add|the|name|phone|email|address|date|time|price|link|city|street|number|company|business)[^\]\n]{0,40}\](?!\()|\bX{3,}\b|\blorem ipsum\b', re.I)


def plain(s):
    """no emoji, no leftover Markdown marks"""
    s = EMOJI.sub('', html.unescape(str(s)))
    s = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda m: m[1] or m[2], s)
    s = re.sub(r'(?<![\w*])\*([^*\n]+)\*(?!\w)', r'\1', s).replace('`', '')
    s = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', s)
    return re.sub(r'\s+', ' ', s).strip(' \t*_')


def rich(s):
    """safe HTML for running text: bold and links kept"""
    s = html.escape(EMOJI.sub('', html.unescape(str(s))).strip(), quote=True)
    s = re.sub(r'\[([^\]]+)\]\(((?:https?://|mailto:|tel:|#)[^)\s]+|[\w./-]+\.html)\)', r'<a href="\2">\1</a>', s)
    s = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda m: f'<strong>{m[1] or m[2]}</strong>', s)
    s = re.sub(r'(?<![\w*])\*([^*\n]+)\*(?!\w)', r'<em>\1</em>', s)
    return s.replace('`', '').replace('\n', '<br>')


def _from_json(v, depth=1):
    """Markdown from the JSON some models send"""
    out = []
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        for i, x in enumerate(v):
            if isinstance(x, (str, int, float)):
                out.append(f'- {x}')
            elif isinstance(x, dict) and depth > 1 and not any(isinstance(y, (list, dict)) for y in x.values()):
                x = {k.lower(): y for k, y in x.items()}
                t = x.get('title') or x.get('name') or x.get('heading') or x.get('question') or ''
                d = x.get('description') or x.get('text') or x.get('body') or x.get('answer') or ''; p = x.get('price') or ''
                out.append(f'### {t}\n{d}' if x.get('question') else f'- {t}' + (f': {d}' if d else '') + (f' | {p}' if p else ''))
            else:
                out += (['---'] if i or depth > 1 else []) + _from_json(x, depth + 1)
        return out
    if isinstance(v, dict):
        for k, x in v.items():
            l = k.lower().replace('_', ' ')
            if isinstance(x, (list, dict)):
                if l not in ('slides', 'sections', 'pages', 'items', 'points', 'bullets', 'features', 'content', 'list') and depth == 1:
                    out.append(f'## {k.replace("_", " ").capitalize()}')
                out += _from_json(x, 1 if l in ('slides', 'sections', 'pages') else depth + 1)
            elif x in (None, '', False):
                continue
            elif SMALL.get(l) == 'title':
                out.append(('# ' if depth == 1 else '## ') + str(x))
            elif SMALL.get(l) == 'para' or l in ('type', 'layout', 'slide', 'id'):
                if SMALL.get(l): out.append(str(x))
            else:
                out.append(f'{l}: {x}')
    return out


def clean(text):
    t = (text or '').replace('\r\n', '\n').strip()
    m = re.fullmatch(r'```[\w-]*\n(.*?)\n?```', t, re.S)
    if m: t = m[1].strip()
    if t[:1] in '[{':
        try: t = '\n'.join(_from_json(json.loads(t)))
        except ValueError: pass
    if '\n' not in t and t.count('\\n') > 1:             # line breaks sent as the two characters \n
        t = t.replace('\\n', '\n')
    return t


def is_code(text):
    return bool(re.search(r'<!doctype|<html|<head|<body|<div\b|<section\b|<style\b', text or '', re.I))


def part(title='', level=2):
    return {'title': title, 'level': level, 'paras': [], 'items': [], 'steps': [], 'quote': '', 'by': '', 'faq': [], 'buttons': [], 'photo': '', 'facts': [], 'plans': [], 'subs': [], 'page': ''}


def item(s):
    """"Flat white: double shot, steamed milk | $4.50" -> title, detail, price"""
    s = s.strip(); p = ''
    m = re.search(r'\s*(?:\||[-–—:]|\.{2,}|\t|\()\s*(' + PRICE + r')\)?\s*$', s, re.I)
    if m and m.start() > 0:
        p = plain(m[1]); s = s[:m.start()]
    m = re.match(r'^\*\*(.+?)\*\*\s*(?:[:|]|[-–—])?\s*(.*)$', s) or re.match(r'^([^:|]{2,60}?)\s*(?:\||:(?!//|\d))\s+(.+)$', s) or re.match(r'^(.{2,48}?)\s+[-–—]\s+(.+)$', s)
    t, d = (m[1], m[2]) if m else (s, '')
    if not p and re.fullmatch(PRICE, plain(d), re.I):
        p, d = plain(d), ''
    return {'t': plain(t).rstrip(':'), 'd': d.strip(), 'p': p}


FORM = {'headline that says what it is and where', 'a section title', 'another section title', 'what this is about, as a short headline', 'one idea per picture', 'short headline', 'the business name',
        'one short line', 'one or two plain sentences', 'one or two short sentences', 'a short paragraph', 'what people should do next', 'what to do', 'a question?', 'its answer'}


def unform(p):
    """drops words of KARG's own form that a small model copied along with its own"""
    isform = lambda s: plain(s).lower().rstrip('.') in FORM
    p['paras'] = [x for x in p['paras'] if not isform(x)]; p['buttons'] = [b for b in p['buttons'] if not isform(b[0])]
    if isform(p['title']):
        p['title'] = plain(p['paras'].pop(0)) if p['paras'] and len(plain(p['paras'][0])) < 90 else ''


def empty(p):
    return not any(p[k] for k in ('title', 'paras', 'items', 'steps', 'quote', 'faq', 'buttons', 'photo', 'facts', 'plans', 'subs'))


def read(text, slides=False):
    meta = {}; parts = []; cur = part(level=1); sub = None; page = ''; gap = True; q = None
    def push():
        nonlocal cur, sub, q
        if not empty(cur): parts.append(cur)
        cur = part(level=2); cur['page'] = page; sub = None; q = None
    lines = clean(text).split('\n'); heads = sum(1 for l in lines if re.match(r'^#{1,3}\s', l)); rules = sum(1 for l in lines if re.fullmatch(r'\s*([-*_=])\1{2,}\s*', l))
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('<!--'):
            gap = True; continue
        if re.fullmatch(r'([-*_=])\1{2,}', line):
            push(); gap = True; continue
        line = re.sub(r'^\*\*([^*]+)\*\*:?$', r'\1', line) if SLIDE.match(plain(line)) else line
        m = re.match(r'^(#{1,6})\s*(.+?)\s*#*$', line); head = plain(m[2]) if m else ''
        s = SLIDE.match(head or plain(line))
        if s and (slides or m) and not re.match(r'(?i)page', head or plain(line)):       # "Slide 3: The price" starts a new slide
            push(); cur['title'] = plain(s[1] or ''); gap = False; continue
        if m:
            n = len(m[1])
            if slides:
                if cur['title'] and (not rules or n <= 2 and not cur['paras'] and not cur['items']) and (n <= 2 or heads > 2 and not rules): push()
                if cur['title'] and n >= 2: cur['paras'].append(m[2])
                elif cur['title']: push(); cur['title'] = head
                else:
                    if not empty(cur): cur['paras'], cur['small'] = [], ' '.join(plain(x) for x in cur['paras'])[:60]
                    cur['title'] = head
            elif n <= 2 and not (n == 2 and not parts and empty(cur)):
                push(); cur['title'] = head; cur['level'] = n
            elif n <= 2:
                cur['title'] = head
            else:
                sub = {'t': head, 'paras': [], 'items': [], 'p': ''}; cur['subs'].append(sub)
            gap = False; continue
        k = re.match(r'^(?:[-*]\s+)?(?:\*\*)?([A-Za-z][A-Za-z ]{0,20}?)(?:\*\*)?\s*:(?:\*\*)?\s*(.+)$', line)
        key = k[1].strip().lower() if k else ''; val = k[2].strip() if k else ''
        if key == 'page' and not slides:
            push(); page = plain(val); cur['page'] = page; gap = True; continue
        if key in BUTTON:
            b = re.match(r'^\[([^\]]+)\]\(([^)]+)\)$', val) or re.match(r'^(.+?)\s*(?:->|=>|→|\|)\s*(\S+)$', val)
            cur['buttons'].append((plain(b[1]), b[2].strip()) if b else (plain(val), '')); continue
        if key in PHOTO:
            b = re.search(r'\(([^)]+\.\w{3,4})\)', val); cur['photo'] = (b[1] if b else val).strip('"\'` '); continue
        b = re.match(r'^!\[[^\]]*\]\(([^)]+)\)$', line)
        if b:
            cur['photo'] = b[1]; continue
        if key in META and (not parts or key not in ('text',)) and not (key == 'text' and slides):
            meta.setdefault({'brand': 'name', 'business': 'name', 'colours': 'colors', 'color': 'colors', 'colour': 'colors', 'look': 'style'}.get(key, key), plain(val) if key != 'logo' else val); continue
        if key in SMALL and (slides or not parts):
            if SMALL[key] == 'title' and not cur['title']: cur['title'] = plain(val)
            else: cur['paras'].append(val)
            gap = True; continue
        if key in FACTS and len(val) < 120:
            cur['facts'].append((FACTS[key], plain(val))); continue
        if key in ('q', 'question'):
            q = {'q': plain(val), 'a': ''}; cur['faq'].append(q); continue
        if key in ('a', 'answer') and q:
            q['a'] = val; continue
        if line.startswith('>'):
            t = line.lstrip('> ').strip(); b = re.match(r'^[-–—]\s*(.+)$', t)
            if b and cur['quote']: cur['by'] = plain(b[1])
            else:
                b = re.match(r'^(.+?["”])\s*[-–—]\s*(.+)$', t)
                if b: t, cur['by'] = b[1], plain(b[2])
                cur['quote'] = (cur['quote'] + ' ' + plain(t)).strip().strip('"“”')
            continue
        b = re.match(r'^[-–—]\s*(\S.*)$', line)
        if b and cur['quote'] and not cur['by'] and line[0] in '–—':
            cur['by'] = plain(b[1]); continue
        if line.startswith('|') and line.endswith('|'):
            cells = [c.strip() for c in line.strip('|').split('|')]
            if all(re.fullmatch(r':?-+:?', c) for c in cells):
                if cur['items'] and cur.get('head') is None: cur['head'] = cur['items'].pop()
                continue
            cur['items'].append(item(cells[0] + (': ' + ', '.join(c for c in cells[1:-1] if c) if len(cells) > 2 and any(cells[1:-1]) else '') + (' | ' + cells[-1] if len(cells) > 1 else ''))); continue
        b = re.match(r'^(?:[-*•+✓✔]|\d+[.)])\s+(.*)$', line)
        if b:
            it = item(b[1]); steps = line[0].isdigit()
            if not it['t']: continue
            (sub['items'] if sub else cur['steps'] if steps else cur['items']).append(it); gap = True; continue
        into = sub['paras'] if sub else cur['paras']
        if slides and not cur['title'] and not cur['quote'] and len(plain(line)) < 90 and not into:
            cur['title'] = plain(line); gap = True; continue
        if into and not gap: into[-1] += ('\n' if slides and max(len(line), len(into[-1].split('\n')[-1])) < 60 else ' ') + line       # short lines of a flyer stay lines
        else: into.append(line)
        gap = False
    push()
    for p in parts:
        unform(p); settle(p); t = re.match(r'(.{8,60}?[.!?])\s+(\S.{7,})$', p['title']) if slides and len(p['title']) > 32 else None
        if t: p['title'] = t[1].rstrip('.'); p['paras'].insert(0, t[2])       # "Works offline. Use it anywhere.": a headline and its line
    return {'meta': meta, 'parts': [p for p in parts if not empty({'subs': [], **p})]}


def settle(p):
    """what the ### headings of a section are: questions, price plans, or a list of things"""
    subs = p.pop('subs')
    if not subs: return
    if all(s['t'].endswith('?') for s in subs) or re.search(r'\bfaq|questions?\b', p['title'], re.I):
        p['faq'] += [{'q': s['t'], 'a': ' '.join(s['paras'] + [f"{i['t']}{': ' + i['d'] if i['d'] else ''}." for i in s['items']])} for s in subs]; return
    for s in subs:
        t = item(s['t']); s['t'], s['p'] = t['t'] + (f": {plain(t['d'])}" if t['d'] else ''), t['p']
        if not s['p'] and s['paras'] and re.fullmatch(PRICE, plain(s['paras'][0]), re.I): s['p'] = plain(s['paras'].pop(0))
    if any(s['items'] for s in subs) and any(s['p'] for s in subs):
        p['plans'] = [{'t': s['t'], 'p': s['p'], 'd': ' '.join(s['paras']), 'items': s['items']} for s in subs]; return
    for s in subs:
        p['items'].append({'t': s['t'], 'd': ' '.join(s['paras'] + ([', '.join(i['t'] for i in s['items']) + '.'] if s['items'] else [])), 'p': s['p']})


def leftovers(text):
    """placeholders a model left in, such as [Your phone]"""
    return list(dict.fromkeys(m.group(0) for m in BRACKET.finditer(text or '')))[:6]
