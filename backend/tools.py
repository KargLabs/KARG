"""KARG's built-in tools. Each returns a short text result, capped at MAX_RESULT characters (set from the model's context)."""
import os, re, html, json, subprocess, urllib.request, urllib.parse, difflib, contextlib
import safety
from undo import Undo

MAX_RESULT = 2400          # characters handed back to the model per tool call (~600 tokens)
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'

# Schemas shown to the model. Descriptions are kept short on purpose: they are sent with every conversation.
SPECS = [
    ('list_dir', 'List files in a folder.', {'path': 'folder, relative to the workspace (default ".")'}, []),
    ('read_file', 'Read a text file (numbered lines).', {'path': 'file path', 'start': 'first line, default 1'}, ['path']),
    ('search_doc', 'Find the parts of a long document (PDF, Word, Markdown, text) that answer a question, and read only those. '
     'Use instead of read_file for long documents', {'path': 'document path', 'query': 'what to look for'}, ['path']),
    ('write_file', 'Create or overwrite a whole file in one call, however long; never split it into parts.',
     {'path': 'file path', 'content': 'full file text', 'append': 'true adds to the end of the file instead'}, ['path', 'content']),
    ('edit_file', 'Replace one exact, unique piece of text in a file.', {'path': 'file path', 'old': 'exact text to find', 'new': 'replacement'}, ['path', 'old', 'new']),
    ('make_design', 'Make an image, graphic or website; call it first with only kind to get the form to fill in',
     {'kind': 'post, website, carousel, flyer, logo...', 'content': 'the words, in the form', 'name': 'short name', 'look': 'style or colors'}, ['kind']),
    ('run', 'Run a shell command in the workspace (zsh). The user approves it first.', {'command': 'the command'}, ['command']),
    ('quick', 'One-step answer for weather, time, math, unit conversions and quick facts. Use first for simple questions', {'q': 'the question'}, ['q']),
    ('web_search', 'Search the web and read the top pages. Returns the lines that answer the question; answer from them', {'query': 'search words'}, ['query']),
    ('fetch_url', 'Read a web page as plain text.', {'url': 'https:// address'}, ['url']),
]
PICTURE = ('make_picture', 'Paint a photo, drawing or scene from a description, with the picture model. Takes about a minute. Not for words, logos or flyers: that is make_design',
           {'prompt': 'what the picture shows: subject, place, light, style, in one full paragraph', 'shape': 'square, wide or tall', 'name': 'short file name'}, ['prompt'])
FILE_TOOLS = ('write_file', 'edit_file', 'make_design', 'make_picture')      # these change files in the workspace
NEEDS_APPROVAL = {'run'}   # writes outside the workspace also ask (see Tools.needs_approval)


def spec_json():
    out = []
    for name, desc, params, req in SPECS:
        out.append(json.dumps({'name': name, 'description': desc, 'parameters': {
            'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in params.items()}, 'required': req}},
            separators=(',', ':')))
    return '\n'.join(out)


def yes(v):
    return str(v).strip().lower() in ('true', '1', 'yes')


def clip(s, n=None):
    n = n or MAX_RESULT                                 # MAX_RESULT is raised for long-context models (see registry)
    s = s if len(s) <= n else s[:n] + f'\n[... {len(s) - n} more characters cut]'
    return s



PHOTO = re.compile(r"\b(?:photo(?:graph)?|picture|pic|painting|drawing|illustration|portrait|sketch|cartoon|render(?:ing)?)s? of\b|\b(?:photo-?)?realistic\b|\b(?:generate|make|create|draw|paint|take)\b[^.?!]{0,24}\b(?:photo(?:graph)?|painting|portrait|cartoon|illustration)s?\b|\b(?:draw|paint)(?: me)? an? ", re.I)
IMAGE_OF = re.compile(r'\bimages? of (?:an? |my |the |two |some )?(?:\w+ ){0,3}?(?:dog|cat|puppy|kitten|person|man|woman|child|people|car|house|beach|sunset|mountain|forest|city|animal|bird|horse|food|cake|flower|dragon|robot|landscape)s?\b', re.I)
OWN = re.compile(r'\b(?:my|our|this|these|attached|own) (?:\w+ )?(?:photo|picture|pic|painting|drawing|illustration)|\.(?:jpe?g|png|heic|webp)\b|\b(?:flyer|flier|poster|website|carousel|post|story|banner|thumbnail|logo|slides?|menu|invitation|business card|brand)s?\b', re.I)


def design_kind(r):
    m = re.search(r'with kind=(\w+)', r); return m[1] if m else None


def design_photo(ask, kind=''):
    """is this a request for a photo or a realistic picture, which make_design can't draw?"""
    return bool((PHOTO.search(ask) or IMAGE_OF.search(ask) or re.search(r'photo|realistic|painting|illustration', kind or '', re.I)) and not OWN.search(ask))


class Tools:
    def __init__(self, workspace, log):
        self.workspace = workspace; self.log = log
        self.online = False                             # True for one command the person just allowed; otherwise it has no internet
        self.strict = False                             # Abliterated mode (safety.py): only the workspace, commands sandboxed
        self.shared = lambda: False                     # the open chat is shared with a friend (friends.py): the same folder lock
        self.made = []; self.picture = None; self.check = []             # what the last make_design saved, and a preview of it, for the window
        self.pictures = None; self.painting = None      # the person's own picture server (pictures.py), and the picture being made there
        self.undo = Undo(); self.undo_id = None; self.undo_note = ''        # the last call's undo copy, for the window's Undo button

    @contextlib.contextmanager
    def keeping(self, path, what):
        """keeps a copy of the file first, so the person can undo the change"""
        try:
            rec = self.undo.begin_file(path, what)
        except Exception:
            rec = None; self.undo_note = 'KARG could not keep a copy of this file, so this change has no Undo.'
        try:
            yield
        finally:
            if rec:
                self.undo_id = self.undo.commit(rec)

    @property
    def locked(self): return self.strict or self.shared()

    def path(self, p):
        p = os.path.expanduser((p or '.').strip())
        p = os.path.normpath(p if os.path.isabs(p) else os.path.join(self.workspace, p))
        return safety.check_path(p, self.workspace) if self.locked else p

    def inside(self, p):
        w = os.path.realpath(self.workspace)
        return os.path.realpath(p) == w or os.path.realpath(p).startswith(w + os.sep)

    def needs_approval(self, name, args):
        if name in NEEDS_APPROVAL:
            return True
        if name in ('write_file', 'edit_file'):
            return not self.inside(self.path(args.get('path', '')))
        return False

    def preview(self, name, args):
        """what the approval card shows"""
        if name == 'run':
            return args.get('command', '')
        if name == 'edit_file':
            d = difflib.unified_diff(args.get('old', '').splitlines(), args.get('new', '').splitlines(), lineterm='', n=1)
            return '\n'.join(list(d)[2:]) or args.get('new', '')
        if name == 'make_design':
            return clip(args.get('content', '') or args.get('kind', ''), 1500)
        if name == 'make_picture':
            return clip(str(args.get('prompt', '')), 1500)
        if name == 'write_file':
            return clip(args.get('content', ''), 1500)
        return json.dumps(args)

    def call(self, name, args):
        f = getattr(self, 't_' + name, None)
        if f is None:
            return f'error: unknown tool {name}'
        try:
            r = f(**{k: v for k, v in args.items()})
        except TypeError as e:
            r = f'error: bad arguments ({e})'
        except Exception as e:
            r = f'error: {e}'
        self.log(name, args, r)
        return clip(r)

    # ---- files ----
    def t_list_dir(self, path='.'):
        p = self.path(path)
        items = sorted(os.listdir(p))
        lines = [(n + '/' if os.path.isdir(os.path.join(p, n)) else n) for n in items if not n.startswith('.')]
        return '\n'.join(lines[:200]) or '(empty folder)'

    def t_read_file(self, path, start='1'):
        p = self.path(path); s = max(int(str(start or 1)), 1)
        if os.path.splitext(p)[1].lower() in ('.pdf', '.docx'):
            return 'error: this is a document, not plain text. Use search_doc with this path and a question.'
        with open(p, 'r', errors='replace') as fh:
            lines = fh.read().splitlines()
        out, size = [], 0
        for i in range(s - 1, len(lines)):
            row = f'{i + 1}\t{lines[i]}'
            if size + len(row) > MAX_RESULT - 80:
                out.append(f'[... file continues: {len(lines)} lines in all, read again with start={i + 1}]'); break
            out.append(row); size += len(row) + 1
        return '\n'.join(out) or '(empty file)'

    def t_search_doc(self, path, query=''):
        import docs
        import fastread
        return (fastread.doc(self.path(path), query) if query else '') or docs.search(self.path(path), query, MAX_RESULT)

    def t_write_file(self, path, content, append=''):
        p = self.path(path)
        existed = os.path.exists(p); more = existed and yes(append)
        if not isinstance(content, str): content = json.dumps(content, indent=2, ensure_ascii=False)      # a .json file, given as JSON
        if more:
            with open(p, 'rb') as fh:
                fh.seek(0, 2)
                if fh.tell(): fh.seek(-1, 2); content = ('' if fh.read(1) == b'\n' or content.startswith('\n') else '\n') + content
        with self.keeping(os.path.realpath(p), 'write_file'):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'a' if more else 'w') as fh:
                fh.write(content)
        again = self.redraw(p)
        if again: return again
        return f'{"added to" if more else "overwrote" if existed else "created"} {p} ({len(content.splitlines())} lines)' + self.page_note(p)

    def t_edit_file(self, path, old, new):
        p = self.path(path)
        with open(p) as fh:
            text = fh.read()
        n = text.count(old)
        if n != 1:
            return f'error: the text to replace was found {n} times; it must appear exactly once. Read the file and copy it exactly.'
        with self.keeping(os.path.realpath(p), 'edit_file'):
            with open(p, 'w') as fh:
                fh.write(text.replace(old, new, 1))
        again = self.redraw(p, new)
        return f'edited {p}. {again}' if again else f'edited {p}' + self.page_note(p)

    page_url = staticmethod(lambda p: None)             # the address at which the browser panel shows a saved page (set by the registry)

    def page_note(self, p):
        """what the model is told after it saved a web page"""
        if not p.lower().endswith(('.html', '.htm')): return ''
        with open(p, errors='replace') as fh: text = fh.read().lower()
        if '<html' in text and '</html>' not in text: return '\nThe page is not finished: it has no </html>. Add the rest with write_file and append=true.'
        url = self.page_url(p)
        return f'\nKARG opens it for the person in the browser panel by itself when you finish, at {url} . Do not start a server or paste the code.' if url else ''

    # ---- websites and graphics (design.py) ----
    @contextlib.contextmanager
    def keeping_folder(self, folder, what):
        """like keeping, for a design's own folder"""
        new = not os.path.isdir(folder); rec = self.undo.begin_folder(folder, what)
        if rec is None: self.undo_note = 'KARG could not keep a copy of this folder, so this change has no Undo.'
        try:
            yield
        finally:
            if rec:
                rec['root_new'] = new; self.undo_id = self.undo.commit(rec) or self.undo_id

    def designer(self, keep=None):
        import design
        def path(p):
            q = self.path(p)
            if not self.inside(q) : raise ValueError('designs and their pictures stay inside this chat\'s folder')
            return q
        return design.Designer(self.workspace, path, keep or self.keeping_folder)

    def t_make_design(self, kind='', content='', name='', look='', **lines):
        ask = getattr(self, 'question', '')
        if design_photo(ask, kind) and self.pictures and self.picture_on() and getattr(self, 'told', None) != ask:
            self.told = ask
            return 'error: make_design draws only words, shapes and colors. For this request call make_picture with a prompt that describes the picture.'
        if design_photo(ask, kind) and getattr(self, 'told', None) != ask:       # once per request, so a design is still possible
            self.told = ask
            return ("error: KARG can't make photos, cartoons, illustrations or any picture of a thing, animal or person. It makes designs from words, shapes and colors, and can use the person's own photos. "
                    'Tell the person that plainly in one or two sentences and offer a post or flyer with words. Make nothing now.')
        if lines:                                        # small models give the form's lines (font, logo, phone) as arguments of their own
            flat = lambda v: ' '.join(map(str, v)) if isinstance(v, list) else str(v)
            content = '\n'.join([f'{k}: {flat(v)}' for k, v in {**({'name': name} if name and kind == 'brand' else {}), **lines}.items() if v not in (None, '') and not isinstance(v, dict)] + [content or ''])
        d = self.designer(); d.fresh, self.fresh = getattr(self, 'fresh', None), None; d.said = getattr(self, 'said', ''); d.short = getattr(self, 'short', False); d.question = ask
        was = getattr(self, 'kind', (None, None)); d.last = was[1] if was[0] == ask else None; d.of = getattr(self, 'options', ''); d.done = getattr(self, 'optioned', None)
        r = d.make(kind, content, name, look); self.short = d.asked; self.options = d.options or d.of; self.optioned = d.done
        self.kind = (ask, d.made_kind or design_kind(r) or d.last)      # a next call for the same request may leave the kind out
        self.made, self.picture, self.check = d.files, d.preview, d.check
        return r

    picture_on = staticmethod(lambda: True)              # set by the registry: is the tool switched on?

    def t_make_picture(self, prompt='', shape='', name=''):
        import pictures
        if not self.pictures: return 'error: no picture model is set up'
        prompt = ' '.join(str(prompt or '').split()); job = self.painting = pictures.Job(); folder = self.path(pictures.FOLDER)
        if len(prompt) < 3: return 'error: prompt must describe the picture'
        if not self.inside(folder): return "error: the pictures folder leads outside this chat's folder"
        shape = pictures.shape_of(shape)
        try: data, kind = pictures.draw(self.pictures, prompt[:4000], shape, job)
        except ValueError as e: return f'error: {e}. Tell the person this in one sentence.'
        if job.stopped: return 'error: stopped by the person'
        p = pictures.free_path(folder, name, prompt, kind)
        with self.keeping(p, 'make_picture'):
            os.makedirs(folder, exist_ok=True)
            with open(p, 'xb') as fh: fh.write(data)
        self.made = [p]
        return (f'Saved {pictures.FOLDER}/{os.path.basename(p)} ({shape}). The person sees the picture in the chat now. You cannot see it, so do not describe or praise how it came out. '
                'Say in one short sentence that it is ready. To change it, call make_picture again with a new prompt.')

    def redraw(self, p, fresh=None):
        """the words of a design were changed: draw it again"""
        import design
        if not design.is_content(p) or not self.inside(p): return ''
        first = self.undo_id; self.fresh = fresh; r = self.t_make_design(name=os.path.relpath(os.path.dirname(os.path.realpath(p)), os.path.realpath(self.workspace)))
        if first and self.undo_id and first != self.undo_id: self.undo_id = self.undo.join(first, self.undo_id)
        return r

    # ---- terminal ----
    def t_run(self, command):
        argv, env, tmp = safety.sandboxed(command, self.workspace) if self.locked else (['/bin/zsh', '-lc', command] if self.online else safety.offline(command), None, None)
        rec = self.undo.begin_folder(self.workspace, 'run')
        if rec is None:
            self.undo_note = 'This folder is too large to keep a copy of, so changes made by this command have no Undo.'
        try:
            r = subprocess.run(argv, cwd=self.workspace, capture_output=True, text=True, timeout=120, env=env)
        finally:
            if rec:
                self.undo_id = self.undo.commit(rec)
            if tmp:
                safety.cleanup(tmp)
        out = (r.stdout + ('\n' + r.stderr if r.stderr else '')).strip()
        if len(out) > MAX_RESULT:                       # keep the end: errors and results are usually last
            out = '[... start cut]\n' + out[-(MAX_RESULT - 40):]
        if r.returncode and not self.online and not self.locked:
            out += '\n(This ran without internet, because the person was not asked. If it needs the internet, run it again starting with ONLINE=1 and KARG will ask them.)'
        return f'exit code {r.returncode}\n{out}'.strip()

    # ---- web ----
    def t_quick(self, q):
        import quick
        return quick.answer(q, self.web_on())

    web_on = staticmethod(lambda: True)                 # is the Web search switch on? (set by the registry)
    question = ''                                       # what the person asked, set by the agent for each message

    def t_web_search(self, query):
        import fastread
        return fastread.web(query, self.question if len(self.question) < 200 else query)

    def old_web_search(self, query):
        data = urllib.parse.urlencode({'q': query}).encode()
        req = urllib.request.Request('https://lite.duckduckgo.com/lite/', data=data, headers={'User-Agent': UA})
        page = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')
        links = re.findall(r"<a[^>]*href=\"([^\"]+)\"[^>]*class='result-link'>(.*?)</a>", page, re.S)
        snips = re.findall(r"class='result-snippet'>(.*?)</td>", page, re.S)
        out = []
        for i, (u, t) in enumerate(links[:5]):                  # 5 short results: every token here is read before the next step
            s = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', snips[i]))).strip() if i < len(snips) else ''
            out.append(f'{i + 1}. {html.unescape(t).strip()}\n   {u}\n   {s[:200]}')
        return '\n'.join(out) or 'no results'

    def old_fetch_url(self, url):
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        raw = urllib.request.urlopen(req, timeout=20).read(2_000_000).decode('utf-8', 'replace')
        return html_to_text(raw)

    def t_fetch_url(self, url):
        import fastread
        if self.locked:
            safety.check_url(url if url.startswith('http') else 'https://' + url)
        return fastread.one_page(url if url.startswith('http') else 'https://' + url, self.question or url)


def html_to_text(raw):
    raw = re.sub(r'(?is)<(script|style|noscript|svg|nav|footer|header|form)\b.*?</\1>', ' ', raw)
    title = re.search(r'(?is)<title>(.*?)</title>', raw)
    raw = re.sub(r'(?i)<(br|/p|/div|/h[1-6]|/li|/tr)[^>]*>', '\n', raw)
    raw = re.sub(r'(?i)<li[^>]*>', '- ', raw)
    text = html.unescape(re.sub(r'<[^>]+>', ' ', raw))
    text = re.sub(r'[ \t\r\f\v]+', ' ', text)
    lines, seen = [], set()
    for l in text.split('\n'):
        l = re.sub(r'(\s*[-|•·]\s*){3,}', ' ', l).strip()           # menus and separators ("- - - -") cost tokens, say nothing
        if len(l) > 2 and re.search(r'[A-Za-z0-9]', l) and l not in seen:
            seen.add(l); lines.append(l)
    t = html.unescape(title.group(1).strip()) if title else ''
    body = '\n'.join(x for x in lines if x != t)
    if len(body) < 200:
        body += ('\n\n[This page has almost no readable text (it is probably built by scripts). Use the search results, '
                 'or try a different site.]')
    return ((t + '\n\n') if t else '') + body
