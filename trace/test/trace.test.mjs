import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
import { spawn, spawnSync } from 'node:child_process';

const H = fs.mkdtempSync(path.join(os.tmpdir(), 'karg-')), ROOT = path.resolve(import.meta.dirname, '..');
for (const k of ['CLAUDE_CONFIG_DIR', 'CODEX_HOME']) delete process.env[k];
process.env.HOME = H; process.env.KARG_TRACE_HOME = path.join(H, 'data');
const put = (f, v) => { const p = path.join(H, f); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, v); return p; };
const lines = (l) => l.map((o) => JSON.stringify(o)).join('\n') + '\n';
const T = (n) => new Date(Date.UTC(2026, 10, 1, 10, n)).toISOString();

const cu = (uuid, n, content, x = {}) => ({ type: 'user', uuid, timestamp: T(n), cwd: '/w/shop', sessionId: 'c1', message: { role: 'user', content }, ...x });
const ca = (uuid, n, content, x = {}) => ({ type: 'assistant', uuid, timestamp: T(n), cwd: '/w/shop', message: { model: 'claude-x', content }, ...x });
const c1 = put('.claude/projects/-w-shop/c1.jsonl', lines([
  cu('u1', 0, 'Fix the login page'), ca('a1', 1, [{ type: 'text', text: 'Looking.' }, { type: 'tool_use', name: 'Edit', input: { file_path: '/w/shop/login.js' } }]),
  cu('r1', 2, [{ type: 'tool_result', content: 'ok' }]), ca('a2', 3, [{ type: 'text', text: 'Fixed it.' }]),
  cu('m1', 4, 'hidden', { isMeta: true }), cu('n1', 4, '<task-notification>done</task-notification>'),
  cu('w1', 5, '<wake><message from="human" id="1">Now the &quot;cart&quot;</message></wake>'), ca('a3', 6, [{ type: 'text', text: 'Cart done. Key was sk-abcdefghijklmnopqrstuvwxyz123' }]),
  { type: 'ai-title', aiTitle: 'Login and cart' }]));
fs.utimesSync(c1, 1.79e9, 1.79e9);
put('.claude/projects/-w-shop/c1/subagents/agent-7.jsonl', lines([cu('s1', 1, 'Look up the docs', { isSidechain: true }), ca('s2', 2, [{ type: 'text', text: 'Found.' }], { isSidechain: true })]));
const item = (n, turn, type, text) => ({ timestamp: T(n), type: 'event_msg', payload: { type: 'item_completed', turn_id: turn, item: { type, content: [{ type: 'text', text }] } } });
const meta = (id, x = {}) => ({ timestamp: T(20), type: 'session_meta', payload: { id, cwd: '/w/shop', source: 'vscode', creator_user_id: 'user-ABCD', ...x } });
const raw = (n, turn, role, text) => ({ timestamp: T(n), type: 'response_item', payload: { type: 'message', role, content: [{ type: 'input_text', text }], internal_chat_message_metadata_passthrough: { turn_id: turn } } });
const main = [meta('x1'), { timestamp: T(20), type: 'event_msg', payload: { type: 'task_started', turn_id: 't1' } }, raw(21, 't1', 'user', '<environment_context>x</environment_context>'), item(21, 't1', 'UserMessage', 'Add checkout'), raw(21, 't1', 'user', 'Add checkout'), item(22, 't1', 'AgentMessage', 'Added.'), raw(22, 't1', 'assistant', 'Added.'),
  { timestamp: T(22), type: 'response_item', payload: { type: 'custom_tool_call', name: 'apply_patch', input: '*** Begin Patch\n*** Update File: /w/shop/login.js\n' } }];
put('.codex/sessions/2026/11/01/rollout-2026-11-01T10-20-00-x1.jsonl.zst', zlib.zstdCompressSync(Buffer.from(lines(main))));
put('.codex/sessions/2026/11/01/rollout-2026-11-01T10-30-00-x2.jsonl', lines([meta('x2', { source: { subagent: { thread_spawn: { parent_thread_id: 'x1', agent_path: '/root/audit' } } } }), ...main.slice(1), item(31, 't2', 'AgentMessage', 'Audit done.')]));
put('.codex/sessions/2026/01/01/rollout-2026-01-01T10-30-00-x0.jsonl', lines([meta('x0', { creator_user_id: undefined, cwd: `${H}/Documents/Codex/2026-01-01/hi` }), { timestamp: T(1), type: 'event_msg', payload: { type: 'user_message', message: 'Old one' } }, { timestamp: T(2), type: 'event_msg', payload: { type: 'agent_message', message: 'Old answer' } }, { timestamp: T(3), type: 'event_msg', payload: { type: 'user_message', message: 'Old two' } }]) + '{"half');
put('Library/Application Support/KARG/chats/k1/chat.json', JSON.stringify({ id: 'k1', title: 'Weather', folder: '/w/karg', created: 1793e6, updated: 1793000600, model: 'kern', history: [{ type: 'user', text: 'Rain?' }, { type: 'text', delta: 'N' }, { type: 'text', delta: 'o.' }, { type: 'done' }, { type: 'user', text: 'Sure?' }, { type: 'text', delta: 'Yes.' }] }));
put('.gemini/antigravity/conversations/22222222-2222-2222-2222-222222222222.trajectory.json', JSON.stringify({ cascadeId: 'g1', steps: [{ metadata: { createdAt: T(9) }, userInput: { userResponse: 'Health check' } }, { metadata: { createdAt: T(9) }, plannerResponse: { response: 'Now 503.' } }, { metadata: { createdAt: T(9) }, codeAction: { actionSpec: { command: { file: { absoluteUri: 'file:///w/api/h.go', workspaceUrisToRelativePaths: { 'file:///w/api': 'h.go' } } } } } }] }));
put('.gemini/antigravity/conversations/33333333-3333-3333-3333-333333333333.pb', 'coded');

const { openDb, setMeta } = await import('../src/db.mjs');
const { sync, importFile } = await import('../src/sync.mjs');
const { search, continueNote, getTurn } = await import('../src/read.mjs');
const db = openDb();
const turns = (s) => db.prepare('SELECT * FROM turns WHERE session=? ORDER BY ts, n').all(s);

test('reads every tool', async () => {
  await sync(db);
  const c = turns('claude:c1');
  assert.deepEqual(c.map((t) => t.prompt), ['Fix the login page', 'Now the "cart"']);
  assert.match(c[0].response, /Looking\.\n\nFixed it\./);
  assert.match(c[1].response, /\[secret hidden\]/);
  assert.equal(db.prepare("SELECT title FROM sessions WHERE id='claude:c1'").get().title, 'Login and cart');
  assert.deepEqual({ ...db.prepare("SELECT kind, parent FROM sessions WHERE id='claude:agent-7'").get() }, { kind: 'subagent', parent: 'claude:c1' });
  assert.deepEqual(turns('codex:x1').map((t) => [t.prompt, t.response]), [['Add checkout', 'Added.']]);
  assert.deepEqual(turns('codex:x2').map((t) => t.response), ['Audit done.'], 'a fork does not repeat its parent');
  assert.deepEqual(turns('codex:x0').map((t) => [t.prompt, t.response]), [['Old one', 'Old answer'], ['Old two', '']]);
  assert.equal(db.prepare("SELECT project FROM sessions WHERE id='codex:x0'").get().project, 'Codex chats');
  assert.deepEqual(turns('karg:k1').map((t) => t.response), ['No.', 'Yes.']);
  assert.equal(turns('antigravity:g1')[0].response, 'Now 503.');
  assert.match(db.prepare("SELECT error FROM seen WHERE path LIKE '%.pb'").get().error, /agy-reader/);
});
test('ties a file to every tool that touched it', () => {
  assert.equal(db.prepare("SELECT count(*) c FROM files WHERE path='/w/shop/login.js'").get().c, 2);
  assert.ok(getTurn(db, turns('claude:c1')[0].id).files.some((f) => f.uses === 2));
});
test('a second read changes nothing, and deleted originals stay on the map', async () => {
  const before = db.prepare('SELECT count(*) c FROM turns').get().c;
  assert.equal((await sync(db)).added, 0);
  fs.rmSync(c1); await sync(db);
  assert.equal(db.prepare('SELECT count(*) c FROM turns').get().c, before);
});
test('newest work crosses tools', () => {
  const note = continueNote(db, '/w/shop', {});
  assert.match(note, /NEWEST: "Add checkout" in Codex/); assert.match(note, /Earlier: "Login and cart" in Claude Code/);
  assert.match(continueNote(db, '/w/shop', { skip: 'x1' }), /NEWEST: "Login and cart"/);
  assert.match(continueNote(db, '/w/none', {}), /no chat for this folder/);
});
test('search', () => { assert.equal(search(db, 'check')[0].session.length > 0, true); assert.deepEqual(search(db, '"* OR ('), []); });
test('app exports', () => {
  const conv = [{ uuid: 'e1', name: 'Trip', account: { uuid: 'ac' }, chat_messages: [{ uuid: 'h', sender: 'human', text: 'Plan Rome', created_at: T(1) }, { uuid: 'i', sender: 'assistant', content: [{ type: 'text', text: 'Three days.' }], created_at: T(2) }] }];
  const files = { 'conversations.json': JSON.stringify(conv), 'users.json': JSON.stringify([{ uuid: 'ac', email_address: 'a@example.com' }]) };
  const local = [], dir = []; let pos = 0;
  for (const [name, text] of Object.entries(files)) {
    const d = zlib.deflateRawSync(text), n = Buffer.from(name), l = Buffer.alloc(30), c = Buffer.alloc(46);
    l.writeUInt32LE(0x04034b50); l.writeUInt16LE(8, 8); l.writeUInt16LE(n.length, 26); c.writeUInt32LE(0x02014b50); c.writeUInt16LE(8, 10); c.writeUInt32LE(d.length, 20); c.writeUInt16LE(n.length, 28); c.writeUInt32LE(pos, 42);
    local.push(l, n, d); dir.push(c, n); pos += 30 + n.length + d.length;
  }
  const D = Buffer.concat(dir), e = Buffer.alloc(22); e.writeUInt32LE(0x06054b50); e.writeUInt16LE(2, 10); e.writeUInt32LE(D.length, 12); e.writeUInt32LE(pos, 16);
  assert.deepEqual(importFile(db, put('claude.zip', Buffer.concat([...local, D, e])), 'claude.zip'), { sessions: 1, added: 1 });
  assert.equal(db.prepare("SELECT label FROM accounts WHERE id='claude-app:ac'").get().label, 'a@example.com');
  const node = (id, parent, role, text, t) => [id, { id, parent, message: role && { author: { role }, create_time: t, content: { content_type: 'text', parts: [text] } } }];
  const gpt = put('g.json', JSON.stringify([{ id: 'g', title: 'Soup', create_time: 1.79e9, mapping: Object.fromEntries([node('0', null), node('1', '0', 'user', 'Soup?', 1.79e9), node('2', '1', 'assistant', 'Leek.', 1.79e9 + 1), node('3', '0', 'user', 'Cold soup?', 1.79e9 + 9), node('4', '3', 'assistant', 'Gazpacho.', 1.79e9 + 10)]) }]));
  importFile(db, gpt, 'g.json');
  assert.deepEqual(turns('chatgpt:g').map((t) => [t.prompt, t.response]), [['Soup?', 'Leek.'], ['Cold soup?', 'Gazpacho.']]);
  assert.throws(() => importFile(db, put('bad.json', '{}'), 'bad.json'), /No chats/);
});
test('start hook prints the newest work and skips its own chat', () => {
  const run = (o) => spawnSync(process.execPath, ['--no-warnings', path.join(ROOT, 'src/hook.mjs')], { input: JSON.stringify(o), encoding: 'utf8' }).stdout;
  assert.match(run({ cwd: '/w/shop', session_id: 'c9', source: 'startup' }), /NEWEST: "Add checkout"/);
  assert.equal(run({ cwd: '/w/shop', source: 'resume' }), '');
  const short = spawnSync(process.execPath, ['--no-warnings', path.join(ROOT, 'src/hook.mjs'), '--short'], { input: '{"cwd":"/w/shop"}', encoding: 'utf8' }).stdout;
  assert.match(short, /^Newest chat: "Add checkout"/); assert.ok(short.length < 800);
});
test('MCP', async () => {
  const p = spawn(process.execPath, ['--no-warnings', path.join(ROOT, 'src/mcp.mjs')]); let out = '';
  p.stdout.on('data', (d) => (out += d));
  const ask = [['initialize', { protocolVersion: '2025-06-18' }], ['tools/list'], ['tools/call', { name: 'continue_work', arguments: { folder: '/w/shop' } }], ['tools/call', { name: 'record', arguments: { source: 'My AI', chat: 'z', folder: '/w/shop', prompt: 'Hi from another AI', response: 'Hello' } }], ['nope']];
  ask.forEach(([method, params], id) => p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n'));
  p.stdin.end(); await new Promise((r) => p.on('close', r));
  const r = out.trim().split('\n').map((l) => JSON.parse(l)).sort((a, b) => a.id - b.id);
  assert.equal(r[1].result.tools.length, 6); assert.match(r[2].result.content[0].text, /Add checkout/); assert.equal(r[4].error.code, -32601);
  assert.equal(search(db, 'another')[0].source, 'myai');
});
test('connecting keeps existing settings and can be undone', async () => {
  put('.claude/settings.json', '{"model":"x","hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"mine"}]}]}}');
  put('.codex/config.toml', 'model = "y"\n'); put('.gemini/GEMINI.md', 'My rule\n');
  const S = 'Library/Application Support/', J = {
    '.gemini/config/mcp_config.json': { mcpServers: { other: { command: 'o' } } }, [`${S}KARG/tools.json`]: { servers: { browser: { command: 'npx' } }, always: [] },
    [`${S}Claude/claude_desktop_config.json`]: { mcpServers: { mine: { command: 'm' } }, preferences: { a: 1 } }, '.cursor/mcp.json': { mcpServers: { mine: { url: 'u' } } },
    [`${S}Code/User/mcp.json`]: { servers: { mine: { url: 'u' } }, inputs: [] }, '.codeium/windsurf/mcp_config.json': { mcpServers: { mine: { serverUrl: 'u' } } },
    '.gemini/settings.json': { theme: 'dark' }, '.lmstudio/mcp.json': { mcpServers: { mine: { url: 'u' } } }, '.config/opencode/opencode.json': { model: 'z' } };
  for (const [f, v] of Object.entries(J)) put(f, JSON.stringify(v));
  const files = ['.claude/settings.json', '.codex/config.toml', '.gemini/GEMINI.md', ...Object.keys(J)].map((f) => path.join(H, f));
  const read = () => Object.fromEntries(files.map((f) => [path.relative(H, f), f.endsWith('json') ? JSON.parse(fs.readFileSync(f, 'utf8')) : fs.readFileSync(f, 'utf8')])), before = read();
  process.env.PATH = '';
  const { setConnection, connections } = await import('../src/connect.mjs');
  assert.ok(connections(db).every((c) => !c.on && c.privacy));
  for (const c of connections(db)) if (!c.local) assert.throws(() => setConnection(db, c.id, true), /Confirm this first/);
  assert.deepEqual(read(), before);
  assert.throws(() => setConnection(db, 'constructor', true, true), /Unknown tool/);
  for (let i = 0; i < 2; i++) for (const c of connections(db)) setConnection(db, c.id, true, true);
  const on = read();
  assert.equal(on['.claude/settings.json'].hooks.SessionStart.length, 2); assert.equal(on['.codex/config.toml'].match(/mcp_servers/g).length, 1);
  assert.ok(on[`${S}KARG/tools.json`].servers['karg-trace'].enabled);
  for (const [f, id] of [[`${S}Claude/claude_desktop_config.json`, 'claude-app'], ['.cursor/mcp.json', 'cursor'], ['.codeium/windsurf/mcp_config.json', 'windsurf'], ['.gemini/settings.json', 'gemini'], ['.lmstudio/mcp.json', 'lmstudio']])
    assert.deepEqual(on[f].mcpServers['karg-trace'].args.slice(-2), ['--app', id]);
  assert.equal(on[`${S}Code/User/mcp.json`].servers['karg-trace'].type, 'stdio'); assert.equal(on['.config/opencode/opencode.json'].mcp['karg-trace'].command.at(-1), 'opencode');
  assert.ok(connections(db).every((c) => c.on));
  for (const c of connections(db)) setConnection(db, c.id, false);
  assert.deepEqual(read(), before); assert.ok(connections(db).every((c) => !c.on));
  const K = 'Library/Application Support/KARG/', kargOn = () => connections(db).find((c) => c.id === 'karg').on;
  setConnection(db, 'karg', true); put(`${K}history-change.json`, '{"server":null,"note":null}'); assert.equal(kargOn(), false); // waiting for KARG to start again
  setConnection(db, 'karg', false); assert.ok(!fs.existsSync(path.join(H, K, 'history-change.json')));
  put('.cursor/mcp.json', '{ // a comment\n}');
  assert.throws(() => setConnection(db, 'cursor', true, true), /not valid JSON/); assert.equal(fs.readFileSync(path.join(H, '.cursor/mcp.json'), 'utf8'), '{ // a comment\n}');
});
test('an app that is off gets nothing, even while it is still connected', async () => {
  const { setShared, lastUsed } = await import('../src/share.mjs');
  const p = spawn(process.execPath, ['--no-warnings', path.join(ROOT, 'src/mcp.mjs'), '--app', 'cursor']), waiting = [];
  let rest = ''; p.stdout.on('data', (d) => { rest += d; for (let i; (i = rest.indexOf('\n')) >= 0; rest = rest.slice(i + 1)) waiting.shift()(JSON.parse(rest.slice(0, i)).result); });
  const ask = (name, args) => new Promise((r) => { waiting.push(r); p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }) + '\n'); });
  for (const [n, a] of [['continue_work', {}], ['search_history', { query: 'cart' }], ['recent_chats', {}], ['read_chat', { chat: 'claude:c1' }], ['file_history', { path: 'login.js' }], ['record', { source: 'x', chat: 'x', prompt: 'x', response: 'x' }]]) {
    const r = await ask(n, a); assert.ok(r.isError); assert.match(r.content[0].text, /not allowed/);
  }
  setShared(db, 'cursor', true); assert.match((await ask('search_history', { query: 'cart' })).content[0].text, /Login and cart/); assert.ok(lastUsed(db, 'cursor'));
  setShared(db, 'cursor', false); assert.ok((await ask('search_history', { query: 'cart' })).isError);
  p.stdin.end();
  const hook = (id) => spawnSync(process.execPath, ['--no-warnings', path.join(ROOT, 'src/hook.mjs'), '--app', id], { input: '{"cwd":"/w/shop"}', encoding: 'utf8' }).stdout;
  assert.equal(hook('codex'), ''); setShared(db, 'codex', true); assert.match(hook('codex'), /NEWEST/); setShared(db, 'codex', false);
});
test('web server', async (t) => {
  const PORT = 4799, p = spawn(process.execPath, ['--no-warnings', path.join(ROOT, 'src/server.mjs')], { env: { ...process.env, KARG_TRACE_PORT: PORT } });
  t.after(() => p.kill());
  await new Promise((r) => p.stdout.once('data', r));
  const url = `http://127.0.0.1:${PORT}/api/`, post = (n, b, h = {}) => fetch(url + n, { method: 'POST', body: JSON.stringify(b), headers: h });
  assert.equal((await fetch(url + 'graph')).status, 401);
  assert.equal((await post('signin', { name: 'J', pass: 'short' })).status, 400);
  const inn = await post('signin', { name: 'J', pass: 'long enough' }), headers = { cookie: inn.headers.get('set-cookie').split(';')[0] };
  assert.equal((await post('signin', { pass: 'wrong pass' })).status, 401);
  assert.equal((await post('signin', { pass: 'x' }, { origin: 'http://evil.example' })).status, 403);
  const g = await (await fetch(url + 'graph', { headers })).json(), rows = new Uint32Array(await (await fetch(url + 'dots', { headers })).arrayBuffer());
  const { build } = await import('../public/layout.js'), m = build(g, rows);
  assert.ok(m.prompts === rows.length / 4 && m.pos.every(Number.isFinite) && m.lines.pos.every(Number.isFinite));
  assert.equal(g.sessions.filter((s) => s.newest && s.project === 'shop').length, 1);
  const auth = { authorization: `Bearer ${(await (await fetch(url + 'setup', { headers })).json()).key}` };
  assert.equal((await fetch(url + 'latest?folder=/w/shop', { headers: auth })).status, 403);
  assert.equal((await post('connect', { tool: 'other', on: true }, headers)).status, 500);
  assert.equal((await post('connect', { tool: 'other', on: true, agreed: true }, headers)).status, 200);
  assert.match((await (await fetch(url + 'latest?folder=/w/shop', { headers: auth })).json()).note, /NEWEST/);
  assert.equal((await fetch(url + 'setup', { headers: auth })).status, 401);
  assert.equal((await fetch(`http://127.0.0.1:${PORT}/..%2fsrc/db.mjs`)).status, 404);
});
