// Small helpers that every reader uses.
import fs from 'node:fs';
import zlib from 'node:zlib';
import readline from 'node:readline';

export const ms = (v) => { const n = typeof v === 'number' ? (v < 1e11 ? v * 1000 : v) : Date.parse(v); return Number.isFinite(n) ? Math.round(n) : 0; };
export const short = (v) => (typeof v === 'string' ? v : JSON.stringify(v ?? '')).replace(/\s+/g, ' ').slice(0, 200);
export const newTurn = (uid, ts, prompt = '') => ({ uid, ts, prompt, response: '', model: '', tools: [], files: [] });
export const say = (t, text) => { if (text?.trim()) t.response += (t.response ? '\n\n' : '') + text.trim(); };

export async function* jsonl(file) {
  const raw = fs.createReadStream(file);
  const input = file.endsWith('.zst') ? raw.pipe(zlib.createZstdDecompress()) : raw;
  if (input !== raw) raw.on('error', (e) => input.destroy(e));
  for await (const line of readline.createInterface({ input, crlfDelay: Infinity })) {
    if (!line) continue;
    let o;
    try { o = JSON.parse(line); } catch { continue; } // the last line of a live file can be half written
    if (o && typeof o === 'object') yield o;
  }
}

/** The fields of one protobuf message, or null when it is not one. */
export function fields(buf) {
  const out = []; let pos = 0;
  const varint = () => { let v = 0, k = 1; for (;;) { if (pos >= buf.length || k > 2 ** 63) return -1; const b = buf[pos++]; v += (b & 127) * k; if (b < 128) return v; k *= 128; } };
  while (pos < buf.length) {
    const key = varint(), wire = key % 8;
    if (key < 0) return null;
    if (wire === 0) out.push([Math.floor(key / 8), varint()]);
    else if (wire === 2) { const n = varint(); if (n < 0 || pos + n > buf.length) return null; out.push([Math.floor(key / 8), buf.subarray(pos, pos += n)]); } else if (wire === 1) pos += 8;
    else if (wire === 5) pos += 4; else return null;
  }
  return pos === buf.length ? out : null;
}
