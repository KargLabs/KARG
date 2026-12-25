"""quick: tiny, clean answers for simple questions in one step (weather, time, math, unit conversion, quick facts).
Every token of a tool result is read by the local model (~25 tokens a second), so these answers are a line or two,
not a web page. Free services, no keys: Open-Meteo (weather, places), Wikipedia and DuckDuckGo (facts)."""
import ast, datetime, json, math, operator, re, urllib.parse, urllib.request
UA = {'User-Agent': 'KARG/0.1 (local assistant)'}


def _get(url, timeout=8):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read())


def _place(name):
    name = re.sub(r'\b(right now|now|today|currently|current|forecast|tomorrow|this week)\b', '', name, flags=re.I).strip(' ,?.')
    parts = [p.strip() for p in re.split(r',|\s+(?=[A-Z]{2}$)', name) if p.strip()]
    r = _get('https://geocoding-api.open-meteo.com/v1/search?' + urllib.parse.urlencode({'name': parts[0], 'count': 10}))
    res = r.get('results') or []
    if len(parts) > 1:                                   # "Rolesville NC" / "Paris, France": prefer the matching state or country
        want = parts[1].lower()
        res = sorted(res, key=lambda x: not any(want in (x.get(k) or '').lower() or want == (x.get(k) or '').lower()[:2]
                                                    for k in ('admin1', 'country', 'country_code'))
                     and not _state(want, x))
    return res[0] if res else None


STATES = {'al': 'alabama', 'ak': 'alaska', 'az': 'arizona', 'ar': 'arkansas', 'ca': 'california', 'co': 'colorado', 'ct': 'connecticut',
          'de': 'delaware', 'fl': 'florida', 'ga': 'georgia', 'hi': 'hawaii', 'id': 'idaho', 'il': 'illinois', 'in': 'indiana', 'ia': 'iowa',
          'ks': 'kansas', 'ky': 'kentucky', 'la': 'louisiana', 'me': 'maine', 'md': 'maryland', 'ma': 'massachusetts', 'mi': 'michigan',
          'mn': 'minnesota', 'ms': 'mississippi', 'mo': 'missouri', 'mt': 'montana', 'ne': 'nebraska', 'nv': 'nevada', 'nh': 'new hampshire',
          'nj': 'new jersey', 'nm': 'new mexico', 'ny': 'new york', 'nc': 'north carolina', 'nd': 'north dakota', 'oh': 'ohio', 'ok': 'oklahoma',
          'or': 'oregon', 'pa': 'pennsylvania', 'ri': 'rhode island', 'sc': 'south carolina', 'sd': 'south dakota', 'tn': 'tennessee',
          'tx': 'texas', 'ut': 'utah', 'vt': 'vermont', 'va': 'virginia', 'wa': 'washington', 'wv': 'west virginia', 'wi': 'wisconsin', 'wy': 'wyoming'}


def _state(abbr, x):
    return STATES.get(abbr) == (x.get('admin1') or '').lower()


WMO = {0: 'clear', 1: 'mostly clear', 2: 'partly cloudy', 3: 'cloudy', 45: 'fog', 48: 'fog', 51: 'light drizzle', 53: 'drizzle', 55: 'heavy drizzle',
       61: 'light rain', 63: 'rain', 65: 'heavy rain', 66: 'freezing rain', 67: 'freezing rain', 71: 'light snow', 73: 'snow', 75: 'heavy snow',
       77: 'snow grains', 80: 'rain showers', 81: 'rain showers', 82: 'heavy showers', 85: 'snow showers', 86: 'snow showers',
       95: 'thunderstorms', 96: 'thunderstorms with hail', 99: 'thunderstorms with hail'}


def weather(where):
    p = _place(where)
    if not p:
        return f'No place called "{where}" found.'
    us = p.get('country_code') == 'US'
    q = {'latitude': p['latitude'], 'longitude': p['longitude'], 'timezone': 'auto', 'forecast_days': 3,
         'current': 'temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m',
         'daily': 'temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max'}
    if us:
        q.update(temperature_unit='fahrenheit', wind_speed_unit='mph')
    d = _get('https://api.open-meteo.com/v1/forecast?' + urllib.parse.urlencode(q))
    c = d['current']; u = '°F' if us else '°C'; w = 'mph' if us else 'km/h'; dl = d['daily']
    days = '; '.join(f"{['Today', 'Tomorrow', datetime.date.fromisoformat(dl['time'][i]).strftime('%A')][i]} {round(dl['temperature_2m_min'][i])}-"
                     f"{round(dl['temperature_2m_max'][i])}{u}, {WMO.get(dl['weather_code'][i], '')}, {dl['precipitation_probability_max'][i]}% rain"
                     for i in range(3))
    return (f"{p['name']}, {p.get('admin1') or p.get('country')}: now {round(c['temperature_2m'])}{u} (feels {round(c['apparent_temperature'])}{u}), "
            f"{WMO.get(c['weather_code'], '')}, wind {round(c['wind_speed_10m'])} {w}, humidity {c['relative_humidity_2m']}%. {days}.")


def clock(where):
    now = datetime.datetime.now().astimezone()
    if not where.strip():
        return now.strftime('Here: %A, %B %-d, %Y, %-I:%M %p %Z')
    p = _place(where)
    if not p or not p.get('timezone'):
        return now.strftime('Here: %A, %B %-d, %Y, %-I:%M %p %Z') + f' (no place called "{where}" found)'
    from zoneinfo import ZoneInfo
    t = datetime.datetime.now(ZoneInfo(p['timezone']))
    return t.strftime(f"{p['name']}: %A, %B %-d, %Y, %-I:%M %p (%Z)")


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
       ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos}
FUNCS = {k: getattr(math, k) for k in ('sqrt', 'sin', 'cos', 'tan', 'log', 'log10', 'exp', 'floor', 'ceil')} | {'abs': abs, 'round': round, 'pi': math.pi, 'e': math.e}


def calc(expr):
    expr = expr.replace('^', '**').replace('×', '*').replace('÷', '/').replace(',', '')
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in FUNCS:
            return FUNCS[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS:
            return FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError('not math')
    v = ev(ast.parse(expr, mode='eval').body)
    return f'{expr} = {round(v, 10):g}' if isinstance(v, float) else f'{expr} = {v}'


UNITS = {  # to a base unit per kind
    'length': {'mm': .001, 'cm': .01, 'm': 1, 'km': 1000, 'in': .0254, 'inch': .0254, 'inches': .0254, 'ft': .3048, 'foot': .3048, 'feet': .3048,
               'yd': .9144, 'yard': .9144, 'yards': .9144, 'mi': 1609.344, 'mile': 1609.344, 'miles': 1609.344, 'meter': 1, 'meters': 1,
               'kilometer': 1000, 'kilometers': 1000, 'centimeters': .01, 'millimeters': .001},
    'mass': {'g': 1, 'gram': 1, 'grams': 1, 'kg': 1000, 'kilo': 1000, 'kilos': 1000, 'kilograms': 1000, 'lb': 453.59237, 'lbs': 453.59237,
             'pound': 453.59237, 'pounds': 453.59237, 'oz': 28.349523, 'ounce': 28.349523, 'ounces': 28.349523, 'ton': 907184.74, 'tons': 907184.74},
    'volume': {'ml': .001, 'l': 1, 'liter': 1, 'liters': 1, 'litre': 1, 'litres': 1, 'gal': 3.785411784, 'gallon': 3.785411784,
               'gallons': 3.785411784, 'cup': .2365882, 'cups': .2365882, 'tbsp': .0147868, 'tsp': .00492892, 'floz': .0295735, 'quart': .946353, 'quarts': .946353},
    'speed': {'mph': .44704, 'kph': 1 / 3.6, 'km/h': 1 / 3.6, 'kmh': 1 / 3.6, 'm/s': 1, 'knots': .514444, 'knot': .514444},
}
TEMPS = {'c': 'c', 'celsius': 'c', '°c': 'c', 'f': 'f', 'fahrenheit': 'f', '°f': 'f', 'k': 'k', 'kelvin': 'k'}


def convert(n, a, b):
    a, b = a.lower().rstrip('.'), b.lower().rstrip('.')
    if a in TEMPS and b in TEMPS:
        c = {'c': n, 'f': (n - 32) * 5 / 9, 'k': n - 273.15}[TEMPS[a]]
        out = {'c': c, 'f': c * 9 / 5 + 32, 'k': c + 273.15}[TEMPS[b]]
        return f'{n:g} {a} = {round(out, 2):g} {b}'
    for kind in UNITS.values():
        if a in kind and b in kind:
            return f'{n:g} {a} = {round(n * kind[a] / kind[b], 4):g} {b}'
    return None


def fact(q):
    q2 = re.sub(r'^(what|who|where|when) (is|are|was|were) (the )?|\?$', '', q.strip(), flags=re.I).strip()
    try:
        d = _get('https://api.duckduckgo.com/?' + urllib.parse.urlencode({'q': q, 'format': 'json', 'no_html': 1, 'skip_disambig': 1}))
        if d.get('Answer'):
            return str(d['Answer'])[:300]
        if d.get('AbstractText'):
            return d['AbstractText'][:400] + (f" ({d.get('AbstractSource')})" if d.get('AbstractSource') else '')
    except Exception:
        pass
    try:
        s = _get('https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode({'action': 'query', 'list': 'search', 'srsearch': q2,
                                                                                 'srlimit': 1, 'format': 'json'}))
        hit = s['query']['search'][0]['title']
        r = _get('https://en.wikipedia.org/api/rest_v1/page/summary/' + urllib.parse.quote(hit.replace(' ', '_')))
        ex = r.get('extract', '')
        return (ex[:450].rsplit('. ', 1)[0] + '.' if len(ex) > 450 else ex) + f' (Wikipedia: {hit})'
    except Exception:
        return 'No quick answer found. Use web_search.'


def answer(q, web=True):
    return _answer(q, web).strip()


def _answer(q, web=True):
    q = (q or '').strip()
    low = q.lower()
    try:
        m = re.search(r'(?:weather|forecast|temperature|rain|snow)\b(?:\s+(?:in|for|at))?\s+(.+)', q, re.I) or \
            re.search(r'^(.+?)\s+(?:weather|forecast)\b', q, re.I)
        if m and re.search(r'weather|forecast|temperature|rain|snow', low):
            return weather(m.group(1))
        m = re.search(r'\btime\b(?:\s+is it)?(?:\s+(?:in|at))?\s*(.*)', q, re.I)
        if m and re.search(r"\b(what time|time in|current time|time now|time is it)\b", low):
            return clock(re.sub(r'(?i)\b(right )?now\b|\?', '', m.group(1)).strip())
        if re.search(r"\b(today'?s date|what day|what'?s the date|date today)\b", low):
            return clock('')
        m = re.match(r'(?i)^\s*(-?[\d.,]+)\s*([a-z°/]+)\s+(?:to|in|into|as)\s+([a-z°/]+)\s*\??$', q)
        if m:
            r = convert(float(m.group(1).replace(',', '')), m.group(2), m.group(3))
            if r:
                return r
        m = re.match(r'(?i)^\s*([\d.]+)\s*%\s+of\s+([\d.,]+)\s*\??$', q)
        if m:
            return f'{m.group(1)}% of {m.group(2)} = {float(m.group(1)) * float(m.group(2).replace(",", "")) / 100:g}'
        if re.fullmatch(r'[\d\s.+\-*/^()%×÷,a-z]*\d[\d\s.+\-*/^()%×÷,a-z]*', low.rstrip('?=').replace('what is', '')) and re.search(r'\d', low):
            try:
                return calc(low.replace('what is', '').rstrip('?= '))
            except Exception:
                pass
        return fact(q) if web else 'Web search is switched off, so KARG did not look this up. Answer from what you know, and say so.'
    except Exception as e:
        return f'Quick lookup failed ({e}). Use web_search.'
