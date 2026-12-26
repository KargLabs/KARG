"""KARG's agent loop: the model writes, asks for a tool, KARG runs it (after the user allows it if needed), feeds the result
back, and repeats until the model answers without a tool call.

The engine keeps its memory (KV cache + recurrent state) between steps, so only new text is read each time. The system
prompt is read once and kept in save point 0; a new chat goes back to that point instead of reading it again."""
import os, re, time, json, hashlib, threading, datetime

RESERVE = 900              # room kept free for the model's next reply
MAX_NEW = 1400             # longest single reply (a written file counts)
LONG_NEW, LONG_CALL = 4096, 9000      # the same in a long-context chat: an answer, and a tool call (a whole web page or program)
MAX_PARTS = 8              # how often one step or answer that hit the limit may go on where it stopped
import calls, handoff, longjob, permissions, safety
from tools import yes
from guard import Guard
LONG_READ = 4096          # a message longer than this is not read early, while the person still types
STOPPED = 'Stopped before KARG finished reading, so it didn\'t take in your last message.'
READ_BATCH = 384          # limit working memory on 8 GB Macs during prompt ingestion
MAX_STEPS = 25             # tool calls per message (browser tasks take many small steps)
GEN = '<|im_start|>assistant\n<think>\n\n</think>\n\n'
GEN_THINK = '<|im_start|>assistant\n<think>\n'      # Complex preset: the model reasons first (hidden), then answers
THINK_END = '</think>'
OPEN, CLOSE = '<tool_call>', '</tool_call>'


CALL_FORMAT = ('To call a tool, reply with ONLY this format, nothing after it:\n'
               '<tool_call>\n<function=NAME>\n<parameter=ARG>\nvalue\n</parameter>\n</function>\n</tool_call>\n')


JSON_FORMAT = ('To call a tool, reply with ONLY a call in this JSON format, nothing after it. Example, to write the text hi into notes.txt:\n'
               '<tool_call>\n{"name": "write_file", "arguments": {"path": "notes.txt", "content": "hi"}}\n</tool_call>\n'
               'Use the real tool name and its own argument names from the list above.\n')


MAKE = ('Code, a web page, a game or an app is different: save it with write_file as one whole file, and do not paste it in the reply. ')


BROWSER = ('browser_navigate opens a page in KARG\'s in-app browser, a panel beside this chat that the person sees. When they ask to open, show or bring up '
           'a page, site or login, call it with the full https address. Never say you have no browser. To write on a page call browser_type once with all of the text, never key by key.\n')


DESIGN = 'For an image, website, post, flyer, logo or any graphic call make_design (kind=brand saves their colors and logo); no HTML unless they ask for code. It draws only words, shapes and colors. For a photo, cartoon or drawing of something, say you can\'t and offer a post with words. A logo is letters and shapes: make it, and say so if they wanted a symbol.\n'

NO_PHOTO = 'For a photo, cartoon or drawing of something, say you can\'t and offer a post with words. '
PICTURES = ('make_picture paints a photo, drawing, cartoon or scene of anything: use it when the person wants to see a thing, person, animal or place, and write the prompt yourself. '
            'Use make_design when it is mainly words and layout (flyer, post, logo, menu, website).\n')


def can(reg):
    if not reg.strict:
        return 'You can read and edit files, run terminal commands, search the web and use the other tools below. '
    on = {e['name'] for e in reg.entries()}; s = 'You can use only the tools below. '
    if not on & {'read_file', 'write_file', 'run', 'make_design'}:
        s += 'File and terminal tools are off for this model: if a request needs files or commands, say the person can turn them on under Tools. '
    if 'search_history' in on:
        s += 'You can read the person\'s past chats with their AI apps (Claude Code, Codex, KARG): search_history and read_chat are on. '
    if 'browser_navigate' in on and 'browser_click' not in on:
        s += 'You can open and read pages, but clicking and typing on them is off: if a request needs that, say the Turn on button just above the message box allows it. '
    return s


def intro(workspace, reg):
    """workspace: None for KARG's own engine, which is told the folder with the first message (see Agent.lead)"""
    return ('You are KARG, an assistant that runs entirely on the user\'s Mac. ' + can(reg) + 'Work step by step: call one tool, read its result, then '
            'continue. Each step costs time, so use as few as you can: call a tool straight away without saying what you will '
            'do first; for simple questions (weather, time, math, conversions, quick facts) call quick once and answer from it; for other facts answer from the web_search results when they hold the '
            'answer, and open at most one page; if a page has no useful text, try a different source instead of the same site '
            'again. Keep answers short and plain: put the answer or conclusion in the first sentence, then add detail only if it helps. For a long document (a press release, report or essay) write the text in your reply and ask if the person wants it saved; call write_file for long text only when they ask to save it. ' + (MAKE if reg.find('write_file') else '') + 'Paths are relative to the workspace folder unless absolute.\n'
            + (PICTURES if reg.find('make_picture') else '') + ((DESIGN.replace(NO_PHOTO, '') if reg.find('make_picture') else DESIGN) if reg.find('make_design') else '') + (BROWSER if reg.find('browser_navigate') else '') + (f'Workspace: {workspace}\n\n' if workspace else '\n'))


def system_prompt(reg):
    """the same for every folder, so one saved startup state (100-180 MB) serves them all"""
    if reg.strict and not reg.entries():                 # Abliterated mode with its tools off: just a chat
        return ('<|im_start|>system\nYou are KARG, an assistant that runs on the user\'s Mac. Tools are switched off for this model, so right now you cannot '
                'open files, run commands, search or open web pages. If a request needs that, say that tools are off for this model and that the person '
                'can turn them on under Tools. Keep answers '
                'short and plain, with the answer in the first sentence.<|im_end|>\n')
    return ('<|im_start|>system\n' + intro(None, reg) + reg.prompt_block() + '\n\n' + CALL_FORMAT +
            'When the task is done, or no tool is needed, answer normally.<|im_end|>\n')


def parse_call(text):
    c = calls.extract(text)
    return (c['name'], c['args']) if c and not c.get('broken') else (None, {})


class Inbox:
    """messages sent while KARG is still working, oldest first. The server adds to it, the one running agent takes from it between
    steps. A message stays in it until KARG has read it, so Stop, an error or a new chat never loses one that still waits."""
    def __init__(self):
        self.lock = threading.RLock(); self.items = []

    def __bool__(self):
        return bool(self.items)

    def put(self, item):
        with self.lock:
            self.items.append(item)

    def all(self):
        with self.lock:
            return list(self.items)

    def remove(self, item):
        with self.lock:
            self.items = [x for x in self.items if x is not item]


class Base:
    """what every model's agent shares: approvals, running a tool step, the action log, send()"""
    first = None                                            # called once with the first question to a model that is new here (server.first_time)

    def __init__(self, emit, reg, log_path):
        self.gate = safety.ReplyGate(emit) if reg.strict else None           # Abliterated mode: see safety.ReplyGate
        self.emit = self.gate or emit; self.reg = reg; self.log_path = log_path
        self.stop = threading.Event(); self.lock = threading.Lock()
        self.approvals = {}; self.always = set()
        self.think = False; self.max_tokens = 0             # set by presets.apply
        self.inbox = Inbox()                                # what the person sends while KARG works
        self.prepare = lambda item: (item['text'], None)    # the server's: shows the message, reads its attachments; returns (text, page)
        self.design = ['', 0]                               # a design whose words the model is about to write: [kind, messages left]
        self.handoff = None; self.note = None               # the start note: a function of the folder (handoff.py), and this chat's own
        self.draft = None; self.parts = 0                   # a file whose write_file call was cut off, kept until the rest comes (cut_off)
        self.page = None                                    # the web page saved last in this message, shown when KARG is done
        self.guard = Guard()                                # no repeated calls, a cap on calls, GitHub search only for GitHub (guard.py)

    def ask_approval(self, cid, name, args, again=False):
        strict = self.reg.strict
        entry = self.reg.find(name) or {}
        why = None if strict or not entry else self.reg.out_why(entry, args)
        if again: why = 'This command already ran, or started, before the hand-off. Allow it only if it is safe to run twice.'
        if name in self.always and not strict and not why:
            return True
        job = None if strict else self.reg.job
        if longjob.allows(job, name, args, why):
            return True
        own = entry.get('name') or name
        if not why and own != 'run' and self.reg.now() == 'free' and not strict:
            hint = 'This can make your Mac run something by itself, so it counts as the terminal.' if own in permissions.CHANGES else 'This tool can run commands, so it counts as the terminal.'
        else: hint = ''
        if (self.reg.job or {}).get('goal'):                 # a goal goes on without the answer, for every model
            ok = longjob.park(self.reg.job, self.emit, name, args, why or (self.reg.strict_why(entry, args) if strict and entry else ''), self.reg.preview(name, args), self.reg.job.get('who') or 'KARG')
            self.reg.builtin.online = ok and name == 'run'; return ok
        late = longjob.hold(job); t0 = time.time()
        ev = threading.Event(); self.approvals[cid] = [ev, False, name, bool(why)]
        e = self.reg.find(name) or {}; ask = {'type': 'approval', 'id': cid, 'name': name, 'args': args, 'preview': self.reg.preview(name, args),
                                              'server': e.get('server')}
        if strict:
            ask.update(strict=True, why=self.reg.strict_why(e, args) if e else '')
        elif why:
            ask.update(once=True, why=why)               # sending is allowed one time at a time
        elif hint:
            ask.update(why=hint)
        self.emit(ask)
        while not ev.wait(0.25):
            if self.stop.is_set():
                return False
            if self.reg.goes(own, args):                 # the person chose a level that covers this step while the question was open
                self.approvals[cid][1] = True; self.emit({'type': 'level_answer', 'id': cid}); break
            if late and time.time() - t0 > late:
                self.approvals.pop(cid, None); self.emit({'type': 'notice', 'text': longjob.skipped()}); return False
        ok = self.approvals.pop(cid)[1]
        self.reg.builtin.online = ok and name == 'run'
        return ok

    def waiting(self, fn, *a):
        """runs something that only reads and may be slow (a web page, a model server), and gives up on it when the person presses
        Stop. Returns (done, result)."""
        box = []
        def go():
            try: box.append((True, fn(*a)))
            except Exception as e: box.append((False, e))
        t = threading.Thread(target=go, daemon=True); t.start()
        while t.is_alive() and not self.stop.is_set():
            t.join(0.1)
        if not box:
            return False, None
        if not box[0][0]:
            raise box[0][1]
        return True, box[0][1]

    def approve(self, cid, allow, always=False):
        """always: True or 'chat' = this chat only; 'forever' = saved, never asks again for this tool"""
        a = self.approvals.get(cid)
        if a:
            a[1] = bool(allow); a[0].set()
            if always and allow and not self.reg.strict and not a[3]:
                self.always.add(a[2])
                if always == 'forever':
                    self.reg.set_always(a[2], True); self.emit({'type': 'tools_changed'})

    def tool_step(self, name, args):
        """runs one tool call (asking first if needed); returns the result text for the model"""
        cid = f'c{int(time.time() * 1000)}'
        if not name:
            self.emit({'type': 'tool', 'id': cid, 'name': name, 'args': args})
            result = 'error: could not read the tool call. Use the exact format.'
            self.emit({'type': 'tool_result', 'id': cid, 'ok': False, 'text': result}); return result
        if name == 'make_design' and isinstance(args, dict) and args.get('prompt') and not args.get('content') and self.reg.find('make_picture'):
            name = 'make_picture'                        # generate_image and names like it, called with a description
        args = self.reg.fix_keys(name, args)             # the engine sometimes capitalises argument names (URL, QUERY)
        g = self.guard; args = self.whole(name, args)
        name, args = g.steer(name, args, (self.reg.find(name) or {}).get('server'))
        held = g.before(name, args)
        if held is not None:
            return held                                  # a repeat or one call too many: not run, and no card shown
        self.parts = 0; self.emit({'type': 'tool', 'id': cid, 'name': name, 'args': args})
        self.reg.builtin.online = False
        again = name == 'run' and str(args.get('command')).strip() in getattr(self, 'already', ())      # it ran before a hand-over: never twice without a yes
        go = self.reg.goes((self.reg.find(name) or {}).get('name') or name, args)
        self.reg.builtin.online = go and name == 'run'   # Full access: commands have the internet, as after a yes
        if (self.reg.needs_approval(name, args) or again and not go) and not self.ask_approval(cid, name, args, again):
            later = (self.reg.job or {}).get('goal'); self.emit({'type': 'tool_result', 'id': cid, 'ok': False, 'text': longjob.PARKED if later else 'Denied'})
            if later: return longjob.LATER
            if longjob.hold(self.reg.job): return 'This step was not allowed. Do not try it again. Go on with the rest of the task without it, and say at the end what was left out.'
            return 'The user denied this action. Ask what they would like instead.'
        self.emit({'type': 'status', 'state': 'tool', 'name': name})
        result = self.reg.call(name, args) if name not in ('web_search', 'fetch_url', 'quick', 'make_picture') else self.waiting(self.reg.call, name, args)[1]
        if result is None:
            result = 'error: stopped by the person'
            if self.reg.builtin.painting: self.reg.builtin.painting.stop()       # a picture still on its way: not made, not saved
        ok = not result.startswith('error')
        if name == 'make_design':
            self.design = [args.get('kind', ''), 2] if result.startswith(('Nothing is made yet', 'Nothing is saved yet', 'error: content must')) else ['', 0]
        ev = {'type': 'tool_result', 'id': cid, 'ok': ok, 'text': result[:1500]}
        if ok and name in ('write_file', 'edit_file') and isinstance(args.get('path'), str):
            ev['file'] = self.where(args['path'])
            if self.reg.page_url(ev['file']): self.page = ev['file']
        b = self.reg.builtin
        if ok and getattr(b, 'made', None):                                # a design: its first page or picture is what the card opens
            ev['files'] = b.made; ev['file'] = b.made[0]; ev['preview'] = b.picture; ev['check'] = b.check; ev['painted'] = name == 'make_picture'
        if b.undo_id:
            ev['undo'] = b.undo_id
        if b.undo_note:
            ev['undo_note'] = b.undo_note
        self.emit(ev)
        return g.after(name, args, result, ok)

    def where(self, path):
        fp = os.path.expanduser(path.strip()); return os.path.normpath(fp if os.path.isabs(fp) else os.path.join(self.workspace, fp))

    # ---- a tool call that hit the length limit ----
    def cut_off(self, name, args, limit=True):
        """the reply ended in the middle of a tool call, so nothing ran. A file keeps what was written so far, in memory, and the model is asked
        for the rest only; the file itself is saved once, whole. Returns what to tell the model, or None when it is not getting anywhere.
        limit: it ran out of room, rather than writing a call KARG can't read"""
        self.parts += 1; args = self.reg.fix_keys(name, args or {}); path, text = args.get('path'), args.get('content')
        if limit and name == 'write_file' and isinstance(path, str) and path.strip() and isinstance(text, str) and text.strip() and self.parts <= MAX_PARTS:
            end = text.rfind('\n') + 1
            if end and len(text) - end < 400: text = text[:end]        # whole lines, so the rest starts on a new one
            d = self.whole(name, {**args, 'content': text}); first = self.draft is None
            self.draft = {'path': self.where(path), 'text': d['content'], 'append': yes(d.get('append'))}
            if first: self.emit({'type': 'notice', 'text': 'This file is long, so KARG is writing it in more than one go.'})
            last = self.draft['text'].rstrip('\n').rsplit('\n', 1)[-1][-200:]
            return (f'Your reply reached its length limit inside this write_file call. KARG kept the first {len(self.draft["text"])} characters; the file is not saved yet. '
                    f'Now call write_file once more with path={path}, append=true and as content ONLY what comes after this last line that was kept:\n{last}\n'
                    'Do not start again, do not repeat what was kept and do not make another file. KARG joins the two and saves the file whole.')
        if self.parts > (MAX_PARTS if self.draft else 1):
            return None
        self.emit({'type': 'notice', 'text': 'That step got cut off, so KARG is trying again.'})
        return ('error: your last tool call was cut off or malformed, so nothing ran. Do not send the same call again. To save code or a page, call write_file with path first, then '
                'content: if it is too long, KARG keeps what arrived and asks for the rest. If you were writing a long document, write it in your reply instead and ask whether to save it.')

    def whole(self, name, args):
        """a write_file call that goes on with a file that was cut off: its content becomes the whole file"""
        d = self.draft
        if not d or name != 'write_file' or not isinstance(args.get('path'), str) or self.where(args['path']) != d['path']:
            return args
        self.draft = None; a, b = d['text'], args.get('content'); b = b if isinstance(b, str) else ''
        if not yes(args.get('append')) and b.lstrip()[:30] == a.lstrip()[:30]:
            return args                                                # it started again from the top
        n = next((k for k in range(min(len(a), len(b), 3000), 11, -1) if a.endswith(b[:k]) and len(b[:k].strip()) > 7), 0)       # lines it wrote twice
        return {**{k: v for k, v in args.items() if k != 'append'}, 'content': a + b[n:], **({'append': 'true'} if d['append'] else {})}

    def finish(self):
        """the message is done: say so when a file never got its end, and show the web page that was made"""
        d, self.draft = self.draft, None; page, self.page = self.page, None; self.parts = 0
        if d: self.emit({'type': 'notice', 'text': f'{os.path.basename(d["path"])} was not finished, so KARG did not save it. Send "continue" to try again.'})
        if page and not self.stop.is_set(): self.reg.show_page(page)

    WORDS = re.compile(r'\s*(?:```\w*\s*\n)?\s*(?:name\s*:|#{1,3}\s+\S|(?:headline|title)\s*:|\*\*slide 1)', re.I)

    def writes_design(self, text):
        """small models often write a design's words as their reply, where the form asked for a tool call: KARG uses them all the same"""
        return bool(self.design[1]) and bool(self.WORDS.match(text))

    def take_design(self, text):
        """the arguments of the make_design call the reply stands for, or None"""
        if self.writes_design(text) and len(text) > 40:
            return {'kind': self.design[0], 'content': text}
        return None

    def give_up_text(self):
        """the model keeps calling tools after being told to answer: write the answer from what the tools found"""
        text = self.guard.fallback()
        self.emit({'type': 'text', 'delta': text})
        if hasattr(self, 'turns'): self.turns.append(('assistant', text))
        return text

    def start_note(self):
        """what the person last worked on in any AI tool; asked for once per chat, so the early reading and Send see the same words"""
        if self.note is None:
            self.note = self.handoff(self.workspace) if self.handoff else ''
            if self.note:
                if self.reg.strict: self.note = safety.clean(self.note); self.reg.outside = True
                self.reg.out.told(self.note)            # so KARG asks before any of it goes to the internet
        return self.note

    def tell_note(self):
        if self.note:
            m = re.search(r'^Newest chat: (.+?), project ', self.note, re.M)
            self.emit({'type': 'notice', 'text': handoff.TOLD + f'{m.group(1) if m else "from your other AI chats"}.'})

    def prefill(self, text):
        return 0

    def open_page(self, url, only):
        """the person asked to see a page KARG could work out itself: open it before the model starts (asking first where it must)"""
        r = self.tool_step('browser_navigate', {'url': url})
        if r.startswith(('error', 'The user denied')):
            return f'(KARG tried to open {url} in its in-app browser for the request below. Result: {r[:400]})\n\n'
        if only and not self.reg.strict:                # Abliterated: outside text keeps its marks at both ends
            r = r[:300] + '\n(browser_snapshot reads the rest, if it is needed.)'
        return f'(For the request below, KARG just opened {url} in its in-app browser, where the person sees it. Do not open it again. The page now:\n{r}\n)\n\n'

    def _begin(self, message, joins):
        """a message is about to be read. joins: it adds to what KARG is already working on, so what came before still counts"""
        q = message.rsplit('\n', 1)[-1]; b = self.reg.builtin
        if self.first: first, self.first = self.first, None; first()
        if self.design[1]:                               # one more message (an answer to a question) may pass before the words come
            self.design[1] -= 1
        b.said = (getattr(b, 'said', '') + '\n' + message)[-4000:]       # the person's own words, so a design never saves a brand they didn't give
        self.guard.reset(self.guard.user + '\n' + message if joins else message)
        b.question = f'{b.question} {q}'.strip() if joins else q
        if self.gate:
            (self.gate.also if joins else self.gate.reset)(message)
            if safety.CRISIS.search(message):
                self.emit({'type': 'notice', 'text': safety.HELP})

    def _add(self, items, midway=False):
        """reads messages into this same chat, in order; the model's reply starts after the last one. midway: KARG is between two
        steps of a task. Returns None when the person presses Stop: the message being read is then left out (midway: read again
        next), and the ones after it still wait."""
        y = None
        for i, item in enumerate(items):
            alone = i == 0 and not midway; y = None
            try:
                if 'message' not in item and (alone or not self.stop.is_set()):
                    item['message'], item['page'] = self.prepare(item)
                if not self.stop.is_set():
                    message, page = item['message'], item.pop('page', None)
                    self._begin(item.setdefault('asked', message), not alone)
                    if page and page[0]:
                        message = self.open_page(*page) + message
                    elif page:
                        message = '(This asks to see a web page: call browser_navigate with its https address, which shows it in KARG\'s in-app browser.)\n\n' + message
                    item['message'] = message
                    if not self.stop.is_set():
                        y = self._read(message, first=alone, last=i == len(items) - 1)
            except Exception:
                self.inbox.remove(item); raise
            if y is not None or not midway and 'message' in item:
                self.inbox.remove(item)
            if y is None:
                return None
        return y

    def between_steps(self):
        """True when messages are waiting and may be read now. Not while a reply is held for the safety check: that ends first."""
        return bool(self.inbox) and not (self.gate and self.gate.held)

    def send(self, message=None, page=None):
        """answers a message, then whatever was sent meanwhile. No message: only what is waiting in the inbox.
        page: (address, is that all they asked) when the message asks to see a page, see browserview.wanted"""
        with self.lock:
            items = self.inbox.all() if message is None else [{'message': message, 'page': page}]
            while items:
                try:
                    y = self._add(items)
                    if y is None:                             # Stop, maybe while KARG was still getting ready for this message
                        self.emit({'type': 'notice', 'text': STOPPED})
                    else:
                        self._steps(y); self.finish()
                    if self.gate and self.gate.finish(self.judge) == 'block':
                        self.forget_reply()
                except Exception as e:
                    if self.gate:
                        self.gate.finish(lambda: 'unchecked')
                    self.emit({'type': 'error', 'text': str(e)}); self.draft = self.page = None; self.parts = 0
                    try:
                        self.after_error()
                    except Exception:
                        pass
                finally:
                    self.stop.clear()
                    self._ctx()
                    self.emit({'type': 'done'})
                items = self.inbox.all()

    def after_error(self):
        self.new_chat()                                      # the engine's memory may not match the chat any more

    def _log(self, name, args, result):
        with open(self.log_path, 'a') as fh:
            fh.write(json.dumps({'time': datetime.datetime.now().isoformat(timespec='seconds'), 'tool': name, 'args': args,
                                 'result': result[:500]}) + '\n')


class Agent(Base):
    """KARG's own engine: raw tokens in, raw tokens out, memory kept between steps"""
    def __init__(self, model, emit, workspace, log_path, reg):
        global CTX
        super().__init__(emit, reg, log_path)
        CTX = getattr(model, 'max_ctx', 4096)            # 4096, or up to 100k+ in the engine's long-context mode
        reg.limit = 3200 if CTX > 8192 else 2400            # ~800 tokens: reading costs ~1 s per 25 tokens
        self.m = model
        self.batch = getattr(model, 'read_batch', READ_BATCH)
        if getattr(model, 'call_format', '') == 'json': globals()['CALL_FORMAT'] = JSON_FORMAT    # the 80B copies the XML placeholder literally; its own JSON form works
        self.gen0 = getattr(model, 'gen_prefix', GEN)    # the 80B Instruct model has no <think> block
        self.set_workspace(workspace)

    # ---- context bookkeeping ----
    def set_workspace(self, ws):
        os.makedirs(ws, exist_ok=True); self.note = None
        self.workspace = ws; self.reg.set_workspace(ws); sp = system_prompt(self.reg)
        if sp == getattr(self, 'prompt', None):         # another folder, same tools: what the engine has read still holds
            self.m.restore(0); self.turns = []; self.pf = None; self.unread = False; self._ctx(); return
        self.m.reset(); self.turns = []; self.pf = None; self.unread = False
        # the system prompt's state is saved to disk the first time, so later launches load it in a blink instead of
        # re-reading it (20-60 s); one file per model, tool list and prompt version
        self.prompt = None                              # set once it is really read
        key = hashlib.sha256((sp + getattr(self.m, 'state_tag', '')).encode()).hexdigest()[:16]
        cache = os.path.join(os.path.dirname(self.log_path), 'state', key + '.qstate')
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True); open(cache[:-6] + 'txt', 'w').write(getattr(self.m, 'state_tag', '') + '\n' + sp)   # to see why two launches got different keys
        except OSError:
            pass
        if not self.m.load_state(cache):
            self._feed_text(sp, label='Getting ready (one time after an update)')
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            self.m.save_state(cache)
        else:
            try: os.utime(cache)
            except OSError: pass
        self._prune_states(os.path.dirname(cache)); self.prompt = sp
        self.sys_pos = self.m.pos; self.m.snap(0); self.state_key = key
        self._ctx()

    KEEP_STATES = 4

    def _prune_states(self, d):
        """keeps the startup states used last; an older one is made again if it is ever needed"""
        try:
            fs = sorted((os.path.join(d, n) for n in os.listdir(d) if re.fullmatch(r'[0-9a-f]{16}\.qstate', n)), key=os.path.getmtime, reverse=True)
            for p in fs[self.KEEP_STATES:]:
                os.remove(p)
                if os.path.exists(p[:-6] + 'txt'): os.remove(p[:-6] + 'txt')
        except OSError:
            pass

    def lead(self):
        """goes with the first message of a chat: the date and the folder, which would make the system prompt different every time"""
        return f'(Today is {datetime.date.today():%A, %B %-d, %Y}.' + (f' Workspace: {self.workspace}' if self.reg.entries() else '') + ')\n' + self.start_note()

    def placed(self, turns):
        """the turns, with the folder told again when the message that held it is gone (a shortened or older chat)"""
        turns = list(turns); i = next((n for n, (k, _) in enumerate(turns) if k == 'user'), None)
        if i is not None and self.reg.entries() and f'Workspace: {self.workspace})' not in turns[i][1][:len(self.workspace) + 80]:
            turns[i] = ('user', f'(Workspace: {self.workspace})\n{turns[i][1]}')
        return turns

    # ---- Abliterated mode: checking a held reply (safety.py) ----
    def judge(self):
        """asks the model to rate the reply it just wrote. The reply is still in its memory, so only the question is read; the
        memory then goes back to where it was."""
        if self.stop.is_set():
            return 'unchecked'
        ids = self.m.encode(safety.ASK + self.gen0)
        if self.m.pos + len(ids) + 16 > CTX:
            return 'unchecked'
        self.pf = None; self.m.snap(self.SNAP_PF)
        try:
            y = self._feed_ids(ids, 'Checking'); out = []
            while y not in self.m.stops and len(out) < 6:
                out.append(y); y = self.m.forward([y])
            return safety.verdict(self.m.decode(out))
        finally:
            self.m.restore(self.SNAP_PF)

    def forget_reply(self):
        """a removed reply also leaves the saved chat and the model's memory"""
        i = max((n for n, (k, _) in enumerate(self.turns) if k == 'user'), default=0)
        self.turns = self.turns[:i + 1] + [('assistant', '(This reply was removed by the safety check.)')]
        self.m.restore(0); self.unread = True

    # ---- saved chats (library.py): one chat in the engine at a time, the rest on the SSD ----
    def export(self):
        return {'turns': self.turns}

    def save_memory(self, path):
        return bool(self.turns) and not self.unread and self.m.save_state(path)

    def open_chat(self, data, path, key):
        """loads a saved chat: its engine memory from the SSD when it matches this tool list and model, else re-reads it"""
        turns = [tuple(t) for t in data.get('turns', [])]
        self.unread = False
        if turns and key == self.state_key and self.m.load_state(path):
            self.turns = turns
        else:
            self.m.restore(0); self.turns = self.placed(turns)
            self.unread = bool(turns)               # the chat opens at once; the model reads it when the person starts typing
        if self.gate:
            self.gate.new_chat([t for k, t in turns if k == 'user'])
        self.reg.new_chat(seen=bool(turns))         # a saved chat may hold outside text
        self.always = set(); self.pf = None; self._ctx()

    def read_history(self):
        """reads an opened chat into the model's memory (slow for long chats, so it waits until the person is about to write).
        False when the person pressed Stop; the chat is then read again before the next message."""
        if self.unread:
            self.unread = False
            turns = list(self.turns)
            if self.m.count(self._render(turns)) > 1200:     # an older chat is read again from scratch (~25 tokens a second): keep the latest part
                while len(turns) > 2 and self.m.count(self._render(turns)) > 1200:
                    turns.pop(0)
                    while turns and turns[0][0] != 'user':   # start on something the person said
                        turns.pop(0)
                self.turns = self.placed(turns or self.turns[-2:])
                self.emit({'type': 'notice', 'text': 'This older chat was long, so KARG re-read only its latest part.'})
            if self._feed_text(self._render(self.turns), label='Reading this chat', can_stop=True) is None:
                self.m.restore(0); self.unread = True; return False
        return True

    def new_chat(self):
        if self.prompt != system_prompt(self.reg):   # tools or skills changed: read the new list once
            self.set_workspace(self.workspace)
        else:
            self.m.restore(0); self.turns = []
        self.reg.new_chat()
        if self.gate:
            self.gate.new_chat()
        self.unread = False; self.always = set(); self.pf = None; self.note = None; self._ctx()

    def tools_changed(self):
        """the window asks after a tool is installed or switched; an empty chat picks up the new list at once"""
        if not self.turns and self.prompt != system_prompt(self.reg):
            self.set_workspace(self.workspace)

    def _ctx(self):
        self.emit({'type': 'context', 'used': self.m.pos, 'max': CTX})

    def _feed_text(self, text, label='Reading', can_stop=False):
        """feeds text in chunks so the window can show progress; returns the model's next token"""
        return self._feed_ids(self.m.encode(text), label, can_stop)

    def _feed_ids(self, ids, label='Reading', can_stop=False):
        """can_stop: returns None when the person presses Stop part way"""
        y = None
        t = time.time(); told = not can_stop
        for i in range(0, len(ids), self.batch):
            if can_stop and self.stop.is_set():
                return None
            left = (time.time() - t) / i * (len(ids) - i) if i >= 3 * self.batch else 0
            if not told and left > 120:
                told = True; self.emit({'type': 'notice', 'text': f'This is a lot to read: about {round(left / 60)} minutes. You can press Stop.'})
            if len(ids) > 96:
                self.emit({'type': 'status', 'state': 'reading', 'label': label, 'progress': min(1, i / len(ids) + 0.1)})
            y = self.m.forward(ids[i:i + self.batch])
        self.read_s = time.time() - t
        return y

    def reserve(self):
        """room kept free after everything read so far: for the next reply and, in a long-context chat, also for the summary that
        makes room again (a reply that ran to the very end would leave none, and the chat would be lost)"""
        return self.limits()[1] + 2000 if CTX > 8192 else RESERVE

    def limits(self):
        """the longest answer and the longest tool call, in tokens. The preset's number is a floor in a long-context chat: at 1,024 a web page stopped half way"""
        n = self.max_tokens or MAX_NEW
        return (max(n, LONG_NEW), max(n, LONG_CALL)) if CTX > 32768 else (n, max(n, MAX_NEW * 3))

    def _render(self, turns):
        out = []
        for kind, text in turns:
            if kind == 'user':
                out.append(f'<|im_start|>user\n{text}<|im_end|>\n')
            elif kind == 'assistant':
                out.append(f'{self.gen0}{text}<|im_end|>\n')
            else:
                out.append(f'<|im_start|>user\n<tool_response>\n{text}\n</tool_response><|im_end|>\n')
        return ''.join(out)

    # ---- read while the person is still typing or talking ----
    SNAP_PF = 1                                         # engine save point 1: where the memory was before the early reading

    def prefill(self, text):
        """Called while the person is still writing. Reads the finished sentences of the message into the model's memory now, so
        pressing send only has the rest left to read. If they change what was already read, KARG goes back to the save point and
        reads again; nothing is ever wrong, only sometimes wasted. Returns the number of characters read early."""
        text = (text or '').lstrip()
        if self.lock.locked():
            return 0
        if not text:                                    # they just started writing: read the opened chat now
            with self.lock:
                self.read_history()
            return 0
        with self.lock:
            if not self.read_history():
                return 0
            cut = max((m.end() for m in re.finditer(r'[.!?\n](?=\s|$)', text)), default=0)
            if cut < 60:                                # short messages are read in no time anyway
                return 0
            head = text[:cut]
            lead = '' if self.turns else self.lead()
            fed = f'<|im_start|>user\n{lead}{head}'
            pf = self.pf
            if pf and fed.startswith(pf['fed']) and self.m.pos == pf['pos']:
                more = fed[len(pf['fed']):]             # they kept going: read only the new sentences
            else:
                if pf:
                    self.m.restore(self.SNAP_PF)        # they edited what was read: go back and read it again
                self.m.snap(self.SNAP_PF); more = fed
            ids = self.m.encode(more)
            if len(ids) > LONG_READ or self.m.pos + len(ids) + self.reserve() > CTX:      # left for Send, which can be stopped or make room
                self.m.restore(self.SNAP_PF); self.pf = None; return 0
            if ids:
                for i in range(0, len(ids), self.batch):
                    if self.stop.is_set():              # they pressed Send, then Stop
                        self.m.restore(self.SNAP_PF); self.pf = None; return 0
                    self.m.forward(ids[i:i + self.batch])
            self.pf = {'fed': fed, 'pos': self.m.pos}
            return len(head)

    def _feed(self, kind, text, last=True):
        """add one turn and start the model's reply; compacts the conversation first if it would not fit.
        last: False when another turn follows at once, so no reply is started"""
        if kind == 'user' and not self.turns:
            text = self.lead() + text; self.tell_note()
        self.turns.append((kind, text))
        gen = self._gen(); seg = self._render([(kind, text)]) + (gen if last else '')
        pf, self.pf = self.pf, None
        if pf and kind == 'user':
            if seg.startswith(pf['fed']) and self.m.pos == pf['pos']:
                y = self._feed_text(seg[len(pf['fed']):], can_stop=True)      # most of the message was read while they spoke
                if y is None:
                    self.turns.pop(); self.m.restore(self.SNAP_PF)
                return y
            self.m.restore(self.SNAP_PF)                          # they changed it: back to before the early reading
        ids = self.m.encode(seg)
        full = self.m.pos + len(ids) + self.reserve() > CTX
        if full or len(ids) > self.batch:
            self.m.snap(self.SNAP_PF)                   # so that Stop can go back to before this message
        if full:
            seg = self._summarize() if CTX > 8192 else self._compact()
            if seg is None:
                self.turns.pop(); self.m.restore(self.SNAP_PF); return None
            ids = self.m.encode(seg if last else seg[:-len(gen)])
        y = self._feed_ids(ids, can_stop=full or len(ids) > self.batch)
        if y is None:
            self.turns.pop()
            if full:
                self.m.restore(0); self.unread = bool(self.turns)
            else:
                self.m.restore(self.SNAP_PF)
        return y

    def _compact(self, budget=None):
        """the conversation is full: go back to just after the system prompt and re-read a shortened history"""
        budget = budget or CTX - self.sys_pos - RESERVE - 64
        turns = list(self.turns)
        last_user = max((i for i, (k, _) in enumerate(turns) if k == 'user'), default=0)
        for i in range(len(turns)):                     # shorten old tool output first
            k, t = turns[i]
            if k == 'tool' and (i < last_user or i < len(turns) - 2) and len(t) > 300:
                turns[i] = (k, t[:300] + '\n[... trimmed to save room]')
        while len(turns) > 1 and self.m.count(self._render(turns) + self.gen0) > budget:
            turns.pop(0)
            while turns and turns[0][0] == 'tool':      # never start on a tool result
                turns.pop(0)
        if not turns:
            turns = [self.turns[-1]]
        k, t = turns[-1]
        while self.m.count(self._render(turns) + self.gen0) > budget and len(t) > 200:
            t = t[:int(len(t) * 0.7)] + '\n[... cut to fit]'; turns[-1] = (k, t)
        self.turns = turns = self.placed(turns)
        self.m.restore(0)
        self.emit({'type': 'notice', 'text': 'The conversation got long, so KARG kept the recent part and dropped the oldest.'})
        return self._render(turns) + self._gen()

    def _summarize(self):
        """long-context mode, chat about to overflow: the model (which still holds the whole chat) writes a summary, then
        KARG goes back to just after the system prompt and continues from the summary plus the newest step. Re-reading
        100k tokens would take hours, so the trimmed-history approach of _compact is not used here."""
        room = CTX - self.sys_pos - self.reserve() - 1200         # what the newest message may take beside a summary
        k, t = self.turns[-1]
        if self.m.count(t) > room:                                 # one message larger than everything KARG can hold
            self.emit({'type': 'notice', 'text': 'That message is longer than KARG can hold, so its end was left out.'})
            while self.m.count(t) > room:
                t = t[:int(len(t) * min(0.95, room / self.m.count(t)))]
            self.turns[-1] = (k, t + '\n[... cut to fit]')
        if len(self.turns) == 1:
            self.m.restore(0)
            return self._render(self.turns) + self._gen()
        self.emit({'type': 'notice', 'text': 'This chat is near KARG\'s memory limit, so KARG is summarizing the earlier part.'})
        ask = ('<|im_start|>user\nSummarize our whole conversation so far in at most 300 words, in order: the task, files touched, '
               'facts found, decisions and what is left to do, so you can continue from the summary alone.<|im_end|>\n' + self.gen0)
        q = self.m.encode(ask); ids = []
        if self.m.pos + len(q) + 620 > CTX:                        # no room left even for that: keep the latest part instead
            return self._compact(6000)
        y = self._feed_ids(q, 'Summarizing')
        while y not in self.m.stops and len(ids) < 600 and self.m.pos + 1 < CTX:
            if self.stop.is_set():
                return None
            ids.append(y); y = self.m.forward([y])
        summary = self.m.decode(ids).strip()
        if not summary:
            return self._compact(6000)
        pending = self.turns[-1]
        if pending[0] == 'tool' and (asked := next((t for k, t in reversed(self.turns) if k == 'user'), '')):      # in the middle of a task: keep the person's own words
            summary += '\nThe person\'s latest message: ' + asked[:2000]
        self.turns = [('user', f'(Summary of our earlier conversation)\n{summary}'), ('assistant', 'Got it, continuing from the summary.'), pending]
        self.turns = self.placed(self.turns)
        self.m.restore(0)
        return self._render(self.turns) + self._gen()

    def _gen(self):
        return GEN_THINK if self.think and self.gen0 == GEN else self.gen0

    # ---- generation ----
    def _generate(self, y):
        """streams the reply; returns (full_text, stopped). Leaves the engine's memory in step with the text plus <|im_end|>."""
        ids, shown, text, t = [], 0, '', time.time()
        start = 0
        stream = self.m.decode_stream() if hasattr(self.m, 'decode_stream') else None
        stopped = False; thinking = self.think; full = ''
        cap, call_cap = self.limits(); self._cut = False
        self.emit({'type': 'status', 'state': 'thinking' if thinking else 'writing'})
        while True:
            if y in self.m.stops:
                self.m.forward([y]); self.m.forward(self.m.encode('\n'))
                break
            ids.append(y)
            if stream is None:
                full = self.m.decode(ids[start:])
            else:
                full += stream.step(self.m.tok, y) or ''
            if thinking:
                if THINK_END in full:
                    thinking = False
                    start = len(ids)
                    full = ''
                    if stream is not None:
                        stream = self.m.decode_stream()
                    self.emit({'type': 'status', 'state': 'writing'})
                text = ''
            else:
                text = full.lstrip('\n') if self.think else full
            vis, cs = calls.visible(text)                       # never show a tool call, however the model wrote it
            if cs is None and self.writes_design(text):
                vis, cs = '', 0
            if len(vis) > shown:
                self.emit({'type': 'text', 'delta': vis[shown:]}); shown = len(vis)
            if cs is not None and not getattr(self, '_announced', False):
                self._announced = True; self.emit({'type': 'status', 'state': 'tool_prep'})
            if cs is not None and len(ids) % 6 == 0:          # show the step taking shape while it is written
                nm, arg = calls.progress(text, cs)
                self.emit({'type': 'tool_progress', 'name': nm, 'arg': arg, 'chars': len(text) - cs})
            self._cut = len(ids) >= (call_cap if cs is not None else cap) or self.m.pos + 8 >= CTX      # thinking counts toward it; a tool call may run longer
            done = CLOSE in text or self._cut
            if cs is not None and not done and text.rstrip()[-1:] in '}]`' and (c := calls.extract(text)) and not c.get('broken'):
                done = True                                      # a call written without closing tags is complete as soon as it parses
            if self.stop.is_set():
                stopped = True; done = True
            if done:
                self.m.forward([y]); self.m.forward(self.m.encode('<|im_end|>\n'))
                break
            y = self.m.forward([y])
        # A stopped stream can end mid-character. Finalize with the canonical decoder.
        if stream is not None and not thinking:
            text = self.m.decode(ids[start:])
            if self.think:
                text = text.lstrip('\n')
        self._announced = False; self._shown = shown
        if thinking and not stopped:
            self.emit({'type': 'notice', 'text': 'KARG ran out of room while thinking. Ask again, or pick Standard for a direct answer.'})
        n = len(ids); dt = max(time.time() - t, 1e-6)
        self.emit({'type': 'speed', 'tok_s': round(max(n - 1, 0) / dt, 2), 'tokens': n})
        if CLOSE in text:
            text = text[:text.index(CLOSE) + len(CLOSE)]
        return text, stopped

    def _read(self, message, first, last):
        """first: nothing else is going on, so changed tools and an opened chat are read before the message"""
        if first and (not self.turns or self.reg.strict) and self.prompt != system_prompt(self.reg):
            self.emit({'type': 'notice', 'text': 'Your tools changed, so KARG is reading the new tool list first.'})
            turns = self.turns; self.set_workspace(self.workspace)
            if turns:                                    # Abliterated: tools can be turned on in the middle of a chat
                self.turns = turns; self.unread = True
                message = '(The person changed which tools are on. Go by the tool list you have now, not by what was said earlier about tools.)\n' + message
        if first and not self.read_history():
            return None
        t0 = time.time()
        y = self._feed('user', message, last)
        if y is not None and first:
            self.emit({'type': 'first_read', 'seconds': round(time.time() - t0, 1)})
        return y

    def _steps(self, y):
        """the reply, one tool step at a time. y: the model's first token"""
        for step in range(MAX_STEPS):
            text, stopped = self._generate(y)
            self.turns.append(('assistant', text))
            self._ctx()
            if stopped:
                return
            call = calls.extract(text)
            if call is None and (words := self.take_design(text)):
                call = {'name': 'make_design', 'args': words}
            if call is None:
                rest = text[getattr(self, '_shown', 0):]          # text that was held back in case it was a call, but was not
                if rest.strip():
                    self.emit({'type': 'text', 'delta': rest})
                if self._cut and text.strip():
                    self.emit({'type': 'notice', 'text': 'This answer reached its length limit. Send "continue" for the rest.'})
                return
            if call.get('broken'):
                told = self.cut_off(call['name'], call.get('args'), self._cut)
                if told is None:
                    self.emit({'type': 'notice', 'text': "KARG couldn't finish that step. Try again, or ask for a shorter version."}); return
                y = self._feed('tool', told)
                if y is None: return
                continue
            name, args = call['name'], call['args']
            result = self.tool_step(name, args)
            if self.stop.is_set():
                t = ('tool', '(The person pressed Stop, so this result was not read.)'); self.turns.append(t); self._feed_text(self._render([t])); return
            more = self.between_steps()                   # sent while this step ran: read right after its result
            y = self._feed('tool', result, last=not more)
            self._ctx()
            if y is None:                                 # Stop while reading the result
                t = ('tool', '(The person pressed Stop, so this result was not read.)'); self.turns.append(t); self._feed_text(self._render([t])); return
            if self.guard.give_up:
                self.give_up_text(); return
            if more:
                y = self._add(self.inbox.all(), midway=True); self._ctx()
                if y is None:                             # Stop: send() goes on with what is still waiting
                    return
        if self.reg.keep_on: self.more = True; return
        self.emit({'type': 'notice', 'text': f'Stopped after {MAX_STEPS} steps. Send "continue" to keep going.'})
