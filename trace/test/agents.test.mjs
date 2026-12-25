// The AIs a person signs in to through KARG. Every chat here is made up in the shape the makers' public code describes; no real program was run.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';

const H = fs.mkdtempSync(path.join(os.tmpdir(), 'karg-ai-'));
for (const k of ['CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'COPILOT_HOME', 'GROK_HOME', 'XDG_DATA_HOME']) delete process.env[k];
process.env.HOME = H; process.env.KARG_TRACE_HOME = path.join(H, 'data');
const put = (f, v) => { const p = path.join(H, f); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, v); return p; };
const lines = (l) => l.map((o) => JSON.stringify(o)).join('\n') + '\n';
const M = (n) => Date.UTC(2026, 10, 1, 10, n), T = (n) => new Date(M(n)).toISOString();
const chat = (id, x) => put(`Library/Application Support/KARG/chats/${id}/chat.json`, JSON.stringify({ id, title: id, folder: '/w/shop', created: M(0) / 1000, updated: M(30) / 1000, ...x }));
const u = (text) => ({ type: 'user', text }), a = (delta) => ({ type: 'text', delta }), sw = (text, to_label = 'KARG') => ({ type: 'switch', text, to_label });

/* chats made in each tool itself */
const cp = (type, n, data, x = {}) => ({ type, id: `e${n}-${type}`, timestamp: T(n), data, ...x });
const copilotChat = (id, asked, answered, n = 1) => {
  put(`.copilot/session-state/${id}/workspace.yaml`, `id: ${id}\ncwd: /w/shop\nname: "Copilot: ${id}"\n`);
  return put(`.copilot/session-state/${id}/events.jsonl`, lines([cp('session.start', n, { sessionId: id }), cp('session.model_change', n, { newModel: 'gpt-x' }), cp('user.message', n, { content: asked }),
    cp('assistant.message', n + 1, { content: answered, toolRequests: [{ name: 'edit', arguments: { path: '/w/shop/a.js' } }] }), cp('assistant.message', n + 1, { content: 'helper talk', parentToolCallId: 'x' })]));
};
copilotChat('cp-own', 'Sort the imports', 'Sorted.');
put('.copilot/session-state/cp-long/events.1.jsonl', lines([cp('user.message', 1, { content: 'One' }), cp('assistant.message', 2, { content: 'First' })]));
put('.copilot/session-state/cp-long/events.jsonl', lines([cp('session.journal_link', 3, {}), cp('user.message', 1, { content: 'One' }, { checkpoint: true }), cp('user.message', 4, { content: 'Two' }), cp('assistant.message', 5, { content: 'Second' })]));
put('.copilot/config.json', '{"token":"do-not-read"}');
const g = (n, update, promptId) => ({ timestamp: M(n) / 1000, method: 'session/update', params: { sessionId: 'gr', update, _meta: { promptId } } });
const chunk = (who, text) => ({ sessionUpdate: `${who}_message_chunk`, content: { type: 'text', text } });
put('.grok/sessions/%2Fw%2Fshop/gr-own/summary.json', JSON.stringify({ info: { id: 'gr-own', cwd: '/w/shop' }, generated_title: 'Prices', session_summary: 'x', current_model_id: 'grok-x', created_at: T(1) }));
put('.grok/sessions/%2Fw%2Fshop/gr-own/updates.jsonl', lines([g(1, chunk('user', '<user_query>Check the '), 'p1'), g(1, chunk('user', 'prices</user_query>'), 'p1'), g(2, chunk('agent', 'All '), 'p1'), g(2, chunk('agent', 'good.'), 'p1'),
  g(2, { sessionUpdate: 'tool_call', title: 'Edit file', kind: 'edit', locations: [{ path: '/w/shop/p.js' }] }, 'p1'), g(3, chunk('agent', 'Changed.'), 'p1'), g(4, chunk('user', 'Thanks'), 'p2')]));
put('.cursor/projects/w-shop/agent-transcripts/cu-own/cu-own.jsonl', lines([{ role: 'user', message: { content: [{ type: 'text', text: '<timestamp>Sunday, Nov 1, 2026, 3:05 AM (UTC-7)</timestamp>\n<user_query>\nMake it blue\n</user_query>' }] } }, { role: 'assistant', message: { content: [{ type: 'text', text: 'It is blue.' }, { type: 'tool_use', name: 'Write', input: { path: '/w/shop/c.css' } }] } }]));
const store = (file, list) => {
  fs.mkdirSync(path.dirname(path.join(H, file)), { recursive: true });
  const d = new DatabaseSync(path.join(H, file)); d.exec('CREATE TABLE blobs(id TEXT PRIMARY KEY, data BLOB); CREATE TABLE meta(key TEXT, value TEXT)');
  const root = [];
  list.forEach((m, i) => { const id = String(i + 1).padStart(64, '0'); d.prepare('INSERT INTO blobs VALUES(?,?)').run(id, Buffer.from(JSON.stringify(m))); root.push(Buffer.from([0x0a, 32]), Buffer.from(id, 'hex')); });
  const at = Buffer.from('file:///w/shop'); root.push(Buffer.from([0x4a, at.length]), at);
  d.prepare('INSERT INTO blobs VALUES(?,?)').run('root', Buffer.concat(root)); d.close();
};
store('.cursor/acp-sessions/cu-acp/store.db', [{ role: 'user', content: '<user_info>Mac</user_info>' }, { role: 'user', content: [{ type: 'text', text: '<user_query>Add a cart</user_query>' }] }, { role: 'assistant', content: [{ type: 'text', text: 'Cart added.' }] }]);
store('.cursor/chats/abc/cu-own/store.db', [{ role: 'user', content: '<user_query>Make it blue</user_query>' }, { role: 'assistant', content: 'Said twice' }]);
fs.mkdirSync(path.join(H, '.local/share/opencode'), { recursive: true });
const oc = new DatabaseSync(path.join(H, '.local/share/opencode/opencode.db'));
oc.exec(`PRAGMA journal_mode=WAL; CREATE TABLE credential(id TEXT, value TEXT); INSERT INTO credential VALUES('x','secret-login');
  CREATE TABLE session(id TEXT, parent_id TEXT, directory TEXT, title TEXT, time_created INT, time_updated INT); CREATE TABLE message(id TEXT, session_id TEXT, time_created INT, time_updated INT, data TEXT); CREATE TABLE part(id TEXT, message_id TEXT, session_id TEXT, time_created INT, data TEXT);
  CREATE TABLE session_v2(id TEXT, parent_id TEXT, directory TEXT, title TEXT, time_created INT, time_updated INT); CREATE TABLE session_message(id TEXT, session_id TEXT, type TEXT, seq INT, time_created INT, time_updated INT, data TEXT);
  CREATE TABLE session_part(message_id TEXT, session_id TEXT, ordinal INT, type TEXT, data TEXT)`);
const row = (t, ...v) => oc.prepare(`INSERT INTO ${t} VALUES(${v.map(() => '?').join(',')})`).run(...v.map((x) => (x && typeof x === 'object' ? JSON.stringify(x) : x)));
row('session', 'oc1', null, '/w/shop', 'Old chat', M(1), M(2)); row('session_v2', 'oc1', null, '/w/shop', 'Old chat', M(1), M(6));
row('message', 'm1', 'oc1', M(1), M(1), { role: 'user' }); row('part', 'p1', 'm1', 'oc1', M(1), { type: 'text', text: 'Old question' });
row('message', 'm2', 'oc1', M(2), M(2), { role: 'assistant', modelID: 'big' }); row('part', 'p2', 'm2', 'oc1', M(2), { type: 'text', text: 'Old answer' });
const v2 = (sid, id, type, seq, n, data) => row('session_message', id, sid, type, seq, M(n), M(n), data);
v2('oc1', 'm1', 'user', 1, 1, { text: 'Old question' }); v2('oc1', 'm3', 'user', 3, 5, { text: 'New question' });
v2('oc1', 'm4', 'assistant', 4, 6, { model: { id: 'pickle' }, content: [{ type: 'text', text: 'New answer' }, { type: 'tool', name: 'write', state: { input: { filePath: '/w/shop/o.js' } } }] });

/* Antigravity: protobuf records in a database */
const vi = (n) => { const o = []; for (; n > 127; n = Math.floor(n / 128)) o.push((n % 128) | 128); return Buffer.from([...o, n]); };
const pb = (...l) => Buffer.concat(l.map(([k, v]) => { if (typeof v === 'number') return Buffer.concat([vi(k * 8), vi(v)]); const b = Buffer.from(v); return Buffer.concat([vi(k * 8 + 2), vi(b.length), b]); }));
const at = (n) => [5, pb([1, pb([1, M(n) / 1000], [2, 5e8])])];
const antigravity = (root, id, steps, { parent = '', title = '' } = {}) => {
  const dir = path.join(H, '.gemini', root); fs.mkdirSync(path.join(dir, 'conversations'), { recursive: true });
  const d = new DatabaseSync(path.join(dir, 'conversations', `${id}.db`));
  d.exec('CREATE TABLE trajectory_meta(trajectory_id text, cascade_id text); CREATE TABLE steps(idx integer, step_type integer, step_payload blob); CREATE TABLE trajectory_metadata_blob(id text, data blob)');
  d.prepare('INSERT INTO trajectory_meta VALUES(?,?)').run('t', id); d.prepare('INSERT INTO trajectory_metadata_blob VALUES(?,?)').run('main', pb([1, pb([1, 'file:///w/my%20shop'])], ...(parent ? [[5, parent]] : []), [7, 'file:///w/my%20shop']));
  steps.forEach(([type, data], i) => d.prepare('INSERT INTO steps VALUES(?,?,?)').run(i, type, data)); d.close();
  const l = new DatabaseSync(path.join(dir, 'conversation_summaries.db')); l.exec('CREATE TABLE IF NOT EXISTS conversation_summaries(conversation_id text, title text)'); l.prepare('INSERT INTO conversation_summaries VALUES(?,?)').run(id, title); l.close();
};
const asks = (n, t) => [14, pb([1, 14], at(n), [19, pb([2, t], [3, pb([1, t])])])], call = (name, args) => [7, pb([1, 'c'], [2, name], [3, JSON.stringify(args)])], answers = (n, t, ...calls) => [15, pb([1, 15], at(n), [20, pb(...(t ? [[1, t]] : []), ...calls)])];
const A1 = 'aaaaaaaa-0000-0000-0000-000000000001', A2 = 'aaaaaaaa-0000-0000-0000-000000000002', A3 = 'aaaaaaaa-0000-0000-0000-000000000003', A4 = 'aaaaaaaa-0000-0000-0000-000000000004', A5 = 'aaaaaaaa-0000-0000-0000-000000000005';
antigravity('antigravity', A1, [asks(1, 'Design the crêpe sign ☕'), answers(2, 'Looking.', call('read_file', { Path: '/w/my shop/a.md' })), [132, pb([1, 132], [140, 'unknown'])], answers(3, 'Sign done.', call('write_to_file', { TargetFile: 'file:///w/my%20shop/sign.svg' }), call('run_command', { CommandLine: 'open sign.svg' })), asks(4, 'Bigger please')], { title: 'Café sign' });
antigravity('antigravity', A2, [asks(2, 'Help out'), answers(2, 'Helped.')], { parent: A1 });
antigravity('antigravity', A4, []);
antigravity('antigravity', A5, [[14, Buffer.from([255, 255])]]);
put(`.gemini/antigravity/conversations/${A1}.pb`, 'locked'); put(`.gemini/antigravity/conversations/${A1}.trajectory.json`, JSON.stringify({ cascadeId: A1, steps: [{ userInput: { userResponse: 'Decoded copy' } }] }));
put('.gemini/antigravity/conversations/aaaaaaaa-0000-0000-0000-000000000009.pb', 'locked');
antigravity('antigravity-cli', A3, [asks(21, 'Name the new bakery please'), answers(22, 'Crumb.')]);

/* chats made in KARG, and the companies' own copies of them */
const wrap = (t) => `(What happened in this chat before you joined. Steps marked DONE have already run.\n…\n)\n\n${t}`;
copilotChat('cp-karg', 'Build the menu for the cafe', 'Menu built.', 10);
chat('k-copilot', { model: 'agent:copilot', cloud: { from: 0, sessions: { 'agent:copilot': { id: 'cp-karg', seen: 2 } }, live: 'agent:copilot' }, history: [u('Build the menu for the cafe'), a('Menu '), a('built.')] });
v2('oc2', 'n1', 'user', 1, 12, { text: wrap('Then test it') }); v2('oc2', 'n2', 'assistant', 2, 13, {}); row('session_part', 'n2', 'oc2', 0, 'text', { text: 'Tested.' }); row('session_v2', 'oc2', null, '/w/shop', 'x', M(12), M(13));
chat('k-mixed', { model: 'rank', cloud: { from: 2, sessions: { 'agent:claude': { id: 'cl1', seen: 4 }, 'agent:opencode': { id: 'oc2', seen: 9 } }, live: null },
  history: [u('Private one'), a('Stays here.'), u('Write the parser'), a('Half'), sw('Claude Code stopped: it reached its limit until 3:00 PM. OpenCode goes on from here.', 'OpenCode'), a(' and done.'), u('Then test it'), a('Tested.')] });
const cl = (type, uuid, n, content, x = {}) => ({ type, uuid, timestamp: T(n), cwd: '/w/shop', message: { role: type, content: type === 'user' ? content : [{ type: 'text', text: content }] }, ...x });
const old = put('.claude/projects/-w-shop/cl1.jsonl', lines([cl('user', 'x1', 11, 'Write the parser'), cl('assistant', 'x2', 11, 'Half'), cl('user', 'x3', 50, 'Typed in the terminal later'), cl('assistant', 'x4', 51, 'Answered there.')]));
fs.utimesSync(old, 1.79e9, 1.79e9);
const cx = (id, prompt, answer, n) => put(`.codex/sessions/2026/11/01/rollout-2026-11-01T10-20-00-${id}.jsonl`, lines([{ timestamp: T(n), type: 'session_meta', payload: { id, cwd: '/w/shop', creator_user_id: 'user-ABCD' } },
  ...[['UserMessage', prompt], ['AgentMessage', answer]].map(([type, text]) => ({ timestamp: T(n), type: 'event_msg', payload: { type: 'item_completed', turn_id: `t-${id}`, item: { type, content: [{ type: 'text', text }] } } }))]));
cx('cx-now', 'Explain the tax rules', 'Explained.', 20); cx('cx-lost', 'Explain the tax rules', 'Broke off.', 19); cx('cx-other', 'Something else entirely', 'Own chat.', 19);
chat('k-codex', { model: 'agent:chatgpt', cloud: { from: 0, sessions: { 'agent:chatgpt': { id: 'cx-now', seen: 2 } } }, history: [u('Explain the tax rules'), a('Explained.')] });
chat('k-anti', { model: 'agent:antigravity', cloud: { from: 0, sessions: { 'agent:antigravity': { id: A3, seen: 2 } } }, history: [u('Name the new bakery please'), a('Crumb.')] });
chat('k-local', { model: 'kern', history: [u('Rain?'), a('No.')] });
chat('k-back', { model: 'kern', cloud: { from: 0, sessions: { 'agent:grok': { id: 'gone', seen: 2 } } }, history: [u('A'), a('1'), sw('KARG 35B answers from here.'), u('B'), a('2'), u('C'), a('3')] });
chat('k-team', { model: 'rank', cloud: { from: 0, sessions: { 'agent:cursor': { id: 'none', seen: 2 } } }, history: [u('Plan it'), { type: 'switch', text: 'Planner is working, with Cursor (Cursor)', to_label: 'Planner', agent: 'p' }, a('Planned.')] });
const accounts = (ready) => put('Library/Application Support/KARG/ai-accounts.json', JSON.stringify({ ready }));
accounts(['agent:copilot', 'agent:antigravity', 'agent:claude']);

const { openDb, setMeta } = await import('../src/db.mjs');
const { sync } = await import('../src/sync.mjs');
const { shownAccounts } = await import('../src/accounts.mjs');
const { search, getTurn } = await import('../src/read.mjs');
const db = openDb();
const turns = (s) => db.prepare('SELECT * FROM turns WHERE session=? ORDER BY ts, id').all(s);
const said = (s) => turns(s).map((t) => [t.prompt, t.response]);
const session = (s) => db.prepare('SELECT * FROM sessions WHERE id=?').get(s);
const files = (s) => db.prepare("SELECT path FROM files JOIN turns ON turns.id=turn WHERE session=? AND op='write'").all(s).map((f) => f.path);
await sync(db);

test('reads the chats each tool saves, with no desktop app', () => {
  assert.deepEqual(db.prepare("SELECT path, error FROM seen WHERE error IS NOT NULL AND path NOT LIKE '%/.gemini/%'").all(), []);
  assert.deepEqual(said('copilot:cp-own'), [['Sort the imports', 'Sorted.']]); assert.deepEqual(files('copilot:cp-own'), ['/w/shop/a.js']);
  assert.equal(session('copilot:cp-own').title, 'Copilot: cp-own'); assert.equal(turns('copilot:cp-own')[0].model, 'gpt-x');
  assert.deepEqual(said('copilot:cp-long'), [['One', 'First'], ['Two', 'Second']], 'a chat split over two files is one chat');
  assert.deepEqual(said('grok:gr-own'), [['Check the prices', 'All good.\n\nChanged.'], ['Thanks', '']]); assert.deepEqual(files('grok:gr-own'), ['/w/shop/p.js']);
  assert.equal(session('grok:gr-own').title, 'Prices'); assert.equal(session('grok:gr-own').cwd, '/w/shop');
  assert.deepEqual(said('opencode:oc1'), [['Old question', 'Old answer'], ['New question', 'New answer']], 'both versions of the database, nothing twice'); assert.deepEqual(files('opencode:oc1'), ['/w/shop/o.js']);
  assert.deepEqual(said('cursor:cu-own'), [['Make it blue', 'It is blue.']]); assert.equal(turns('cursor:cu-own')[0].ts, M(5)); assert.deepEqual(files('cursor:cu-own'), ['/w/shop/c.css']);
  assert.deepEqual(said('cursor:cu-acp'), [['Add a cart', 'Cart added.']]); assert.equal(session('cursor:cu-acp').cwd, '/w/shop');
});
test('reads Antigravity chats without any other program', () => {
  const id = `antigravity:${A1}`, x = turns(id);
  assert.deepEqual(said(id), [['Design the crêpe sign ☕', 'Looking.\n\nSign done.'], ['Bigger please', '']]); assert.equal(x[0].ts, M(1) + 500);
  assert.deepEqual([session(id).title, session(id).cwd, session(id).project, session(id).kind], ['Café sign', '/w/my shop', 'my shop', 'main']);
  assert.deepEqual(files(id), ['/w/my shop/sign.svg']); assert.deepEqual(JSON.parse(x[0].tools).map((t) => t[0]), ['read_file', 'write_to_file', 'run_command']);
  assert.deepEqual([session(`antigravity:${A2}`).kind, session(`antigravity:${A2}`).parent], ['subagent', id]);
  assert.equal(session(`antigravity:${A4}`), undefined, 'an empty chat');
  assert.equal(session('karg:k-anti').account, 'antigravity:local'); assert.equal(session(`antigravity:${A3}`), undefined, 'made in KARG: shown once');
  const wrong = db.prepare('SELECT path, error FROM seen WHERE error IS NOT NULL ORDER BY path').all();
  assert.equal(wrong.length, 2); assert.match(wrong[0].error, /does not know yet/); assert.match(wrong[1].error, /^Older Antigravity chats need/);
});
test('a KARG chat is filed under the AI that answered', () => {
  const who = (id) => session(`karg:${id}`).account;
  assert.equal(who('k-copilot'), 'copilot:local'); assert.equal(turns('karg:k-copilot')[0].model, 'GitHub Copilot');
  assert.equal(who('k-local'), 'karg:local'); assert.equal(turns('karg:k-local')[0].model, 'kern');
  assert.equal(who('k-mixed'), 'opencode:local'); assert.deepEqual(turns('karg:k-mixed').map((t) => t.model), ['KARG', 'Claude Code, then OpenCode', 'OpenCode']);
  assert.equal(who('k-back'), 'karg:local'); assert.deepEqual(turns('karg:k-back').map((t) => t.model), ['Grok Build', 'kern', 'kern']);
  assert.equal(who('k-team'), 'cursor:local');
  assert.equal(who('k-codex'), 'codex:user-ABCD', 'the account the company\'s own file names');
  assert.equal(getTurn(db, turns('karg:k-copilot')[0].id).ai, 'copilot'); assert.equal(search(db, 'cafe')[0].ai, 'copilot');
});
test('no chat shows twice, and what was typed outside KARG stays', async () => {
  for (const id of ['copilot:cp-karg', 'opencode:oc2', 'codex:cx-now', 'codex:cx-lost']) assert.equal(session(id), undefined, id);
  assert.deepEqual(said('codex:cx-other'), [['Something else entirely', 'Own chat.']]);
  assert.deepEqual(said('claude:cl1'), [['Typed in the terminal later', 'Answered there.']]);
  assert.equal(search(db, 'cafe').length, 1);
  assert.equal(db.prepare('SELECT count(*) c FROM files WHERE turn NOT IN (SELECT id FROM turns)').get().c, 0);
  assert.equal((await sync(db)).added, 0);
  // The company's file changes again on its own, before KARG's does.
  copilotChat('cp-karg', 'Build the menu for the cafe', 'Menu built. ', 10); fs.appendFileSync(old, '\n'); await sync(db);
  assert.equal(session('copilot:cp-karg'), undefined); assert.equal(said('claude:cl1').length, 1);
});
test('a chat read before KARG saved it is taken out afterwards', async () => {
  copilotChat('cp-new', 'Draw the floor plan', 'Drawn.', 40); await sync(db); assert.ok(session('copilot:cp-new'));
  chat('k-new', { updated: M(45) / 1000, model: 'agent:copilot', cloud: { from: 0, sessions: { 'agent:copilot': { id: 'cp-new', seen: 2 } } }, history: [u('Draw the floor plan'), a('Drawn.')] }); await sync(db);
  assert.equal(session('copilot:cp-new'), undefined); assert.equal(search(db, 'floor plan').length, 1);
});
test('an answer that KARG did not save is kept', async () => {
  copilotChat('cp-cut', 'Write the long report now', 'All of the report.', 50);
  chat('k-cut', { updated: M(55) / 1000, model: 'agent:copilot', cloud: { from: 0, sessions: { 'agent:copilot': { id: 'cp-cut', seen: 1 } } }, history: [u('Write the long report now')] }); await sync(db);
  assert.equal(said('copilot:cp-cut')[0][1], 'All of the report.');
  copilotChat('cp-cut2', wrap('Write the second report now'), 'All of the second.', 50);
  chat('k-cut2', { updated: M(55) / 1000, model: 'agent:copilot', cloud: { from: 0, sessions: { 'agent:copilot': { id: 'cp-cut2', seen: 1 } } }, history: [u('Write the second report now')] }); await sync(db);
  assert.equal(said('copilot:cp-cut2')[0][1], 'All of the second.');
});
test('new OpenCode chats are found while OpenCode is open', async () => {
  const now = Date.now(); row('session_v2', 'oc3', null, '/w/shop', 'New session - x', now, now); row('session_message', 'q1', 'oc3', 'user', 1, now, now, { text: 'Live one' }); await sync(db);
  assert.equal(session('opencode:oc3').title, 'Live one');
});
test('an AI that is signed in shows before its first chat', async () => {
  const list = () => shownAccounts(db).map((x) => [x.label, x.prompts > 0]);
  accounts(['agent:copilot', 'agent:antigravity']); await sync(db); assert.equal(list().filter(([l]) => l === 'Antigravity').length, 1); assert.equal(list().filter(([l]) => l === 'GitHub Copilot').length, 1);
  db.prepare("DELETE FROM accounts WHERE source='grok'").run(); accounts(['agent:copilot', 'agent:grok']); db.prepare("UPDATE sessions SET account='other:x' WHERE source='grok'").run(); await sync(db);
  assert.ok(list().some(([l, n]) => l === 'Grok Build' && !n)); accounts(['agent:copilot']); await sync(db);
  assert.ok(!list().some(([l]) => l === 'Grok Build'), 'signed out and never used: gone from the list');
});
test('no sign-in reaches the history', () => {
  const all = fs.readdirSync(path.join(H, 'data')).map((f) => fs.readFileSync(path.join(H, 'data', f), 'latin1')).join('');
  assert.ok(!all.includes('secret-login') && !all.includes('do-not-read'));
});
test('KARG\'s older chats are read once more after the update', async () => {
  db.prepare("UPDATE sessions SET account='karg:local' WHERE id='karg:k-copilot'").run(); setMeta(db, 'karg-reader', ''); await sync(db);
  assert.equal(session('karg:k-copilot').account, 'copilot:local'); oc.close();
});
