"""Builds a website from the words in designtext.py and a look from designlook.py: plain HTML and CSS, no scripts, no outside links, works offline and on any host."""
import datetime, html, re, urllib.parse
import designlook as look
from designtext import plain, rich

E = lambda s: html.escape(plain(s), quote=True)
CSS = '''*{box-sizing:border-box;margin:0}
html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{background:var(--bg);color:var(--ink);font:400 17px/1.6 var(--body);-webkit-font-smoothing:antialiased;overflow-wrap:break-word}
img,svg{display:block;max-width:100%}
a{color:var(--accink);text-underline-offset:.18em;text-decoration-thickness:1px}a:hover{text-decoration-thickness:2px}
:focus-visible{outline:3px solid var(--accink);outline-offset:3px}
h1,h2,h3,.big{font-family:var(--head);font-weight:var(--hw);letter-spacing:var(--tr);line-height:1.08;text-wrap:balance}
h1{font-size:clamp(38px,6.1vw,84px);line-height:1.02}h1.mid{font-size:clamp(34px,4.7vw,66px);line-height:1.05}h1.long{font-size:clamp(31px,3.7vw,52px);line-height:1.1}
h2{font-size:clamp(28px,3.3vw,46px)}h3{font-size:clamp(19px,1.6vw,23px);line-height:1.25;letter-spacing:-.01em}
p{text-wrap:pretty}.lead{font-size:clamp(18px,1.5vw,21px);line-height:1.55;max-width:34em}.lead+.lead{margin-top:14px}
.w{width:min(1200px,100% - 48px);margin-inline:auto}
.skip{position:absolute;left:24px;top:-60px;background:var(--ink);color:var(--bg);padding:10px 16px;z-index:9}.skip:focus{top:12px}
.nav{display:flex;align-items:center;gap:32px;min-height:84px}
.name{display:flex;align-items:center;gap:12px;font:var(--hw) 20px/1.1 var(--head);letter-spacing:-.02em;color:inherit;text-decoration:none;margin-right:auto;min-height:44px}.name img{max-height:44px;max-width:180px}
.nav ul{display:flex;gap:28px;list-style:none;padding:0}.nav li a{color:inherit;text-decoration:none;font-size:16px;font-weight:500;padding:10px 0;display:block;border-bottom:2px solid transparent}.nav li a:hover,.nav li a[aria-current]{border-color:currentColor}
.menu{display:none}
.b{display:inline-flex;align-items:center;justify-content:center;min-height:52px;padding:12px 26px;border-radius:var(--rb);background:var(--accent);color:var(--on);font:600 17px/1.2 var(--body);text-decoration:none;border:2px solid var(--accent);transition:transform .15s,background .15s,color .15s}
.b:hover{transform:translateY(-2px)}.b:active{transform:none}.nav .b{min-height:46px;padding:8px 20px;font-size:16px}
.b.o{background:none;color:inherit;border-color:currentColor}.bs{display:flex;flex-wrap:wrap;gap:12px;margin-top:32px}
section{padding:clamp(64px,8.2vw,120px) 0}.hero{padding:0}
.t{background:var(--tint)}.d{background:var(--deep);color:var(--ondeep)}.d a:not(.b){color:var(--accdeep)}.a{background:var(--accent);color:var(--on)}.a a:not(.b){color:inherit}
.a .b,.hero.a .b{background:var(--on);color:var(--accent);border-color:var(--on)}.a .b.o{background:none;color:inherit;border-color:currentColor}
.pic{overflow:hidden;border-radius:var(--r);background:var(--tint)}.pic img,.pic svg{width:100%;height:100%;object-fit:cover}
.split{display:grid;grid-template-columns:7fr 5fr;gap:clamp(32px,5vw,80px);align-items:center;padding:clamp(12px,2vw,28px) 0 clamp(56px,6vw,88px)}.split .pic{height:min(74vh,640px);min-height:420px}.split .lead{margin-top:24px}
.cover{padding:clamp(28px,4.5vw,64px) 0 0}.cover .top{display:grid;grid-template-columns:8fr 4fr;gap:32px 64px;align-items:end}.cover .top .bs{margin-top:24px}.cover .pic{margin-top:clamp(36px,4vw,56px);height:min(56vh,560px);min-height:300px}
.cover.bleed .pic{border-radius:0;width:100%}
.poster{display:grid;grid-template-columns:7fr 5fr;min-height:min(calc(100vh - 84px),760px)}.poster .say{padding:clamp(48px,6vw,96px) clamp(24px,5vw,80px) clamp(48px,6vw,96px) max(24px,calc((100vw - 1200px)/2));display:flex;flex-direction:column;justify-content:center;align-items:flex-start}.poster .say .lead{margin-top:24px}.poster .pic{border-radius:0;min-height:320px}
.sub{padding:clamp(40px,6vw,88px) 0 clamp(28px,4vw,48px)}.sub .lead{margin-top:20px}
.head{max-width:22em;margin-bottom:clamp(32px,3.6vw,52px)}.head .lead{margin-top:16px}
.side{display:grid;grid-template-columns:4fr 8fr;gap:32px clamp(32px,5vw,80px)}.side .head{margin:0}
.g{display:grid;gap:24px;grid-template-columns:repeat(3,1fr)}.g.two{grid-template-columns:repeat(2,1fr)}
.c{background:var(--tint);border-radius:var(--r);padding:clamp(24px,2.3vw,34px);display:flex;flex-direction:column;gap:10px;min-height:190px}.t .c{background:var(--bg)}.d .c{background:color-mix(in srgb,var(--ondeep) 9%,var(--deep))}
.r{list-style:none;padding:0}.r li{padding:22px 0;border-top:1px solid color-mix(in srgb,currentColor 20%,transparent);display:grid;grid-template-columns:5fr 7fr;gap:6px 32px}.r li:last-child{border-bottom:1px solid color-mix(in srgb,currentColor 20%,transparent)}.r.one li{display:block;font:var(--hw) clamp(20px,2vw,28px)/1.25 var(--head);letter-spacing:-.015em}
.m{list-style:none;padding:0;columns:2;column-gap:clamp(32px,5vw,80px)}.m.few{columns:1}.m li{break-inside:avoid;padding:16px 0;border-top:1px solid color-mix(in srgb,currentColor 20%,transparent);display:grid;grid-template-columns:1fr auto;gap:2px 24px}.m b{font-weight:600;font-size:18px}.m i{font-style:normal;font-weight:600;font-variant-numeric:tabular-nums}.m p{grid-column:1/-1;font-size:16px;max-width:32em}
.s{list-style:none;padding:0;display:grid;gap:32px 24px;grid-template-columns:repeat(var(--n),1fr)}.s li{border-top:3px solid currentColor;padding-top:18px}.s .big{font-size:clamp(34px,3.4vw,50px);display:block;margin-bottom:12px}.s p{margin-top:8px}
.q{max-width:20em;font-size:clamp(28px,3.9vw,56px);line-height:1.14}.by{margin-top:28px;font-weight:600}
details{border-top:1px solid color-mix(in srgb,currentColor 20%,transparent)}details:last-child{border-bottom:1px solid color-mix(in srgb,currentColor 20%,transparent)}summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;gap:24px;padding:20px 0;font-weight:600;font-size:18px}summary::-webkit-details-marker{display:none}summary::after{content:"+";font-size:26px;line-height:1;font-weight:400}details[open] summary::after{content:"\\2212"}details p{padding:0 40px 22px 0;max-width:40em}
.p{display:grid;gap:24px;grid-template-columns:repeat(var(--n),1fr)}.p .c{gap:14px;padding:32px}.p .big{font-size:clamp(30px,3vw,42px)}.p ul{padding:16px 0 0;list-style:none;border-top:1px solid var(--line)}.p ul li{padding:5px 0}.p .c.on{background:var(--deep);color:var(--ondeep)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:32px clamp(32px,5vw,80px);align-items:center}.two .pic{aspect-ratio:5/4}.two .lead{margin-top:18px}.two.flip .pic{order:-1}
.f{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:28px 32px}.f dt{font-size:15px;font-weight:600;color:var(--muted)}.d .f dt,.a .f dt{color:inherit}.f dd{margin:4px 0 0;font:var(--hw) clamp(19px,1.8vw,25px)/1.3 var(--head);letter-spacing:-.01em}
.close{text-align:left}.close h2{font-size:clamp(34px,5.2vw,72px);max-width:14em}
footer{padding:32px 0;font-size:15px}footer .w{display:flex;flex-wrap:wrap;gap:8px 28px;justify-content:space-between}footer nav{display:flex;flex-wrap:wrap;gap:4px 22px}footer nav a{color:inherit;padding:6px 0}
@media(prefers-reduced-motion:no-preference){.hero h1,.hero .lead,.hero .bs{animation:in .6s cubic-bezier(.2,.7,.2,1) both}.hero .lead{animation-delay:.08s}.hero .bs{animation-delay:.16s}@keyframes in{from{opacity:0;transform:translateY(14px)}}.pic img{transition:transform .5s}.pic:hover img{transform:scale(1.02)}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
@media(max-width:900px){.g,.p,.s{grid-template-columns:repeat(2,1fr)}.split,.cover .top,.side,.two,.poster{grid-template-columns:1fr}.split .pic{height:min(46vh,380px);min-height:300px}.poster{min-height:0}.poster .say{padding:48px 24px}.poster .pic{height:min(42vh,360px)}.two.flip .pic{order:0}.nav>ul,.nav>.b{display:none}.menu{display:block;border:0;position:relative}.menu summary{font-size:16px;padding:12px 0;min-height:44px}.menu summary::after{content:none}.menu ul{display:block;position:absolute;right:0;top:100%;z-index:5;background:var(--ink);color:var(--bg);padding:12px 24px;min-width:230px;border-radius:var(--r)}.menu:last-child{border:0}.menu li a{padding:12px 0}}
@media(max-width:620px){body{font-size:16px}.w{width:calc(100% - 40px)}.nav{min-height:68px}.g,.g.two,.p,.s{grid-template-columns:1fr}.m{columns:1}.r li{grid-template-columns:1fr}.c{min-height:0}.bs .b{width:100%}.poster .say{padding:40px 20px}details p{padding-right:0}}
@media print{.nav .b,.menu{display:none}}'''


SECOND = {'waves': 'sun', 'sun': 'waves', 'blocks': 'arcs', 'arcs': 'blocks', 'lines': 'arcs', 'dots': 'lines', 'stripes': 'blocks'}      # the second picture on a page differs from the first


def slug(s, d='page'):
    return re.sub(r'[^a-z0-9]+', '-', plain(s).lower()).strip('-')[:40] or d


def target(label, to, ctx):
    """where a button goes: what was written, else the way to reach them"""
    to = (to or '').strip()
    if re.match(r'(?:https?://|mailto:|tel:)', to, re.I): return to
    if re.fullmatch(r'[\w.+-]+@[\w-]+\.[\w.]+', to): return 'mailto:' + to
    if re.fullmatch(r'\+?[\d ().-]{7,}', to): return 'tel:' + re.sub(r'[^\d+]', '', to)
    if re.match(r'(?:www\.)?[\w-]+\.(?:com|org|net|io|co|app|dev|shop)\b', to): return 'https://' + to
    k = slug(to.lstrip('#/').removesuffix('.html') or label)
    for name, href in ctx['places']:
        if k == name or len(k) > 3 and (k in name or name in k): return href
    w = [x for x in re.findall(r'[a-z]{4,}', label.lower()) if x not in ('your', 'with', 'more', 'today', 'free', 'this')]
    for name, href in ctx['places']:
        if any(x in name for x in w): return href
    f = dict(ctx['facts']); at = f.get('Address') or f.get('Where')
    if at and re.search(r'direction|\bmap\b|find us|visit us|get here', label, re.I): return 'https://www.google.com/maps/search/?api=1&query=' + urllib.parse.quote(at)
    if f.get('Phone') and re.search(r'\bcall\b|phone|ring', label, re.I): return 'tel:' + re.sub(r'[^\d+]', '', f['Phone'])
    if f.get('Email') and re.search(r'mail|quote|contact|write|message|book|order|reserve|touch', label, re.I): return 'mailto:' + f['Email']
    if ctx['contact']: return ctx['contact']
    ctx['loose'].add(plain(label)); return '#main'


def fact(k, v):
    if k == 'Email' and '@' in v: return f'<a href="mailto:{E(v)}">{E(v)}</a>'
    if k in ('Phone', 'WhatsApp') and len(re.sub(r'\D', '', v)) > 6: return f'<a href="tel:{re.sub(r"[^0-9+]", "", v)}">{E(v)}</a>'
    m = {'Instagram': 'instagram.com/', 'TikTok': 'tiktok.com/@', 'X': 'x.com/', 'Facebook': 'facebook.com/', 'YouTube': 'youtube.com/@'}.get(k)
    if m and re.fullmatch(r'@?[\w.]+', v): return f'<a href="https://{m}{E(v.lstrip("@"))}">{E(v)}</a>'
    return E(v).replace(', ', ',<br>', 1) if k == 'Address' else E(v)


def buttons(bs, ctx, cls=''):
    return '<div class="bs">' + ''.join(f'<a class="b{" o" if i else ""}{cls}" href="{html.escape(target(l, t, ctx), quote=True)}">{E(l)}</a>' for i, (l, t) in enumerate(bs[:2])) + '</div>' if bs else ''


def leads(ps):
    return ''.join(f'<p class="lead">{rich(p)}</p>' for p in ps)


def picture(p, L, w, h, n, pics):
    f = pics.get(p.get('photo') or '')
    return f'<div class="pic"><img src="{E(f)}" alt="{E(p["title"])}"></div>' if f else f'<div class="pic">{look.art(L, w, h, kind=SECOND.get(L['art']) if n else None, n=n)}</div>'


def hero(p, L, ctx, first=True):
    t = plain(p['title']) or ctx['name']; size = ' class="long"' if len(t) > 64 else ' class="mid"' if len(t) > 34 else ''; h1 = f'<h1{size}>{E(t)}</h1>'
    if not first:
        return f'<section class="hero"><div class="w sub">{h1}{leads(p["paras"])}{buttons(p["buttons"], ctx)}</div></section>'
    s = leads(p['paras'][:2]); b = buttons(p['buttons'], ctx); photo = bool(ctx['pics'].get(p['photo'])); kind = ('split', 'cover', 'bleed')[L['seed'] % 3] if photo else ('split', 'poster', 'cover', 'poster')[L['seed'] % 4]
    if kind == 'split':
        return f'<section class="hero"><div class="w split"><div>{h1}{s}{b}</div>{picture(p, L, 600, 760, 0, ctx["pics"])}</div></section>'
    if kind == 'poster':
        a = L if L['art'] != 'mono' else L
        return f'<section class="hero {"a" if not L["dark"] and L["seed"] % 8 > 3 else "t"}"><div class="poster"><div class="say">{h1}{s}{b}</div><div class="pic">{look.art(a, 700, 900, ground=L["two"] if ratio_ok(L) else None)}</div></div></section>'
    pic = picture(p, L, 1500, 560, 0, ctx['pics'])
    return f'<section class="hero cover{" bleed" if kind == "bleed" or L["radius"] < 3 else ""}"><div class="w top"><div>{h1}</div><div>{s}{b}</div></div>' + (pic if kind == 'bleed' or L['radius'] < 3 else f'<div class="w">{pic}</div>') + '</section>'


def ratio_ok(L):
    return look.ratio(L['two'], L['accent']) > 1.6


def body(p, L, ctx, i, state):
    """(html, ground wanted) of one section"""
    h = f'<div class="head"><h2>{E(p["title"])}</h2>' if p['title'] else '<div class="head">'; paras = p['paras']; n = i + 3
    head = h + leads(paras) + '</div>'; b = buttons(p['buttons'], ctx); extra = ''; big = max(len(p['items']), len(p['steps'])) > 0
    if p['facts'] and (p['items'] or p['steps'] or p['plans'] or p['faq']): extra = facts(p['facts'])
    def side(x): return f'<div class="side">{h}{leads(paras)}{b}</div><div>{x}{extra}</div></div>'
    def top(x): return f'{head}{x}{extra}{b}'
    if p['plans']:
        k = min(len(p['plans']), 4 if len(p['plans']) == 4 else 3); mid = 1 if len(p['plans']) == 3 else -1
        cards = ''.join(f'<div class="c{" on" if j == mid else ""}"><h3>{E(x["t"])}</h3><div class="big">{E(x["p"])}</div>' + (f'<p>{rich(x["d"])}</p>' if x['d'] else '') + ('<ul>' + ''.join(f'<li>{E(y["t"])}{(": " + rich(y["d"])) if y["d"] else ""}</li>' for y in x['items']) + '</ul>' if x['items'] else '') + '</div>' for j, x in enumerate(p['plans']))
        return top(f'<div class="p" style="--n:{k}">{cards}</div>'), ''
    if p['quote']:
        return f'<blockquote><p class="big q">{E(p["quote"])}</p>' + (f'<p class="by">{E(p["by"])}</p>' if p['by'] else '') + f'</blockquote>{b}', 'a'
    if p['faq']:
        return side(''.join(f'<details><summary>{E(x["q"])}</summary><p>{rich(x["a"])}</p></details>' for x in p['faq'])), ''
    if p['steps']:
        k = len(p['steps'])
        if k <= 4: return top(f'<ol class="s" style="--n:{k}">' + ''.join(f'<li><span class="big">{j + 1}</span><h3>{E(x["t"])}</h3>' + (f'<p>{rich(x["d"])}</p>' if x['d'] else '') + '</li>' for j, x in enumerate(p['steps'])) + '</ol>'), ''
        p['items'] = p['steps'] + p['items']
    it = p['items']
    if it and sum(bool(x['p']) for x in it) * 2 >= len(it):
        x = f'<ul class="m{" few" if len(it) < 6 else ""}">' + ''.join(f'<li><b>{E(x["t"])}</b><i>{E(x["p"])}</i>' + (f'<p>{rich(x["d"])}</p>' if x['d'] else '') + '</li>' for x in it) + '</ul>'
        return (side(x) if len(it) < 6 else top(x)), 't'
    if it and not any(x['d'] for x in it):
        x = '<ul class="r one">' + ''.join(f'<li>{E(x["t"])}{" " + E(x["p"]) if x["p"] else ""}</li>' for x in it) + '</ul>'
        return side(x), ''
    if it:
        grid = len(it) in (2, 3, 4, 6, 9) and not state.get('grid') or len(it) in (3, 6) and state.get('grid', 0) < 2 and state.get('last') != 'grid'
        if grid:
            state['grid'] = state.get('grid', 0) + 1; state['last'] = 'grid'
            return top(f'<div class="g{" two" if len(it) in (2, 4) else ""}">' + ''.join(f'<div class="c"><h3>{E(x["t"])}{" " + E(x["p"]) if x["p"] else ""}</h3><p>{rich(x["d"])}</p></div>' for x in it) + '</div>'), ''
        state['last'] = 'list'
        x = '<ul class="r">' + ''.join(f'<li><h3>{E(x["t"])}{" " + E(x["p"]) if x["p"] else ""}</h3><p>{rich(x["d"])}</p></li>' for x in it) + '</ul>'
        return (top(x) if len(it) > 4 else side(x)), 't'
    if p['facts']:
        return f'<div class="side">{h}{leads(paras)}{b}</div>{facts(p["facts"])}</div>', 'd'
    if ctx['pics'].get(p['photo']) or not state.get('art') and paras and not b and len(' '.join(paras)) > 90:
        state['art'] = 1; state['flip'] = not state.get('flip')
        return f'<div class="two{" flip" if state["flip"] else ""}"><div><h2>{E(p["title"])}</h2>{leads(paras)}{b}</div>{picture(p, L, 900, 720, n, ctx["pics"])}</div>', ''
    if p['buttons'] and len(' '.join(paras)) < 220:
        return f'<div class="close"><h2>{E(p["title"])}</h2>' + (f'<div style="margin-top:20px">{leads(paras)}</div>' if paras else '') + f'{b}</div>', 'a'
    return f'<div class="side">{h}</div><div>{leads(paras)}{b}</div></div>', 't'


def facts(fs):
    return '<dl class="f">' + ''.join(f'<div><dt>{E(k)}</dt><dd>{fact(k, v)}</dd></div>' for k, v in fs) + '</dl>'


def build(doc, L, name, pics, logo='', loose=None):
    """{file name: html}. pics: {the photo as written: its file in the site's folder}"""
    pages = {}
    for p in doc['parts']: pages.setdefault(p['page'], []).append(p)
    names = list(pages); files = {n: 'index.html' if i == 0 else slug(n) + '.html' for i, n in enumerate(names)}; multi = len(names) > 1
    allf = [f for p in doc['parts'] for f in p['facts']]; out = {}; year = datetime.date.today().year
    b0 = next((p['buttons'][0] for p in doc['parts'] if p['buttons']), None)
    fcss, _ = look.font_css(L, 'fonts/')
    for n in names:
        parts = pages[n]; first = n == names[0]
        if first or parts[0]['paras'] and not (parts[0]['items'] or parts[0]['faq'] or parts[0]['plans']) or len(parts) > 1 and not (parts[0]['items'] or parts[0]['plans'] or parts[0]['steps'] or parts[0]['faq'] or parts[0]['facts']): top, rest = parts[0], parts[1:]
        else: top, rest = {**parts[0], 'paras': [], 'buttons': [], 'title': n or parts[0]['title']}, parts
        if first and (top['items'] or top['steps'] or top['facts'] or top['quote'] or top['plans']):      # the first part holds more than a headline
            rest = [{**top, 'title': '', 'paras': [], 'buttons': [], 'photo': ''}] + rest
        if top['title'] and rest and rest[0]['title'] == top['title']: rest[0] = {**rest[0], 'title': ''}
        ids = []; places = [(slug(files[x].removesuffix('.html')), files[x]) for x in names if x != n and multi]
        for i, p in enumerate(rest):
            s = slug(p['title'], f'part-{i + 1}')
            while s in ids: s += '-2'
            ids.append(s); places.append((s, '#' + s))
        contact = next(('#' + s for s, p in zip(ids, rest) if p['facts']), next((files[x] for x in names if any(p['facts'] for p in pages[x])), ''))
        ctx = {'name': name, 'pics': pics, 'facts': allf, 'places': places, 'contact': contact, 'loose': loose if loose is not None else set()}
        links = [(x or 'Home', files[x], x == n) for x in names] if multi else [(p['title'], '#' + s, False) for p, s in zip(rest, ids) if 0 < len(plain(p['title'])) <= 20][:4]
        lis = ''.join(f'<li><a href="{E(u)}"{" aria-current=page" if c else ""}>{E(t)}</a></li>' for t, u, c in links)
        nb = f'<a class="b" href="{html.escape(target(b0[0], b0[1], ctx), quote=True)}">{E(b0[0])}</a>' if b0 and len(b0[0]) < 24 else ''
        who = f'<img src="{E(logo)}" alt="{E(name)}">' if logo else look.mark(L, name, 36) + E(name)
        nav = f'<header class="w nav"><a class="name" href="{files[names[0]]}">{who}</a>' + (f'<ul>{lis}</ul>{nb}<details class="menu"><summary>Menu</summary><ul>{lis}</ul></details>' if lis else nb) + '</header>'
        main = hero(top, L, ctx, first); state = {}; prev = 'a' if 'class="hero a' in main else 't' if 'class="hero t' in main else ''; loud = 0
        for i, (p, s) in enumerate(zip(rest, ids)):
            x, g = body(p, L, ctx, i, state)
            if g in ('a', 'd'):
                if loud and prev in ('a', 'd'): g = ''
                loud += 1
            if g == prev and g: g = {'t': '', 'a': 'd', 'd': ''}[g]
            elif not g and not prev and i: g = 't'
            prev = g; main += f'<section id="{s}"' + (f' class="{g}"' if g else '') + f'><div class="w">{x}</div></section>'
        desc = plain((top['paras'] or [top['title']])[0])[:155]; title = plain(top['title'])
        foot = f'<footer><div class="w"><span>&copy; {year} {E(name)}</span>' + (f'<nav aria-label="Footer">{"".join(f"<a href={chr(34)}{E(u)}{chr(34)}>{E(t)}</a>" for t, u, _ in links)}</nav>' if links else '') + '</div></footer>'
        icon = html.escape(look.mark(L, name, 100).replace('class="mark" ', ''), quote=True).replace('#', '%23').replace('&quot;', "'").replace('\n', '')
        out[files[n]] = (f'<!doctype html>\n<html lang="{doc.get("lang", "en")}">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                         f'<title>{E(name if title.lower() == name.lower() or not title else f"{title} | {name}")}</title>\n<meta name="description" content="{E(desc)}">\n<meta name="theme-color" content="{L["bg"]}">\n'
                         f'<link rel="icon" href="data:image/svg+xml,{icon}">\n<link rel="stylesheet" href="style.css">\n</head>\n<body>\n<a class="skip" href="#main">Skip to content</a>\n{nav}\n<main id="main">\n'
                         + main.replace('<section', '\n<section').lstrip() + f'\n</main>\n{foot}\n</body>\n</html>\n')
    out['style.css'] = f'{fcss}\n{look.root_css(L)}\n{CSS}\n'
    return out
