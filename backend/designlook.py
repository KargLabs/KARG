"""Looks for designs: the ready-made styles, the person's own saved brand, colors that stay readable, and the drawn artwork.
Everything here is KARG's own; the fonts are open source (SIL OFL, ui/design-fonts)."""
import colorsys, hashlib, json, math, os, random, re

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
BRAND = os.path.join(SUPPORT, 'brand.json')
SANS = '-apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
FONTS = {   # name: (heading family, weight, tracking, files, the words that pick it)
    'modern': ('Inter', 700, '-0.03em', ['inter', 'inter-ext'], 'sans clean simple inter helvetica arial'),
    'bold': ('Montserrat', 800, '-0.025em', ['montserrat-800', 'montserrat-800-ext'], 'montserrat strong heavy poppins futura rounded'),
    'elegant': ('Fraunces', 600, '-0.02em', ['fraunces-600'], 'fraunces serif editorial fancy playfair didot'),
    'classic': ('Lora', 600, '-0.015em', ['lora'], 'lora traditional georgia times garamond'),
    'code': ('JetBrains Mono', 600, '-0.04em', ['jetbrains-600'], 'mono monospace tech terminal jetbrains'),
}
FACES = {'inter': ('Inter', '100 900', 'woff2'), 'inter-ext': ('Inter', '100 900', 'woff2'), 'montserrat-800': ('Montserrat', '800', 'woff2'),
         'montserrat-800-ext': ('Montserrat', '800', 'woff2'), 'fraunces-600': ('Fraunces', '600', 'woff2'), 'lora': ('Lora', '400 700', 'ttf'), 'jetbrains-600': ('JetBrains Mono', '600', 'woff2')}
EXT = 'U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF'
LOOKS = {   # name: ground, ink, accent, second color, font, radius, artwork, what it suits
    'clean':     ('#FFFFFF', '#11161C', '#1B5CFF', '#BFD3FF', 'modern', 14, 'arcs', 'app software startup saas ai service consult agency finance bank online platform'),
    'bold':      ('#FFF4E8', '#1C0F0A', '#FF4A1C', '#FFC23D', 'bold', 0, 'blocks', 'gym fitness sale event music party festival sport launch burger pizza street youth game boxing dance garage mechanic auto car construction roofing electrician electric moving barbershop'),
    'editorial': ('#F6F1E7', '#231B15', '#9E3A1D', '#E2B07E', 'elegant', 2, 'sun', 'restaurant wine magazine wedding hotel studio photo fashion interior gallery author book florist flower ceramic pottery candle jewel'),
    'classic':   ('#F6F5EF', '#15241C', '#1D5A41', '#C9B27A', 'classic', 4, 'lines', 'law legal estate property school church heritage accountant barber tailor tea garden farm museum funeral'),
    'tech':      ('#0D1114', '#EDF2F4', '#46E08A', '#27424A', 'code', 6, 'dots', 'developer code api crypto cyber security hardware robot data engineering terminal model gpu macbook'),
    'warm':      ('#FCEFE2', '#3A1A10', '#B9421F', '#F2B66D', 'bold', 22, 'waves', 'coffee cafe bakery bread kids nursery pet dog cat craft soap food truck taco ice cream donut'),
    'fresh':     ('#F1F8EF', '#11301F', '#23773A', '#BFE08A', 'modern', 18, 'blocks', 'vegan plant organic health yoga wellness clean cleaning lawn landscape eco energy grocery juice nutrition'),
    'calm':      ('#EEF5F7', '#0E2A37', '#0F6A80', '#A9D3DA', 'modern', 16, 'waves', 'clinic dental dentist doctor therapy therapist spa massage pool water travel boat insurance care physio plumbing plumber heating pipe'),
    'mono':      ('#FFFFFF', '#0B0B0B', '#0B0B0B', '#D9D9D6', 'modern', 0, 'stripes', 'architect architecture portfolio designer minimal film video director art tattoo'),
}
KNOWN = {'red': '#D92B2B', 'orange': '#E8641B', 'yellow': '#F5C518', 'green': '#1F8A4C', 'blue': '#1F5FE0', 'navy': '#14274E', 'teal': '#0F766E', 'pink': '#E0457B', 'purple': '#6D3FC4', 'brown': '#6B4226',
         'black': '#111111', 'white': '#FFFFFF', 'gray': '#6B7280', 'grey': '#6B7280', 'gold': '#C79A3B', 'cream': '#F7F0E1', 'beige': '#EDE3D0', 'maroon': '#7A1F2B', 'turquoise': '#1FB5AC', 'mint': '#BFE8D2', 'lavender': '#C9B8F0', 'silver': '#C7CBD1', 'coral': '#F2694B', 'olive': '#6B7030', 'burgundy': '#6E1A2D'}


# ---------- colors ----------
def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def hexs(c):
    return '#%02X%02X%02X' % tuple(max(0, min(255, round(x))) for x in c)


def lum(h):
    f = [(x / 255) / 12.92 if x / 255 <= .03928 else ((x / 255 + .055) / 1.055) ** 2.4 for x in rgb(h)]
    return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]


def ratio(a, b):
    a, b = sorted((lum(a), lum(b)), reverse=True); return (a + .05) / (b + .05)


def mix(a, b, t):
    return hexs([x + (y - x) * t for x, y in zip(rgb(a), rgb(b))])


def sat(h):
    r, g, b = [x / 255 for x in rgb(h)]; hi, lo = max(r, g, b), min(r, g, b); return hi - lo


def readable(c, on, need=4.5):
    """c, moved toward black or white until it reads well on that ground"""
    to = '#000000' if lum(on) > .18 else '#FFFFFF'
    for i in range(21):
        x = mix(c, to, i / 20)
        if ratio(x, on) >= need: return x
    return to


def colors(s):
    """the colors in a text: #E5202B, #abc, or plain names"""
    out = []
    for m in re.finditer(r'#([0-9a-fA-F]{6})\b|#([0-9a-fA-F]{3})\b|\b(' + '|'.join(KNOWN) + r')\b', s or '', re.I):
        c = '#' + m[1].upper() if m[1] else '#' + ''.join(x * 2 for x in m[2]).upper() if m[2] else KNOWN[m[3].lower()]
        if c not in out: out.append(c)
    return out[:5]


# ---------- the look of one design ----------
def font_of(s):
    s = (s or '').lower()
    for k, f in FONTS.items():
        if re.search(rf'\b{k}\b', s) or f[0].lower() in s or any(w in s.split() for w in f[4].split()): return k
    return None


def seed_of(s):
    return int(hashlib.md5((s or '').encode()).hexdigest()[:8], 16)


def pick(text, seed):
    """a style that suits the subject, when nobody chose one"""
    w = re.findall(r"[a-z]+", (text or '').lower()); best, top = None, 0
    for k, l in LOOKS.items():
        ks = l[7].split(); n = sum(3 - 2 * (i > 60) for i, x in enumerate(w) if x in ks or x.endswith('s') and x[:-1] in ks)
        if n > top: best, top = k, n
    return best or ['clean', 'editorial', 'bold', 'fresh'][seed % 4]


def load_brand():
    try:
        with open(BRAND) as fh: b = json.load(fh)
        return b if isinstance(b, dict) else {}
    except (OSError, ValueError):
        return {}


def save_brand(b):
    keep = {k: str(b[k])[:400] for k in ('name', 'colors', 'background', 'text', 'accent', 'font', 'style', 'logo', 'handle', 'tagline') if b.get(k)}
    os.makedirs(SUPPORT, exist_ok=True)
    with open(BRAND + '.tmp', 'w') as fh: json.dump(keep, fh, indent=1)
    os.replace(BRAND + '.tmp', BRAND); return keep


def make(ask, brand, text, name):
    """ask: what this design should look like, in words. brand: the saved one ({} for none). text: the subject, to choose a style by"""
    seed = seed_of(name); ask = (ask or '').lower(); style = next((k for k in LOOKS if re.search(rf'\b{k}\b', ask)), None); mine = {}
    asked = colors(re.sub(r'\b(clean)\b', '', ask))
    if not style and not asked or re.search(r'\b(my|our|saved|brand)\b', ask):
        mine = brand; style = style or next((k for k in LOOKS if k == (brand.get('style') or '').lower()), None)
    chosen = style; style = style or pick(text, seed)
    bg, ink, acc, two, font, rad, art, _ = LOOKS[style]
    cs = asked or colors(mine.get('colors', '')); named = {k: (colors(mine.get(k, '')) or [None])[0] for k in ('background', 'text', 'accent')}
    dark = bool(re.search(r'\bdark|night|black background|on black\b', ask))
    if cs or any(named.values()):
        by = sorted(cs, key=lum); vivid = max(cs, key=sat) if cs else None; light = [c for c in by if lum(c) > .72]; deep = [c for c in by if lum(c) < .06 and c != vivid]
        acc = named['accent'] or (vivid if vivid and sat(vivid) > .12 else (deep or by or [acc])[0])
        bg = named['background'] or (deep[0] if deep and (dark or not light) else light[-1] if light and light[-1] != acc else mix('#FFFFFF', acc, .035))
        ink = named['text'] or (('#FFFFFF' if lum(bg) < .18 else deep[0] if deep else mix(acc, '#0A0A0A', .86)))
        rest = [c for c in cs if c not in (bg, acc, ink)]; two = rest[0] if rest else mix(acc, bg, .62)
    elif dark and lum(bg) > .3:
        bg, ink, two = mix(ink, '#000000', .25), mix(bg, '#FFFFFF', .4), mix(acc, ink, .6)
    ink = readable(ink, bg, 9)
    font = font_of(ask if re.search(r'font|serif|mono(space)', ask) else '') or font_of(mine.get('font')) or font
    isdark = lum(bg) < .18
    L = {'style': style, 'chosen': bool(chosen or cs), 'bg': bg, 'ink': ink, 'accent': acc, 'two': two, 'font': font, 'radius': rad, 'art': art, 'dark': isdark, 'seed': seed,
         'tint': mix(bg, ink, .06 if isdark else .045), 'line': mix(bg, ink, .16), 'muted': readable(mix(ink, bg, .38), mix(bg, ink, .06), 4.6),
         'on': max(('#FFFFFF', '#0B0B0B'), key=lambda c: ratio(c, acc) * (1.35 if c == '#FFFFFF' else 1)),
         'deep': mix(ink, '#000000', .1) if not isdark else mix(bg, '#FFFFFF', .07), 'ondeep': bg if not isdark else ink}
    if ratio(L['on'], acc) < 4.5: L['on'] = max(('#FFFFFF', '#0B0B0B'), key=lambda c: ratio(c, acc))
    L['accink'] = readable(acc, L['tint'], 4.6)          # the accent, as text on the ground
    L['accdeep'] = readable(acc, L['deep'], 4.6)
    return L


def font_css(L, base, extra=()):
    out = []; files = dict.fromkeys(FONTS[L['font']][3] + FONTS['modern'][3])
    for f in files:
        fam, w, kind = FACES[f]; u = f'{f}.{kind}'
        out.append(f"@font-face{{font-family:'{fam}';font-weight:{w};font-display:swap;src:url('{base}{u}') format('{'truetype' if kind == 'ttf' else kind}');" + (f'unicode-range:{EXT}' if f.endswith('-ext') else '') + '}')
    return '\n'.join(out), [f"{f}.{FACES[f][2]}" for f in files]


def root_css(L):
    h, w, tr, _, _ = FONTS[L['font']]
    fb = 'Georgia, "Times New Roman", serif' if L['font'] in ('elegant', 'classic') else 'ui-monospace, Menlo, Consolas, monospace' if L['font'] == 'code' else SANS
    v = {'bg': L['bg'], 'ink': L['ink'], 'accent': L['accent'], 'two': L['two'], 'tint': L['tint'], 'line': L['line'], 'muted': L['muted'], 'on': L['on'], 'deep': L['deep'], 'ondeep': L['ondeep'],
         'accink': L['accink'], 'accdeep': L['accdeep'], 'r': f"{L['radius']}px", 'rb': f"{min(L['radius'], 999) if L['radius'] < 16 else 999}px", 'head': f"'{h}', {fb}", 'hw': w, 'tr': tr, 'body': f"Inter, {SANS}"}
    return ':root{' + ';'.join(f'--{k}:{x}' for k, x in v.items()) + '}'


# ---------- artwork, drawn from the look's own colors ----------
def art(L, w, h, kind=None, n=0, ground=None):
    """an SVG picture w x h. The same design always gets the same picture; n gives another one of the family"""
    r = random.Random(L['seed'] * 31 + n); g = ground or L['tint']; kind = kind or L['art']
    pal = [c for c in (L['accent'], L['two'], L['ink'], mix(L['accent'], L['two'], .5)) if ratio(c, g) > 1.12] or [L['ink']]
    o = [f'<rect width="{w}" height="{h}" fill="{g}"/>']; u = max(w, h)
    if kind == 'blocks':
        c = min(w, h) / (2 if min(w, h) < 500 else 3); nx, ny = max(1, round(w / c)), max(1, round(h / c)); cx, cy = w / nx, h / ny; last = None
        for j in range(ny):
            for i in range(nx):
                x, y = i * cx, j * cy; f, b = r.sample(pal + [g], 2) if len(pal) > 1 else (pal[0], g); s = r.choice([k for k in ('q', 'half', 'dot', 'ring', 'tri', 'solid') if k != last]); last = s
                o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cx + .6:.1f}" height="{cy + .6:.1f}" fill="{b}"/>'); a = r.choice((0, 90, 180, 270)); m = min(cx, cy)
                shape = {'q': f'<path d="M0 0H{m}A{m} {m} 0 0 1 0 {m}Z"/>', 'half': f'<path d="M0 {m/2}A{m/2} {m/2} 0 0 1 {m} {m/2}Z"/>', 'dot': f'<circle cx="{m/2}" cy="{m/2}" r="{m*.3}"/>',
                         'ring': f'<circle cx="{m/2}" cy="{m/2}" r="{m*.31}" fill="none" stroke="{f}" stroke-width="{m*.17}"/>', 'tri': f'<path d="M0 0H{m}L0 {m}Z"/>', 'solid': f'<rect width="{m}" height="{m}"/>'}[s]
                o.append(f'<g fill="{f}" transform="translate({x:.1f} {y:.1f}) scale({cx/m:.4f} {cy/m:.4f}) rotate({a} {m/2} {m/2})">{shape}</g>')
    elif kind == 'sun':
        cy = h * r.uniform(.4, .52); R = min(w, h) * r.uniform(.3, .38); cx = w * r.uniform(.42, .6)
        o.append(f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{R:.0f}" fill="{L["accent"]}"/>'); y = cy + R * .25; bands = [L['two'], mix(L['two'], L['accent'], .45), mix(L['accent'], L['ink'], .55), L['ink'] if not L['dark'] else L['deep']]
        for k, c in enumerate(bands):
            y0 = y + (h - y) * (k / 4) ** 1.15; a = h * r.uniform(.03, .09) * (-1) ** (k + n)
            o.append(f'<path d="M0 {y0:.0f}C{w*.3:.0f} {y0-a:.0f} {w*.65:.0f} {y0+a:.0f} {w} {y0-a*.4:.0f}V{h}H0Z" fill="{c}"/>')
    elif kind == 'waves':
        k = 6; ph = r.uniform(0, 6)
        cols = [mix(L['two'], L['accent'], t / (k - 1)) for t in range(k)]
        for i in range(k):
            y = h * (.22 + .145 * i); a = u * (.035 + .012 * (i % 3)); pts = [f'{w*t/24:.0f} {y + a * math.sin(ph + i * .9 + t / 24 * (3.2 + w / h)):.1f}' for t in range(25)]
            o.append(f'<path d="M{"L".join(pts)}V{h}H0Z" fill="{cols[i]}"/>')
        o.append(f'<circle cx="{w*r.uniform(.6,.8):.0f}" cy="{h*.16:.0f}" r="{min(w,h)*.085:.0f}" fill="{L["accent"]}"/>')
    elif kind == 'arcs':
        cx, cy = r.choice(((0, h), (w, h), (w, 0))); k = 7; st = u * 1.05 / k; cs = [L['accent'], L['two'], mix(L['accent'], '#FFFFFF' if not L['dark'] else '#000000', .35), g]
        for i in range(k, 0, -1): o.append(f'<circle cx="{cx}" cy="{cy}" r="{st*i:.0f}" fill="{cs[(i + n) % 4]}"/>')
    elif kind == 'lines':
        cx, cy = w * r.uniform(.3, .7), h * r.uniform(.35, .65); a, b, ph = r.uniform(.08, .16), r.uniform(.04, .09), r.uniform(0, 6)
        for i in range(1, 30):
            R = u * .032 * i; pts = [f'{cx + R*(1 + a*math.sin(2*t+ph) + b*math.sin(3*t - ph + i*.09))*math.cos(t):.1f} {cy + R*(1 + a*math.sin(2*t+ph) + b*math.sin(3*t - ph + i*.09))*math.sin(t):.1f}' for t in [x * math.pi / 45 for x in range(90)]]
            o.append(f'<path d="M{"L".join(pts)}Z" fill="{L["accent"] if i == 3 else "none"}" stroke="{L["accent"] if i % 5 else L["two"]}" stroke-width="{u*.0032 if i % 5 else u*.007:.1f}"/>')
    elif kind == 'dots':
        st = u / 34; fx, fy = r.uniform(.25, .75), r.uniform(.25, .75); ph = r.uniform(0, 6)
        for j in range(int(h / st) + 1):
            for i in range(int(w / st) + 1):
                x, y = (i + .5) * st, (j + .5) * st; d = math.hypot(x / w - fx, y / h - fy); v = .5 + .5 * math.sin(d * 15 - ph + math.sin(i * .35) * .7); R = st * (.06 + .38 * v * max(.15, 1.15 - d))
                o.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{R:.1f}" fill="{L["accent"] if v > .55 else mix(L["accent"], g, .55)}"/>')
    else:
        x = -h; k = 0
        while x < w + h:
            b = u * r.choice((.015, .03, .06, .11)); o.append(f'<path d="M{x:.0f} {h}L{x+h:.0f} 0H{x+h+b:.0f}L{x+b:.0f} {h}Z" fill="{pal[k % len(pal)]}"/>'); x += b + u * r.choice((.02, .035, .06)); k += 1
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">{"".join(o)}</svg>'


def mark(L, name, size, fg=None, bg=None, shape=None):
    """a simple mark: the first letter in a shape"""
    letter = next((c for c in name if c.isalnum()), 'K').upper(); fg = fg or L['on']; bg = bg or L['accent']; s = shape if shape is not None else L['seed'] % 4
    body = [f'<circle cx="50" cy="50" r="50"/>', f'<rect width="100" height="100" rx="{min(28, L["radius"] * 1.6):.0f}"/>', '<path d="M0 0H50A50 50 0 0 1 100 50V100H50A50 50 0 0 1 0 50Z"/>', '<path d="M50 0A50 50 0 0 1 100 50V100H0V50A50 50 0 0 1 50 0Z"/>'][s]
    h, w, *_ = FONTS[L['font']]
    return f'<svg class="mark" width="{size}" height="{size}" viewBox="0 0 100 100" aria-hidden="true"><g fill="{bg}">{body}</g><text x="50" y="{71 if s != 3 else 75}" text-anchor="middle" font-family="{h}" font-weight="{w}" font-size="60" fill="{fg}">{letter if letter not in "<&" else ""}</text></svg>'
