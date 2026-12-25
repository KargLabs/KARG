"""Personalizing KARG, model by model. KARG keeps a private list of the kinds of things this person asks (on this Mac only,
never uploaded). Any model can be fitted to it later: the engine finds which parts of that model the person's requests use
most and keeps those exact and in memory, and shrinks the rarely used ones. Two ways to fill it:
  Personalize: read a chat export from ChatGPT, Claude or Gemini once (only the person's own messages are kept).
  Learn as I go: add each new message as KARG is used."""
import io, json, os, zipfile

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
FILE = os.path.join(SUPPORT, 'profile', 'prompts.jsonl')
KEEP = 5000


def _user_texts(data):
    out = []
    if isinstance(data, dict):
        data = data.get('conversations') or [data]
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        if 'mapping' in c:                                            # ChatGPT conversations.json
            for n in (c['mapping'] or {}).values():
                m = (n or {}).get('message') or {}
                if (m.get('author') or {}).get('role') == 'user':
                    out += [p for p in (m.get('content') or {}).get('parts') or [] if isinstance(p, str)]
        elif 'chat_messages' in c:                                    # Claude conversations.json
            for m in c['chat_messages'] or []:
                if m.get('sender') == 'human':
                    out.append(m.get('text') or ' '.join(x.get('text', '') for x in m.get('content') or [] if isinstance(x, dict)))
        elif str(c.get('title', '')).startswith('Prompted '):          # Gemini (Google Takeout My Activity)
            out.append(c['title'][len('Prompted '):])
    return [t.strip() for t in out if t and t.strip()]


def import_export(name, raw):
    """reads an export (.zip or .json) and keeps the person's own messages; returns how many"""
    texts = []
    if name.lower().endswith('.zip') or raw[:2] == b'PK':
        z = zipfile.ZipFile(io.BytesIO(raw))
        for f in z.namelist():
            if f.lower().endswith('.json') and ('conversation' in f.lower() or 'myactivity' in f.lower().replace(' ', '')):
                texts += _user_texts(json.loads(z.read(f)))
    else:
        texts = _user_texts(json.loads(raw))
    if not texts:
        raise ValueError("No chats found in that file. Use the conversations export from ChatGPT or Claude, or Gemini's Takeout file.")
    add(texts, 'import')
    return len(texts)


def add(texts, source='use'):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, 'a') as fh:
        for t in texts:
            fh.write(json.dumps({'source': source, 'text': t[:4000]}) + '\n')
    os.chmod(FILE, 0o600)
    lines = open(FILE).readlines()
    if len(lines) > KEEP:
        open(FILE, 'w').writelines(lines[-KEEP:])


def count():
    try:
        return sum(1 for _ in open(FILE))
    except OSError:
        return 0


def reset():
    try:
        os.remove(FILE)
    except OSError:
        pass
