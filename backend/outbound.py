"""Ask before private data leaves the Mac. For every model except 122B Abliterated, which has stricter rules of its own (safety.py).

Reading files and reading the web never ask. KARG remembers, for the open chat, what the model has read from the person's files and
commands. Before a step that sends something out it looks at what would be sent, and asks when that holds:

  - a password, key, card number or similar, wherever it came from
  - text or numbers from the person's files, also when hidden in a web address or encoded (percent, base64, hex, reversed)

Steps that post, upload, submit or message always ask, and so do terminal commands that use the network. A command that runs without
asking ("Always allow") has no internet, so it can't send anything unnoticed (see tools.t_run).

What this can't see, by design or by nature: private facts the model puts in its own words, and what an installed tool's own program
does with its access to the Mac."""
import base64, binascii, json, re, urllib.parse

WEB = {'web_search', 'fetch_url', 'quick', 'browser_navigate'}     # reading the web: asks only for private data in the address or query
HISTORY = {'search_history', 'read_chat', 'continue_work', 'recent_chats', 'file_history'}     # KARG Trace: the person's chats with other AI tools
PRIVATE = {'read_file', 'search_doc', 'run'} | HISTORY                        # results that come from the person's Mac
RUN_WEB, RUN_SEND = 8, 5                                            # words in a row that count as copied text: searches may share a phrase

SECRET = [
    ('a private key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY')),
    ('an access key', re.compile(r'\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|hf_[A-Za-z0-9]{20,}|xox[abprs]-[\w-]{10,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|'
                                 r'glpat-[\w-]{16,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})')),
    ('a password or key', re.compile(r'(?i)\b(pass(word|wd|code|phrase)?|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)["\']?\s*[=:]\s*["\']?[^\s"\'&<>]{4,}')),
    ('a password in a web address', re.compile(r'\b[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]{3,}@')),
    ('a Social Security number', re.compile(r'(?<![\w-])(?!000|666|9)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])')),
]
FIELD = re.compile(r'(?i)\b(pass(?:word|wd|code|phrase)?|pwd|pin|secret|token|api[ _-]?key|key|recovery code|account(?: number| no\.?)?|routing(?: number)?|ssn|license(?: key)?)\b["\']?\s*(?:is|[=:])\s*["\']?([^\s"\'<>,;]{4,})')
def _verbs(w):
    return re.compile(r'(?:^|[_.\- ])(' + w + r')(?=$|[_.\- ])', re.I)


SENDS = _verbs('send|post|publish|upload|submit|share|invite|reply|comment|tweet|message|e?mail|forward|transfer|pay|buy|purchase')
CHANGES = _verbs('create|update|write|add|push|merge|commit|fork|delete|remove|draft|insert|append|modify|edit|set|put|patch')     # for tools on the web, a change is a send
READS = re.compile(r'^(get|list|search|read|fetch|find|query|view|show|download|count|describe)(?=$|[_.\- ])', re.I)
BUTTON = re.compile(r'\b(send|post|publish|upload|submit|share|invite|reply|comment|tweet|pay|buy|(place|complete) (the |your )?order|order now|book now|checkout|purchase|confirm|'
                    r'sign ?up|register|log ?in|sign ?in|transfer|donate|subscribe)\b', re.I)
NET = re.compile(r'\b(curl|wget|https?|ftp|sftp|scp|ssh|rsync|nc|ncat|netcat|telnet|socat|mailx?|sendmail|mutt|open|osascript|dig|nslookup|host\s+\S+\.\S|ping|traceroute|whois|'
                 r'git\s+(-\S+\s+\S+\s+)*(push|pull|fetch|clone|remote|submodule|ls-remote)|gh|glab|aws|gcloud|gsutil|heroku|vercel|netlify|wrangler|kubectl|docker|podman|'
                 r'brew|npm|npx|pnpm|yarn|bun|pip3?|pipx|uvx?|cargo|gem|go\s+(get|install|mod)|conda|poetry|tailscale|cloudflared|ngrok|shortcuts|launchctl|crontab|at\s+(now|-|\d)|sudo|top|ps|'
                 r'/dev/tcp|urllib|httpx|aiohttp|ONLINE=1)\b')
PLAIN = {'required', 'optional', 'password', 'passwords', 'username', 'undefined', 'disabled', 'incorrect', 'protected', 'protection', 'changeme', 'forgotten', 'encryption'}


# words that say nothing about the person's work: a search may share these with the history without asking
COMMON = set('''about above after again against also always another anything around asked asking away back because been before being below best better between both
build built call came cannot change check code come could data date does doing done down each even ever every everything example file files find first folder from
full gave general give given going good great have having help here home https html http idea info into just keep know last later latest least left less like line list little live
long look made mail make making many maybe mode month more most much must name near need never news next none nothing number once only open order other over page part people place
plan please possible price question quick read really request right said same search second send show simple since site small some something start started still stop such sure take text
than thank thanks that their them then there these they thing things think this those three through time today tomorrow tool tools total turn type under until update used user using
version very want wants wanted website week well went were what when where which while will with within without word words work worked working world would write year yesterday
your chat chats newest project claude codex karg january february march april june july august september october november december'''.split())


def content(s):
    """the words that carry meaning: no short ones, no everyday ones, no plain numbers"""
    return {w for w in words(s) if len(w) >= 4 and w not in COMMON and not w.isdigit()}


def words(s):
    return re.findall(r"[^\W_]+", s.lower())


def squash(s):
    return re.sub(r'[\W_]+', '', s.lower())


def luhn(s):
    d = [int(c) for c in s][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0


def odd(v):
    """looks made up rather than written: digits or symbols mixed in, or capitals inside"""
    return bool(re.search(r'\d', v) or re.search(r'[a-z][A-Z]', v) or re.search(r'[^\w.\s-]', v))


def random_part(t):
    """a stretch like a key or id (letters and digits all mixed up), not a name like qwen3-next-80b"""
    return any(len(p) >= 10 and len(re.findall(r'(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])', p)) >= 3 for p in re.split(r'[-_/.+=]', t))


def fields(s):
    """what follows "password:" and the like"""
    out = set()
    for m in FIELD.finditer(s):
        name, v = m.group(1).lower(), m.group(2).rstrip('.)')
        if odd(v) or (name.startswith('pass') and len(v) >= 8 and v.lower() not in PLAIN):
            out.add(squash(v))
    return {x for x in out if len(x) >= 4}


def telling(s):
    """single values that point to one person or account: emails, long numbers, key-like strings, and what follows "password:" """
    out = fields(s)
    out |= {squash(m) for m in re.findall(r'[\w.+-]+@[\w-]+\.[\w.-]+', s)}
    out |= {squash(m) for m in re.findall(r'(?<![\w.])\+?\d[\d ().-]{7,}\d(?!\w)', s) if len(squash(m)) >= 9}
    for t in re.findall(r'[A-Za-z0-9_+/=-]{12,}', s):
        if random_part(t):
            out.add(squash(t))
    return {x for x in out if len(x) >= 4}


def forms(s):
    """the text as sent, and what it says once decoded"""
    out = [s]
    for _ in range(2):
        u = urllib.parse.unquote_plus(out[-1])
        if u == out[-1]:
            break
        out.append(u)
    for t in list(out):
        for b in re.findall(r'(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){6,}(?![0-9a-fA-F])', t):
            out.append(bytes.fromhex(b).decode('utf-8', 'ignore'))
        for b in dict.fromkeys(re.findall(r'[A-Za-z0-9+/_-]{12,}', t) + re.findall(r'[A-Za-z0-9+_-]{12,}', t)):      # with and without the path before it
            for k in range(0, 1 if len(b) < 24 else 4):              # the start may be glued to other characters
                p = b[k:]
                try:
                    d = base64.urlsafe_b64decode(p.replace('+', '-').replace('/', '_') + '=' * (-len(p) % 4))
                except (ValueError, binascii.Error):
                    continue
                txt = d.decode('utf-8', 'ignore')
                if len(txt) >= 6 and sum(c.isprintable() for c in txt) > .95 * len(txt) and len(txt) > .8 * len(d):
                    out.append(txt)
    return out + [out[0][::-1]]


def flat(v):
    if isinstance(v, dict):
        return '\n'.join(flat(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return '\n'.join(flat(x) for x in v)
    return '' if v is None else str(v)


class Outbound:
    def __init__(self):
        self.reset()

    def reset(self):
        self.runs = {RUN_WEB: {}, RUN_SEND: {}}; self.values = {}      # copied-text fingerprints and single values -> where they came from
        self.own = set()
        self.any = False                                               # this chat has read something from the Mac
        self.hist = set(); self.looked = False                         # words from the person's other AI chats; whether KARG looked something up there
        self.known_words = set(); self.public_words = set()
        self.known = ''; self.known_runs = set(); self.public = ''; self.public_sq = ''; self.typed = 0

    # ---- what the model has seen ----
    def person(self, text):
        """the person's own message: repeating it in a search is what they asked for"""
        self.known += ' ' + squash(text); self.own |= fields(text)     # a password they typed is still theirs alone
        w = words(text); self.known_words |= set(w)
        for n in self.runs:
            self.known_runs |= {hash(tuple(w[i:i + n])) for i in range(len(w) - n + 1)}

    def told(self, note):
        """the start note (handoff.py). It is in every chat, so it does not make the whole chat count as private, only its own words"""
        was = self.any; self.private(note, 'your other AI chats'); self.any = was; self.hist |= content(note)

    def history(self, text, web):
        """what a step would tell about the person's other AI chats, or None. Stricter than found(): a single telling word is enough, and
        after a look into the history so is any word in a web step that the person did not type and no web page showed."""
        new = set().union(*(content(t) for t in forms(text)[:-1])) - self.known_words - self.public_words
        return 'something from your other AI chats' if new & self.hist or web and self.looked and new else None

    def private(self, text, source):
        """text from the person's files or commands"""
        self.any = True
        for line in text.split('\n'):
            for v in telling(line):
                if len(self.values) < 20000:
                    self.values.setdefault(v, source)
        w = words(re.sub(r'(?m)^\d+\t', '', text))                   # read_file's line numbers are not part of the text
        for n, seen in self.runs.items():
            for i in range(len(w) - n + 1):
                if len(seen) < 400_000:
                    seen.setdefault(hash(tuple(w[i:i + n])), source)

    def after(self, name, args, result, server=None):
        """called with every tool result. server: the installed tool it came from, None for KARG's own"""
        web = name in WEB or name.startswith('browser_')
        mine = name in PRIVATE if not server else not web and server != 'github'      # files, mail, calendar: whatever a tool on this Mac can read
        if mine and not result.startswith('error'):
            if name in HISTORY: self.looked = True; self.hist |= content(result)
            src = 'your other AI chats' if name in HISTORY else server or ('a command\'s output' if name == 'run' else str(args.get('path', 'a file')).rstrip('/').split('/')[-1])
            self.private(result, src)
        elif web and len(self.public) < 1_000_000:         # already out there, so sending it back reveals nothing
            self.public_words |= set(words(result)); self.public += '\n' + result; self.public_sq += ' ' + squash(result)
        if name == 'browser_navigate':
            self.typed = 0
        elif name in ('browser_type', 'browser_fill_form'):
            self.typed += len(flat(args))

    # ---- what is about to be sent ----
    def found(self, text, run=RUN_SEND):
        """what private thing the text holds, in words for the card (never the thing itself), or None"""
        for t in forms(text):
            for label, rx in SECRET:
                for m in rx.finditer(t):
                    if m.group(0) not in self.public and (label != 'a password or key' or odd(re.split(r'[=:]', m.group(0), maxsplit=1)[1])):
                        return label
            for m in re.findall(r'(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-])', t):
                d = re.sub(r'\D', '', m)
                if d[0] in '3456' and 13 <= len(d) <= 19 and luhn(d) and len(set(d)) > 1:
                    return 'a card number'
            sq = squash(t); w = words(t); whole = set(w)
            has = lambda v: v in sq if len(v) >= 8 else v in whole
            if any(has(v) for v in self.own):
                return 'a password or key from your message'
            for v, src in self.values.items():
                if has(v) and v not in self.known and v not in self.public_sq:
                    return f'private details from {src}'
            for i in range(len(w) - run + 1):
                h = hash(tuple(w[i:i + run]))
                if h in self.runs[run] and h not in self.known_runs:
                    return f'text from {self.runs[run][h]}'
        return None

    def why(self, e, args):
        """why this step asks even when it is set to "Always allow", or None. e: the tool's entry in the registry"""
        n = e['name']
        if e['kind'] == 'builtin':
            if n in WEB:
                f = self.found(flat(args), RUN_WEB) or self.history(flat(args), True)
                return f'This would send {f} to the internet.' if f else None
            if n == 'run' and NET.search(str(args.get('command', ''))):
                f = self.found(str(args.get('command', '')))
                return f'This command can use the internet or another app, so it could send data off your Mac.{" It holds " + f + "." if f else ""}'
            return None
        if n in WEB:
            f = self.found(flat(args), RUN_WEB) or self.history(flat(args), True)
            return f'This would send {f} to the internet.' if f else None
        f = self.found(flat(args)) or self.history(flat(args), n in ('browser_type', 'browser_fill_form'))
        if f:
            return f'This would give {f} to {e["server"]}.'
        if n.startswith('browser_'):
            if n in ('browser_file_upload', 'browser_evaluate', 'browser_run_code', 'browser_run_code_unsafe', 'browser_handle_dialog', 'browser_drop'):
                return 'This can send data from your Mac to the page.'
            if n == 'browser_click' and (self.typed or BUTTON.search(flat(args))):
                return 'This may send or submit something on the page.' if BUTTON.search(flat(args)) or self.typed > 200 else None
            enter = n == 'browser_press_key' and 'enter' in flat(args).lower() or n == 'browser_type' and str(args.get('submit', '')).lower() == 'true'
            if enter and self.typed + (len(str(args.get('text', ''))) if n == 'browser_type' else 0) > 120:
                return 'This may send what KARG typed on the page.'
            return None
        v = re.sub(r'([a-z])([A-Z])', r'\1_\2', n)
        if not READS.match(v) and (SENDS.search(v) or (e.get('remote') and CHANGES.search(v))):
            return f'This sends or changes something in {e["server"]}.'
        return None

    # ---- a saved chat ----
    def reload(self, history, turns, msgs=()):
        """a saved chat was opened: learn again what it holds. Whatever can't be told apart counts as private."""
        import calls
        self.reset()
        mine = [h.get('text') or '' for h in history if h.get('type') == 'user']
        for t in mine:
            self.person(t)
        import handoff
        name, args = None, {}
        for kind, text in turns:
            if kind == 'user' and handoff.NOTE.search(text):
                if handoff.FOUND in text: self.after('search_history', {}, text[:text.rfind(')\n')], handoff.SERVER)
                for x in handoff.NOTE.findall(text): self.told(x)
                text = handoff.NOTE.sub('', text)
            if kind == 'user' and not any(text.endswith(t) and len(text) - len(t) < 80 for t in mine if t):
                self.private(text, 'an attached file')
            elif kind == 'assistant':
                c = calls.extract(text) or {}; name, args = c.get('name'), c.get('args') or {}
            elif kind == 'tool' and name:
                name = name.split('.')[-1] if name.split('.')[-1] in HISTORY else name
                self.after(name, args, text); name = None
        ids = {}
        for m in msgs:
            if m.get('role') == 'user' and handoff.NOTE.search(str(m.get('content'))):
                if handoff.FOUND in m['content']: self.after('search_history', {}, m['content'][:m['content'].rfind(')\n')], handoff.SERVER)
                for x in handoff.NOTE.findall(m['content']): self.told(x)
            for c in m.get('tool_calls') or []:
                try:
                    a = json.loads(c['function'].get('arguments') or '{}')
                except ValueError:
                    a = {}
                ids[c.get('id')] = (c['function'].get('name'), a if isinstance(a, dict) else {})
            if m.get('role') == 'tool' and m.get('tool_call_id') in ids:
                self.after(*ids[m['tool_call_id']], str(m.get('content') or ''))
