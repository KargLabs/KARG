// Each adapter turns one tool's own files into the same shape:
// { source, id, account, project?, cwd?, title?, kind, parent?, turns: [{ uid, ts, prompt, response, model, tools, files }] }
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { readZip } from './zip.mjs';
import { jsonl, ms, newTurn, say, short } from './common.mjs';
import { AGENT_TOOLS } from './agents.mjs';
import { antigravityChat } from './antigravity.mjs';

const home = (...p) => path.join(os.homedir(), ...p);
/** What a tool's chats are filed under when the file does not say which account they belong to. */
const LOCAL = { claude: 'Claude Code (account not recorded)', codex: 'Codex (account not recorded)' };
const WRITES = /^(Write|Edit|MultiEdit|NotebookEdit|Artifact|SendUserFile|apply_patch|write_file|edit_file|create_file)$/i;
function* walk(dir, depth = 9) {
  let list;
  try { list = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
  for (const e of list) {
    const p = path.join(dir, e.name);
    if (e.isDirectory() && depth && e.name !== 'node_modules') yield* walk(p, depth - 1);
    else if (e.isFile()) yield p;
  }
}

/* ---------- Claude Code ---------- */
function claudePrompt(content) {
  const parts = typeof content === 'string' ? [content] : (Array.isArray(content) ? content : []).map((b) =>
    b.type === 'text' ? b.text : b.type === 'image' ? '[image]' : b.type === 'document' ? '[document]' : '');
  let text = parts.filter(Boolean).join('\n').replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, '').trim();
  const cmd = text.match(/<command-name>([\s\S]*?)<\/command-name>/);
  // Notices written by a program are not prompts. When one carries a person's own words, only those words are kept.
  if (/^(<(task-notification|relay|wake|coordinator-relay|project_claude_message)\b|This session is being continued from|\[auto-continue\])/.test(text) || /<message\b[^>]*from="human"/.test(text)) {
    const words = [...text.matchAll(/<(message)\b[^>]*from="human"[^>]*>([\s\S]*?)<\/message>|<(cited)\b[^>]*author="user"[^>]*>([\s\S]*?)<\/cited>/g)].map((m) => (m[2] || m[4] || '').trim());
    return [...new Set(words)].filter(Boolean).join('\n\n').replace(/&(lt|gt|quot|#34|#39|amp);/g, (_, e) => ({ lt: '<', gt: '>', quot: '"', '#34': '"', '#39': "'", amp: '&' })[e]);
  }
  if (cmd) text = `${cmd[1].trim()} ${(text.match(/<command-args>([\s\S]*?)<\/command-args>/)?.[1] || '').trim()}`.trim();
  return /^<(local-command|bash-std)/.test(text) ? '' : text;
}

function signedInClaude() {
  const dir = process.env.CLAUDE_CONFIG_DIR;
  try { return JSON.parse(fs.readFileSync(dir ? path.join(dir, '.claude.json') : home('.claude.json'), 'utf8')).oauthAccount?.emailAddress; } catch { return ''; }
}

async function claudeCode(file, ctx) {
  const sub = /[/\\]subagents[/\\]/.test(file);
  const s = { source: 'claude', id: path.basename(file, '.jsonl'), kind: sub ? 'subagent' : 'main', turns: [] };
  if (sub) s.parent = file.split(/[/\\]subagents[/\\]/)[0].split(/[/\\]/).pop();
  let turn = null, title = '';
  for await (const o of jsonl(file)) {
    if (o.type === 'summary' && o.summary) title ||= o.summary;
    else if (o.type === 'ai-title' && o.aiTitle) title = o.aiTitle;
    else if (o.type === 'custom-title' && o.customTitle) { title = o.customTitle; s.named = true; }
    if (o.type !== 'user' && o.type !== 'assistant') continue;
    if (o.isSidechain && !sub) continue;
    if (o.cwd) s.cwd ||= o.cwd;
    const c = o.message?.content;
    if (o.type === 'user') {
      if (o.isMeta || o.isCompactSummary) continue;
      const prompt = claudePrompt(c);
      if (prompt) s.turns.push(turn = newTurn(o.uuid, ms(o.timestamp), prompt));
      continue;
    }
    if (!turn) s.turns.push(turn = newTurn(o.uuid, ms(o.timestamp)));
    if (o.message?.model && o.message.model !== '<synthetic>') turn.model = o.message.model;
    for (const b of Array.isArray(c) ? c : [{ type: 'text', text: c }]) {
      if (b.type === 'text') say(turn, b.text);
      if (b.type !== 'tool_use') continue;
      const i = b.input || {}, f = i.file_path || i.notebook_path;
      turn.tools.push([b.name, short(i.description || i.command || f || i.pattern || i.query || i.url || i)]);
      if (typeof f === 'string') turn.files.push({ path: f, op: WRITES.test(b.name) ? 'write' : 'read' });
    }
  }
  s.title = title;
  // Claude Code does not write the account into a chat. A chat that is active right now belongs to whoever is signed in.
  const live = !ctx.account && Date.now() - fs.statSync(file).mtimeMs < 15 * 60000 && signedInClaude();
  s.account = ctx.account || (live ? `claude:${live}` : 'claude:local');
  ctx.addAccount({ id: s.account, source: 'claude', label: live || LOCAL.claude, detail: 'This computer' });
  return [s];
}

/* ---------- Codex ---------- */
const injected = (t) => /^\s*(<[a-z_]+>|# AGENTS\.md|<environment_context)/.test(t);
const texts = (c) => (Array.isArray(c) ? c : []).map((b) => b.text || (/image/i.test(b.type) ? '[image]' : '')).filter(Boolean).join('\n');

async function codex(file, ctx) {
  const s = { source: 'codex', id: '', kind: 'main', turns: [] };
  // Codex has written the same messages in three ways over time. Read all three, then keep the best one per turn.
  const groups = new Map();
  let current = 'start', model = '', user = '';
  const group = (id, ts) => {
    const k = id || current;
    if (!groups.has(k)) groups.set(k, { id: k, ts, model, item: [], event: [], raw: [], act: [] });
    return groups.get(k);
  };
  for await (const o of jsonl(file)) {
    const p = o.payload || {}, ts = ms(o.timestamp);
    if (o.type === 'session_meta') {
      if (s.id) continue; // a forked session repeats its parent's header
      s.id = p.id; s.cwd = p.cwd; user = p.creator_user_id || p.creator_account_id || '';
      const from = p.source?.subagent;
      s.parent = p.parent_thread_id || from?.thread_spawn?.parent_thread_id;
      if (from) { s.kind = from.other === 'guardian' ? 'review' : 'subagent'; s.title = from.thread_spawn?.agent_path?.split('/').pop(); }
    } else if (o.type === 'turn_context') { current = p.turn_id || current; model = p.model || model; group(current, ts).model = model; }
    else if (o.type === 'event_msg') {
      if (p.type === 'task_started') { current = p.turn_id || current; group(current, ts); }
      else if (p.type === 'user_message') {
        // Very old files have no turn ids, so each message starts its own turn.
        if (current === 'start' || current.startsWith('m')) current = `m${groups.size}`;
        group(current, ts).event.push(['user', p.message, ts]);
      } else if (p.type === 'agent_message') group('', ts).event.push(['assistant', p.message, ts]);
      else if (p.type === 'item_completed') {
        const i = p.item || {}, g = group(p.turn_id, ts);
        if (i.type === 'UserMessage') g.item.push(['user', texts(i.content), ts]);
        else if (i.type === 'AgentMessage') g.item.push(['assistant', texts(i.content), ts]);
        else if (i.type === 'FileChange') for (const f of Object.keys(i.changes || {})) g.act.push([ts, null, { path: f, op: 'write' }]);
        else if (i.type === 'ImageView' && i.path) g.act.push([ts, null, { path: i.path, op: 'read' }]);
        else if (i.type === 'Extension' && i.savedPath) g.act.push([ts, null, { path: i.savedPath, op: 'write' }]);
        else if (i.type === 'WebSearch') g.act.push([ts, ['web_search', short(i.query)]]);
      }
    } else if (o.type === 'response_item') {
      const g = group(p.internal_chat_message_metadata_passthrough?.turn_id, ts);
      if (p.type === 'message' && p.role !== 'developer' && p.role !== 'system') {
        const t = texts(p.content);
        if (p.role === 'assistant' || !injected(t)) g.raw.push([p.role, t, ts]);
      } else if (p.type === 'function_call' || p.type === 'custom_tool_call') {
        const arg = p.arguments || p.input || '';
        g.act.push([ts, [p.name, short(arg)]]);
        if (p.name === 'apply_patch') for (const m of arg.matchAll(/^\*\*\* (?:Add|Update|Delete) File: (.+)$/gm)) g.act.push([ts, null, { path: m[1].trim(), op: 'write' }]);
      }
    }
  }
  if (!s.id) return [];
  for (const g of groups.values()) {
    const has = (l, role) => l.some((m) => m[0] === role);
    const pick = (role) => [g.item, g.event, g.raw].find((l) => has(l, role)) || [];
    const flow = [
      ...pick('user').filter((m) => m[0] === 'user' && m[1] && !injected(m[1])),
      ...pick('assistant').filter((m) => m[0] === 'assistant'),
      ...g.act.map((a) => ['act', a, a[0]]),
    ].map((m, i) => [...m, i]).sort((a, b) => a[2] - b[2] || a[3] - b[3]);
    let turn = null, n = 0;
    // Copied turns keep their id, so a fork is recognized as the same prompt. "start" is only unique per session.
    const base = /^(start|m\d+)$/.test(g.id) ? `${s.id}/${g.id}` : g.id;
    const start = (ts, prompt) => { s.turns.push(turn = newTurn(`${base}#${n++}`, ts || g.ts, prompt)); turn.model = g.model; };
    for (const [role, body, ts] of flow) {
      if (role === 'user') { start(ts, body.trim()); continue; }
      if (!turn) start(ts, '');
      if (role === 'assistant') say(turn, body);
      else { if (body[1]) turn.tools.push(body[1]); if (body[2]) turn.files.push(body[2]); }
    }
  }
  s.turns.sort((a, b) => a.ts - b.ts);
  // The Codex app makes a dated folder for each chat that has no project.
  if (/[/\\]Documents[/\\]Codex[/\\]\d{4}-/.test(s.cwd || '')) s.project = 'Codex chats';
  s.account = ctx.account || (user ? `codex:${user}` : 'codex:local');
  ctx.addAccount({ id: s.account, source: 'codex', label: user ? `Codex account ${user.slice(-4)}` : LOCAL.codex, detail: 'This computer' });
  return [s];
}

/* ---------- KARG ---------- */
/** The AIs a person can sign in to through KARG: KARG's id and name for each, and the tool it is here. */
export const SIGNED_IN = {
  'agent:claude': ['claude', 'Claude Code'], 'agent:chatgpt': ['codex', 'ChatGPT (Codex)'], 'agent:antigravity': ['antigravity', 'Antigravity'], 'agent:copilot': ['copilot', 'GitHub Copilot'],
  'agent:cursor': ['cursor', 'Cursor'], 'agent:opencode': ['opencode', 'OpenCode'], 'agent:grok': ['grok', 'Grok Build'],
};
const byLabel = new Map(Object.entries(SIGNED_IN).map(([id, [, label]]) => [label, id]));
/** Who a line like "Cursor answers from here." hands the chat to: an AI's id, '' for KARG's own model, or undefined when it does not say. */
function handedTo(text) {
  const m = /^(.+?) answers from here\.$/.exec(text) || /\. (.+?) goes on from here\.$/.exec(text) || / is working, with (.+?)(?: \([^()]*\))?$/.exec(text);
  if (!m) return undefined;
  return [...byLabel].find(([label]) => m[1] === label || m[1].endsWith(`. ${label}`))?.[1] || '';
}

async function karg(file, ctx) {
  const o = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (!Array.isArray(o.history)) return [];
  const s = { source: 'karg', id: String(o.id), cwd: o.folder || '', title: o.title, kind: 'main', turns: [], project: typeof o.project === 'string' ? o.project : '' };
  const from = ms(o.created), to = Math.max(from, ms(o.updated)), total = o.history.filter((e) => e.type === 'user').length;
  const own = SIGNED_IN[o.model] || o.model === 'rank' ? 'KARG' : String(o.model || ''), cloud = o.cloud && typeof o.cloud === 'object' ? o.cloud : null;
  const used = Object.entries(cloud?.sessions || {}).filter(([k]) => SIGNED_IN[k]);
  // Before the first hand-over, a chat was answered by the AI it began with. What came before cloud.from stayed on this Mac.
  const first = used[0]?.[0] || (SIGNED_IN[o.model] ? o.model : ''), start = Number(cloud?.from) || 0;
  let turn = null, who = '', told = false;
  const answers = () => { const name = who ? SIGNED_IN[who][1] : own; turn.by ||= []; if (turn.by.at(-1) !== who) { turn.by.push(who); turn.model = turn.model && turn.model !== name ? `${turn.model}, then ${name}` : name; } };
  for (const [i, e] of o.history.entries()) {
    if (!told && cloud && i >= start) who = first;
    if (e.type === 'switch') {
      const next = handedTo(String(e.text || ''));
      const stopped = !told && byLabel.get(/^(.+?) stopped: /.exec(e.text || '')?.[1]);
      if (stopped && turn) { for (const t of s.turns) if (t.by?.includes(first) && first !== stopped) { t.by = [stopped]; t.model = SIGNED_IN[stopped][1]; } }
      if (next !== undefined) { who = next; told = true; }
    } else if (e.type === 'user') {
      // KARG saves only the start and end time of a chat, so the prompts in between are spread evenly.
      const n = s.turns.length;
      s.turns.push(turn = newTurn(`${o.id}#${n}`, Math.round(from + ((to - from) * n) / Math.max(1, total)), e.text || (e.images?.length ? '[image]' : '')));
      for (const f of [...(e.files || []), ...(e.images || [])]) { const p = typeof f === 'string' ? f : f?.path; if (p && p.length < 1000 && !p.startsWith('data:')) turn.files.push({ path: p, op: 'read' }); }
    } else if (!turn) continue;
    else if (e.type === 'text') { turn.response += e.delta || ''; answers(); }
    else if (e.type === 'tool') { turn.tools.push([e.name, short(e.args)]); answers(); }
    else if (e.type === 'tool_result' && e.file) { const p = typeof e.file === 'string' ? e.file : e.file.path; if (p) turn.files.push({ path: p, op: 'write' }); }
  }
  for (const t of s.turns) if (!t.by) t.model = own;
  // The chat goes under the AI that answered most of it, and under the later one when two are even.
  const score = new Map();
  for (const t of s.turns) for (const w of new Set(t.by || [])) { const n = (score.get(w) || 0) + 1; score.delete(w); score.set(w, n); }
  const most = [...score].reduce((a, b) => (b[1] >= a[1] ? b : a), ['', 0])[0];
  const [source, label] = SIGNED_IN[most] || ['karg', 'KARG'];
  s.account = ctx.account || `${source}:local`;
  ctx.addAccount({ id: s.account, source, label: LOCAL[source] || label, detail: 'This computer' });
  // The company's own tool saves the same chat again, under these ids.
  s.copies = used.filter(([, v]) => v?.id).map(([k, v]) => `${SIGNED_IN[k][0]}:${v.id}`);
  s.until = to;
  return [s];
}

/* ---------- Antigravity ---------- */
// Its chats are read directly. Only the oldest ones, which Antigravity locked, need the open source agy-reader (MIT), when it is installed.
export function agyReader() {
  return ['/opt/homebrew/bin', '/usr/local/bin', home('.local/bin'), home('go/bin'), ...(process.env.PATH || '').split(path.delimiter)]
    .map((d) => path.join(d, 'agy-reader')).find((p) => { try { fs.accessSync(p, fs.constants.X_OK); return true; } catch { return false; } });
}

export function antigravityTrajectory(o, id, ctx) {
  const account = ctx.account || 'antigravity:local';
  ctx.addAccount({ id: account, source: 'antigravity', label: 'Antigravity', detail: 'This computer' });
  const s = { source: 'antigravity', id: o.cascadeId || id, account, kind: o.agyReader?.parentCascadeId ? 'subagent' : 'main', parent: o.agyReader?.parentCascadeId, turns: [] };
  const local = (u) => { try { return decodeURIComponent(String(u).replace(/^file:\/\//, '')); } catch { return String(u); } };
  let turn = null;
  (o.steps || []).forEach((step, n) => {
    const ts = ms(step.metadata?.createdAt);
    if (step.userInput) { s.turns.push(turn = newTurn(`${s.id}#${n}`, ts, step.userInput.userResponse || (step.userInput.items || []).map((i) => i.text).filter(Boolean).join('\n'))); return; }
    if (!turn) s.turns.push(turn = newTurn(`${s.id}#${n}`, ts));
    say(turn, step.plannerResponse?.response);
    const uri = step.codeAction?.actionSpec?.command?.file?.absoluteUri;
    if (uri) {
      turn.files.push({ path: local(uri), op: 'write' });
      s.cwd ||= local(Object.keys(step.codeAction.actionSpec.command.file.workspaceUrisToRelativePaths || {})[0] || '');
      turn.tools.push(['edit', short(step.codeAction.description || local(uri))]);
    }
    if (step.runCommand) { s.cwd ||= step.runCommand.cwd; turn.tools.push(['command', short(step.runCommand.commandLine)]); }
  });
  return [s];
}

async function antigravity(file, ctx) {
  const id = path.basename(file).split('.')[0];
  if (file.endsWith('.json')) return antigravityTrajectory(JSON.parse(fs.readFileSync(file, 'utf8')), id, ctx);
  const reader = agyReader();
  if (file.endsWith('.db')) {
    const account = ctx.account || 'antigravity:local';
    ctx.addAccount({ id: account, source: 'antigravity', label: 'Antigravity', detail: 'This computer' });
    try { return [antigravityChat(file, id, account)]; } catch (e) { if (!reader) { e.retry = /locked|busy/i.test(e.message); throw e; } }
  }
  if (!reader) { const e = new Error('Older Antigravity chats need the free agy-reader tool to be read.'); e.retry = true; throw e; }
  const out = execFileSync(reader, ['export-offline', '--format=json', file], { maxBuffer: 1 << 29, timeout: 120000, stdio: ['ignore', 'pipe', 'pipe'] });
  return antigravityTrajectory(JSON.parse(out), id, ctx);
}

/* ---------- Exports from the Claude and ChatGPT apps ---------- */
export function claudeExport(list, users, ctx) {
  const who = new Map(users.map((u) => [u.uuid, u.email_address || u.full_name]));
  return list.map((c) => {
    const uid = c.account?.uuid || users[0]?.uuid || 'export';
    const account = ctx.account || `claude-app:${uid}`;
    ctx.addAccount({ id: account, source: 'claude-app', label: who.get(uid) || 'Claude app', detail: 'Imported export' });
    const s = { source: 'claude-app', id: c.uuid, account, project: c.project?.name || 'Claude chats', title: c.name, kind: 'main', turns: [] };
    let turn = null;
    for (const m of c.chat_messages || []) {
      const text = m.text || texts(m.content);
      if (m.sender === 'human') {
        s.turns.push(turn = newTurn(m.uuid, ms(m.created_at), text));
        for (const f of [...(m.attachments || []), ...(m.files || [])]) if (f.file_name) turn.files.push({ path: f.file_name, op: 'read' });
        continue;
      }
      if (!turn) s.turns.push(turn = newTurn(m.uuid, ms(m.created_at)));
      say(turn, text);
      for (const b of m.content || []) if (b.type === 'tool_use') {
        turn.tools.push([b.name, short(b.input?.title || b.input)]);
        if (b.name === 'artifacts' && b.input?.id) turn.files.push({ path: `${c.uuid}/artifact/${b.input.title || b.input.id}`, op: 'write' });
      }
    }
    return s;
  });
}

export function chatgptExport(list, user, ctx) {
  const account = ctx.account || `chatgpt:${user?.id || 'export'}`;
  ctx.addAccount({ id: account, source: 'chatgpt', label: user?.email || 'ChatGPT', detail: 'Imported export' });
  return list.map((c) => {
    const id = c.id || c.conversation_id;
    const s = { source: 'chatgpt', id, account, project: 'ChatGPT chats', title: c.title, kind: 'main', turns: [] };
    const map = c.mapping || {}, turns = new Map();
    // Edited prompts create branches. Every branch is kept, and each answer goes to the prompt it belongs to.
    const nodes = Object.values(map).filter((n) => n.message?.content).sort((a, b) => (a.message.create_time || 0) - (b.message.create_time || 0));
    const body = (m) => (m.content.parts || [m.content.text]).map((p) => (typeof p === 'string' ? p : p?.text || (p?.asset_pointer ? '[image]' : ''))).filter(Boolean).join('\n');
    for (const n of nodes) if (n.message.author?.role === 'user' && body(n.message)) {
      const t = newTurn(n.id, ms(n.message.create_time || c.create_time), body(n.message));
      turns.set(n.id, t); s.turns.push(t);
    }
    for (const n of nodes) if (n.message.author?.role === 'assistant' && ['text', 'multimodal_text', 'code'].includes(n.message.content.content_type)) {
      let up = map[n.parent];
      while (up && !turns.has(up.id)) up = map[up.parent];
      if (!up) continue;
      const t = turns.get(up.id);
      t.model ||= n.message.metadata?.model_slug || '';
      if (n.message.recipient && n.message.recipient !== 'all') t.tools.push([n.message.recipient, short(body(n.message))]);
      else say(t, body(n.message));
    }
    return s;
  });
}

const parse = (t, fallback) => { try { return JSON.parse(t); } catch { return fallback; } };

/** Reads a file the person added by hand: an export .zip, a conversations.json, or a plain list of role/content messages. */
export function importExport(file, name, ctx) {
  const zip = fs.readFileSync(file).subarray(0, 2).toString() === 'PK';
  const parts = zip ? readZip(file, /(^|\/)(conversations[^/]*|users?|projects)\.json$/) : [{ name: 'conversations.json', text: fs.readFileSync(file, 'utf8') }];
  const pickJson = (re) => parts.filter((p) => re.test(p.name)).flatMap((p) => parse(p.text, []));
  const convs = pickJson(/conversations[^/]*\.json$/);
  if (convs[0]?.chat_messages || convs[0]?.uuid) return claudeExport(convs, pickJson(/users\.json$/), ctx);
  if (convs[0]?.mapping) return chatgptExport(convs, pickJson(/user\.json$/)[0], ctx);
  const msgs = convs[0]?.messages ? convs : convs[0]?.role ? [{ id: name, title: name, messages: convs }] : null;
  if (!msgs) throw new Error('No chats were found in this file. Add the .zip that Claude or ChatGPT sent you.');
  const account = ctx.account || 'other:import';
  ctx.addAccount({ id: account, source: 'other', label: 'Imported chats', detail: name });
  const now = fs.statSync(file).mtimeMs;
  return msgs.map((c, k) => {
    const id = String(c.id || `${name}#${k}`), s = { source: 'other', id, account, project: c.project || 'Imported', title: c.title, kind: 'main', turns: [] };
    let turn = null;
    c.messages.forEach((m, i) => {
      const text = typeof m.content === 'string' ? m.content : texts(m.content), ts = ms(m.ts || m.timestamp || m.created_at || c.created_at) || Math.round(now) + i;
      if (m.role === 'user') s.turns.push(turn = newTurn(`${id}#${i}`, ts, text));
      else if (m.role === 'assistant') { if (!turn) s.turns.push(turn = newTurn(`${id}#${i}`, ts)); say(turn, text); }
    });
    return s;
  });
}

/* ---------- Where to look ---------- */
export const TOOLS = {
  claude: {
    read: claudeCode, match: (f) => f.endsWith('.jsonl'),
    // The Claude desktop app keeps the transcripts of its own agent sessions apart from the terminal's.
    roots: () => [process.env.CLAUDE_CONFIG_DIR && path.join(process.env.CLAUDE_CONFIG_DIR, 'projects'), home('.claude/projects'), home('.config/claude/projects'),
      home('Library/Application Support/Claude/local-agent-mode-sessions')],
    inside: (d) => ['projects', ''].map((x) => path.join(d, x)),
  },
  codex: {
    read: codex, match: (f) => /rollout-.*\.jsonl(\.zst)?$/.test(f),
    roots: () => [process.env.CODEX_HOME || home('.codex')].flatMap((d) => [path.join(d, 'sessions'), path.join(d, 'archived_sessions')]),
    inside: (d) => ['sessions', 'archived_sessions', ''].map((x) => path.join(d, x)),
  },
  antigravity: {
    read: antigravity, match: (f) => /[0-9a-f-]{36}\.(db|pb|trajectory\.json)$/.test(f),
    roots: () => ['antigravity', 'antigravity-cli', 'antigravity-ide'].map((d) => home('.gemini', d, 'conversations')),
    inside: (d) => ['conversations', ''].map((x) => path.join(d, x)),
  },
  ...AGENT_TOOLS,
  // KARG comes last, so that the companies' own copies of its chats are there to be matched.
  karg: {
    read: karg, match: (f) => path.basename(f) === 'chat.json',
    roots: () => ['chats', 'chats-trash'].map((d) => home('Library/Application Support/KARG', d)),
    inside: (d) => [d],
  },
};

/** Every history file for a tool, oldest name first so that a parent is stored before its forks. */
export function* historyFiles(source, added = []) {
  const tool = TOOLS[source], done = new Set(), told = new Set();
  const roots = [...added.map((a) => ({ dir: tool.inside(a.path).find((d) => fs.existsSync(d)), account: a.account })), ...tool.roots().filter(Boolean).map((dir) => ({ dir }))];
  for (const { dir, account } of roots) {
    if (!dir || done.has(dir)) continue;
    done.add(dir);
    const files = [...walk(dir, tool.flat ? 0 : 9)].filter(tool.match).sort();
    for (const f of files) {
      if (done.has(f)) continue;
      done.add(f);
      // The chat itself wins over a decoded copy beside it, and a decoded copy wins over an older, locked one.
      if (source === 'antigravity' && f.endsWith('.pb') && ['.trajectory.json', '.db'].some((x) => files.includes(f.replace(/\.pb$/, x)))) continue;
      if (source === 'antigravity' && f.endsWith('.trajectory.json') && files.includes(f.replace(/\.trajectory\.json$/, '.db'))) continue;
      if (source === 'cursor') {
        if (f.endsWith('.jsonl')) told.add(path.basename(f, '.jsonl')); else if (told.has(path.basename(path.dirname(f)))) continue;
      }
      yield { file: f, account };
    }
  }
}
