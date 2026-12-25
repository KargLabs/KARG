"""Everything the model can call: KARG's built-in tools, installed MCP servers' tools, and skills.

Settings live in ~/Library/Application Support/KARG/tools.json:
  {"servers": {"browser": {"command": "npx", "args": [...], "env": {}, "enabled": true, "tools_off": [...], "label": "Browser"}},
   "always": ["browser_navigate", ...],     # tools the user marked "always allow"
   "tools_off": ["fetch_url"]}              # built-in tools switched off
Server entries use the Claude Desktop "mcpServers" format ({"command", "args", "env"} or {"url", "headers"}), so configs
from other apps can be pasted in as they are.

The system prompt lists tools in a compact one-line form instead of full JSON schemas: the local engine reads ~20
tokens a second, so a big tool list would cost minutes at the start of every chat."""
import os, re, json, threading, uuid
import browserview, handoff, mcp, outbound, safety, tools as builtin_tools
from tools import Tools, SPECS, clip
from skills import Skills

SUPPORT = os.path.expanduser('~/Library/Application Support/KARG')
CONFIG = os.path.join(SUPPORT, 'tools.json')
BUILTIN_DESC = {n: d for n, d, _, _ in SPECS}


def schema_of(params, req):
    return {'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in params.items()}, 'required': req}


def short(s, n):
    s = re.sub(r'\s+', ' ', (s or '')).strip()
    first = re.split(r'(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?])\s', s, 1)[0]
    s = first if len(first) >= 20 else s
    return s if len(s) <= n else s[:n - 1].rstrip() + '…'


def type_word(p):
    if 'enum' in p:
        return '|'.join(str(x) for x in p['enum'][:6])
    t = p.get('type')
    if isinstance(t, list):
        t = next((x for x in t if x != 'null'), 'string')
    if t == 'array':
        it = p.get('items', {})
        return f'list of {it.get("type", "item")}s' if it.get('type') in ('string', 'number', 'integer') else 'JSON list'
    if t == 'object':
        return 'JSON object'
    if t is None and ('anyOf' in p or 'oneOf' in p):
        return 'value'
    return {'integer': 'int', 'number': 'number', 'boolean': 'true|false'}.get(t, 'text')


NOISE = {'fields', 'page', 'perPage', 'per_page', 'after', 'cursor', 'minimal_output', 'boxes', 'depth', 'filename',
         'allow_symlink_write', 'isolatedContext', 'field_filters', 'issue_fields', 'slowly', 'modifiers', 'sha', 'direction', 'orderBy'}


def compact(name, desc, schema, desc_len=90, param_len=40, max_opt=5):
    """one line per tool: required arguments with a short note, then a few optional ones by name only. Full JSON schemas
    would cost ~4x the tokens, and the local engine reads ~20 tokens a second."""
    props = (schema or {}).get('properties', {}) or {}; req = set((schema or {}).get('required', []) or [])
    ps, opt = [], []
    for k, p in props.items():
        if k in req:
            d = short(p.get('description', ''), param_len)
            ps.append(f'{k}: {type_word(p)}' + (f' ({d})' if d and d.lower() != k.lower() else ''))
        elif k not in NOISE and len(opt) < max_opt:
            t = type_word(p); opt.append(f'{k}?' + (f': {t}' if t != 'text' else ''))
    return f'- {name}({", ".join(ps + opt)}): {short(desc, desc_len)}'


CONTAINER = re.compile(r'^\s*- (table|rowgroup|row|cell|generic|list|group|region|none|presentation|separator)( \[ref=\w+\])?:?$')


def tidy(text):
    """shrinks tool output the model does not need: browser page snapshots repeat layout boxes, indents and pointer hints
    that cost thousands of tokens (and the local engine reads ~20 tokens a second). Refs like [ref=e40] are kept so the
    model can still click."""
    text = re.sub(r'### Ran Playwright code\n```\w*\n.*?```\n?', '', text, flags=re.S)
    if '[ref=' not in text:
        return text
    text = text.replace(' [cursor=pointer]', '').replace('```yaml\n', '').replace('\n```', '')
    out = []
    for line in text.split('\n'):
        st = line.strip()
        if CONTAINER.match(line) or st in ('- /url: ""', '- text: "|"', '- text: (', '- text: )'):
            continue
        m = re.match(r'^- /url: (.*)$', st)
        if m and out:
            u = m.group(1).strip('"')
            if u.startswith('http') and len(u) < 120:
                out[-1] = out[-1].rstrip(':') + ' -> ' + u
            continue
        if st.startswith('- '):
            st = st[2:].rstrip(':') if st.endswith(':') and '"' in st or re.search(r'\[ref=\w+\]:$', st) else st[2:]
        out.append(st)
    return '\n'.join(out)


SKIP_ROLES = {'navigation', 'banner', 'contentinfo', 'complementary', 'search'}
CONTROL_ROLES = {'link', 'button', 'textbox', 'searchbox', 'combobox', 'checkbox', 'radio', 'tab', 'menuitem', 'option', 'switch', 'slider'}
SNAP_LINE = re.compile(r'^(\s*)- ([a-z]+)(?: "((?:[^"\\]|\\.)*)")?((?: \[[^\]]+\])*)(?::\s*(.*))?$')


def page_view(text, cap=1800, landmarks=True):
    """turns a browser page snapshot into what a reader needs: the main part of the page as plain text, with [ref] only on
    things the model can click or type into, menus and footers left out, and a cap (~600 tokens). The local model reads
    ~20 tokens a second, so a raw snapshot (2,000-50,000 tokens) took minutes and the old cap kept mostly menus."""
    lines = text.split('\n')
    head = [l.lstrip('- ').strip() for l in lines if l.startswith(('- Page URL', '- Page Title'))]
    snap = [l for l in lines if SNAP_LINE.match(l)]
    if not snap:
        return text
    # the page's main landmark, when it has one
    start, end = 0, len(snap)
    for i, l in enumerate(snap if landmarks else []):
        m = SNAP_LINE.match(l)
        if m.group(2) == 'main':
            ind = len(m.group(1)); start = i + 1; end = len(snap)
            for j in range(i + 1, len(snap)):
                if len(SNAP_LINE.match(snap[j]).group(1)) <= ind:
                    end = j; break
            break
    out, skip_ind = [], None
    para, para_ind = None, None                          # text of a paragraph-like block, links folded into it
    BLOCKS = ('paragraph', 'listitem', 'cell', 'definition', 'blockquote', 'caption', 'term')

    def flush():
        nonlocal para, para_ind
        if para:
            t = re.sub(r'\s+([.,;:!?)])', r'\1', re.sub(r'\s+', ' ', ' '.join(para))).strip()
            if t:
                out.append(t)
        para, para_ind = None, None

    for l in snap[start:end]:
        m = SNAP_LINE.match(l); ind, role, name, attrs, val = len(m.group(1)), m.group(2), m.group(3), m.group(4) or '', (m.group(5) or '').strip()
        if skip_ind is not None:
            if ind > skip_ind:
                continue
            skip_ind = None
        if para is not None and ind <= para_ind:
            flush()
        if role in SKIP_ROLES and landmarks:
            skip_ind = ind; continue
        if para is not None and role in BLOCKS + ('row', 'rowgroup', 'table', 'list', 'article', 'region', 'heading', 'section', 'form'):
            flush()                                      # a block inside a block (table cells, nested lists): start over
        ref = re.search(r'\[ref=(\w+)\]', attrs)
        name = (name or '').replace('\\"', '"'); val = val.strip('"') if val and not val.endswith(':') else ''
        if role in ('/url', 'img'):
            continue
        if para is not None:                             # inside a paragraph: plain text, citations dropped
            word = name or val
            if word and not re.fullmatch(r'\[\d+\]|\[citation needed\]', word):
                para.append(word)
            continue
        if role in BLOCKS and not val and l.rstrip().endswith(':') and landmarks:      # search results keep every [ref]
            para, para_ind = ([name] if name else []), ind; continue
        if role in CONTROL_ROLES and ref:
            label = name or val
            if label and not re.fullmatch(r'\[\d+\]', label):
                out.append(f'[{ref.group(1)}] {role} "{label[:80]}"' + (f' = {val[:60]}' if val and name and role in ('textbox', 'combobox', 'searchbox') else ''))
        elif role == 'heading' and (name or val):
            out.append('## ' + (name or val))
        elif val:
            out.append(val)
        elif name and role in BLOCKS + ('text', 'code'):
            out.append(name)
    flush()
    dedup = []
    for x in out:
        if x and dedup and dedup[-1].endswith(':') and len(dedup[-1]) < 30 and not x.startswith(('[', '##')):
            dedup[-1] += ' ' + x                         # "Genus:" + "Zea" -> "Genus: Zea"
        elif x and (not dedup or dedup[-1] != x):
            dedup.append(x)
    body, n = [], 0
    for i, x in enumerate(dedup):
        if len(x) > cap // 2:
            x = x[:cap // 2] + ' …'
        if n + len(x) > cap:
            body.append(f'[... {len(dedup) - i} more lines on this page. To find something (or the [ref] of a link in the text), call '
                        f'browser_find with a few words.]')
            break
        body.append(x); n += len(x) + 1
    return '\n'.join(head + [''] + body)


def find_view(text, cap=2400):
    """browser_find results: each match as readable text (with the [ref] of what can be clicked), not the path of layout
    boxes above it"""

    head, _, rest = text.partition('\n\n')
    parts = [page_view(b, cap=900, landmarks=False).split('\n\n', 1)[-1] for b in rest.split('\n----\n') if b.strip()]
    return clip((head.replace('### Result\n', '') + '\n\n' + '\n---\n'.join(p for p in parts if p.strip())).strip(), cap)


def inline_snapshot(text):
    """the browser tool saves a page's snapshot to a file and returns only its link; put the page text in the result, so the
    model sees the page after opening it without another step"""
    m = re.search(r'(?:- )?\[Snapshot\]\(([^)]+\.ya?ml)\)', text)
    if not m:
        return text
    p = m.group(1)
    for cand in (p, os.path.join(os.path.expanduser('~'), p)):
        if os.path.isfile(cand):
            try:
                return text.replace(m.group(0), '\n' + open(cand, errors='replace').read(200000))
            except Exception:
                break
    return text


def coerce(schema, args):
    """the engine's tool calls carry every value as text; turn them into the types the tool's schema asks for"""
    props = (schema or {}).get('properties', {}) or {}; out = {}
    for k, v in args.items():
        t = props.get(k, {}).get('type')
        if isinstance(t, list):
            t = next((x for x in t if x != 'null'), None)
        if not isinstance(v, str) or t in (None, 'string'):
            out[k] = v; continue
        s = v.strip()
        try:
            if t == 'integer':
                out[k] = int(float(s))
            elif t == 'number':
                out[k] = float(s)
            elif t == 'boolean':
                out[k] = s.lower() in ('true', '1', 'yes')
            elif t in ('array', 'object'):
                out[k] = json.loads(s)
            else:
                out[k] = v
        except Exception:
            out[k] = [x.strip() for x in s.split(',')] if t == 'array' else v
    return out


class Registry:
    def __init__(self, workspace, log, emit=lambda e: None):
        self.builtin = Tools(workspace, log); self.builtin.web_on = lambda: self.find("web_search") is not None; self.log = log; self.emit = emit
        self.skills = Skills(); self.servers = {}; self.status = {}; self.lock = threading.RLock()
        self.cfg = {'servers': {}, 'always': [], 'tools_off': [], 'strict_on': [], 'strict_off': []}
        self.strict = False                             # Abliterated mode: see safety.py
        self.job = None; self.keep_on = False           # a long task (longjob.py), and whether a model at its step limit is told to go on
        self.trace_ok = True; self.in_task = False      # the person's history from other AI tools: only for the owner's own models (handoff.allowed), never in agent tasks
        self.out = outbound.Outbound()                  # asks before private data leaves the Mac
        self.outside = self.private = False             # strict: this chat has read outside text / the person's files
        self.limit = 2400                               # characters of tool output per call; raised for long-context models
        handoff.take_change(CONFIG)
        try:
            self.cfg.update(json.load(open(CONFIG)))
        except Exception:
            pass

    def save(self):
        os.makedirs(SUPPORT, exist_ok=True)
        cfg = json.loads(json.dumps(self.cfg)); tmp = f'{CONFIG}.{uuid.uuid4().hex}.tmp'       # its own file: two saves at once don't collide
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as fh:     # may hold tokens: owner only
            json.dump(cfg, fh, indent=1)
        os.replace(tmp, CONFIG)

    def set_strict(self, on):
        self.strict = self.builtin.strict = bool(on); self.new_chat()

    def new_chat(self, seen=False):
        self.outside = self.private = bool(seen); self.out.reset()

    def set_workspace(self, ws):
        self.builtin.workspace = ws

    # ---- MCP servers ----
    def connect_all(self, wait=True):
        ths = [threading.Thread(target=self.connect, args=(n,), daemon=True) for n, c in self.cfg['servers'].items() if c.get('enabled', True)]
        for t in ths:
            t.start()
        if wait:
            for t in ths:
                t.join(150)

    def connect(self, name):
        c = self.cfg['servers'].get(name)
        if not c:
            return
        self.disconnect(name)
        self.status[name] = {'state': 'starting'}; self.emit({'type': 'tools_changed'})
        try:
            cfg = {k: v for k, v in c.items() if k in ('command', 'args', 'env', 'cwd', 'url', 'headers')}
            if (cfg.get('headers') or {}).get('Authorization') == 'gh-cli':      # GitHub: use the GitHub CLI's sign-in, fresh
                import installer
                cfg['headers'] = {**cfg['headers'], 'Authorization': 'Bearer ' + installer.gh_token()}
            s = mcp.connect(name, browserview.attach(c, cfg))
            with self.lock:
                self.servers[name] = s
            self.status[name] = {'state': 'ready', 'tools': len(s.tools), 'server': s.info.get('name', '')}
        except Exception as e:
            self.status[name] = {'state': 'error', 'error': str(e)[:400]}
        self.emit({'type': 'tools_changed'})

    def disconnect(self, name):
        with self.lock:
            s = self.servers.pop(name, None)
        if s:
            s.close()
            if browserview.is_browser(self.cfg['servers'].get(name, {})):
                browserview.stopped()

    def close(self):
        for n in list(self.servers):
            self.disconnect(n)

    def add_server(self, name, cfg, label=None, tools_on=None, replace=False):
        """saves a server entry and connects it; tools_on: only these start switched on (keeps the prompt small)"""
        name = re.sub(r'[^\w-]+', '-', (name or 'tool').strip().lower()).strip('-') or 'tool'
        if not replace:
            base, i = name, 2
            while name in self.cfg['servers']:
                name = f'{base}-{i}'; i += 1
        entry = {k: v for k, v in cfg.items() if k in ('command', 'args', 'env', 'cwd', 'url', 'headers')}
        entry.update(enabled=True, label=label or name)
        self.cfg['servers'][name] = entry; self.save()
        self.connect(name)
        s = self.servers.get(name)
        if s and tools_on is not None:
            entry['tools_off'] = [t['name'] for t in s.tools if t['name'] not in tools_on]; self.save()
            self.emit({'type': 'tools_changed'})
        return name

    def update_env(self, name, env):
        c = self.cfg['servers'].get(name)
        if c is None:
            return
        c['env'] = {k: v for k, v in (env or {}).items() if k}; self.save()
        threading.Thread(target=self.connect, args=(name,), daemon=True).start()

    def public(self):
        """what the Tools panel shows (secrets stay here: only env names and header names go to the window)"""
        servers = []
        for n, c in self.cfg['servers'].items():
            st = self.status.get(n, {'state': 'off' if not c.get('enabled', True) else 'starting'})
            servers.append({'name': n, 'label': c.get('label', n), 'enabled': c.get('enabled', True), **st,
                            'where': c.get('url') or ' '.join([c.get('command', '')] + [str(a) for a in c.get('args', [])])[:160],
                            'env': sorted((c.get('env') or {}).keys()),
                            'panel': browserview.in_panel(c) if browserview.is_browser(c) else None})
        tools = [{k: e[k] for k in ('id', 'kind', 'server', 'name', 'on', 'always', 'readonly')} | {'desc': short(e['desc'], 140)}
                 for e in self.entries(include_off=True)]
        return {'strict': self.strict, 'servers': servers, 'tools': tools, 'skills': [{k: s[k] for k in ('name', 'description')} for s in self.skills.list()]}

    def remove_server(self, name):
        self.disconnect(name); self.cfg['servers'].pop(name, None); self.status.pop(name, None); self.save()
        self.emit({'type': 'tools_changed'})

    def open_page(self, url):
        """the person typed an address and no page is open yet: start the browser. Never called for the model."""
        with self.lock:
            s = next((v for n, v in self.servers.items() if browserview.in_panel(self.cfg['servers'].get(n, {}))), None)
        if not s:
            raise RuntimeError('Turn on the Browser tool under Tools first.')
        r = s.call('browser_navigate', {'url': url})
        if r.startswith('error') and not browserview.state()['open']:
            raise RuntimeError('The browser could not open that page. ' + r[7:200])

    def show_tab(self, tid):
        """the person chose a tab in the panel. Through the Browser tool itself, so the model is on the same tab afterwards."""
        i = next((k for k, t in enumerate(browserview.state()['list']) if t['id'] == tid), None)
        with self.lock:
            s = next((v for n, v in self.servers.items() if browserview.in_panel(self.cfg['servers'].get(n, {}))), None)
        if s and i is not None:
            s.call('browser_tabs', {'action': 'select', 'index': i})

    def set_panel(self, name, on):
        """shows this browser inside KARG, or in its own Chrome window. The browser restarts, so its open pages close."""
        c = self.cfg['servers'].get(name)
        if not c or not browserview.is_browser(c):
            return
        c['panel'] = bool(on); self.save()
        if c.get('enabled', True):
            threading.Thread(target=self.connect, args=(name,), daemon=True).start()

    def set_server_enabled(self, name, on):
        c = self.cfg['servers'].get(name)
        if not c:
            return
        c['enabled'] = bool(on); self.save()
        if on:
            threading.Thread(target=self.connect, args=(name,), daemon=True).start()
        else:
            self.disconnect(name); self.status[name] = {'state': 'off'}; self.emit({'type': 'tools_changed'})

    # ---- the tool list ----
    def entries(self, include_off=False):
        """[{id, kind, server, name, desc, schema, on, always, readonly}] in a stable order"""
        out, seen = [], set()
        for n, d, params, req in SPECS:
            out.append({'id': n, 'kind': 'builtin', 'server': None, 'name': n, 'desc': d, 'schema': schema_of(params, req),
                        'on': n not in self.cfg['tools_off'], 'readonly': n in ('list_dir', 'read_file', 'search_doc', 'web_search', 'fetch_url', 'quick')})
        if self.lazy_servers():
            out.append({'id': 'use_tools', 'kind': 'builtin', 'server': None, 'name': 'use_tools',
                        'desc': 'Show how to call the tools of a group listed under "More tools".',
                        'schema': schema_of({'group': 'group name'}, ['group']), 'on': True, 'readonly': True})
        if self.skills.list():
            out.append({'id': 'use_skill', 'kind': 'builtin', 'server': None, 'name': 'use_skill',
                        'desc': 'Load a skill\'s full instructions before doing a task it covers.',
                        'schema': schema_of({'name': 'skill name'}, ['name']), 'on': True, 'readonly': True})
        seen = {e['id'] for e in out}
        with self.lock:
            servers = list(self.servers.items())
        for sname, s in servers:
            off = set(self.cfg['servers'].get(sname, {}).get('tools_off', []))
            for t in s.tools:
                tid = t['name'] if t['name'] not in seen else f'{sname}.{t["name"]}'
                seen.add(tid)
                out.append({'id': tid, 'kind': 'mcp', 'server': sname, 'name': t['name'], 'desc': t.get('description', ''),
                            'schema': t.get('inputSchema') or {}, 'on': t['name'] not in off,
                            'readonly': bool((t.get('annotations') or {}).get('readOnlyHint'))})
        always = set(self.cfg['always'])
        for e in out:
            e['always'] = e['id'] in always and not self.strict
        if self.strict:                                 # everything is off until the person turns it on for this mode
            on = set(self.cfg['strict_on']); off = set(self.cfg['strict_off'])
            for e in out:                               # except reading the web, which is on and doesn't ask
                free = self.web_read(e) or self.history_read(e) and e['on']
                e['on'] = e['id'] in on or free and e['id'] not in off
                e['always'] = free and e['name'] != 'browser_press_key'
            lazy = self.lazy_servers()
            for e in out:
                if e['id'] == 'use_tools':
                    e['on'] = any(x['on'] and x['server'] in lazy for x in out)
        if not self.trace_ok:
            for e in out:
                if e['server'] == handoff.SERVER: e['on'] = False
        return out if include_off else [e for e in out if e['on']]

    def web_read(self, e):
        """Abliterated: a step that only searches, opens or reads the web"""
        if e['kind'] == 'builtin':
            return e['name'] in safety.WEB_READ
        return e['name'] in safety.PAGE_READ and browserview.is_browser(self.cfg['servers'].get(e['server'] or '', {}))

    def history_read(self, e):
        """looking something up in the person's own history (KARG Trace): it only reads, and nothing leaves the Mac by it"""
        return e['server'] == handoff.SERVER and e['name'] in handoff.TOOLS

    def look_back(self, text, skip=''):
        """a question about the person's own chats: what KARG found by itself (handoff.lookup), under the same limits as search_history"""
        if not self.trace_ok or self.in_task or not handoff.about(text) or not any(self.history_read(e) for e in self.entries()):
            return None
        try:
            self.servers[handoff.SERVER].call('recent_chats', {'limit': 1})      # KARG Trace takes in the newest chats first
        except Exception:
            pass
        got = handoff.lookup(text, skip)
        if got:
            self.out.after('search_history', {}, got[0], handoff.SERVER)         # so KARG asks before any of it goes to the internet
            if self.strict:
                self.private = self.outside = True; got = (safety.clean(got[0]), safety.clean(got[1]), got[2])
        return got

    def lazy_servers(self):
        """tool groups kept out of the startup prompt: the model reads ~25 tokens a second, so 12 GitHub tools cost ~2 minutes of
        launch each time the prompt changes. They are listed by name and described on request (use_tools), as a tool result."""
        with self.lock:
            servers = list(self.servers.items())
        return {n for n, sv in servers if self.cfg['servers'].get(n, {}).get('lazy', n != 'browser' and len(sv.tools) > 6)}

    def searches_itself(self):
        """may KARG search the web by itself for a message? Only while the Web search switch is on, for every model"""
        return self.find('web_search') is not None and not (self.strict and self.private)

    def find(self, tid):
        return next((e for e in self.entries() if e['id'] == tid), None)

    def fix_keys(self, tid, args):
        """match an argument's name to the tool's real one whatever its capitalisation (the engine sometimes sends URL, QUERY)."""
        if not isinstance(args, dict) or not args:
            return args
        e = self.find(tid) or next((x for x in self.entries(True) if x['id'] == tid), None)
        props = ((e or {}).get('schema') or {}).get('properties') or {}
        if not props:
            return args
        low = {k.lower(): k for k in props}
        return {(k if k in props else low.get(k.lower(), k) if isinstance(k, str) else k): v for k, v in args.items()}

    def prompt_block(self):
        """the tool list and skill list as they go into the system prompt"""
        lazy = self.lazy_servers()
        if self.strict:
            lazy &= {e['server'] for e in self.entries()}
        es = sorted(enumerate(self.entries()), key=lambda ie: (1, ie[1]['server'], ie[1]['id']) if ie[1]['server'] else (0, '', ie[0]))   # the same order every launch, whichever tool server answers first
        es = [e for _, e in es]
        lines = [compact(e['id'], e['desc'], e['schema']) for e in es if e['server'] not in lazy]
        block = 'Tools (call one at a time; arguments are text, JSON for lists and objects):\n' + '\n'.join(lines)
        more = [f'- {n} ({len([e for e in es if e["server"] == n])} tools): ' + ', '.join(e['id'] for e in es if e['server'] == n)
                for n in sorted(lazy)]
        if more:
            block += '\n\nMore tools (call use_tools with the group name first to see their arguments, then call them as usual):\n' + '\n'.join(more)
        sk = self.skills.list() if not self.strict or self.find('use_skill') else []
        if sk:
            block += '\n\nSkills (call use_skill with the name before a task that matches one):\n' + '\n'.join(
                f'- {s["name"]}: {short(s["description"], 80)}' for s in sk)
        return block

    def openai_tools(self):
        """the same tools for OpenAI-style servers, slimmed like the prompt list: full schemas for 30 tools run to ~10k
        tokens, which a small local model reads for over a minute"""
        out = []
        for e in self.entries():
            sc = e['schema'] or {}; props = sc.get('properties', {}) or {}; req = [k for k in sc.get('required', []) or [] if k in props]
            keep = {}
            for k, p in props.items():
                if k in req or (k not in NOISE and len(keep) < len(req) + 4):
                    q = {x: p[x] for x in ('type', 'enum') if x in p}
                    if p.get('type') == 'array':
                        it = p.get('items', {}) or {}
                        q['items'] = {'type': it['type']} if it.get('type') in ('string', 'number', 'integer', 'boolean') else {}
                    if 'type' not in q and 'enum' not in q:
                        q['type'] = 'string'
                    d = short(p.get('description', ''), 60)
                    if d:
                        q['description'] = d
                    keep[k] = q
            out.append({'type': 'function', 'function': {'name': e['id'], 'description': short(e['desc'], 160),
                                                         'parameters': {'type': 'object', 'properties': keep, 'required': req}}})
        return out

    def signature(self):
        """changes when the tool list in the prompt changes (a new chat is needed then)"""
        return self.prompt_block()

    # ---- permissions ----
    def needs_approval(self, tid, args):
        e = self.find(tid)
        if self.strict:
            return bool(e) and self.strict_why(e, args or {}) is not None
        if e and self.out_why(e, args):
            return True
        if not e or e['always']:
            return False
        if e['kind'] == 'builtin':
            return self.builtin.needs_approval(e['name'], args)
        return not e['readonly']

    def out_why(self, e, args):
        """ordinary models: why this step asks although reading and "Always allow" don't (outbound.py), or None"""
        if self.history_read(e):
            return None
        if e['kind'] == 'builtin' and e['name'] == 'run' and not os.path.exists(safety.SANDBOX):
            return 'KARG can\'t switch off the internet for commands on this Mac, so it asks for each one.'
        return self.out.why({**e, 'remote': bool(self.cfg['servers'].get(e['server'] or '', {}).get('url')) or e['server'] == 'google'}, args or {})

    def strict_why(self, e, args):
        """Abliterated mode: why this step asks first, or None when it may go ahead"""
        n = e['name']
        if self.history_read(e):
            return None
        if self.web_read(e):
            sends = n in safety.WEB_READ or n == 'browser_navigate' or n == 'browser_tabs' and args.get('url')
            if n == 'browser_press_key' and args.get('key') not in safety.SCROLL:
                return 'This presses a key on the page.'
            if not sends:
                return None
            if self.private:
                return 'This chat has read your files, and this step sends text to the internet.'
            f = self.out.found(outbound.flat(args), outbound.RUN_WEB)
            if f or (f := self.out.history(outbound.flat(args), True)):
                return f'This would send {f} to the internet.'
            if e['kind'] == 'mcp' and not safety.public_address(args.get('url')):
                return 'KARG can\'t confirm that this is a public website. It may be on this Mac or your own network.'
            return None
        if e['kind'] == 'mcp':
            return 'This installed tool runs outside the folder lock.'
        if n == 'run':
            return 'It can only touch your folder and has no internet.'
        if n in builtin_tools.FILE_TOOLS and self.outside:
            return 'This chat has read outside text, which can carry hidden instructions.'
        return None

    def web_ids(self):
        """Abliterated: what "Turn on" above the message box switches on: clicking and typing. Steps that run code or upload files stay off."""
        out = []
        for e in self.entries(True):
            c = self.cfg['servers'].get(e['server'] or '', {})
            if e['kind'] == 'mcp' and not self.web_read(e) and browserview.is_browser(c) and e['name'] not in c.get('tools_off', []) and \
                    not re.search(r'evaluate|run_code|upload|drop|install', e['name']):
                out.append(e['id'])
        return out

    def strict_web(self):
        """the person pressed the button above the message box. Every one of these steps still asks first."""
        if self.strict:
            self.cfg['strict_on'] = sorted(set(self.cfg['strict_on']) | set(self.web_ids())); self.save(); self.emit({'type': 'tools_changed'})

    def set_always(self, tid, on):
        a = set(self.cfg['always']); (a.add if on else a.discard)(tid); self.cfg['always'] = sorted(a); self.save()

    def set_tool_on(self, tid, on):
        e = next((x for x in self.entries(True) if x['id'] == tid), None)
        if not e:
            return
        if self.strict:
            for k, v in (('strict_on', on), ('strict_off', not on)):
                a = set(self.cfg[k]); (a.add if v else a.discard)(tid); self.cfg[k] = sorted(a)
            self.save(); self.emit({'type': 'tools_changed'}); return
        if e['kind'] == 'builtin':
            lst = self.cfg['tools_off']
        else:
            lst = self.cfg['servers'][e['server']].setdefault('tools_off', [])
        name = e['name']
        if on and name in lst:
            lst.remove(name)
        elif not on and name not in lst:
            lst.append(name)
        self.save(); self.emit({'type': 'tools_changed'})

    def preview(self, tid, args):
        e = self.find(tid)
        if e and e['kind'] == 'builtin':
            return self.builtin.preview(e['name'], args)
        return json.dumps(args, indent=1, ensure_ascii=False)[:1500]

    # ---- calling ----
    def call(self, tid, args, limit=None):
        self.builtin.undo_id = None; self.builtin.undo_note = ''; self.builtin.made = []; self.builtin.picture = None
        r = self._call(tid, args, limit)
        e = self.find(tid)
        if e:
            self.out.after(e['name'], args or {}, r, None if e['kind'] == 'builtin' else e['server'])
        if self.strict:
            at = re.search(r'Page URL: *(\S+)', r) if e and e['name'] == 'browser_navigate' else None
            if at and at.group(1) != 'about:blank' and safety.public_address(args.get('url')) and not safety.public_address(at.group(1)):
                self.servers[e['server']].call('browser_navigate', {'url': 'about:blank'})
                r = 'error: that page led to an address on this Mac or its local network, so KARG closed it'
            if tid in ('read_file', 'search_doc', 'run') or e and self.history_read(e):
                self.private = self.outside = True
            elif tid not in ('list_dir', 'use_tools') + builtin_tools.FILE_TOOLS:
                self.outside = True
            r = safety.clean(r) if r.startswith('error') or tid in ('use_tools',) + builtin_tools.FILE_TOOLS else safety.quote(r)
        return r

    def _call(self, tid, args, limit=None):
        e = self.find(tid)
        if not e:
            off = next((x for x in self.entries(True) if x['id'] == tid), None)
            if off and off['server'] == handoff.SERVER and not self.trace_ok:
                return 'error: the history from other AI tools is private, and this model runs on a server that is not the person\'s own. They can ask again with one of their own models.'
            if off and self.strict:
                return f'error: the tool {tid} is off in Abliterated mode. The person can turn it on under Tools.'
            return f'error: the tool {tid} is switched off' if off else f'error: unknown tool {tid}'
        if e['kind'] == 'builtin':
            if e['name'] == 'use_tools':
                g = (args.get('group') or '').strip()
                rows = [compact(x['id'], x['desc'], x['schema'], desc_len=100, param_len=50, max_opt=8) for x in self.entries() if x['server'] == g]
                r = '\n'.join(rows) if rows else f'error: no tool group named {g}. Groups: ' + ', '.join(sorted(self.lazy_servers()))
                if rows and g == 'github':
                    r = ('These tools only look inside GitHub (code, repositories, issues). For news, events, prices, people or any '
                         'question about the world, use web_search instead.\n') + r
                self.log('use_tools', args, r); return clip(r, max(limit or self.limit, 6000))
            if e['name'] == 'use_skill':
                r = self.skills.load(args.get('name', '')); self.log('use_skill', args, r)
                return clip(r, max(limit or self.limit, 6000))
            builtin_tools.MAX_RESULT = limit or self.limit
            return self.builtin.call(e['name'], args)
        if e['server'] == handoff.SERVER and self.in_task:
            return 'error: agent tasks cannot read the history from other AI tools. The person can ask for it in a chat.'
        s = self.servers.get(e['server'])
        if not s:
            return f'error: the {e["server"]} tools are not connected'
        if e['name'] == 'browser_navigate' and browserview.in_panel(self.cfg['servers'].get(e['server'], {})):
            browserview.show()
        try:
            r = s.call(e['name'], coerce(e['schema'], args))
        except Exception as ex:
            r = f'error: {ex}'
        self.log(tid, args, r)
        if self.history_read(e):
            return clip(handoff.brief(e['name'], args, r), limit or self.limit)
        if e['name'] == 'browser_find' and '[ref=' in r:
            return clip(find_view(r), limit or self.limit)
        if e['server'] and e['name'] in ('browser_navigate', 'browser_navigate_back', 'browser_click', 'browser_tabs',
                                         'browser_select_option', 'browser_press_key', 'browser_type', 'browser_wait_for') or \
                (e['name'] == 'browser_snapshot' and not args.get('target')):
            r2 = inline_snapshot(r)
            if r2 is not r and '[ref=' in r2 or (e['name'] == 'browser_snapshot' and '[ref=' in r):
                return clip(page_view(r2), limit or self.limit)
        return clip(tidy(inline_snapshot(r)), limit or self.limit)
