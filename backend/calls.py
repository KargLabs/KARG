"""One place that understands how any model writes a tool call, and keeps those calls out of the chat.

visible(text)  -> (part of the streaming reply that is safe to show, index where a call starts or None)
extract(text)  -> {'name', 'args', 'start'} for a complete call, {'broken': True, 'name', 'start'} for one that was cut off or
                  garbled, or None when the text holds no call
Every model (the 35B, the 80B, anything behind an Ollama / LM Studio / llama.cpp server) goes through these two."""
import ast, json, re

TOOL_ALIAS = {'search': 'web_search', 'web_search': 'web_search', 'websearch': 'web_search', 'google': 'web_search', 'browse': 'fetch_url', 'open': 'fetch_url',
              'fetch': 'fetch_url', 'open_url': 'fetch_url', 'fetch_url': 'fetch_url', 'read': 'read_file', 'read_file': 'read_file', 'list': 'list_dir',
              'ls': 'list_dir', 'list_dir': 'list_dir', 'write': 'write_file', 'write_file': 'write_file', 'create_file': 'write_file', 'save_file': 'write_file',
              'run': 'run', 'shell': 'run', 'bash': 'run', 'command': 'run', 'weather': 'quick', 'quick': 'quick', 'lookup': 'quick',
              'make_design': 'make_design', 'design': 'make_design', 'make_image': 'make_design', 'create_image': 'make_design', 'generate_image': 'make_design', 'image_generator': 'make_design', 'image': 'make_design', 'create_design': 'make_design', 'make_website': 'make_design', 'create_website': 'make_design'}
ARG_ALIAS = {'make_design': {'type': 'kind', 'text': 'content', 'words': 'content', 'markdown': 'content', 'title': 'name', 'style': 'look', 'colors': 'look'},
             'web_search': {'q': 'query', 'search': 'query', 'text': 'query', 'keywords': 'query', 'search_query': 'query'},
             'fetch_url': {'link': 'url', 'href': 'url'}, 'read_file': {'file': 'path', 'filename': 'path', 'file_path': 'path'},
             'list_dir': {'dir': 'path', 'folder': 'path', 'directory': 'path'},
             'run': {'cmd': 'command', 'script': 'command'}, 'quick': {'query': 'q', 'question': 'q', 'text': 'q'},
             'write_file': {'file': 'path', 'filename': 'path', 'file_path': 'path', 'text': 'content', 'contents': 'content', 'body': 'content'}}
NAME_KEYS = ('name', 'tool', 'action', 'function', 'tool_name', 'command_name', 'tool_call')
ARG_KEYS = ('arguments', 'parameters', 'args', 'input', 'params')

# where a call begins inside a reply
_MARK = re.compile(r'<tool_call>|<function=|<\|tool_call|\[TOOL_CALLS\]|<tool_use>|'
                   r'```[ \t]*(?:json|tool_call|tool|tool_code|python)?[ \t]*\n?[ \t]*(?:[\[{]|(?:write_file|read_file|list_dir|web_search|fetch_url|run|quick|edit_file|make_design)\()|'
                   r'(?:^|\n)[ \t]*\[?[ \t]*\{\s*"(?:name|tool|action|function|tool_name|tool_call|type)"\s*:', re.S)
_LITERALS = ('<tool_call>', '<function=', '<|tool_call', '[TOOL_CALLS]', '<tool_use>')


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


def extract(text):
    mk = _MARK.search(text)
    x = _xml(text)
    if x:
        name, args, start, done = x
        if done:
            return {'name': name, 'args': args, 'start': start}
        return {'broken': True, 'name': name, 'start': start}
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
            if nc is None and isinstance(v, dict):               # <tool_call>write_file\n{"path": ..}   (the name before the arguments)
                nm = re.search(r'([A-Za-z_][\w.-]*)\s*$', text[mk.end():text.find('{', mk.end())] if '{' in text[mk.end():] else '')
                if nm and (nm.group(1).lower() in TOOL_ALIAS or nm.group(1) in TOOL_ALIAS.values()):
                    nc = norm_call({'name': nm.group(1), 'arguments': v})
            if nc:
                return {'name': nc[0], 'args': nc[1], 'start': start}
    if py:
        return {'name': py[0], 'args': py[1], 'start': start}
    if mk:                                                          # the start of a call, but it never became a whole one
        nm = re.search(r'"(?:name|tool|action|function)"\s*:\s*"([\w.-]+)"', text[mk.start():])
        return {'broken': True, 'name': TOOL_ALIAS.get(nm.group(1).lower(), nm.group(1)) if nm else '', 'start': start}
    return None


def visible(text):
    """how much of a reply that is still arriving may be shown: everything before a call starts, and nothing that might turn into one"""
    mk = _MARK.search(text)
    if mk:
        s = mk.start()
        if text[s:s + 1] == '\n': s += 1
        return text[:s].rstrip() if s else '', s
    head = text.lstrip()
    if re.match(r'^(\[\s*)?\{\s*("|$)|^\[\s*$', head) and len(head) < 90:       # a reply that opens like a JSON object might be a call: wait until it is clear
        return '', None
    vis = text
    hold = max([j for lit in _LITERALS for j in range(len(lit) - 1, 0, -1) if vis.endswith(lit[:j])] or [0])
    tail = re.search(r'(?:^|\n)[ \t]*(?:\[?\{\s*"?[a-z_]*"?\s*:?\s*|`{1,3}[a-z]*)$', vis)   # a line that so far looks like the start of one
    if tail:
        hold = max(hold, len(vis) - tail.start() - (1 if vis[tail.start():tail.start() + 1] == '\n' else 0))
    return (vis[:len(vis) - hold] if hold else vis), None


def progress(text, start):
    """what the status line says while a call is being written: (tool name, first argument)"""
    seg = text[start:]
    nm = re.search(r'<function=([\w.-]+)>', seg) or re.search(r'"(?:name|tool|action|function)"\s*:\s*"([\w.-]+)"', seg)
    arg = re.search(r'<parameter=[\w.-]+>\n?([^\n<]*)', seg) or re.search(r'"(?:path|query|command|url|q|file|filename)"\s*:\s*"([^"]*)', seg)
    name = nm.group(1) if nm else ''
    return TOOL_ALIAS.get(name.lower(), name), (arg.group(1) if arg else '')
