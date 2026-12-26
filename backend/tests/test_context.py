"""Long chats: room for a summary, nothing silently dropped, Stop while reading.
python3 tests/test_context.py"""
import json, os, subprocess, sys, tempfile, threading, time
T = tempfile.mkdtemp(); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support')
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..'))
import agent, model, registry
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
registry.CONFIG = os.path.join(T, 'support', 'tools.json'); registry.SUPPORT = os.path.join(T, 'support')
reg = registry.Registry(T, lambda *a: None)

class Fake(model.MockModel):
    """one token per character, holds exactly max_ctx, and refuses more, like the engine"""
    read_batch = 512; reply = 'ok'; slow = 0
    def __init__(s, ctx): super().__init__(); s.max_ctx = ctx; s.mem = []; s.saved = {}; s.out = []; s.most = 0; s.asked = 0; s.load = lambda: None
    def count(s, t): return len(t)
    def forward(s, ids):
        if len(ids) > 512 or len(s.mem) + len(ids) > s.max_ctx: raise RuntimeError('Private inference request refused')
        s.load(); time.sleep(s.slow)
        s.mem += ids; s.most = max(s.most, len(s.mem)); t = s.decode([i for i in s.mem[-60:] if i >= 0])
        if t.endswith('</think>\n\n') or t.endswith('<think>\n'):
            summ = 'Summarize our whole conversation' in s.decode([i for i in s.mem[-500:] if i >= 0]); s.asked += summ
            r = 'SUMMARY: the sky fact is 42.' if summ else s.reply; s.out = s.encode(r) + [-1]
        return s.out.pop(0) if s.out else -1
    @property
    def pos(s): return len(s.mem)
    def reset(s): s.mem = []
    def snap(s, k): s.saved[k] = list(s.mem)
    def restore(s, k): s.mem = list(s.saved[k]); s.out = []
    text = property(lambda s: s.decode([i for i in s.mem if i >= 0]))

def make(ctx, reply='ok', cap=0):
    ev = []; m = Fake(ctx); a = agent.Agent(m, ev.append, T, os.path.join(T, 'log'), reg); m.reply = reply; a.max_tokens = cap; return a, m, ev
said = lambda ev, w: any(w in str(e.get('text', '')) for e in ev if e['type'] in ('notice', 'error'))

for cap, reply in ((1024, 'x' * 900), (4096, 'long answer ' * 340), (0, '<tool_call>\n<function=write_file>\n<parameter=content>\n' + 'y' * 9000)):
    a, m, ev = make(100000, reply, cap); i = 0
    while not m.asked and i < 200:
        a.send(f'message {i} ' + 'w' * 2500); i += 1
        if any(e['type'] == 'error' for e in ev): break
    check(f'cap {cap}: fills to near the limit, then summarizes, no error', m.asked == 1 and m.most > 84000 and not any(e['type'] == 'error' for e in ev))
    check(f'cap {cap}: goes on from the summary and the newest message', 'SUMMARY: the sky fact is 42.' in m.text and f'message {i - 1} ' in m.text and m.pos < 30000)
    check(f'cap {cap}: nothing dropped without a summary', not said(ev, 'dropped'))
a, m, ev = make(100000); a.send('hi'); a.send('z' * 150000)
check('a message larger than everything is cut, and it says so', said(ev, 'longer than KARG can hold') and not any(e['type'] == 'error' for e in ev) and m.most <= 100000 and 'hi' in str(a.turns) + 'hi')
a, m, ev = make(100000); a.send('q' * 150000); check('also as the first message', said(ev, 'longer than KARG can hold') and not any(e['type'] == 'error' for e in ev) and a.turns[-1][1] == 'ok')
a, m, ev = make(4096, 'x' * 300)
for i in range(12): a.send(f'message {i} ' + 'w' * 300)
check('a 4,096 model works as before', not m.asked and said(ev, 'dropped') and not any(e['type'] == 'error' for e in ev) and m.most <= 4096)

a, m, ev = make(100000); a.send('first'); before = m.text; turns = list(a.turns); m.slow = .02
t = threading.Thread(target=a.send, args=('d' * 60000,)); t.start(); time.sleep(.4); a.stop.set(); t0 = time.time(); t.join(5); m.slow = 0
check('Stop while reading a long document', time.time() - t0 < 1 and m.text == before and a.turns == turns)
a.send('next'); check('and the chat goes on', a.turns[-1] == ('assistant', 'ok') and 'dddd' not in m.text)
# Stop while reading, wherever it happens
def stop_during(what, run, unlock=None):
    m.slow = .05; k = len(ev); before = m.text; turns = list(a.turns); t = threading.Thread(target=run); t.start(); time.sleep(.3); a.stop.set(); t0 = time.time(); t.join(5); m.slow = 0
    ok = time.time() - t0 < 1 and any('Stopped before' in str(e.get('text')) for e in ev[k:]) and ev[-1]['type'] == 'done' and not a.stop.is_set()
    check('Stop: ' + what, ok); return before, turns
b4, t4 = stop_during('a message of ordinary length', lambda: a.send('e' * 4000)); check('nothing of it is left', m.text == b4 and a.turns == t4)
def early():
    p = threading.Thread(target=a.prefill, args=('Some words here. ' * 230,)); p.start(); time.sleep(.1); a.send('Some words here. ' * 230); p.join()
b4, t4 = stop_during('sent while KARG still reads it early', early); check('and nothing of that either', m.text == b4 and a.turns == t4)
a.turns = [('user', 'u' * 700), ('assistant', 'v' * 300)]; m.restore(0); a.unread = True; m.batch = 100; a.batch = 100
stop_during('while an opened chat is read again', lambda: a.send('hello')); check('it is read again next time', a.unread); a.batch = 512
a.send('and now'); check('the chat goes on after each', a.turns[-1] == ('assistant', 'ok') and 'uuuu' in m.text)
a.stop.set(); a.send('too early'); check('Stop before reading starts', 'too early' not in m.text and not a.stop.is_set())
import apimodel
class Slow:
    model = 'x'; base = ''; max_ctx = 32768; ram_gb = lambda s: 0
ev2 = []; api = apimodel.ApiAgent(Slow(), ev2.append, T, os.path.join(T, 'log2'), reg); api._stream = lambda: time.sleep(3)
t = threading.Thread(target=api.send, args=('hi',)); t.start(); time.sleep(.3); api.stop.set(); t0 = time.time(); t.join(5); check('Stop while another model server reads', time.time() - t0 < 1 and ev2[-1]['type'] == 'done')
a.prefill('Some text. ' * 1000); check('a very long paste is left for Send', m.text.count('Some text') == 0)
a.prefill('Some text, long enough to be read early, yes really. '); a.prefill('Some text, long enough to be read early, yes really. ' + 'More of it. ' * 1000)
check('nothing half-read stays behind', 'Some text' not in m.text)

# ---- sending while KARG works: read between steps, in order, into the same chat; never lost ----
CALL = '<tool_call>\n<function=list_dir>\n<parameter=path>\n.\n</parameter>\n</function>\n</tool_call>'
def typed(*texts):
    for t in texts: a.inbox.put({'text': t})
def during(step):
    """runs step() while the first tool call runs; the model then answers"""
    real = reg.call
    def call(name, args): reg.call = real; r = real(name, args); m.reply = 'ok'; step(); return r
    reg.call = call
users = lambda: [t for k, t in a.turns if k == 'user']
once = lambda: ''.join('<|im_end|>' if i < 0 else chr(i) for i in m.mem) == agent.system_prompt(reg) + a._render(a.turns)      # the memory is the prompt and each turn, once
a, m, ev = make(100000, CALL); during(lambda: typed('one more thing')); a.send('list it')
check('a message sent during a step is read right after it', [k for k, _ in a.turns] == ['user', 'assistant', 'tool', 'user', 'assistant'] and users()[1] == 'one more thing' and not a.inbox)
check('into the same memory, which holds each turn once', once() and sum(e['type'] == 'done' for e in ev) == 1)
a, m, ev = make(100000, CALL); during(lambda: typed('first', 'second')); a.send('list it')
check('two are read in order before the reply', users()[1:] == ['first', 'second'] and a.turns[-1] == ('assistant', 'ok') and once())
a, m, ev = make(100000, 'long answer ' * 20); m.slow = .002; t = threading.Thread(target=a.send, args=('hello',)); t.start(); time.sleep(.15); typed('first', 'second'); t.join(20); m.slow = 0
check('sent while it writes: the reply is finished, then both are read', [k for k, _ in a.turns] == ['user', 'assistant', 'user', 'user', 'assistant'] and a.turns[1][1] == 'long answer ' * 20 and users()[1:] == ['first', 'second'] and once())
a, m, ev = make(100000, 'long answer ' * 200); m.slow = .002; t = threading.Thread(target=a.send, args=('hello',)); t.start(); time.sleep(.15); typed('still here'); m.reply = 'ok'; a.stop.set(); t.join(20); m.slow = 0
check('Stop ends the reply, and the waiting message is still answered', len(a.turns[1][1]) < 2400 and users()[1:] == ['still here'] and a.turns[-1] == ('assistant', 'ok') and not a.inbox and not a.stop.is_set())
a, m, ev = make(100000, CALL); during(lambda: (typed('after stop', 'and this'), a.stop.set())); a.send('list it')
check('Stop during a step too', users()[1:] == ['after stop', 'and this'] and a.turns[-1] == ('assistant', 'ok') and 'pressed Stop' in str(a.turns))
a, m, ev = make(100000, CALL); real_read = a._read
def stop_once(*x, **k): a._read = real_read; a.stop.set(); a._feed_ids = lambda *y, **z: None; r = real_read(*x, **k); del a._feed_ids; return r
during(lambda: (typed('w' * 2000, 'and this'), setattr(a, '_read', stop_once))); a.send('list it')
check('Stop while a waiting message is read: read again, nothing lost', users()[1:] == ['w' * 2000, 'and this'] and a.turns[-1] == ('assistant', 'ok'))
a, m, ev = make(100000); typed('boom', 'survivor'); real_prep = a.prepare; a.prepare = lambda i: real_prep(i) if i['text'] != 'boom' else 1 / 0; a.send()
check('an error on one does not lose the next', any(e['type'] == 'error' for e in ev) and 'survivor' in users()[-1] and not a.inbox)
a, m, ev = make(4096, CALL); during(lambda: typed('small model')); a.send('q' * 2500); check('a full 4,096 chat still takes it', users()[-1] == 'small model' and a.turns[-1] == ('assistant', 'ok') and m.most <= 4096 and not any(e['type'] == 'error' for e in ev))
ev2.clear(); api = apimodel.ApiAgent(Slow(), ev2.append, T, os.path.join(T, 'log2'), reg); api.native = False; said_ = iter([CALL, 'ok']); api._generate = lambda: (next(said_), [], False)
real_step = api.tool_step; api.tool_step = lambda n, x: (api.inbox.put({'text': 'for another server'}), real_step(n, x))[1]; api.send('list it')
check('models on another server too', [x['role'] for x in api.msgs] == ['user', 'assistant', 'user', 'user', 'assistant'] and api.msgs[3]['content'] == 'for another server')
import safety
g = safety.ReplyGate(ev.append); g.reset('Mia is a character, she is 14'); g.also('and now something else'); check('Abliterated: what was said before still counts', g.aged and 'Mia' in g.asked and 'something else' in g.asked)

print(f'{n - len(fails)}/{n} passed'); sys.exit(bool(fails))
