"""Hand-over: the start note goes in once, early reading still counts, and it stays on this Mac.
python3 tests/test_handoff.py"""
import json, os, sys, tempfile
T = tempfile.mkdtemp(); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = S = os.path.join(T, 'support'); os.makedirs(S)
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..'))
import agent, apimodel, handoff, model, registry
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
registry.CONFIG = os.path.join(S, 'tools.json'); registry.SUPPORT = S
reg = registry.Registry(T, lambda *a: None)

class Fake(model.MockModel):
    """one token per character"""
    read_batch = 512; reply = 'ok'
    def __init__(s): super().__init__(); s.max_ctx = 100000; s.mem = []; s.saved = {}; s.out = []; s.read = 0; s.load = lambda: None
    def count(s, t): return len(t)
    def forward(s, ids):
        s.mem += ids; s.read += len(ids); t = s.decode([i for i in s.mem[-60:] if i >= 0])
        if t.endswith('</think>\n\n') or t.endswith('<think>\n'): s.out = s.encode(s.reply) + [-1]
        return s.out.pop(0) if s.out else -1
    @property
    def pos(s): return len(s.mem)
    def reset(s): s.mem = []
    def snap(s, k): s.saved[k] = list(s.mem)
    def restore(s, k): s.mem = list(s.saved[k]); s.out = []
    text = property(lambda s: s.decode([i for i in s.mem if i >= 0]))
def make(on=True):
    ev = []; m = Fake(); a = agent.Agent(m, ev.append, T, os.path.join(T, 'log'), reg); a.handoff = handoff.start_note if on else None; return a, m, ev
def command(code): json.dump({'command': [sys.executable, '-c', code]}, open(handoff.CONFIG, 'w'))
NOTE = 'Newest chat: "Add checkout" in Codex, project shop, Dec 24\\nLast request: wire the zebra lantern payment form to the ledger today'
runs = os.path.join(T, 'runs')

a, m, ev = make(); a.send('hello'); check('no file, no note', a.note == '' and 'Background' not in m.text and a.turns[-1][1] == 'ok')
command(f'import sys,json; d=json.load(sys.stdin); open({runs!r},"a").write(d["cwd"]+"\\n"); print("""{NOTE}""")')
a, m, ev = make(); a.send('hello')
check('the note goes before the first message', m.text.index('zebra lantern') < m.text.index('hello') and a.turns[0][1].startswith('(Today is'))
check('the window says so, without the text', any(e['type'] == 'notice' and '"Add checkout" in Codex' in e['text'] and 'zebra' not in e['text'] for e in ev))
check('it was asked for this folder', open(runs).read() == T + '\n')
a.send('again'); check('once per chat', m.text.count('zebra lantern') == 1 and open(runs).read().count('\n') == 1)
check('the folder is still found in a saved chat', a.placed(a.turns) == a.turns)
f = reg.out.found('wire the zebra lantern payment form to the ledger today'); check('KARG asks before it leaves the Mac', f and 'your other AI chats' in f)
a.new_chat(); check('and forgets it with the chat', a.note is None and not reg.out.found('wire the zebra lantern payment form to the ledger today'))
long = 'This is the first sentence of a longer message, long enough to read early. And here is more.'
a.prefill(long); pos = m.read; a.send(long); check('early reading is not wasted', a.turns[0][1].endswith(long) and m.read - pos < 120 and open(runs).read().count('\n') == 2)
a.new_chat(); a.note = ''; a.send('a task'); check('agent tasks go without', 'zebra' not in m.text)
command('print("x" * 5000)'); check('a long note is cut', len(handoff.start_note(T)) < handoff.LIMIT + 300)
for what, code in (('fails', 'raise SystemExit("no")'), ('prints nothing', 'pass'), ('hangs', 'import time; time.sleep(30)')):
    handoff.WAIT = .5; command(code); a, m, ev = make(); a.send('hello'); check(f'a command that {what} does not stop the chat', a.note == '' and a.turns[-1][1] == 'ok')
handoff.WAIT = 5; open(handoff.CONFIG, 'w').write('{'); check('nor does a broken file', handoff.start_note(T) == '')

command(f'print("""{NOTE}""")')
api = apimodel.ApiAgent(apimodel.ApiModel('http://127.0.0.1:1', 'x'), ev.append, T, os.path.join(T, 'log'), reg); api.handoff = handoff.start_note; api._generate = lambda: ('fine', [], False)
api.send('hi'); api.send('more'); check('Ollama and the like get it too, once', 'zebra' in api.msgs[0]['content'] and 'zebra' not in api.msgs[2]['content'])
ok = handoff.allowed
check('which models may have it', all(ok(x) for x in ('kern', 'kern:qwen3-next-80b', 'kern:qwen3-next-80b-abliterated', 'http://localhost:11434/v1|m', 'http://127.0.0.1:1234/v1|m'))
      and not any(ok(x) for x in ('http://10.0.0.5:1234/v1|m', 'https://api.example.com/v1|m', 'https://localhost.evil.example/v1|m', 'http://localhost:11434/v1|gpt-oss:120b-cloud', 'http://localhost:11434/v1|kimi:cloud')))

# the history tools follow the same limits as the note
class Srv:
    name = 'karg-trace'; tools = [{'name': 'search_history', 'description': 'Search', 'annotations': {'readOnlyHint': True}, 'inputSchema': {'type': 'object', 'properties': {'query': {'type': 'string'}}}}, {'name': 'read_chat', 'annotations': {'readOnlyHint': True}, 'inputSchema': {}}]; asked = 0
    def call(s, *a, **k): s.asked += 1; return 'zebra lantern result'
    def close(s): pass
srv = Srv(); reg.cfg['servers']['karg-trace'] = {'enabled': True}; reg.servers['karg-trace'] = srv
check('a local model can search the history', reg.find('search_history') and 'zebra' in reg.call('search_history', {'query': 'x'}) and srv.asked == 1)
reg.in_task = True; check('not in an agent task', reg.call('search_history', {'query': 'x'}).startswith('error') and srv.asked == 1); reg.in_task = False
reg.trace_ok = False
check('not for a server elsewhere', not reg.find('search_history') and 'search_history' not in reg.prompt_block() and 'search_history' not in json.dumps(reg.openai_tools()) and 'private' in reg.call('search_history', {'query': 'x'}) and srv.asked == 1)
reg.trace_ok = True
# Abliterated: on without a question, and what was read asks before any search
reg.set_strict(True); reg.servers['karg-trace'] = srv
check('Abliterated can look things up too', reg.find('search_history') and not reg.needs_approval('search_history', {'query': 'lantern'}))
check('a plain search does not ask before', not reg.needs_approval('web_search', {'query': 'weather Boston'}))
reg.call('search_history', {'query': 'x'}); check('after a look into the history every search asks', reg.needs_approval('web_search', {'query': 'weather Boston'}))
a, m, ev = make(); a.new_chat(); a.send('hello'); check('Abliterated gets the note', 'zebra lantern' in m.text)
check('one word of the note asks, other searches do not', reg.needs_approval('web_search', {'query': 'zebra price'}) and not reg.needs_approval('web_search', {'query': 'weather Boston'}))
reg.set_strict(False)
# ordinary models
a, m, ev = make(); a.new_chat(); a.send('hello')
ask = lambda q, t='web_search', k='query': reg.needs_approval(t, {k: q})
check('ordinary: one word of the note asks', ask('zebra price') and ask('https://x.example/?q=lantern', 'fetch_url', 'url') and not ask('weather in Boston today'))
reg.out.person('look up zebra prices'); check('unless the person typed it', not ask('zebra prices'))
reg.call('search_history', {'query': 'x'}); check('after a lookup any new word asks', ask('weather Boston') and not ask('zebra prices'))
check('looking further into the history never asks', not reg.needs_approval('search_history', {'query': 'zebra lantern result'}) and not reg.needs_approval('read_chat', {'chat': 'claude:f487188c-d9ff-411e-89ae-e0be95f1cd92'}))
C = '<tool_call>\n{"name": "search_history", "arguments": {"query": "q"}}\n</tool_call>'
reg.out.reload([{'type': 'user', 'text': 'hi'}], [('user', '(Today.)\n' + handoff.start_note(T) + 'hi'), ('assistant', 'ok')]); check('a reopened chat remembers its note', ask('zebra price') and not ask('weather Boston') and not reg.out.any)
reg.out.reload([{'type': 'user', 'text': 'hi'}], [('user', 'hi'), ('assistant', C), ('tool', 'the walrus plan')]); check('and its lookups', ask('weather Boston') and reg.out.any)
import fastread; check('questions about the history are not searched on the web by themselves', all(fastread.LOCAL.search(q) for q in ('what was the latest thing I worked on in Codex', 'find out what we did this week', 'search the history for lantern')))
reg.new_chat()
import calls
lead = '(Today is Thursday.)\n' + handoff.start_note(T)
call = '<tool_call>\n{"name": "search_history", "arguments": {"query": "lantern"}}\n</tool_call>'; check('the call is understood', (calls.extract(call) or {}).get('name') == 'search_history')
old = {'turns': [('user', lead + 'hello'), ('assistant', 'Hi.'), ('user', 'find it'), ('assistant', call), ('tool', 'secret result'), ('assistant', 'It was a secret result.'), ('user', 'thanks')]}
new, cut = handoff.keep_home(old); flat = json.dumps(new)
check('an older chat goes to a remote model without the note and the results', cut and 'zebra' not in flat and 'secret' not in flat and new['turns'][0] == ('user', '(Today is Thursday.)\nhello') and new['turns'][-1][0] == 'assistant' and len(new['turns']) == 4 and 'zebra' in json.dumps(old))
new, cut = handoff.keep_home({'turns': [['user', lead + 'what was I doing?'], ['assistant', 'You asked to wire the zebra lantern payment form.'], ['user', 'ok']]}); check('nor a reply that repeats the note', cut and 'zebra' not in json.dumps(new))
new, cut = handoff.keep_home({'msgs': [{'role': 'user', 'content': 'q'}, {'role': 'assistant', 'content': '', 'tool_calls': [{'id': '1', 'function': {'name': 'read_chat', 'arguments': '{}'}}]}, {'role': 'tool', 'tool_call_id': '1', 'content': 'secret'}]}); check('the same for Ollama-style chats', cut and 'secret' not in json.dumps(new) and len(new['msgs']) == 2)
new, cut = handoff.keep_home({'turns': [('user', 'later'), ('assistant', 'zebra lantern again')]}, [{'type': 'tool', 'name': 'read_chat'}]); check('a shortened chat that used it stays home whole', cut and 'zebra' not in json.dumps(new))
plain = {'turns': [('user', 'a'), ('assistant', 'b')]}; check('other chats are untouched', handoff.keep_home(plain) == (plain, False))
# KARG answers questions about the chats itself: no tool call, a short digest, the same limits
import sqlite3
handoff.DB = os.path.join(T, 'history.db'); db = sqlite3.connect(handoff.DB)
db.executescript("CREATE TABLE sessions(id TEXT, source TEXT, project TEXT, title TEXT, kind TEXT, started INT, updated INT); CREATE TABLE turns(id INTEGER PRIMARY KEY, session TEXT, ts INT, prompt TEXT, response TEXT); CREATE VIRTUAL TABLE search USING fts5(prompt, response)")
import time; now = int(time.time() * 1000)
def chat(i, src, proj, title, ask, ans, ago, kind='main'):
    db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?)', (i, src, proj, title, kind, now - ago, now - ago)); c = db.execute('INSERT INTO turns(session,ts,prompt,response) VALUES(?,?,?,?)', (i, now - ago, ask, ans)); db.execute('INSERT INTO search(rowid,prompt,response) VALUES(?,?,?)', (c.lastrowid, ask, ans))
D = 86400000; Q = 'Can you analyze the history of the chats that ive had with every harness and give me a quick rundown'
chat('claude:1', 'claude', 'shop', 'Ledger checkout', 'wire the walrus ledger', 'The walrus ledger is wired. ' * 300, 2 * D)
for i in range(60): chat(f'claude:x{i}', 'claude', f'proj{i}', f'Long title number {i} ' * 5, 'q ' * 500, 'a ' * 5000, 3 * D + i)
chat('codex:1', 'codex', 'site', 'Hero section', 'make the otter hero', 'done', 40 * D); chat('codex:2', 'codex', 'site', 'Hidden helper', 'sub', 'x', D, 'subagent')
chat('karg:old', 'karg', 'KARG', 'can you look', Q, 'I cannot', 1000); chat('karg:now', 'karg', 'KARG', 'this chat', 'hippo', 'x', 10); db.commit()
got = handoff.lookup(Q, 'now')
check('a rundown names every app in one short digest', got and 'App: Claude Code, 61 chats' in got[0] and 'App: Codex, 1 chat' in got[0] and len(got[0]) < handoff.DIGEST + 600 and '**Codex**' in got[1])
check('without helpers, this chat, or chats that only asked about the history', 'Hidden helper' not in got[0] and 'hippo' not in got[0] and 'App: KARG' not in got[0])
got2 = handoff.lookup('Search my history: what did I last do with the walrus ledger?'); check('a question about one thing gets that chat', got2 and got2[0].index('claude:1') and 'otter' not in got2[0] and len(got2[0]) < handoff.DIGEST + 400 and got2[2].startswith(handoff.LOOKED))
check('one app, one time', 'Claude Code' not in handoff.lookup('what was I working on in Codex?')[0] and 'Codex' not in handoff.lookup('what did I work on this week')[0])
check('other messages are left alone', not any(handoff.about(x) for x in ('history of Rome', 'clear my browser history', 'make a chat app like claude', 'fix the code so my chats load faster', 'can you make me some logo options for KARG?', 'write an email to Sam', 'open claude.ai', 'what is the weather', '')))
check('the older questions are understood', all(handoff.about(x) for x in ('can you look at the history between every harness and give me a brief rundown of the history', 'can you please look at all of the different history i have with every other harness, (claude code, codex) and tell me all of the history', 'what have i been working on', 'summarize my chats')))
check('nothing found, nothing said', handoff.lookup('what did my chats say about zyxxyq') is None)
command('print("""Newest chat: "can you look" in KARG, project KARG\\nLast request: ' + Q + '""")'); check('the note tells of real work, not of a question about the history', 'Ledger' not in handoff.start_note(T) and 'hippo' in handoff.start_note(T))
for strict in (False, True):
    reg.set_strict(strict); reg.servers['karg-trace'] = srv; reg.trace_ok = True
    g = reg.look_back(Q); check(f'the registry hands it over (strict {strict})', g and 'Codex' in g[0] and reg.needs_approval('web_search', {'query': 'otter hero'}))
    check('the model is told it may read the history', 'search_history and read_chat are on' in agent.can(reg) if strict else True)
    reg.trace_ok = False; check('not for a server elsewhere', reg.look_back(Q) is None); reg.trace_ok = True
    reg.in_task = True; check('nor in a task', reg.look_back(Q) is None); reg.in_task = False
    reg.cfg['servers']['karg-trace']['tools_off'] = ['search_history', 'read_chat']; check('nor when it is switched off under Tools', reg.look_back(Q) is None); reg.cfg['servers']['karg-trace']['tools_off'] = []
reg.set_strict(False); reg.new_chat()
new, cut = handoff.keep_home({'turns': [('user', '(Today.)\n' + got[0] + Q), ('assistant', 'You mostly worked on x.')]}, [{'type': 'notice', 'text': got2[2]}]); check('the digest stays home too', cut and 'Ledger' not in json.dumps(new) and new['turns'][0][1].endswith(Q))
reg.out.reload([{'type': 'user', 'text': Q}], [('user', '(Today.)\n' + got[0] + Q), ('assistant', 'ok')]); check('a reopened chat remembers it', reg.out.looked and reg.needs_approval('web_search', {'query': 'weather Boston'})); reg.new_chat()
long = '\n\n---\n\n'.join(f'#{i} [2026-12-01 10:00]\nUser: {"ask " * 500}\nAssistant: {"answer " * 800}the end {i}' for i in range(5))
b = handoff.brief('read_chat', {'limit': 5}, long); check('a chat the model opens is shortened, newest kept', len(b) < handoff.DIGEST + 200 and 'the end 4' in b)
check('one whole prompt on request', handoff.brief('read_chat', {'limit': 1}, long) == long)

# switched on or off under Trace's Connections
import sqlite3
def share(v):
    db = sqlite3.connect(handoff.DB); db.execute('CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL)'); db.execute("INSERT OR REPLACE INTO meta VALUES('share:karg', ?)", (v,)); db.commit(); db.close()
command('print("""Newest chat: "Add checkout" in Codex""")')
share('1'); check('on: note and lookup work', handoff.start_note(T) and handoff.lookup(Q))
share('0'); check('off counts at once, for the note and for lookups', handoff.start_note(T) == '' and handoff.lookup(Q) is None); share('1')
json.dump({'servers': {'mine': {'command': 'm'}}, 'always': ['a']}, open(registry.CONFIG, 'w'))
json.dump({'server': {'command': 'x', 'args': [], 'enabled': False}, 'note': {'command': ['y']}}, open(handoff.CHANGE, 'w'))
r2 = registry.Registry(T, lambda *a: None)
check('a change made while KARG was open is taken in at the next start', set(r2.cfg['servers']) == {'mine', 'karg-trace'} and r2.cfg['always'] == ['a'] and json.load(open(handoff.CONFIG)) == {'command': ['y']} and not os.path.exists(handoff.CHANGE))
json.dump({'server': None, 'note': None}, open(handoff.CHANGE, 'w')); r2 = registry.Registry(T, lambda *a: None)
check('and so is switching it off', set(r2.cfg['servers']) == {'mine'} and not os.path.exists(handoff.CONFIG))
open(handoff.CHANGE, 'w').write('broken'); check('a broken file does not stop KARG', registry.Registry(T, lambda *a: None).cfg['servers'].keys() == {'mine'}); os.remove(handoff.CHANGE)
print(f'{n - len(fails)}/{n} passed'); sys.exit(bool(fails))
