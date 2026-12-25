// Copilot, Grok Build, OpenCode and Cursor: the chats their command-line tools save on this computer.
// Written from the makers' public code and from public readers of these files. None of the four was tried with the real program yet.
// Only chat files are opened. OpenCode keeps sign-ins in the same database as its chats, so only its chat tables are asked for.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fields, jsonl, ms, newTurn, say, short } from './common.mjs';

const home = (...p) => path.join(os.homedir(), ...p);
const local = (ctx, source, label) => { const id = ctx.account || `${source}:local`; ctx.addAccount({ id, source, label, detail: 'This computer' }); return id; };
const CHANGES = /^(write|edit|multi_?edit|create|str_?replace(_editor|_based_edit_tool)?|search_?replace|apply_?patch|delete|move|(write|edit|create|delete)_?file)$/i;
const READS = /^(read|view|open|read_?file|view_?file)$/i;

/** Notes one step, and the file it worked on when the step names one. */
function step(turn, name, input, kind = '') {
  const i = input && typeof input === 'object' ? input : {};
  turn.tools.push([String(name || kind || 'step'), short(i.description || i.command || i.file_path || i.filePath || i.path || i.target_file || i.pattern || i.query || i.url || input)]);
  const write = CHANGES.test(name) || /^(edit|delete|move)$/.test(kind), f = i.file_path || i.filePath || i.target_file || i.path;
  if (typeof f === 'string' && f && (write || READS.test(name) || kind === 'read')) turn.files.push({ path: f, op: write ? 'write' : 'read' });
}
const words = (c) => (typeof c === 'string' ? c : (Array.isArray(c) ? c : [c]).map((b) => (b?.type === 'text' ? b.text : /image/.test(b?.type) ? '[image]' : '')).filter(Boolean).join('\n'));

/* ---------- GitHub Copilot ---------- */
/** One value of Copilot's small workspace.yaml. */
function yaml(text, key) {
  const m = text.match(new RegExp(`^${key}:[ \\t]*(.*)$((?:\\n[ \\t]+.*)*)`, 'm'));
  if (!m) return '';
  const v = m[1].trim();
  if (/^[|>][+-]?$/.test(v)) return m[2].replace(/\s+/g, ' ').trim();
  if (v.startsWith('"')) try { return JSON.parse(v); } catch { /* as it is */ }
  return v.replace(/^'(.*)'$/, '$1');
}

export async function copilot(file, ctx) {
  const dir = path.dirname(file), own = path.basename(file) === 'events.jsonl';
  const s = { source: 'copilot', id: own ? path.basename(dir) : path.basename(file, '.jsonl'), kind: 'main', turns: [], account: local(ctx, 'copilot', 'GitHub Copilot') };
  let about = '';
  if (own) try { about = fs.readFileSync(path.join(dir, 'workspace.yaml'), 'utf8'); } catch { /* older versions have none */ }
  s.cwd = yaml(about, 'cwd'); s.title = yaml(about, 'name') || yaml(about, 'summary');
  // A long chat is moved into events.1.jsonl, events.2.jsonl and so on. The newest file then repeats some of their events, marked as a checkpoint.
  const older = own ? fs.readdirSync(dir).filter((f) => /^events\.\d+\.jsonl$/.test(f)).sort((a, b) => a.split('.')[1] - b.split('.')[1]) : [];
  let turn = null, model = '', n = 0;
  for (const f of [...older.map((x) => path.join(dir, x)), file]) for await (const o of jsonl(f)) {
    const d = o.data || {}, ts = ms(o.timestamp);
    if (o.checkpoint && older.length) continue;
    if (o.type === 'session.start') { s.cwd ||= d.context?.cwd || ''; model ||= d.selectedModel || ''; }
    else if (o.type === 'session.model_change') model = d.newModel || model;
    else if (o.agentId || d.parentToolCallId) continue; // a helper's own words
    else if (o.type === 'user.message') {
      if (/^(skill|system)/.test(d.source || '')) continue;
      s.turns.push(turn = newTurn(`${s.id}/${o.id || n}`, ts, words(d.content || '').trim())); n++; turn.model = model;
    } else if (o.type === 'assistant.message') {
      if (!turn) { s.turns.push(turn = newTurn(`${s.id}/${o.id || n}`, ts)); n++; }
      say(turn, words(d.content || '')); turn.model = d.model || model || turn.model;
      for (const t of d.toolRequests || []) step(turn, t.name, t.arguments);
    }
  }
  return [s];
}

/* ---------- Grok Build ---------- */
export async function grok(file, ctx) {
  const dir = path.dirname(file);
  let about = {};
  try { about = JSON.parse(fs.readFileSync(path.join(dir, 'summary.json'), 'utf8')); } catch { /* the chat can be read without it */ }
  const s = { source: 'grok', id: about.info?.id || path.basename(dir), kind: /^subagent/.test(about.session_kind || '') ? 'subagent' : 'main', turns: [], account: local(ctx, 'grok', 'Grok Build') };
  if (s.kind === 'subagent') s.parent = about.parent_session_id;
  s.cwd = about.info?.cwd || '';
  if (!s.cwd) { const d = path.basename(path.dirname(dir)); try { s.cwd = decodeURIComponent(d); } catch { s.cwd = ''; } if (!path.isAbsolute(s.cwd)) s.cwd = ''; }
  s.title = about.generated_title || about.session_summary || '';
  const model = typeof about.current_model_id === 'string' ? about.current_model_id : '';
  let turn = null, asking = false, key = '';
  const begin = (id, ts) => { s.turns.push(turn = newTurn(id || `${s.id}#${s.turns.length}`, ts)); turn.model = model; key = id; };
  for await (const o of jsonl(file)) {
    const p = o.params || o, u = p.update || {}, id = String(p._meta?.promptId || u._meta?.promptId || ''), ts = ms(o.timestamp || 0) || ms(about.created_at);
    if (u.sessionUpdate === 'user_message_chunk') {
      // A message can come in pieces. It is a new one when an answer came in between, or when it has another id.
      if (!turn || !asking || (id && id !== key)) begin(id, ts);
      asking = true; turn.prompt += words(u.content); continue;
    }
    if (!['agent_message_chunk', 'tool_call'].includes(u.sessionUpdate)) continue;
    if (!turn) begin(id, ts);
    if (u.sessionUpdate === 'agent_message_chunk') { if (turn.step && turn.response) turn.response += '\n\n'; turn.step = false; turn.response += words(u.content); }
    else {
      step(turn, u.title || u.kind, u.rawInput, u.kind); turn.step = true;
      for (const l of u.locations || []) if (l.path) turn.files.push({ path: l.path, op: /^(edit|delete|move)$/.test(u.kind) ? 'write' : 'read' });
    }
    asking = false;
  }
  for (const t of s.turns) t.prompt = asked(t.prompt);
  return [s];
}

/* ---------- OpenCode ---------- */
export async function opencode(file, ctx) {
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    db.exec('PRAGMA busy_timeout=3000');
    const has = (t) => !!db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?").get(t);
    const json = (t) => { try { return JSON.parse(t) || {}; } catch { return {}; } };
    const account = local(ctx, 'opencode', 'OpenCode'), since = ctx.since || 0, list = new Map();
    const old = has('session') && has('message') && has('part'), now = has('session_v2') && has('session_message'), parts = now && has('session_part');
    if (!old && !now) throw new Error('This version of OpenCode saves its chats in a way KARG Trace does not know yet.');
    // Version 2 copies the chats of version 1 and can leave parts out, so the older copy is read first and the newer one adds to it.
    for (const [on, sessions, messages] of [[old, 'session', 'message'], [now, 'session_v2', 'session_message']]) {
      if (!on) continue;
      for (const r of db.prepare(`SELECT id, parent_id, directory, title, time_created FROM ${sessions} WHERE time_updated>=? OR id IN (SELECT session_id FROM ${messages} WHERE time_updated>=?)`).all(since, since)) list.set(r.id, { ...list.get(r.id), ...r });
    }
    const v1 = old && db.prepare('SELECT id, time_created, data FROM message WHERE session_id=? ORDER BY time_created, id');
    const v1part = old && db.prepare('SELECT data FROM part WHERE message_id=? ORDER BY id');
    const v2 = now && db.prepare("SELECT id, type, time_created, data FROM session_message WHERE session_id=? AND type IN ('user','assistant') ORDER BY seq");
    const v2part = parts && db.prepare('SELECT type, data FROM session_part WHERE message_id=? ORDER BY ordinal');
    const out = [];
    for (const r of list.values()) {
      const s = { source: 'opencode', id: r.id, account, cwd: r.directory || '', title: /^New session - /.test(r.title || '') ? '' : r.title, kind: r.parent_id ? 'subagent' : 'main', parent: r.parent_id || undefined, turns: [] };
      const all = new Map();
      for (const m of v1 ? v1.all(r.id) : []) {
        const d = json(m.data), ps = v1part.all(m.id).map((p) => json(p.data));
        all.set(m.id, { id: m.id, ts: ms(m.time_created), user: d.role === 'user', text: d.role === 'user' ? ps.filter((p) => p.type === 'text' && !p.synthetic).map((p) => p.text).join('\n') : '', parts: ps, model: d.modelID || '' });
      }
      for (const m of v2 ? v2.all(r.id) : []) if (!all.has(m.id)) {
        const d = json(m.data), own = v2part ? v2part.all(m.id).map((p) => ({ ...json(p.data), type: p.type })) : [];
        all.set(m.id, { id: m.id, ts: ms(m.time_created), user: m.type === 'user', text: d.text || '', parts: own.length ? own : d.content || [], model: d.model?.id || '' });
      }
      let turn = null;
      for (const m of [...all.values()].sort((a, b) => a.ts - b.ts)) {
        if (m.user) { if (m.text.trim()) s.turns.push(turn = newTurn(m.id, m.ts, m.text.trim())); continue; }
        if (!turn) s.turns.push(turn = newTurn(m.id, m.ts));
        turn.model = m.model || turn.model;
        for (const p of m.parts) if (p.type === 'text' && !p.synthetic) say(turn, p.text); else if (p.type === 'tool') step(turn, p.tool || p.name, p.state?.input);
      }
      if (s.turns.length) out.push(s);
    }
    return out;
  } finally { db.close(); }
}

/* ---------- Cursor ---------- */
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function sentAt(text) {
  const m = /<timestamp>[A-Za-z]+, ([A-Z][a-z]{2}) (\d+), (\d{4}), (\d+):(\d\d) (AM|PM) \(UTC(?:([+-]\d+)(?::(\d\d))?)?\)<\/timestamp>/.exec(text);
  if (!m || !MONTHS.includes(m[1])) return 0;
  const zone = (Math.abs(m[7] || 0) * 60 + Number(m[8] || 0)) * (m[7]?.startsWith('-') ? -1 : 1);
  return Date.UTC(m[3], MONTHS.indexOf(m[1]), m[2], (m[4] % 12) + (m[6] === 'PM' ? 12 : 0), m[5]) - zone * 60000;
}
/** What the person typed, without what the tool wrapped around it. */
function asked(text) {
  const m = [...text.matchAll(/<user_query>([\s\S]*?)<\/user_query>/g)].map((x) => x[1].trim());
  return m.length ? m.join('\n\n') : text.trim();
}

/** Cursor's store: messages as JSON, and lists that give their order. Its settings row, which holds a key, is not read. */
function cursorStore(file) {
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    const said = new Map(), rest = [], order = new Set(); let cwd = '';
    for (const r of db.prepare('SELECT id, data FROM blobs ORDER BY rowid').all()) {
      const b = typeof r.data === 'string' ? Buffer.from(r.data) : Buffer.from(r.data || []);
      if (b[0] === 0x7b) said.set(r.id, b); else rest.push(b);
    }
    for (const b of rest) {
      const f = fields(b), ids = (f || []).filter(([k, v]) => k === 1 && v.length === 32).map(([, v]) => Buffer.from(v).toString('hex'));
      if (!ids.length || !ids.every((x) => said.has(x))) continue;
      for (const x of ids) order.add(x);
      const at = f.find(([k, v]) => k === 9 && typeof v !== 'number')?.[1];
      if (at) try { cwd = decodeURIComponent(Buffer.from(at).toString().replace(/^file:\/\//, '')); } catch { /* no folder */ }
    }
    const messages = [...order].map((x) => { try { return JSON.parse(said.get(x).toString()); } catch { return null; } }).filter(Boolean);
    if (said.size && !messages.length) throw new Error('This version of Cursor saves its chats in a way KARG Trace does not know yet.');
    return { messages, cwd: path.isAbsolute(cwd) ? cwd : '' };
  } finally { db.close(); }
}

/** Cursor names a project's folder after its path, with a dash for every slash. This finds the path that exists. */
function unfold(name) {
  const seg = name.split('-');
  const go = (dir, i) => {
    if (i >= seg.length) return dir;
    for (let j = i + 1; j <= seg.length; j++) for (const sep of ['-', '.', ' ', '_']) {
      const p = path.join(dir, seg.slice(i, j).join(sep));
      if (fs.existsSync(p)) { const r = go(p, j); if (r) return r; }
      if (j === i + 1) break;
    }
    return '';
  };
  return seg.length > 20 ? '' : go('/', 0);
}

export async function cursor(file, ctx) {
  const store = path.basename(file) === 'store.db', id = store ? path.basename(path.dirname(file)) : path.basename(file, '.jsonl');
  const s = { source: 'cursor', id, kind: 'main', turns: [], account: local(ctx, 'cursor', 'Cursor') }, st = fs.statSync(file);
  let messages = [];
  if (store) ({ messages, cwd: s.cwd } = cursorStore(file));
  else {
    for await (const o of jsonl(file)) messages.push({ role: o.role, content: o.message?.content ?? o.content });
    s.cwd = unfold(file.split(/[/\\]projects[/\\]/).pop().split(/[/\\]/)[0]);
    const up = file.split(/[/\\]/).slice(-3);
    if (up[1] === 'subagents') { s.kind = 'subagent'; s.parent = up[0]; }
  }
  let turn = null, ts = Math.round(Math.min(st.birthtimeMs || st.mtimeMs, st.mtimeMs)), n = 0;
  for (const m of messages) {
    const text = words(m.content);
    if (m.role === 'user') {
      const q = asked(text);
      if (!q || (!/<user_query>/.test(text) && /^\s*<[a-z_]+>/.test(text))) continue; // what Cursor adds by itself
      ts = sentAt(text) || ts; s.turns.push(turn = newTurn(`${id}#${n++}`, ts, q)); continue;
    }
    if (m.role !== 'assistant') continue;
    if (!turn) s.turns.push(turn = newTurn(`${id}#${n++}`, ts));
    say(turn, text);
    for (const b of Array.isArray(m.content) ? m.content : []) if (/^tool[-_](call|use)$/.test(b.type)) step(turn, b.toolName || b.name, b.args || b.input);
  }
  return [s];
}

/* ---------- where they are ---------- */
const data = () => process.env.XDG_DATA_HOME || home('.local/share');
export const AGENT_TOOLS = {
  copilot: {
    read: copilot, match: (f) => /[/\\]session-state[/\\]([^/\\]+[/\\]events|[^/\\]+)\.jsonl$/.test(f),
    roots: () => [path.join(process.env.COPILOT_HOME || home('.copilot'), 'session-state')], inside: (d) => ['session-state', ''].map((x) => path.join(d, x)),
  },
  grok: {
    read: grok, match: (f) => path.basename(f) === 'updates.jsonl',
    roots: () => [path.join(process.env.GROK_HOME || home('.grok'), 'sessions')], inside: (d) => ['sessions', ''].map((x) => path.join(d, x)),
  },
  opencode: { read: opencode, flat: true, match: (f) => /^opencode[^/\\]*\.db$/.test(path.basename(f)), roots: () => [path.join(data(), 'opencode')], inside: (d) => [d] },
  cursor: {
    read: cursor, match: (f) => /[/\\]agent-transcripts[/\\].*\.jsonl$/.test(f) || path.basename(f) === 'store.db',
    // Transcripts come first: a chat that has one is not read again from its store.
    roots: () => ['projects', 'chats', 'acp-sessions'].map((d) => home('.cursor', d)), inside: (d) => [d],
  },
};
