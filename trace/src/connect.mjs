// Turns the automatic hand-over on or off for each tool. Every file is backed up the first time it is changed.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { APPS, PRIVACY } from './apps.mjs';
import { setShared, isShared, fromBefore, lastUsed } from './share.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const MCP = path.join(here, 'mcp.mjs'), HOOK = path.join(here, 'hook.mjs'), NODE = process.execPath;
const home = (...p) => path.join(os.homedir(), ...p);
const argsFor = (id) => ['--no-warnings', MCP, '--app', id];
const q = (s) => `'${s.replace(/'/g, `'\\''`)}'`;
const hookCommand = (id) => [NODE, '--no-warnings', HOOK, '--app', id].map(q).join(' ');
export const mcpFor = (id) => ({ command: NODE, args: argsFor(id) });
export const mcpJson = mcpFor('other');

const read = (f, d = '') => { try { return fs.readFileSync(f, 'utf8'); } catch (e) { if (e.code === 'ENOENT') return d; throw e; } };
function write(f, text) {
  fs.mkdirSync(path.dirname(f), { recursive: true });
  const real = fs.existsSync(f) ? fs.realpathSync(f) : f;
  if (fs.existsSync(real) && !fs.existsSync(`${real}.before-karg-trace`)) fs.copyFileSync(real, `${real}.before-karg-trace`);
  const mode = fs.existsSync(real) ? fs.statSync(real).mode : 0o600;
  fs.writeFileSync(`${real}.tmp`, text, { mode });
  fs.renameSync(`${real}.tmp`, real);
}
function editJson(f, change) {
  let o;
  try { o = JSON.parse(read(f, '{}') || '{}'); } catch { throw new Error(`${f} is not valid JSON, so it was left alone.`); }
  change(o);
  write(f, `${JSON.stringify(o, null, 2)}\n`);
}
const mine = (g) => { const t = JSON.stringify(g); return t.includes(HOOK) || t.includes('hook.mjs') && /KARG Trace|KARG[^/]*\.app\//.test(t); };
function setHook(f, on, matcher, id) {
  if (!on && !fs.existsSync(f)) return;
  editJson(f, (o) => {
    o.hooks ||= {};
    const rest = (o.hooks.SessionStart || []).filter((g) => !mine(g));
    if (on) rest.push({ matcher, hooks: [{ type: 'command', command: hookCommand(id), timeout: 20 }] });
    if (rest.length) o.hooks.SessionStart = rest; else delete o.hooks.SessionStart;
    if (!Object.keys(o.hooks).length) delete o.hooks;
  });
}
const OPEN = 'KARG Trace start', CLOSE = 'KARG Trace end';
function setBlock(f, on, body, [a, b]) {
  const old = read(f), start = old.indexOf(a), end = old.indexOf(b);
  if (!on && start < 0) return;
  const rest = start >= 0 && end > start ? (old.slice(0, start).trimEnd() + '\n' + old.slice(end + b.length).trimStart()) : old;
  const text = on ? `${rest.trimEnd()}${rest.trim() ? '\n\n' : ''}${a}\n${body}\n${b}\n` : `${rest.trim()}\n`;
  if (text !== old) write(f, text);
}
const claudeDir = () => process.env.CLAUDE_CONFIG_DIR || home('.claude'), codexDir = () => process.env.CODEX_HOME || home('.codex');
const find = (n) => [home('.local/bin'), home('.claude/local'), '/opt/homebrew/bin', '/usr/local/bin', ...(process.env.PATH || '').split(path.delimiter)].map((d) => path.join(d, n)).find((p) => fs.existsSync(p));
const TOML = [`# ${OPEN}`, `# ${CLOSE}`], MD = [`<!-- ${OPEN} -->`, `<!-- ${CLOSE} -->`];

const kargDir = () => home('Library/Application Support/KARG');
// A test with its own home folder is not about the apps that are really open.
const running = (name) => { if (os.homedir() !== os.userInfo().homedir) return false; try { execFileSync('/usr/bin/pgrep', ['-x', name], { stdio: 'ignore', timeout: 5000 }); return true; } catch { return false; } };

// KARG writes its settings from memory, so while it is open the change waits in a file that KARG takes in when it starts.
const kargFile = (n) => path.join(kargDir(), n), WAITING = 'history-change.json';
function kargSet(change) {
  const tools = kargFile('tools.json'), note = kargFile('start-note.json');
  if (change.server || fs.existsSync(tools)) editJson(tools, (o) => {
    o.servers ||= {};
    if (change.server) o.servers['karg-trace'] = change.server; else delete o.servers['karg-trace'];
  });
  if (change.note) write(note, `${JSON.stringify(change.note, null, 2)}\n`); else fs.rmSync(note, { force: true });
  fs.rmSync(kargFile(WAITING), { force: true });
}

const HOSTS = {
  karg: {
    name: 'KARG', dir: kargDir, auto: true,
    note: 'New chats start with a short note about your newest work, and KARG can search your history.',
    on() { const w = read(kargFile(WAITING)); return w ? !!JSON.parse(w).server : fs.existsSync(kargFile('start-note.json')); },
    set(on) {
      const change = on ? {
        // Two tools only: KARG reads its whole tool list before the first chat.
        server: { ...mcpFor('karg'), env: {}, enabled: true, label: 'KARG Trace', tools_off: ['continue_work', 'recent_chats', 'file_history', 'record'] },
        note: { command: [NODE, '--no-warnings', HOOK, '--short', '--app', 'karg'] },
      } : { server: null, note: null };
      if (!running('kern-backend')) { kargSet(change); return ''; }
      write(kargFile(WAITING), JSON.stringify(change));
      return on ? 'Quit KARG and open it again to finish.' : 'KARG can no longer read your history.';
    },
  },
  claude: {
    name: 'Claude Code', dir: claudeDir, auto: true,
    note: 'New chats start already knowing your newest work in that folder.',
    on: () => { const f = path.join(claudeDir(), 'settings.json'); return read(f).includes('hook.mjs'); },
    set(on) {
      setHook(path.join(claudeDir(), 'settings.json'), on, 'startup|clear', 'claude');
      const bin = find('claude');
      if (!bin) return on ? 'The automatic note is on. To add search as well, run the command under "Any other AI" with claude mcp add.' : '';
      try { execFileSync(bin, ['mcp', 'remove', '--scope', 'user', 'karg-trace'], { stdio: 'ignore', timeout: 20000 }); } catch { /* it was not there */ }
      if (on) execFileSync(bin, ['mcp', 'add', '--scope', 'user', 'karg-trace', '--', NODE, ...argsFor('claude')], { stdio: 'ignore', timeout: 20000 });
      return '';
    },
  },
  codex: {
    name: 'Codex', dir: codexDir, auto: true,
    note: 'Codex asks you to trust the new hook once. In the Codex command line, type /hooks to approve it.',
    on: () => read(path.join(codexDir(), 'hooks.json')).includes('hook.mjs'),
    set(on) {
      const toml = path.join(codexDir(), 'config.toml');
      const has = /^\s*\[mcp_servers\.["']?karg-trace/m.test(read(toml)) && !read(toml).includes(TOML[0]);
      if (!has) setBlock(toml, on, `[mcp_servers.karg-trace]\ncommand = ${JSON.stringify(NODE)}\nargs = ${JSON.stringify(argsFor('codex'))}`, TOML);
      setHook(path.join(codexDir(), 'hooks.json'), on, 'startup|clear', 'codex');
      return '';
    },
  },
  antigravity: {
    name: 'Antigravity', dir: () => home('.gemini'), auto: false,
    note: 'Antigravity is asked, in its global rules, to check your newest work first. It usually will, but nothing can force it.',
    on: () => read(home('.gemini/config/mcp_config.json')).includes('karg-trace'),
    set(on) {
      const f = home('.gemini/config/mcp_config.json');
      if (on || fs.existsSync(f)) editJson(f, (o) => { o.mcpServers ||= {}; if (on) o.mcpServers['karg-trace'] = mcpFor('antigravity'); else delete o.mcpServers['karg-trace']; });
      setBlock(home('.gemini/GEMINI.md'), on, 'At the start of every new chat, call the `continue_work` tool of the `karg-trace` MCP server with the current workspace folder. It returns what the user was last working on, in any AI tool.', MD);
      return '';
    },
  },
};

for (const [id, a] of Object.entries(APPS)) HOSTS[id] = {
  name: a.name, auto: false, found: a.found, note: a.note || '',
  on: () => !!JSON.parse(read(a.file(), '{}') || '{}')[a.key]?.['karg-trace'],
  set(on) {
    // These apps write their settings from memory, so a change made while they are open could be lost.
    if (a.quit && running(a.quit)) throw new Error(`${a.name} is open. Quit it, then try again.`);
    const f = a.file();
    if (!on && !fs.existsSync(f)) return '';
    editJson(f, (o) => {
      if (on) (o[a.key] ||= {})['karg-trace'] = a.entry(mcpFor(id));
      else if (o[a.key]) { delete o[a.key]['karg-trace']; if (!Object.keys(o[a.key]).length) delete o[a.key]; }
    });
    return '';
  },
};
// Any app KARG has no button for. Its owner pastes the settings, and this switch decides whether they work.
HOSTS.other = { name: 'Any other AI', auto: false, found: () => true, note: 'Connect this, then add the settings shown below to that app.', on: (db) => isShared(db, 'other'), set: () => '' };

const isOn = (db, id) => { try { return HOSTS[id].on(db) && (isShared(db, id) || fromBefore(db, id)); } catch { return false; } }; // unreadable settings count as off
export const connections = (db) => Object.entries(HOSTS).map(([id, h]) => ({
  id, name: h.name, note: h.note, auto: h.auto, found: h.found ? h.found() : fs.existsSync(h.dir()), on: isOn(db, id),
  local: !!PRIVACY[id].local, privacy: PRIVACY[id].text, used: lastUsed(db, id) }));

export function setConnection(db, id, on, agreed = false) {
  const h = Object.hasOwn(HOSTS, id) && HOSTS[id];
  if (!h) throw new Error('Unknown tool');
  if (!on) {
    setShared(db, id, false); // first, so that an app that is still open loses access at once
    return h.set(false);
  }
  if (!PRIVACY[id].local && agreed !== true) throw new Error(`${PRIVACY[id].text} Confirm this first.`);
  // Settings that point into a disk image or a temporary copy would stop working.
  if (/^\/Volumes\/|\/AppTranslocation\//.test(MCP)) throw new Error('Move KARG to your Applications folder and open it from there first.');
  const message = h.set(true);
  setShared(db, id, true);
  return message;
}
