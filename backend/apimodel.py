"""Any local model served by an OpenAI-style server: Ollama, LM Studio, llama.cpp's llama-server, MLX, vLLM, Jan...
KARG finds the ones running on this Mac and talks to them over http://127.0.0.1, so the model still runs locally.

Tools go to the server in the standard `tools` field. Models or servers without tool support get the same tools in the
system prompt in Qwen's text format, and KARG reads the calls out of the reply."""
import json, queue, re, socket, threading, time, urllib.request, urllib.error
import calls as callfmt
from agent import Base, intro, parse_call, CALL_FORMAT, OPEN, CLOSE, MAX_STEPS, MAX_PARTS
import datetime

KNOWN = [('Ollama', 'http://127.0.0.1:11434/v1'), ('LM Studio', 'http://127.0.0.1:1234/v1'),
         ('llama.cpp', 'http://127.0.0.1:8080/v1'), ('MLX', 'http://127.0.0.1:8081/v1'), ('Jan', 'http://127.0.0.1:1337/v1')]


REPLY = 32000               # the longest reply asked for: a large web page or program is 10,000 to 20,000 tokens
QUIET = 3                   # seconds without a new piece before the window says that the model is still writing


def _get(url, timeout=1.5):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'KARG'}), timeout=timeout).read())


def discover(extra=()):
    """[{id, label, base, model}] for every model the local servers offer right now"""
    out = []
    for label, base in list(KNOWN) + [(e.get('label') or e['base'], e['base']) for e in extra]:
        try:
            data = _get(base.rstrip('/') + '/models').get('data', [])
        except Exception:
            continue
        for m in data:
            mid = m.get('id')
            if mid and not any(w in mid.lower() for w in ('embed', 'whisper', 'tts')):
                out.append({'id': f'{base}|{mid}', 'label': mid.rsplit('/', 1)[-1].removesuffix('.gguf'), 'server': label, 'base': base, 'model': mid})
    return out


def context_of(base, model, servers, default):
    """how many tokens this server's chats may hold: "context" in its entry in the settings, else what the server says (vLLM does), else the default"""
    own = next((e.get('context') for e in servers if e.get('base', '').rstrip('/') == base.rstrip('/') and e.get('context')), None)
    if own: return int(own)
    try:
        said = next((m.get('max_model_len') for m in _get(base.rstrip('/') + '/models').get('data', []) if m.get('id') == model), None)
        return min(int(said), default) if said else default
    except Exception:
        return default


class Lines:
    """the lines of a reply as they come in. next() gives None after half a second without one, so Stop works at once and the window can tell
    that a long file is still being written; '' at the end."""
    def __init__(self, r):
        self.r = r; self.q = queue.Queue(); threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for raw in self.r: self.q.put(raw.decode('utf-8', 'replace').strip() or ' ')
            self.q.put('')
        except Exception as e:
            self.q.put(e)
        try: self.r.close()
        except Exception: pass

    def next(self):
        try: x = self.q.get(timeout=.5)
        except queue.Empty: return None
        if isinstance(x, Exception): raise RuntimeError(f'the connection to the model server broke off ({x})')
        return x

    def close(self):
        """hangs up, so the server stops writing. The reading thread closes the reply itself: closing it here would wait for the next line"""
        try: self.r.fp.raw._sock.shutdown(socket.SHUT_RDWR)
        except Exception: pass


def spoken(text):
    """the reply without the model's thinking"""
    return text.split('</think>')[-1].lstrip() if '</think>' in text else text.split('<think>')[0]


class ApiModel:
    """stands in for EngineModel where server.py needs it (RAM, context, names)"""
    long = False; cache_mb = 0; speed = 0

    def __init__(self, base, model, ctx=32768):
        self.base = base.rstrip('/'); self.model = model; self.max_ctx = ctx

    def ram_gb(self):
        return 0

    def close(self):
        pass


class Pace:
    """how fast the server writes, over all the replies to one message. Only the time it writes counts, from its first piece to its last:
    not reading the chat, waiting in line, or KARG's own tools. A server sends pieces, not tokens (often several in one), so the count is the
    server's own; the pieces are only counted when it gives none."""
    def __init__(self): self.tokens = 0; self.secs = 0.0

    def start(self): self.first = self.last = None; self.pieces = 0; self.usage = self.timed = None; self.whole = False

    def piece(self, now, chars):
        if self.first is None: self.first = now; self.whole = chars > 60      # it kept its reply back and sent it in one go: when it began is not known
        self.last = now; self.pieces += 1

    def end(self):
        """adds this reply; returns the event to show. tok_s is None when it can't be measured"""
        t = self.timed or {}; n = int((self.usage or {}).get('completion_tokens') or 0)
        if t.get('predicted_n') and t.get('predicted_ms'): self.tokens += t['predicted_n']; self.secs += t['predicted_ms'] / 1000          # llama.cpp times itself
        elif self.pieces > 3 and not self.whole and self.last - self.first > .05: self.tokens += (n or self.pieces) - 1; self.secs += self.last - self.first
        return {'type': 'speed', 'tok_s': round(self.tokens / self.secs, 1) if self.secs and self.tokens > 4 else None, 'tokens': self.tokens}


class ApiAgent(Base):
    def __init__(self, model, emit, workspace, log_path, reg):
        super().__init__(emit, reg, log_path)
        self.m = model; reg.limit = 12000 if model.max_ctx > 65536 else 6000 if model.max_ctx > 8192 else 2400
        self.native = True          # the server takes tools in the request; set False when it refuses them
        self.counts = True          # the server says how many tokens it wrote; set False when it refuses the question
        self.used = 0; self.pace = Pace(); self.guard.room = 3 if model.max_ctx > 32768 else 1
        self.set_workspace(workspace)

    def set_workspace(self, ws):
        import os
        os.makedirs(ws, exist_ok=True); self.workspace = ws; self.reg.set_workspace(ws); self.new_chat()

    def new_chat(self):
        self.msgs = []; self.always = set(); self.used = 0; self.note = None; self.reg.new_chat(); self._ctx()

    state_key = ''

    def export(self):
        return {'msgs': self.msgs}

    def save_memory(self, path):
        return False                # the model server keeps no memory between requests: the messages are the chat

    def open_chat(self, data, path, key):
        self.msgs = list(data.get('msgs', [])); self.always = set(); self._ctx()

    def tools_changed(self):
        pass                        # the tool list is sent with every request

    def _ctx(self):
        self.emit({'type': 'context', 'used': self.used, 'max': self.m.max_ctx})

    def _system(self):
        s = intro(self.workspace, self.reg)
        if self.native:
            sk = self.reg.skills.list()
            if sk:
                s += 'Skills (call use_skill with the name before a task that matches one):\n' + '\n'.join(
                    f'- {x["name"]}: {x["description"][:140]}' for x in sk)
        else:
            s += self.reg.prompt_block() + '\n\n' + CALL_FORMAT
        return s + '\nWhen the task is done, or no tool is needed, answer normally.'

    def _fit(self):
        """keeps the conversation inside the model's context: first shortens long texts in older steps, then drops the oldest messages, then the
        oldest steps of the task it is working on. What the person asked last always stays, and a tool step is never split."""
        budget = max((self.m.max_ctx - self.reply_most()) * 3 - self.fixed(), 6000)
        size = lambda: sum(len(json.dumps(m)) for m in self.msgs)
        if size() <= budget: return
        short = lambda t: t if len(t) < 700 else t[:400] + '\n[... shortened to save room]'
        for i, m in enumerate(self.msgs[:-6]):
            m = self.msgs[i] = dict(m)
            if m['role'] == 'tool': m['content'] = short(m['content'])
            if m.get('tool_calls'):
                m['tool_calls'] = [{**c, 'function': {**c['function'], 'arguments': json.dumps({k: short(v) if isinstance(v, str) else v for k, v in callfmt.loads_cut(c['function']['arguments'])[0].items()})}} for c in m['tool_calls']]
            if i % 8 == 7 and size() <= budget: return
        step = lambda m: m['role'] == 'tool' or m['role'] == 'user' and m['content'].startswith(('<tool_response>', '(KARG made the design', self.MORE))       # not the person's words
        asks = lambda: [i for i, m in enumerate(self.msgs) if m['role'] == 'user' and not step(m)]
        while size() > budget and len(asks()) > 1: del self.msgs[:asks()[1]]
        while size() > budget and len(self.msgs) > 6:
            end = next((i for i in range(2, len(self.msgs)) if not step(self.msgs[i])), 2); del self.msgs[1:end]

    def fixed(self):
        """the length of what goes with every request beside the chat: KARG's instructions and the tool list"""
        return len(self._system()) + (len(json.dumps(self.reg.openai_tools())) if self.native else 0)

    def reply_most(self):
        return max(self.max_tokens or 0, min(REPLY, self.m.max_ctx // 4))

    def reply_limit(self, body):
        """how long this reply may get: up to a quarter of the context, less when the chat is nearly full. The preset's 1,024 stopped every longer file half way"""
        if self.short: return self.max_tokens or 1024
        left = self.m.max_ctx - len(json.dumps([body['messages'], body.get('tools')])) // 3 - 200
        return max(1024, min(self.reply_most(), left))

    short = False               # True when the server refuses a long reply limit

    def _whole(self):
        """every tool call in the chat has its result: Stop can leave one without, and servers refuse such a chat"""
        out = []
        for i, m in enumerate(self.msgs):
            out.append(m); have = set()
            for n in self.msgs[i + 1:]:
                if n['role'] != 'tool': break
                have.add(n.get('tool_call_id'))
            if m.get('tool_calls') and len(have) < len(m['tool_calls']):
                out += [{'role': 'tool', 'tool_call_id': c['id'], 'content': '(This step was stopped before it finished.)'} for c in m['tool_calls'] if c['id'] not in have]
        self.msgs = out

    def after_error(self):
        """the server failed, but the chat is here, not there: keep it, so the person can send the message again"""
        self._whole()

    def _stream(self):
        body = {'model': self.m.model, 'stream': True, 'temperature': 0.3,
                'messages': [{'role': 'system', 'content': self._system()}] + self.msgs}
        if self.counts: body['stream_options'] = {'include_usage': True}
        if self.native:
            body['tools'] = self.reg.openai_tools()
        body['max_tokens'] = self.reply_limit(body)
        body['chat_template_kwargs'] = {'enable_thinking': bool(self.think)}   # llama.cpp, vLLM, MLX; others ignore it
        body['think'] = bool(self.think)                                       # Ollama
        req = urllib.request.Request(self.m.base + '/chat/completions', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json', 'Authorization': 'Bearer local'})
        try:
            return urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:400]
            if self.counts and e.code in (400, 422) and ('stream_options' in msg or 'include_usage' in msg): self.counts = False; return self._stream()
            if not self.short and e.code in (400, 422) and re.search(r'max_tokens|max_completion|maximum context|context length|too large', msg, re.I): self.short = True; return self._stream()
            if self.native and e.code in (400, 422, 500) and 'tool' in msg.lower():
                self.native = False
                self.emit({'type': 'notice', 'text': 'This model does not take tools directly, so KARG describes them in its instructions.'})
                return self._stream()
            raise RuntimeError(f'the model server said {e.code}: {msg}')

    def _generate(self):
        """streams one reply; returns (text, [tool calls], stopped)"""
        self.emit({'type': 'status', 'state': 'writing'})
        done, r = self.waiting(self._stream)               # the server answers once it has read everything
        if not done:
            return '', [], True
        text = ''; shown = 0; calls = {}; n = 0; stopped = False; usage = None; pace = self.pace; pace.start(); self.ended = ''
        lines = Lines(r); began = last = time.time(); told = 0
        while (line := lines.next()) != '':
            if self.stop.is_set():
                stopped = True; break
            now = time.time()
            if now - last > QUIET and now - told > 1:          # some servers send a long file only when all of it is written
                told = now; s = int(now - began); self.emit({'type': 'status', 'state': 'still', 'label': f'Still writing, {f"{s // 60} min " if s > 59 else ""}{s % 60} s'})
            if not line or not line.startswith('data:'):
                continue
            data = line[5:].strip()
            if data == '[DONE]':
                break
            try:
                ch = json.loads(data)
            except Exception:
                continue
            usage = pace.usage = ch.get('usage') or usage; pace.timed = ch.get('timings') or pace.timed
            if not ch.get('choices'):
                continue
            d = ch['choices'][0].get('delta', {}) or {}; self.ended = ch['choices'][0].get('finish_reason') or self.ended
            wrote = [d.get('content'), d.get('reasoning_content') or d.get('reasoning')] + [(tc.get('function') or {}).get(k) for tc in d.get('tool_calls') or [] for k in ('name', 'arguments')]
            if any(wrote): last = time.time(); pace.piece(time.time(), sum(len(w) for w in wrote if isinstance(w, str)))
            if d.get('content'):
                text += d['content']; n += 1
                said = spoken(text); vis, cs = callfmt.visible(said, marks=self.native)         # never show a tool call as text
                if cs is None and self.writes_design(said): vis, cs = '', None if self.native else 0
                if len(vis) > shown:
                    self.emit({'type': 'text', 'delta': vis[shown:]}); shown = len(vis)
                if cs is not None:
                    self.emit({'type': 'status', 'state': 'tool_prep'})
                    if n % 6 == 0: nm, arg = callfmt.progress(said, cs); self.emit({'type': 'tool_progress', 'name': nm, 'arg': arg, 'chars': len(said) - cs})
                    if CLOSE in said or (said.rstrip()[-1:] in '}]`>' and (c := callfmt.extract(said, marks=self.native)) and not c.get('broken') and (said.rstrip()[-1:] != '>' or re.search(r'(invoke|function)\s*>\s*$', said))):
                        break
            if d.get('tool_calls') and not calls: self.emit({'type': 'status', 'state': 'tool_prep'})
            for tc in d.get('tool_calls') or []:
                c = calls.setdefault(tc.get('index', 0), {'id': '', 'name': '', 'args': ''})
                c['id'] = tc.get('id') or c['id']
                f = tc.get('function') or {}
                c['name'] += f.get('name') or ''; c['args'] += f.get('arguments') or ''
                n += 1
                if n % 6 == 0:
                    got = re.search(r'"(?:path|command|query|url|name)"\s*:\s*"([^"]{1,200})"', c['args'][:2000]); self.emit({'type': 'tool_progress', 'name': c['name'], 'arg': got[1] if got else '', 'chars': len(c['args'])})
        lines.close()
        self.emit(pace.end())
        if usage:
            self.used = usage.get('total_tokens', self.used)
        else:
            self.used = sum(len(json.dumps(m)) for m in self.msgs) // 4
        said = spoken(text)
        if not stopped and not calls and callfmt.extract(said, marks=self.native) is None and said[shown:].strip() and not self.writes_design(said):
            self.emit({'type': 'text', 'delta': said[shown:]})      # held back in case it was a call, but was not
        return text, [calls[k] for k in sorted(calls)], stopped

    def _read(self, message, first, last):
        self._whole()
        if not self.msgs:
            message = f'(Today is {datetime.date.today():%A, %B %-d, %Y}.)\n{self.start_note()}{message}'; self.tell_note()
        self.msgs.append({'role': 'user', 'content': message}); self._fit(); return 0

    MORE = '(KARG: your reply reached its length limit here. Go on with exactly the next word. Do not repeat anything and do not comment on this.)'

    def _call_again(self, before, name, args, told):
        """a call that was cut off goes into the chat as a proper one, with what arrived, so every server can read the chat"""
        cid = f'cut{len(self.msgs)}'
        if not self.native:
            self.msgs.append({'role': 'user', 'content': f'<tool_response>\n{told}\n</tool_response>'}); return
        self.msgs[-1] = {'role': 'assistant', 'content': before, 'tool_calls': [{'id': cid, 'type': 'function', 'function': {'name': name or 'write_file', 'arguments': json.dumps(args)}}]}
        self.msgs.append({'role': 'tool', 'tool_call_id': cid, 'content': told})

    def _steps(self, y=0):
        self.pace = Pace(); longer = 0; steps = MAX_STEPS * self.guard.room
        for step in range(steps):
            text, calls, stopped = self._generate()
            clean = spoken(text).strip() if '</think>' in text else text
            if longer and len(self.msgs) > 1 and self.msgs[-1]['content'] == self.MORE:      # the rest of an answer that was cut off: one message again
                self.msgs.pop(); clean = self.msgs.pop()['content'] + clean
            if not self.native and CLOSE in clean:
                clean = clean[:clean.index(CLOSE) + len(CLOSE)]
            cc = None if calls else callfmt.extract(clean, marks=self.native)
            if cc and self.native and not cc.get('broken'):       # the server passed a call on as text
                calls = [{'id': '', 'name': cc['name'], 'args': json.dumps(cc['args'])}]; clean = clean[:cc['start']].rstrip()
            read = [callfmt.loads_cut(c['args'] or '{}') for c in calls]
            cut = next((i for i, (_, whole) in enumerate(read) if not whole), None)       # only the last one can have been cut off
            if cut is not None:
                cc = {'name': calls[cut]['name'], 'args': read[cut][0], 'start': len(clean), 'broken': True}; calls = calls[:cut]
            msg = {'role': 'assistant', 'content': clean}
            if calls:
                msg['tool_calls'] = [{'id': c['id'] or f'call{len(self.msgs)}_{i}', 'type': 'function',
                                      'function': {'name': c['name'], 'arguments': json.dumps(read[i][0])}} for i, c in enumerate(calls)]
            self.msgs.append(msg); self._ctx()
            if stopped:
                if cc and cc.get('broken'): msg['content'] = clean[:cc['start']].rstrip() or '(stopped)'
                return
            if calls:
                for i, c in enumerate(calls):
                    result = self.tool_step(c['name'], read[i][0])
                    self.msgs.append({'role': 'tool', 'tool_call_id': msg['tool_calls'][i]['id'], 'content': result})
                    if self.stop.is_set():
                        return
                    if self.guard.give_up:
                        self._whole(); self.msgs.append({'role': 'assistant', 'content': self.give_up_text()}); return
            if cc and cc.get('broken'):
                if calls: self.msgs.append({'role': 'assistant', 'content': ''}); clean = ''; cc['start'] = 0
                told = self.cut_off(cc['name'], cc.get('args'), self.ended == 'length' or bool(cc.get('args', {}).get('content')))
                if told is None:
                    self.msgs[-1]['content'] = clean[:cc['start']].rstrip() or '(This step was too long and did not run.)'
                    self.emit({'type': 'notice', 'text': "KARG couldn't finish that step. Try again, or ask for a shorter version."}); return
                args = dict(cc.get('args') or {})
                if self.draft and isinstance(args.get('content'), str): args['content'] = args['content'][:args['content'].rfind('\n') + 1] or args['content']
                self._call_again(clean[:cc['start']].rstrip(), cc['name'], args, told)
            elif calls:
                pass
            elif cc:
                result = self.tool_step(cc['name'], cc['args'])
                self.msgs.append({'role': 'user', 'content': f'<tool_response>\n{result}\n</tool_response>'})
                if self.stop.is_set():
                    return
                if self.guard.give_up:
                    self.msgs.append({'role': 'assistant', 'content': self.give_up_text()}); return
            elif words := self.take_design(clean):
                result = self.tool_step('make_design', words)
                self.msgs.append({'role': 'user', 'content': f'(KARG made the design from the words you just wrote. Result: {result})'})
                if self.stop.is_set() or self.guard.give_up:
                    return
            elif self.ended == 'length' and clean.strip() and longer < MAX_PARTS:      # the answer itself was cut off: the rest follows in the same message
                longer += 1; self.msgs.append({'role': 'user', 'content': self.MORE}); self._fit(); continue
            else:
                if self.design[1] and self.WORDS.match(clean): self.emit({'type': 'text', 'delta': clean})      # held back, but not a design after all
                if self.ended == 'length': self.emit({'type': 'notice', 'text': 'This answer reached its length limit. Send "continue" for the rest.' if clean.strip() else 'The model ran out of room while thinking. Ask again, or pick Standard for a direct answer.'})
                return
            if self.between_steps() and self._add(self.inbox.all(), midway=True) is None:    # sent while this step ran
                return
            self._fit()
        if self.reg.keep_on: self.more = True; return
        self.emit({'type': 'notice', 'text': f'Stopped after {steps} steps. Send "continue" to keep going.'})
