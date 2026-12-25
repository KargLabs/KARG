"""Any local model served by an OpenAI-style server: Ollama, LM Studio, llama.cpp's llama-server, MLX, vLLM, Jan...
KARG finds the ones running on this Mac and talks to them over http://127.0.0.1, so the model still runs locally.

Tools go to the server in the standard `tools` field. Models or servers without tool support get the same tools in the
system prompt in Qwen's text format, and KARG reads the calls out of the reply."""
import json, time, urllib.request, urllib.error
import calls as callfmt
from agent import Base, intro, parse_call, CALL_FORMAT, OPEN, CLOSE, MAX_STEPS
import datetime

KNOWN = [('Ollama', 'http://127.0.0.1:11434/v1'), ('LM Studio', 'http://127.0.0.1:1234/v1'),
         ('llama.cpp', 'http://127.0.0.1:8080/v1'), ('MLX', 'http://127.0.0.1:8081/v1'), ('Jan', 'http://127.0.0.1:1337/v1')]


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


class ApiModel:
    """stands in for EngineModel where server.py needs it (RAM, context, names)"""
    long = False; cache_mb = 0; speed = 0

    def __init__(self, base, model, ctx=32768):
        self.base = base.rstrip('/'); self.model = model; self.max_ctx = ctx

    def ram_gb(self):
        return 0

    def close(self):
        pass


class ApiAgent(Base):
    def __init__(self, model, emit, workspace, log_path, reg):
        super().__init__(emit, reg, log_path)
        self.m = model; reg.limit = 6000 if model.max_ctx > 8192 else 2400
        self.native = True          # the server takes tools in the request; set False when it refuses them
        self.used = 0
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
        """keeps the conversation inside the model's context: drops the oldest messages (never splitting a tool step)"""
        budget = (self.m.max_ctx - 2500) * 3
        while len(self.msgs) > 1 and sum(len(json.dumps(m)) for m in self.msgs) > budget:
            self.msgs.pop(0)
            while self.msgs and self.msgs[0]['role'] != 'user':
                self.msgs.pop(0)

    def _stream(self):
        body = {'model': self.m.model, 'stream': True, 'temperature': 0.3,
                'messages': [{'role': 'system', 'content': self._system()}] + self.msgs}
        if self.native:
            body['tools'] = self.reg.openai_tools()
        if self.max_tokens:
            body['max_tokens'] = self.max_tokens
        body['chat_template_kwargs'] = {'enable_thinking': bool(self.think)}   # llama.cpp, vLLM, MLX; others ignore it
        body['think'] = bool(self.think)                                       # Ollama
        req = urllib.request.Request(self.m.base + '/chat/completions', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json', 'Authorization': 'Bearer local'})
        try:
            return urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:400]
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
        text = ''; shown = 0; calls = {}; n = 0; t = time.time(); stopped = False; usage = None
        for raw in r:
            if self.stop.is_set():
                stopped = True; break
            line = raw.decode('utf-8', 'replace').strip()
            if not line.startswith('data:'):
                continue
            data = line[5:].strip()
            if data == '[DONE]':
                break
            try:
                ch = json.loads(data)
            except Exception:
                continue
            usage = ch.get('usage') or usage
            if not ch.get('choices'):
                continue
            d = ch['choices'][0].get('delta', {}) or {}
            if d.get('content'):
                text += d['content']; n += 1
                vis, cs = (text, None) if self.native else callfmt.visible(text)         # never show a tool call as text
                if cs is None and self.writes_design(text.split('</think>')[-1]): vis, cs = '', None if self.native else 0
                vis = vis.split('<think>')[0] if '<think>' in vis and '</think>' not in vis else vis.split('</think>')[-1].lstrip() if '</think>' in vis else vis
                if len(vis) > shown:
                    self.emit({'type': 'text', 'delta': vis[shown:]}); shown = len(vis)
                if cs is not None:
                    self.emit({'type': 'status', 'state': 'tool_prep'})
                    if CLOSE in text or (text.rstrip()[-1:] in '}]`' and (c := callfmt.extract(text)) and not c.get('broken')):
                        break
            for tc in d.get('tool_calls') or []:
                c = calls.setdefault(tc.get('index', 0), {'id': '', 'name': '', 'args': ''})
                c['id'] = tc.get('id') or c['id']
                f = tc.get('function') or {}
                c['name'] += f.get('name') or ''; c['args'] += f.get('arguments') or ''
                n += 1
                if n % 6 == 0:
                    self.emit({'type': 'tool_progress', 'name': c['name'], 'arg': '', 'chars': len(c['args'])})
        r.close()
        dt = max(time.time() - t, 1e-6)
        self.emit({'type': 'speed', 'tok_s': round(n / dt, 1), 'tokens': n})
        if usage:
            self.used = usage.get('total_tokens', self.used)
        else:
            self.used = sum(len(json.dumps(m)) for m in self.msgs) // 4
        if not self.native and not stopped and not calls and callfmt.extract(text) is None and text[shown:].strip() and '<think>' not in text:
            self.emit({'type': 'text', 'delta': text[shown:]})      # held back in case it was a call, but was not
        return text, [calls[k] for k in sorted(calls)], stopped

    def _read(self, message, first, last):
        if not self.msgs:
            message = f'(Today is {datetime.date.today():%A, %B %-d, %Y}.)\n{self.start_note()}{message}'; self.tell_note()
        self.msgs.append({'role': 'user', 'content': message}); self._fit(); return 0

    def _steps(self, y=0):
        for step in range(MAX_STEPS):
            text, calls, stopped = self._generate()
            clean = text.split('</think>')[-1].strip() if '</think>' in text else text
            if not self.native and CLOSE in clean:
                clean = clean[:clean.index(CLOSE) + len(CLOSE)]
            msg = {'role': 'assistant', 'content': clean}
            if calls:
                msg['tool_calls'] = [{'id': c['id'] or f'call{i}', 'type': 'function',
                                      'function': {'name': c['name'], 'arguments': c['args'] or '{}'}} for i, c in enumerate(calls)]
            self.msgs.append(msg); self._ctx()
            if stopped:
                return
            if calls:
                for i, c in enumerate(calls):
                    try:
                        args = json.loads(c['args'] or '{}')
                    except Exception:
                        args = {}
                    result = self.tool_step(c['name'], args)
                    self.msgs.append({'role': 'tool', 'tool_call_id': c['id'] or f'call{i}', 'content': result})
                    if self.stop.is_set():
                        return
                    if self.guard.give_up:
                        self.msgs.append({'role': 'assistant', 'content': self.give_up_text()}); return
            elif not self.native and (cc := callfmt.extract(clean)) and not cc.get('broken'):
                name, args = cc['name'], cc['args']
                result = self.tool_step(name, args)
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
            else:
                if self.design[1] and self.WORDS.match(clean): self.emit({'type': 'text', 'delta': clean})      # held back, but not a design after all
                return
            if self.between_steps() and self._add(self.inbox.all(), midway=True) is None:    # sent while this step ran
                return
            self._fit()
        if self.reg.keep_on: self.more = True; return
        self.emit({'type': 'notice', 'text': f'Stopped after {MAX_STEPS} steps. Send "continue" to keep going.'})
