"""Draws graphics (posts, carousels, stories, flyers, posters, banners, thumbnails, slides, business cards, logos) as one HTML page that
KARG's picture helper (app/render.swift) turns into PNG and PDF files. Text shrinks or grows to fit, so nothing is ever cut off."""
import html, re
import designlook as look
from designtext import plain, rich, PRICE

E = lambda s: html.escape(plain(s), quote=True)
SIZES = {'carousel': (1080, 1350), 'post': (1080, 1350), 'story': (1080, 1920), 'flyer': (1275, 1650), 'poster': (1350, 1800), 'banner': (1500, 500), 'thumbnail': (1280, 720), 'slides': (1920, 1080), 'card': (1050, 600), 'logo': (1200, 1200)}
CSS = '''*{box-sizing:border-box;margin:0}body{background:#888}body>div{font-family:var(--body);-webkit-font-smoothing:antialiased}
.s{position:relative;overflow:hidden;background:var(--g);color:var(--i);width:var(--W);height:var(--H);display:flex;flex-direction:column;--u:calc(var(--W)/100)}
.s.land{--u:calc(var(--H)/62)}
.in{flex:1;min-height:0;padding:calc(var(--u)*7);display:flex;flex-direction:column;position:relative;z-index:1}
.fit{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:var(--j,flex-end);font-size:calc(var(--u)*3.7*var(--k,1));line-height:1.42;overflow-wrap:break-word}
h1,.big{font-family:var(--head);font-weight:var(--hw);letter-spacing:var(--tr);line-height:1.02;font-size:calc(var(--u)*var(--hs,11)*var(--k,1));text-wrap:balance}
.fit>*+*{margin-top:calc(var(--u)*3.4*var(--k,1))}.fit p{max-width:32em;text-wrap:pretty}
.who{display:flex;align-items:center;gap:calc(var(--u)*1.6);font-weight:600;font-size:calc(var(--u)*2.7);min-height:calc(var(--u)*5)}.who img{max-height:calc(var(--u)*7);max-width:calc(var(--u)*32)}.who span:last-child:not(:first-child){margin-left:auto}
.who{margin-bottom:calc(var(--u)*3.2)}
ul.few li{border:0;padding:calc(var(--u)*.35*var(--k,1)) 0;font-size:1.18em}
ul{list-style:none;padding:0;width:100%}li{padding:calc(var(--u)*1.75*var(--k,1)) 0;border-top:2px solid color-mix(in srgb,currentColor 26%,transparent);display:flex;gap:calc(var(--u)*3);justify-content:space-between;align-items:baseline}li b{font-weight:650}li em{font-style:normal;display:block;opacity:.86;font-size:.86em}li i{font-style:normal;font-weight:700;white-space:nowrap}
ol{list-style:none;padding:0;width:100%}ol li{justify-content:flex-start}ol li>.n{font-family:var(--head);font-weight:var(--hw);min-width:1.3em}
.b{align-self:flex-start;background:var(--bb);color:var(--bi);border-radius:var(--rb);padding:.72em 1.35em;font-weight:650;font-size:1.02em;line-height:1.2}
.pic{position:relative;overflow:hidden;background:var(--two)}.pic svg,.pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.facts{display:flex;flex-wrap:wrap;gap:calc(var(--u)*2.4) calc(var(--u)*6)}.facts div{font-weight:650;font-size:1.12em;line-height:1.25}.facts small{display:block;font-weight:500;font-size:.68em;opacity:.86}
.land>.row{display:flex;flex:1;min-height:0}.land .in{flex:1;min-width:0}.land .pic{flex:0 0 var(--pw,40%)}
.by{font-weight:600}'''
FIT = '''window.kargFit=function(){var bad=[];document.querySelectorAll('[data-shot]').forEach(function(s,n){var f=s.querySelectorAll('.fit');f.forEach(function(b){
var over=function(){if(b.scrollHeight>b.clientHeight+2||b.scrollWidth>b.clientWidth+2)return true;var r=b.getBoundingClientRect();for(var i=0;i<b.children.length;i++){var c=b.children[i].getBoundingClientRect();if(c.top<r.top-2||c.bottom>r.bottom+2||c.right>r.right+2)return true}return false};
b.style.overflowWrap='normal';var k=+(b.dataset.max||1.5);b.style.setProperty('--k',k);while(over()&&k>.3){k-=.03;b.style.setProperty('--k',k.toFixed(2))}if(over()){b.style.overflowWrap='';if(over())bad.push(n+1)}if(k<.5)bad.push(-(n+1))})});return JSON.stringify(bad)};'''


def grounds(L):
    g = {'bg': (L['bg'], L['ink'], L['accent'], L['on']), 'tint': (L['tint'], L['ink'], L['accent'], L['on']), 'accent': (L['accent'], L['on'], L['on'], L['accent']), 'deep': (L['deep'], L['ondeep'], L['accent'], L['on'])}
    if look.ratio(L['two'], L['ink']) >= 7: g['two'] = (L['two'], L['ink'], L['ink'], L['two'])
    return g


def hs(t, wide=False):
    """headline size for its length; the fitting step then settles it"""
    n = len(t); long = max((len(w) for w in t.split()), default=1)
    v = 15 if n < 16 else 12.6 if n < 30 else 10.4 if n < 48 else 8.6 if n < 80 else 6.8
    return min(v, (150 if not wide else 120) / max(long, 6))


def pick_ground(L, i, n, last, kinds):
    seq = [k for k in (['bg', 'accent', 'tint', 'deep'], ['accent', 'bg', 'two', 'bg'], ['deep', 'bg', 'accent', 'tint'], ['two', 'bg', 'deep', 'bg'])[L['seed'] // 7 % 4] if k in kinds]
    return 'accent' if last and n > 1 and seq[(i - 1) % len(seq)] != 'accent' else seq[i % len(seq)]


def slide(p, L, ctx, i, n, kind):
    W, H = ctx['size']; wide = W > H * 1.2; g = grounds(L); last = i == n - 1 and n > 2 and bool(p['buttons'] or not p['items'] and not p['steps'])
    gk = pick_ground(L, i, n, last, g); G, I, BB, BI = g[gk]; t = plain(p['title']); photo = ctx['pics'].get(p['photo']) or (ctx['pics'].get(ctx['photo']) if i == 0 else None); rows = p['items'] or p['steps']; full = []
    num = re.match(r'^(' + PRICE + r'|[\d.,]+\s?(?:%|x|k|m|\+|GB|TB|tok/s|hours?|days?|min(?:utes)?|years?)?)(?=\s|$)[\s:,–-]*(.*)$', t, re.I) if n > 1 and i and not rows else None
    if p['quote']:
        full.append(f'<div class="big" style="--hs:{hs(p["quote"], wide)*.86:.1f}">&ldquo;{E(p["quote"])}&rdquo;</div>' + (f'<p class="by">{E(p["by"])}</p>' if p['by'] else ''))
    elif num and len(num[2]) > 2 and len(num[1]) < 14:
        full.append(f'<div><div class="big" style="--hs:{min(27, 150 / len(num[1])):.1f}">{E(num[1])}</div><div class="big" style="--hs:{hs(num[2], wide)*.62:.1f};margin-top:.35em">{E(num[2][:1].upper() + num[2][1:])}</div></div>')
    elif t:
        full.append(f'<h1 style="--hs:{hs(t, wide) * (.72 if rows and n > 1 else 1 if n == 1 else .84 if i or p["paras"] and len(t) > 40 else 1):.1f}">{E(t)}</h1>')
    full += [f'<p>{rich(x)}</p>' for x in p['paras'][:4]]
    if p['steps']: full.append('<ol>' + ''.join(f'<li><span class="n">{j + 1}</span><span><b>{E(x["t"])}</b>{"<em>" + rich(x["d"]) + "</em>" if x["d"] else ""}</span></li>' for j, x in enumerate(p['steps'])) + '</ol>')
    few = p['items'] and len(p['items']) < 7 and not any(x['d'] or x['p'] for x in p['items'])
    if p['items']: full.append(('<ul class="few">' if few and n == 1 else '<ul>') + ''.join(f'<li><span><b>{E(x["t"])}</b>{"<em>" + rich(x["d"]) + "</em>" if x["d"] else ""}</span>{"<i>" + E(x["p"]) + "</i>" if x["p"] else ""}</li>' for x in p['items'][:12]) + '</ul>')
    for x in p['plans']: full.append(f'<ul><li><b>{E(x["t"])}</b><i>{E(x["p"])}</i></li></ul>')
    for x in p['faq'][:4]: full.append(f'<p><strong>{E(x["q"])}</strong> {rich(x["a"])}</p>')
    if p['facts']: full.append('<div class="facts">' + ''.join(f'<div><small>{E(k)}</small>{E(v)}</div>' for k, v in p['facts'][:6]) + '</div>')
    for l, _ in p['buttons'][:1]: full.append(f'<div class="b">{E(l)}</div>')
    words = sum(len(re.sub('<[^>]+>', '', x)) for x in full); pal = {**L, 'two': L['two']}
    who = (f'<img src="{E(ctx["logo"])}" alt="">' if ctx['logo'] else look.mark(L, ctx['name'], 44, fg=G, bg=I).replace('width="44" height="44"', 'style="width:calc(var(--u)*5);height:calc(var(--u)*5)"') + f'<span>{E(ctx["name"])}</span>') if ctx['name'] else ''
    count = f'<span>{i + 1} / {n}</span>' if n > 1 and kind in ('carousel', 'slides') else ''
    top = f'<div class="who">{who}{count}</div>' if who or count else ''
    art = f'<div class="pic" style="%s">' + (f'<img src="{E(photo)}" alt="">' if photo else look.art(pal, *((int(W * .4), H) if wide else (W, int(H * .5))), n=i, ground=L['two'] if gk == 'bg' and look.ratio(L['two'], L['accent']) > 1.6 else (L['tint'] if gk != 'tint' else L['bg']))) + '</div>'
    show = photo or i == 0 and words < 420 or i and n > 3 and not rows and words < 130 and not last and i % 2 == 0
    style = f'--g:{G};--i:{I};--bb:{BB};--bi:{BI};--W:{W}px;--H:{H}px'
    if kind == 'banner': top = f'<div class="who">{who}</div>' if ctx['name'] and ctx['name'].lower() not in t.lower() else ''
    if wide:
        inner = f'<div class="in">{top}<div class="fit" data-max="{1.6 if kind in ("thumbnail", "banner") else 1.25}" style="--j:{"center" if kind != "slides" or rows else "flex-end"}">{"".join(full)}</div></div>'
        a = art % f'--pw:{"38%" if kind != "slides" else "42%"}' if show else ''
        return f'<section class="s land" data-shot="{i + 1}" style="{style}"><div class="row">{inner}{a}</div></section>'
    a = art % f'flex:0 0 {max(24, 50 - words // (9 if n == 1 else 14))}%' if show else ''
    j = 'flex-end' if show or not rows and words < 260 else 'space-between' if len(full) < 4 and rows else 'center'
    return f'<section class="s" data-shot="{i + 1}" style="{style}">{a if L["seed"] % 2 or kind == "story" else ""}<div class="in">{top}<div class="fit" style="--j:{j}">{"".join(full)}</div></div>{a if not (L["seed"] % 2 or kind == "story") else ""}</section>'


def card(doc, L, ctx):
    """a business card: a front with the name of the business, a back with the person"""
    W, H = ctx['size']; g = grounds(L); ps = doc['parts']; p = ps[-1] if len(ps) > 1 else ps[0]; biz = ctx['name'] or plain(ps[0]['title']); who = plain(p['title']) or biz; role = next((v for k, v in p['facts'] if k == 'Role'), '') or plain((p['paras'] or [''])[0])
    fs = [(k, v) for q in ps for k, v in q['facts'] if k != 'Role'][:5]; G, I, *_ = g['accent']; line = doc['meta'].get('tagline') or (plain(ps[0]['paras'][0]) if len(ps) > 1 and ps[0]['paras'] else '')
    m = f'<img src="{E(ctx["logo"])}" alt="" style="max-height:200px;max-width:520px">' if ctx['logo'] else look.mark(L, biz, 120, fg=G, bg=I)
    a = f'<section class="s land" data-shot="1" style="--g:{G};--i:{I};--W:{W}px;--H:{H}px"><div class="row"><div class="in">{m}<div class="fit" data-max="1.1"><div class="big" style="--hs:{hs(biz, True)*.8:.1f}">{E(biz)}</div>{"<p>" + E(line) + "</p>" if line else ""}</div></div><div class="pic" style="--pw:32%">{look.art(L, 340, 600, ground=L["two"])}</div></div></section>'
    G, I, *_ = g['bg']
    b = f'<section class="s land" data-shot="2" style="--g:{G};--i:{I};--W:{W}px;--H:{H}px"><div class="in"><div><div class="big" style="--hs:7.4">{E(who)}</div>' + (f'<p style="font-size:26px;margin-top:12px;color:var(--muted)">{E(role)}</p>' if role else '') + '</div><div class="fit" data-max=".85"><div>' + ''.join(f'<div style="font-weight:500;line-height:1.55">{E(v)}</div>' for _, v in fs) + '</div></div></div></section>'
    return [a, b]


CONCEPTS = ('the first letter in a solid shape, name below', 'the name alone with an accent dot', 'each letter in its own tile', 'a pattern of circles and quarters beside the name', 'the first letter inside a ring, name below', 'the first letter cut by stripes, name below')


def letters(n):
    """the letters for tiles: a short name itself, else its initials"""
    w = re.findall(r'\w+', n); return ''.join(w).upper() if len(''.join(w)) <= 6 else ''.join(x[0] for x in w[:4]).upper() if len(w) > 1 else n[0].upper()


def logo_block(L, n, concept, ink, acc, on, only=False):
    """one logo in the given colors; only: the mark without the name"""
    px = lambda room, top: f'font-size:{min(top, room / max(3, len(n)) / .66):.0f}px'; h, w, *_ = look.FONTS[L['font']]; one = E(next((c for c in n if c.isalnum()), 'K').upper())
    col = lambda *x: '<div style="display:flex;flex-direction:column;align-items:center;gap:60px;text-align:center">' + ''.join(x) + '</div>'
    word = lambda room, top, extra='': f'<div class="big" style="{px(room, top)};white-space:nowrap;{extra}">{E(n)}</div>'
    svg = lambda body, s: f'<svg width="{s}" height="{s}" viewBox="0 0 100 100" style="flex:none">{body}</svg>'
    text = lambda fill, size, y: f'<text x="50" y="{y}" text-anchor="middle" font-family="{h}" font-weight="{w}" font-size="{size}" fill="{fill}">{one}</text>'
    big = 620 if only else 340
    if concept == 1:
        dot = f'<span style="display:inline-block;width:.2em;height:.2em;margin-left:.07em;background:{acc};border-radius:{"50%" if L["radius"] else 0}"></span>'
        return f'<div class="big" style="{"font-size:640px" if only else px(960, 330)};white-space:nowrap">{one if only else E(n)}{dot}</div>'
    if concept == 2:
        t = letters(n)[:1] if only else letters(n); s = 620 if only else min(300, (1000 - 14 * len(t)) / len(t))
        tiles = ''.join(f'<span class="big" style="width:{s:.0f}px;height:{s:.0f}px;display:flex;align-items:center;justify-content:center;font-size:{s * .6:.0f}px;border-radius:{min(L["radius"], 22) / 100 * s:.0f}px;background:{acc if k % 2 == 0 else ink};color:{on if k % 2 == 0 else look.readable(on, ink, 4.6)}">{E(c)}</span>' for k, c in enumerate(t))
        row = f'<div style="display:flex;gap:14px">{tiles}</div>'
        return row if only or t == re.sub(r'\W', '', n).upper() else col(row, word(960, 130))
    if concept == 3:
        import random
        r = random.Random(L['seed']); b = []; cs = [acc, ink, acc, look.mix(acc, ink, .35)]; r.shuffle(cs)
        for k, s in enumerate(r.sample(['<path d="M0 0H48A48 48 0 0 1 0 48Z"/>', '<circle cx="24" cy="24" r="24"/>', '<path d="M48 48H0A48 48 0 0 1 48 0Z"/>', '<path d="M0 0H48V48A48 48 0 0 1 0 0Z"/>'], 4)):
            b.append(f'<g fill="{cs[k]}" transform="translate({52 * (k % 2)} {52 * (k // 2)})">{s}</g>')
        if only: return svg(''.join(b), 620)
        return f'<div style="display:flex;align-items:center;gap:52px">{svg("".join(b), 250)}{word(700, 220)}</div>' if len(n) < 11 else col(svg(''.join(b), 320), word(980, 170))
    if concept == 4:
        m = svg(f'<circle cx="50" cy="50" r="45" fill="none" stroke="{ink}" stroke-width="3"/><path d="M50 5A45 45 0 0 1 95 50" fill="none" stroke="{acc}" stroke-width="9.5"/>{text(ink, 46, 66)}', big)
        return m if only else col(m, word(760, 120, 'letter-spacing:.14em;text-transform:uppercase'))
    if concept == 5:
        cut = ''.join(f'<rect y="{y}" width="100" height="{t}" fill="#000"/>' for y, t in ((54, 1.6), (62, 2.6), (70.5, 3.8), (80, 5.2)))
        m = svg(f'<defs><mask id="c{L["seed"] % 9999}{int(only)}{ink[1:]}"><rect width="100" height="100" fill="#fff"/>{cut}</mask></defs><g mask="url(#c{L["seed"] % 9999}{int(only)}{ink[1:]})">{text(acc, 118, 92)}</g>', 760 if only else 420)
        return m if only else col(m, word(980, 150))
    m = look.mark(L, n, big, fg=on, bg=acc); return m if only else col(m, word(1000, 190))


def logo(doc, L, ctx):
    """a simple logo: with the name on light and on dark, and the mark alone. An option of several: one picture"""
    n = (plain(doc['parts'][0]['title']) if doc['parts'] else '') or ctx['name'] or 'Name'; S = 1200; c = ctx.get('concept', 0)
    page = lambda g, i, body: f'<section class="s" data-shot="1" style="--g:{g};--i:{i};--W:{S}px;--H:{S}px"><div style="margin:auto">{body}</div></section>'
    lightacc, darkacc = look.readable(L['accent'], '#FFFFFF', 3), look.readable(L['accent'], L['deep'] if not L['dark'] else L['bg'], 3); on = lambda a: max(('#FFFFFF', '#0B0B0B'), key=lambda x: look.ratio(x, a) * (1.35 if x == '#FFFFFF' else 1))
    dark, dink = (L['deep'], L['ondeep']) if not L['dark'] else (L['bg'], L['ink']); ink = look.readable(L['ink'], '#FFFFFF', 7) if not L['dark'] else '#111417'
    if ctx.get('one'):
        if L['dark'] or L['seed'] % 3 == 0: return [page(dark, dink, logo_block(L, n, c, dink, darkacc, on(darkacc)))]
        a = look.readable(L['accent'], L['bg'], 3); return [page(L['bg'], L['ink'], logo_block(L, n, c, L['ink'], a, on(a)))]
    return [page('#FFFFFF', ink, logo_block(L, n, c, ink, lightacc, on(lightacc))), page(dark, dink, logo_block(L, n, c, dink, darkacc, on(darkacc))),
            page('#FFFFFF', ink, logo_block(L, n, c, ink, lightacc, on(lightacc), only=True))]


def sections(kind, doc, L, name, pics, logo_file, size, **more):
    ctx = {'name': name, 'pics': pics, 'logo': logo_file, 'size': size or SIZES[kind], 'photo': doc['meta'].get('photo', ''), **more}; ps = doc['parts']
    if kind == 'logo': return logo(doc, L, ctx)
    if kind == 'card': return card(doc, L, ctx)
    if kind not in ('carousel', 'slides', 'post', 'story'): ps = [join(ps)]
    return [slide(p, L, ctx, i, len(ps), kind) for i, p in enumerate(ps[:20])]


def build(kind, doc, looks, name, pics, logo_file='', fonts='', size=None, concept=None):
    """the page to draw, and how many pictures it holds. looks: one look, or a list of them for that many different options.
    concept: which logo idea (for a list: the ideas, in order)"""
    if isinstance(looks, dict): groups = [(looks, sections(kind, doc, looks, name, pics, logo_file, size, concept=concept or 0))]
    else: groups = [(L, sections(kind, doc, L, name, pics, logo_file, size, concept=(concept or [0] * 9)[i], one=True)[:1]) for i, L in enumerate(looks)]
    css = []; body = []; n = 0
    for i, (L, ss) in enumerate(groups):
        css += [x for x in look.font_css(L, fonts)[0].split('\n') if x not in css]; css.append(look.root_css(L).replace(':root', f'.o{i}'))
        for s in ss: n += 1; body.append(f'<div class="o{i}">' + re.sub(r'data-shot="\d+"', f'data-shot="{n}"', s, count=1) + '</div>')
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{chr(10).join(css)}\n{CSS}</style><script>{FIT}</script></head><body>{"".join(body)}</body></html>', n


def join(ps):
    """a flyer, banner or thumbnail is one picture: what was written as several parts becomes one"""
    if len(ps) < 2: return ps[0]
    o = {**ps[0]}
    for p in ps[1:]:
        if p['title'] and (p['items'] or p['steps']) and not (o['items'] or o['steps']): pass
        elif p['title'] and not p['facts']: o['paras'] = o['paras'] + [p['title']]
        for k in ('paras', 'items', 'steps', 'buttons', 'facts', 'faq', 'plans'): o[k] = o[k] + p[k]
        o['photo'] = o['photo'] or p['photo']; o['quote'] = o['quote'] or p['quote']; o['by'] = o['by'] or p['by']
    return o
