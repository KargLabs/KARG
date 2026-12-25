import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { Worker } from 'node:worker_threads';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { pipeline } from 'node:stream/promises';
import { openDb, getMeta, setMeta, ensureAccount, HOME } from './db.mjs';
import { TOOLS, agyReader } from './adapters.mjs';
import { search, getTurn, chats, chatTurns, continueNote } from './read.mjs';
import { connections, setConnection, mcpJson } from './connect.mjs';
import { record } from './mcp.mjs';
import { bump } from './sync.mjs';
import { shownAccounts } from './accounts.mjs';
import { isShared, markUsed, OFF } from './share.mjs';

const PORT = Number(process.env.KARG_TRACE_PORT) || 4747;
const PUBLIC = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'public');
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml' };
const db = openDb();
if (!getMeta(db, 'key')) setMeta(db, 'key', `kt_${crypto.randomBytes(24).toString('hex')}`);
if (!getMeta(db, 'cookie')) setMeta(db, 'cookie', crypto.randomBytes(32).toString('hex'));

/* ---------- background reading ---------- */
const worker = new Worker(new URL('./sync.mjs', import.meta.url));
let progress = { idle: true }, jobs = 0;
const waiting = new Map();
worker.on('message', (m) => {
  if (m.progress) { progress = m.progress; return; }
  const w = waiting.get(m.id); waiting.delete(m.id);
  if (m.error) w?.reject(new Error(m.error)); else w?.resolve(m.result);
});
worker.on('error', (e) => { console.error('Reader stopped:', e); process.exit(1); });
const job = (m) => new Promise((resolve, reject) => { const id = ++jobs; waiting.set(id, { resolve, reject }); worker.postMessage({ ...m, id }); });
let busy = false;
async function refresh() { if (busy) return; busy = true; try { await job({ type: 'sync' }); } catch (e) { console.error('Sync failed:', e.message); } finally { busy = false; } }
refresh(); setInterval(refresh, 15000);

/* ---------- sign in ---------- */
const equal = (a, b) => { const x = crypto.createHash('sha256').update(String(a)).digest(), y = crypto.createHash('sha256').update(String(b)).digest(); return crypto.timingSafeEqual(x, y); };
const hash = (pass, salt) => crypto.scryptSync(String(pass), salt, 32).toString('hex');
const cookie = () => { const t = String(Date.now() + 30 * 864e5); return `${t}.${crypto.createHmac('sha256', getMeta(db, 'cookie')).update(t).digest('hex')}`; };
const signedIn = (req) => {
  const [t, sig] = (/(?:^|; )karg=([^;]+)/.exec(req.headers.cookie || '')?.[1] || '').split('.');
  return Number(t) > Date.now() && equal(sig, crypto.createHmac('sha256', getMeta(db, 'cookie')).update(t).digest('hex'));
};
const hasKey = (req) => equal((req.headers.authorization || '').replace(/^Bearer /, ''), getMeta(db, 'key'));
let misses = 0, lockedUntil = 0;

const body = async (req, max = 5e6) => { const parts = []; let n = 0; for await (const c of req) { if ((n += c.length) > max) throw fail(413, 'Too large'); parts.push(c); } try { return JSON.parse(Buffer.concat(parts).toString() || '{}'); } catch { throw fail(400, 'Expected JSON'); } };
const fail = (status, message) => Object.assign(new Error(message), { status });

function graph() {
  const sessions = db.prepare('SELECT id, source, account, project, title, kind, parent, started, updated, (SELECT a.source FROM accounts a WHERE a.id=sessions.account) ai FROM sessions ORDER BY started, id').all();
  // A chat made in KARG takes the name and color of the AI that answered it.
  for (const s of sessions) if (s.source !== 'karg' || !s.ai) s.ai = s.source;
  const newest = new Map();
  for (const s of sessions) if (s.kind === 'main' && !(newest.get(s.project)?.updated >= s.updated)) newest.set(s.project, s);
  for (const s of newest.values()) s.newest = true;
  return { version: Number(getMeta(db, 'version', 0)), sessions,
    accounts: shownAccounts(db),
    links: db.prepare('SELECT a, b, weight FROM links').all().map((l) => [l.a, l.b, l.weight]),
    // Files that tie prompts together, most used first.
    files: db.prepare(`SELECT path, group_concat(turn) turns FROM files GROUP BY path HAVING max(op='write') OR count(*)>1 ORDER BY count(*) DESC LIMIT 30000`).all().map((f) => [f.path, f.turns.split(',').map(Number)]) };
}
/** One row of four 32-bit numbers per prompt, so that a very large history still loads quickly. */
function dots() {
  const n = db.prepare('SELECT count(*) c FROM turns').get().c, out = new Uint32Array(n * 4);
  const index = new Map(db.prepare('SELECT id FROM sessions ORDER BY started, id').all().map((s, i) => [s.id, i]));
  let i = 0;
  for (const t of db.prepare('SELECT id, session, ts, json_array_length(tools) k, response<>\'\' r FROM turns ORDER BY ts, id').iterate()) {
    if (i >= n || !index.has(t.session)) continue;
    out.set([t.id, index.get(t.session), Math.floor(t.ts / 1000), (Math.min(t.k, 65535) << 1 | t.r) >>> 0], i++ * 4);
  }
  return Buffer.from(out.buffer, 0, i * 16);
}

const routes = {
  'GET /api/graph': () => graph(),
  'GET /api/turn': (u) => getTurn(db, Number(u.get('id'))) || Promise.reject(fail(404, 'Not found')),
  'GET /api/search': (u) => search(db, u.get('q'), { project: u.get('project') || '', limit: Math.min(Number(u.get('limit')) || 200, 2000) }),
  'GET /api/chats': (u) => chats(db, { project: u.get('project') || '', limit: Math.min(Number(u.get('limit')) || 50, 500) }),
  'GET /api/chat': (u) => chatTurns(db, u.get('id'), Number(u.get('from')) || 0, Math.min(Number(u.get('limit')) || 50, 500)),
  'GET /api/latest': (u) => ({ note: continueNote(db, u.get('folder') || '') }),
  'GET /api/status': () => ({ version: Number(getMeta(db, 'version', 0)), synced: Number(getMeta(db, 'synced', 0)), progress, errors: db.prepare('SELECT path, error FROM seen WHERE error IS NOT NULL LIMIT 20').all() }),
  'GET /api/setup': () => ({ connections: connections(db), key: getMeta(db, 'key'), port: PORT, mcp: mcpJson, reader: !!agyReader(), places: db.prepare('SELECT * FROM places').all(),
    counts: db.prepare('SELECT source, count(*) chats FROM sessions GROUP BY source').all(), waiting: db.prepare("SELECT count(*) c FROM seen WHERE error LIKE '%agy-reader%'").get().c }),
  'POST /api/record': (u, b) => { record(db, b); return { ok: true }; },
  'POST /api/sync': async () => { await refresh(); return { ok: true }; },
  'POST /api/connect': (u, b) => ({ message: setConnection(db, b.tool, !!b.on, b.agreed), connections: connections(db) }),
  'POST /api/account': (u, b) => { if (!b.label?.trim()) throw fail(400, 'Enter a name'); db.prepare('UPDATE accounts SET label=? WHERE id=?').run(b.label.trim().slice(0, 80), b.id); bump(db); return { ok: true }; },
  'POST /api/move': (u, b) => {
    if (!db.prepare('SELECT 1 FROM accounts WHERE id=?').get(b.account)) throw fail(400, 'Unknown account');
    const s = db.prepare('SELECT * FROM sessions WHERE id=?').get(b.session);
    if (!s) throw fail(404, 'Unknown chat');
    if (b.project) db.prepare('UPDATE sessions SET account=? WHERE source=? AND project=?').run(b.account, s.source, s.project);
    else db.prepare('UPDATE sessions SET account=? WHERE id=?').run(b.account, b.session);
    bump(db); return { ok: true };
  },
  'POST /api/place': (u, b) => {
    if (!TOOLS[b.source] || !b.label?.trim()) throw fail(400, 'Choose a tool and enter an account name');
    const id = `${b.source}:${crypto.randomUUID()}`;
    if (b.path?.trim()) {
      const dir = path.resolve(b.path.trim().replace(/^~(?=\/|$)/, os.homedir()));
      if (!fs.existsSync(dir)) throw fail(400, 'That folder does not exist');
      db.prepare('INSERT INTO places VALUES(?,?,?) ON CONFLICT(path, source) DO UPDATE SET account=excluded.account').run(dir, b.source, id);
    }
    ensureAccount(db, { id, source: b.source, label: b.label.trim().slice(0, 80), detail: b.path || '' });
    bump(db); refresh(); return { ok: true, id };
  },
};
// What another program may do with the key. Settings and sign-in stay in the browser.
const WITH_KEY = new Set(['GET /api/latest', 'GET /api/search', 'GET /api/chats', 'GET /api/chat', 'GET /api/turn', 'POST /api/record']);

async function answer(req, res) {
  const host = req.headers.host || '';
  // Refusing other host names stops a web page from reaching this server through a made-up address.
  if (host !== `127.0.0.1:${PORT}` && host !== `localhost:${PORT}`) throw fail(403, 'Open this on the computer it runs on');
  if (req.headers.origin && req.headers.origin !== `http://${host}`) throw fail(403, 'Wrong origin');
  const url = new URL(req.url, `http://${host}`), name = `${req.method} ${url.pathname}`;
  const json = (v) => { res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(JSON.stringify(v ?? null)); };
  if (!url.pathname.startsWith('/api/')) {
    const file = path.join(PUBLIC, path.normalize(url.pathname === '/' ? '/index.html' : decodeURIComponent(url.pathname)));
    if (!file.startsWith(PUBLIC + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) throw fail(404, 'Not found');
    res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'cache-control': 'no-cache',
      'content-security-policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'", 'x-content-type-options': 'nosniff', 'referrer-policy': 'no-referrer' });
    return res.end(fs.readFileSync(file));
  }
  const setup = !getMeta(db, 'pass'), ok = !setup && signedIn(req);
  if (name === 'GET /api/me') return json({ setup, signedIn: ok, name: ok ? getMeta(db, 'name') : '' });
  if (name === 'POST /api/signin') {
    const b = await body(req);
    if (Date.now() < lockedUntil) throw fail(429, 'Too many tries. Wait a minute.');
    if (setup) {
      if (!b.name?.trim() || String(b.pass || '').length < 8) throw fail(400, 'Enter a name and a password of at least 8 characters');
      const salt = crypto.randomBytes(16).toString('hex');
      setMeta(db, 'name', b.name.trim().slice(0, 60)); setMeta(db, 'salt', salt); setMeta(db, 'pass', hash(b.pass, salt));
    } else if (!equal(hash(b.pass, getMeta(db, 'salt')), getMeta(db, 'pass'))) {
      if (++misses >= 8) { misses = 0; lockedUntil = Date.now() + 60000; }
      throw fail(401, 'That password is not right');
    }
    misses = 0;
    res.setHeader('set-cookie', `karg=${cookie()}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${30 * 86400}`);
    return json({ ok: true });
  }
  if (name === 'POST /api/signout') { res.setHeader('set-cookie', 'karg=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'); return json({ ok: true }); }
  if (!ok && !(WITH_KEY.has(name) && hasKey(req))) throw fail(401, 'Sign in first');
  if (!ok && !isShared(db, 'other')) throw fail(403, OFF);
  if (!ok) markUsed(db, 'other');
  if (name === 'GET /api/dots') { res.writeHead(200, { 'content-type': 'application/octet-stream', 'cache-control': 'no-store' }); return res.end(dots()); }
  if (name === 'POST /api/import') {
    const tmp = path.join(HOME, `import-${crypto.randomUUID()}`);
    try { await pipeline(req, fs.createWriteStream(tmp, { mode: 0o600 })); return json(await job({ type: 'import', file: tmp, name: String(url.searchParams.get('name') || 'import').slice(0, 200) })); }
    finally { fs.rmSync(tmp, { force: true }); }
  }
  if (!routes[name]) throw fail(404, 'Not found');
  return json(await routes[name](url.searchParams, req.method === 'POST' ? await body(req) : null));
}

const address = `http://localhost:${PORT}`;
const open = () => { if (process.argv.includes('--open')) spawn(process.platform === 'darwin' ? 'open' : 'xdg-open', [address], { stdio: 'ignore', detached: true }).on('error', () => {}).unref(); };
const server = http.createServer((req, res) => answer(req, res).catch((e) => {
  if (!e.status) console.error(e);
  if (res.headersSent) return res.destroy();
  res.writeHead(e.status || 500, { 'content-type': 'application/json' }); res.end(JSON.stringify({ error: e.message }));
}));
server.on('error', (e) => { if (e.code === 'EADDRINUSE') { console.log(`KARG Trace is already running at ${address}`); open(); setTimeout(() => process.exit(0), 500); } else throw e; });
server.listen(PORT, '127.0.0.1', () => { console.log(`KARG Trace is running at ${address}\nKeep this window open while you use the map.`); open(); });
