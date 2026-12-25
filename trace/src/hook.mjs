// Runs when Claude Code, Codex or KARG (with --short) starts a chat. Prints what the user was just working on, in any tool.
import fs from 'node:fs';
import { openDb } from './db.mjs';
import { appId, isShared, markUsed } from './share.mjs';
import { sync } from './sync.mjs';
import { continueNote, shortNote } from './read.mjs';

let input = {};
try { input = JSON.parse(fs.readFileSync(0, 'utf8')); } catch { /* started by hand */ }
// A resumed or compacted chat already knows its own work.
if (!['resume', 'compact', 'fork'].includes(input.source)) {
  try {
    const db = openDb(), short = process.argv.includes('--short'), app = appId();
    if (!isShared(db, app)) process.exit(0);
    await Promise.race([sync(db).catch(() => {}), new Promise((r) => setTimeout(r, short ? 3000 : 6000))]);
    const folder = input.cwd || process.cwd(), note = short ? shortNote(db, folder) : continueNote(db, folder, { skip: input.session_id });
    if (note) { markUsed(db, app); fs.writeSync(1, note); }
  } catch (e) { fs.writeSync(2, `KARG Trace: ${e.message}\n`); }
}
process.exit(0);
