import fs from 'node:fs';
import zlib from 'node:zlib';

/** Reads named entries from a .zip without unpacking it to disk. */
export function readZip(file, want) {
  const fd = fs.openSync(file, 'r');
  try {
    const size = fs.fstatSync(fd).size;
    const read = (pos, len) => { const b = Buffer.alloc(len); fs.readSync(fd, b, 0, len, pos); return b; };
    const tail = read(Math.max(0, size - 65557), Math.min(size, 65557));
    const end = tail.lastIndexOf(Buffer.from([0x50, 0x4b, 5, 6]));
    if (end < 0) throw new Error('This is not a readable .zip file.');
    const count = tail.readUInt16LE(end + 10), dirSize = tail.readUInt32LE(end + 12), dirPos = tail.readUInt32LE(end + 16);
    if (dirPos === 0xffffffff || count === 0xffff) throw new Error('This .zip is too large to read directly. Unzip it and add conversations.json instead.');
    const dir = read(dirPos, dirSize), out = [];
    for (let i = 0, p = 0; i < count; i++) {
      const method = dir.readUInt16LE(p + 10), packed = dir.readUInt32LE(p + 20), local = dir.readUInt32LE(p + 42);
      const nameLen = dir.readUInt16LE(p + 28);
      const name = dir.toString('utf8', p + 46, p + 46 + nameLen);
      p += 46 + nameLen + dir.readUInt16LE(p + 30) + dir.readUInt16LE(p + 32);
      if (!want.test(name)) continue;
      const head = read(local, 30);
      const raw = read(local + 30 + head.readUInt16LE(26) + head.readUInt16LE(28), packed);
      out.push({ name, text: (method === 8 ? zlib.inflateRawSync(raw) : raw).toString('utf8') });
    }
    return out;
  } finally { fs.closeSync(fd); }
}
