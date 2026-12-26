"""One place that understands how any model writes a tool call, and keeps those calls out of the chat.

visible(text)  -> (part of the streaming reply that is safe to show, index where a call starts or None)
extract(text)  -> {'name', 'args', 'start'} for a complete call, {'broken': True, 'name', 'start'} for one that was cut off or
                  garbled, or None when the text holds no call
Every model (the 35B, the 80B, anything behind an Ollama / LM Studio / llama.cpp server) goes through these two.
marks=True: only a model's own call marks count, not JSON in the text. For servers that hand calls over separately: marks show up in the
text there only when the server could not read a call (often one that was cut off), while JSON is part of an answer.
A broken call carries what did arrive in 'args', so a long file can go on where it stopped (agent.Base.cut_off)."""
import ast, json, re

TOOL_ALIAS = {'search': 'web_search', 'web_search': 'web_search', 'websearch': 'web_search', 'google': 'web_search', 'browse': 'fetch_url', 'open': 'fetch_url',
              'fetch': 'fetch_url', 'open_url': 'fetch_url', 'fetch_url': 'fetch_url', 'read': 'read_file', 'read_file': 'read_file', 'list': 'list_dir',
              'ls': 'list_dir', 'list_dir': 'list_dir', 'write': 'write_file', 'write_file': 'write_file', 'create_file': 'write_file', 'save_file': 'write_file',
              'run': 'run', 'shell': 'run', 'bash': 'run', 'command': 'run', 'weather': 'quick', 'quick': 'quick', 'lookup': 'quick',
              'make_picture': 'make_picture', 'generate_picture': 'make_picture', 'text_to_image': 'make_picture', 'make_design': 'make_design', 'design': 'make_design', 'make_image': 'make_design', 'create_image': 'make_design', 'generate_image': 'make_design', 'image_generator': 'make_design', 'image': 'make_design', 'create_design': 'make_design', 'make_website': 'make_design', 'create_website': 'make_design'}
ARG_ALIAS = {'make_picture': {'description': 'prompt', 'content': 'prompt', 'text': 'prompt', 'size': 'shape', 'aspect_ratio': 'shape', 'filename': 'name', 'title': 'name'},
             'make_design': {'type': 'kind', 'text': 'content', 'words': 'content', 'markdown': 'content', 'title': 'name', 'style': 'look', 'colors': 'look'},
             'web_search': {'q': 'query', 'search': 'query', 'text': 'query', 'keywords': 'query', 'search_query': 'query'},
             'fetch_url': {'link': 'url', 'href': 'url'}, 'read_file': {'file': 'path', 'filename': 'path', 'file_path': 'path'},
             'list_dir': {'dir': 'path', 'folder': 'path', 'directory': 'path'},
             'run': {'cmd': 'command', 'script': 'command'}, 'quick': {'query': 'q', 'question': 'q', 'text': 'q'},
             'write_file': {'file': 'path', 'filename': 'path', 'file_path': 'path', 'text': 'content', 'contents': 'content', 'body': 'content'}}
NAME_KEYS = ('name', 'tool', 'action', 'function', 'tool_name', 'command_name', 'tool_call')
ARG_KEYS = ('arguments', 'parameters', 'args', 'input', 'params')

# the bars DeepSeek puts inside its tags, <｜DSML｜invoke name="run">, with or without spaces; other models write the same tags without them
_B = r'\s*(?:[｜|]+\s*DSML\s*[｜|]+\s*)?'
_OWN = (r'<tool_calls?>|<function=|<\|tool_calls?|\[TOOL_CALLS\]|<tool_use>|<[｜|]+\s*DSML|<(?:antml:)?invoke\s+name=|<(?:antml:)?function_calls>|<minimax:tool_call>|<｜tool▁calls?▁')
_TAGS = re.compile(_OWN)
# where a call begins inside a reply
_MARK = re.compile(_OWN + r'|'
                   r'```[ \t]*(?:json|tool_call|tool|tool_code|python)?[ \t]*\n?[ \t]*(?:[\[{]|(?:write_file|read_file|list_dir|web_search|fetch_url|run|quick|edit_file|make_design|make_picture)\()|'
                   r'(?:^|\n)[ \t]*\[?[ \t]*\{\s*"(?:name|tool|action|function|tool_name|tool_call|type)"\s*:', re.S)
_LITERALS = ('<tool_call>', '<function=', '<|tool_call', '[TOOL_CALLS]', '<tool_use>', '<｜DSML', '< ｜ DSML', '<|DSML', '<invoke name=', '<function_calls>', '<minimax:tool_call>', '<｜tool▁call')


def norm_call(d):
    """a JSON object written as a tool call, in any usual shape -> (tool, string arguments), or None"""
    if not isinstance(d, dict):
        return None
    if isinstance(d.get('tool_call'), dict):
        d = d['tool_call']
    if isinstance(d.get('function'), dict):                       # OpenAI style {"function": {"name":..,"arguments":..}}
        f = d['function']; d = {'name': f.get('name'), 'arguments': f.get('arguments', {})}
    name = None
    for k in NAME_KEYS:
        if isinstance(d.get(k), str) and d[k].strip():
            name = d[k].strip(); nk = k; break
    if not name:
        return None
    args = None
    for k in ARG_KEYS:
        v = d.get(k)
        if isinstance(v, str):
            try: v = json.loads(v)
            except Exception: v = None
        if isinstance(v, dict):
            args = v; break
    if args is None:
        args = {k: v for k, v in d.items() if k not in NAME_KEYS and k not in ARG_KEYS and k not in ('type', 'id')}
    name = TOOL_ALIAS.get(name.lower().replace('-', '_').replace(' ', '_'), name)
    amap = ARG_ALIAS.get(name, {})
    return name, {amap.get(k, k): (v if isinstance(v, str) else json.dumps(v)) for k, v in args.items()}


def _json_at(text, i):
    """the first JSON value that starts at or after index i: (value, end) or None"""
    dec = json.JSONDecoder()
    for m in re.finditer(r'[\[{]', text[i:]):
        try:
            v, end = dec.raw_decode(text, i + m.start()); return v, end
        except Exception:
            if m.start() > 400: break
            continue
    return None


def _xml(text):
    m = re.search(r'<function=([\w.-]+)>(.*?)(?:</function>|</tool_call>|$)', text, re.S)
    if not m:
        return None
    args = {}
    for k, v in re.findall(r'<parameter=([\w.-]+)>(.*?)(?:</parameter>|(?=<parameter=)|$)', m.group(2), re.S):
        if v.startswith('\n'): v = v[1:]
        if v.endswith('\n'): v = v[:-1]
        args[k] = v
    done = '</function>' in text[m.start():] or '</tool_call>' in text[m.start():]
    done = done or bool(re.search(r'</parameter>\s*(</function>)?\s*(</tool_call>)?\s*$', text))
    return m.group(1), args, m.start(), done


def _invoke(text):
    """<invoke name="x"><parameter name="y">..., as DeepSeek (with its bars), MiniMax and others write it: the first call, like _xml"""
    m = re.search(rf'<{_B}(?:antml:)?invoke\s+name="([^"]+)"[^>]*>(.*?)(?:</{_B}(?:antml:)?invoke\s*>|$)', text, re.S)
    if not m:
        return None
    end = rf'</{_B}(?:antml:)?parameter\s*>'; args = {}; whole = True
    for p in re.finditer(rf'<{_B}(?:antml:)?parameter\s+name="([^"]+)"[^>]*>(.*?)({end}|$)', m.group(2), re.S):
        v = p.group(2); whole = bool(p.group(3))
        args[p.group(1)] = v if whole else re.sub(r'<(?:/[｜|\sA-Zantml:pre]*)?$', '', v)      # without the first letters of the closing tag
    closed = bool(re.search(rf'</{_B}(?:antml:)?invoke\s*>', text[m.start():]))
    return m.group(1), args, m.start(), closed or bool(args) and whole and bool(re.search(end + r'\s*$', text))


def _arg_pairs(text):
    """GLM: <tool_call>name <arg_key>k</arg_key><arg_value>v</arg_value> ... </tool_call>"""
    m = re.search(r'<tool_call>\s*([\w.-]+)\s*(<arg_key>.*?)(</tool_call>|$)', text, re.S)
    if not m:
        return None
    args = {k.strip(): v for k, v in re.findall(r'<arg_key>(.*?)</arg_key>\s*<arg_value>(.*?)(?:</arg_value>|$)', m.group(2), re.S)}
    return m.group(1), args, m.start(), bool(m.group(3)) or m.group(2).rstrip().endswith('</arg_value>')


def _sections(text):
    """a name and JSON between marks. DeepSeek V3: <｜tool▁call▁begin｜>function<｜tool▁sep｜>name + ```json. Kimi: <|tool_call_begin|>functions.name:0<|tool_call_argument_begin|>{...}"""
    m = re.search(r'<｜tool▁call▁begin｜>(?:function)?(?:<｜tool▁sep｜>)?([\w.-]+)|<\|tool_call_begin\|>\s*(?:functions\.)?([\w.-]+?)(?::\d+)?\s*<\|', text)
    if not m:
        return None
    i = text.find('{', m.end()); a = loads_cut(text[i:]) if i >= 0 else ({}, False)
    return m.group(1) or m.group(2), {k: v if isinstance(v, str) else json.dumps(v) for k, v in a[0].items()}, m.start(), a[1]


def loads_cut(s):
    """a JSON object that may have been cut off -> (what arrived as a dict, was it whole)"""
    s = (s or '').strip()
    try:
        v, _ = json.JSONDecoder(strict=False).raw_decode(s); return (v, True) if isinstance(v, dict) else ({}, False)
    except Exception:
        pass
    stack, quoted, i = [], False, 0
    while i < len(s):
        c = s[i]
        if quoted:
            if c == '\\':
                n = 6 if s[i + 1:i + 2] == 'u' else 2
                if i + n > len(s): s = s[:i]; break       # half an escape at the very end
                i += n; continue
            if c == '"': quoted = False
        elif c == '"': quoted = True
        elif c in '{[': stack.append('}' if c == '{' else ']')
        elif c in '}]':
            if not stack: break
            stack.pop()
        i += 1
    tail = ''.join(reversed(stack))
    for t in (s + '"' + tail if quoted else s + tail, re.sub(r',?\s*"[^"]*"?\s*:?\s*$', '', s) + tail):       # the second: a name without its value yet
        try:
            v = json.loads(t, strict=False)
            if isinstance(v, dict):
                return {k: x.encode('utf-8', 'ignore').decode() if isinstance(x, str) else x for k, x in v.items()}, False
        except Exception:
            continue
    return {}, False


def _pycall(text):
    """write_file(path="a", content="b") written like Python"""
    t = re.sub(r'^```[a-z_]*\s*|\s*```$', '', text.strip())
    m = re.match(r'^(\w+)\((.*)\)$', t, re.S)
    if not m or m.group(1).lower() not in TOOL_ALIAS and m.group(1) not in TOOL_ALIAS.values():
        return None
    try:
        c = ast.parse(t, mode='eval').body
        if not isinstance(c, ast.Call): return None
        args = {k.arg: ast.literal_eval(k.value) for k in c.keywords if k.arg}
    except Exception:
        return None
    return norm_call({'name': m.group(1), 'arguments': args})


def extract(text, marks=False):
    mk = (_TAGS if marks else _MARK).search(text)
    if marks and not mk:
        return None
    x = _xml(text) or _invoke(text) or _arg_pairs(text) or _sections(text)
    if x:
        name, args, start, done = x; start = min(start, mk.start()) if mk else start
        return {**({} if done else {'broken': True}), 'name': name, 'args': args, 'start': start}
    py = _pycall(text) if not mk or text.lstrip().startswith(('```', '')) else None
    if mk is None and py is None:
        return None
    start = mk.start() if mk else 0
    if mk:
        j = _json_at(text, mk.start() if text[mk.start():mk.start() + 1] in '[{' else mk.end() - 1 if text[mk.end() - 1] in '[{' else mk.end())
        if j:
            v, end = j
            if isinstance(v, list):
                v = next((e for e in v if isinstance(e, dict)), None)
            nc = norm_call(v)
            if nc and not _TAGS.match(text, mk.start()) and nc[0] not in TOOL_ALIAS.values() and not any(k in v for k in ARG_KEYS + ('function', 'tool_call')):
                return None                                         # {"name": "John", "age": 3}: an example in an answer
            if nc is None and isinstance(v, dict):               # <tool_call>write_file\n{"path": ..}   (the name before the arguments)
                nm = re.search(r'([A-Za-z_][\w.-]*)\s*$', text[mk.end():text.find('{', mk.end())] if '{' in text[mk.end():] else '')
                if nm and (nm.group(1).lower() in TOOL_ALIAS or nm.group(1) in TOOL_ALIAS.values()):
                    nc = norm_call({'name': nm.group(1), 'arguments': v})
            if nc:
                return {'name': nc[0], 'args': nc[1], 'start': start}
    if py:
        return {'name': py[0], 'args': py[1], 'start': start}
    if mk:                                                          # the start of a call, but it never became a whole one
        seg = text[mk.start():]; nm = re.search(r'"(?:name|tool|action|function)"\s*:\s*"([\w.-]+)"', seg)
        name = TOOL_ALIAS.get(nm.group(1).lower(), nm.group(1)) if nm else ''
        if not _TAGS.match(seg) and not (name in TOOL_ALIAS.values() or nm and re.search(r'"(?:arguments|parameters|args|input|params)"\s*:', seg)):
            return None                                             # JSON or code that is simply part of the answer
        i = seg.find('{'); got = norm_call(loads_cut(seg[i:])[0]) if i >= 0 else None
        return {'broken': True, 'name': name, 'args': got[1] if got else {}, 'start': start}
    return None


def visible(text, marks=False):
    """how much of a reply that is still arriving may be shown: everything before a call starts, and nothing that might turn into one"""
    mk = (_TAGS if marks else _MARK).search(text)
    if mk:
        s = mk.start()
        if text[s:s + 1] == '\n': s += 1
        return text[:s].rstrip() if s else '', s
    head = text.lstrip()
    if not marks and re.match(r'^(\[\s*)?\{\s*("|$)|^\[\s*$', head) and len(head) < 90:       # a reply that opens like a JSON object might be a call: wait until it is clear
        return '', None
    vis = text
    hold = max([j for lit in _LITERALS for j in range(len(lit) - 1, 0, -1) if vis.endswith(lit[:j])] or [0])
    tail = None if marks else re.search(r'(?:^|\n)[ \t]*(?:\[?\{\s*"?[a-z_]*"?\s*:?\s*|`{1,3}[a-z]*)$', vis)   # a line that so far looks like the start of one
    if tail:
        hold = max(hold, len(vis) - tail.start() - (1 if vis[tail.start():tail.start() + 1] == '\n' else 0))
    return (vis[:len(vis) - hold] if hold else vis), None


def progress(text, start):
    """what the status line says while a call is being written: (tool name, first argument)"""
    seg = text[start:]
    nm = re.search(r'<function=([\w.-]+)>', seg) or re.search(r'invoke\s+name="([\w.-]+)"', seg) or re.search(r'"(?:name|tool|action|function)"\s*:\s*"([\w.-]+)"', seg)
    arg = re.search(r'<parameter=[\w.-]+>\n?([^\n<]*)', seg) or re.search(r'parameter\s+name="[\w.-]+"[^>]*>\n?([^\n<]*)', seg) or re.search(r'"(?:path|query|command|url|q|file|filename)"\s*:\s*"([^"]*)', seg)
    name = nm.group(1) if nm else ''
    return TOOL_ALIAS.get(name.lower(), name), (arg.group(1) if arg else '')
