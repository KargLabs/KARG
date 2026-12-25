"""Installing tools into KARG. Four ways in, all ending as an MCP server entry (or skills) in the registry:

- a command:   `npx -y @playwright/mcp@latest`, `uvx mcp-server-fetch`, `FOO=1 node server.js`, `docker run -i ...`
- a URL:       a remote MCP server (https://.../mcp), or a GitHub repo (cloned, built, then started locally)
- a config:    Claude Desktop / Cursor style JSON: {"mcpServers": {"name": {"command": ..., "args": [...]}}}
- the catalog: a few ready entries (browser, GitHub, Google)

A GitHub repo can hold skills (folders with SKILL.md), an MCP server, or both; KARG installs what it finds."""
import os, re, json, shlex, shutil, subprocess, urllib.parse
import mcp

SUPPORT = os.path.expanduser('~/Library/Application Support/KARG')
REPOS = os.path.join(SUPPORT, 'repos')

BROWSER_TOOLS = ['browser_navigate', 'browser_find', 'browser_snapshot', 'browser_click', 'browser_type', 'browser_press_key',
                 'browser_navigate_back', 'browser_wait_for', 'browser_tabs', 'browser_select_option', 'browser_fill_form',
                 'browser_hover', 'browser_close']
GITHUB_TOOLS = ['search_repositories', 'get_file_contents', 'search_code', 'list_issues', 'issue_read', 'issue_write',
                'add_issue_comment', 'list_pull_requests', 'pull_request_read', 'create_pull_request', 'list_commits',
                'create_branch', 'create_or_update_file']

CATALOG = [
    {'id': 'browser', 'label': 'Browser', 'blurb': 'Open pages, click, type and read sites with Chrome. You watch it work inside KARG.',
     'config': {'command': 'npx', 'args': ['-y', '@playwright/mcp@latest', '--isolated', '--image-responses', 'omit', '--output-dir', os.path.join(SUPPORT, 'browser')]},
     'tools_on': BROWSER_TOOLS, 'always': ['browser_navigate', 'browser_find', 'browser_navigate_back', 'browser_snapshot', 'browser_wait_for', 'browser_tabs', 'browser_hover', 'browser_close'], 'needs': 'Node.js and Google Chrome'},
    {'id': 'github', 'label': 'GitHub', 'blurb': 'Search code, read files, open issues and pull requests on GitHub.',
     'config': {'url': 'https://api.githubcopilot.com/mcp/', 'headers': {'X-MCP-Toolsets': 'repos,issues,pull_requests,users'}},
     'tools_on': GITHUB_TOOLS, 'fields': [{'key': 'token', 'label': 'GitHub token', 'secret': True,
                                          'hint': 'Leave empty to use your GitHub CLI sign-in (gh auth login).'}]},
    {'id': 'google', 'label': 'Google', 'blurb': 'Gmail, Drive, Calendar and Docs, through your own Google sign-in.',
     'config': {'command': 'uvx', 'args': ['workspace-mcp', '--single-user', '--tool-tier', 'core', '--tools', 'gmail', 'drive', 'calendar', 'docs'],
                'env': {'OAUTHLIB_INSECURE_TRANSPORT': '1'}},
     'needs': 'uv', 'fields': [
         {'key': 'GOOGLE_OAUTH_CLIENT_ID', 'label': 'OAuth client ID', 'hint': 'Google Cloud console: APIs & Services, Credentials, create an OAuth client of type Desktop app.'},
         {'key': 'GOOGLE_OAUTH_CLIENT_SECRET', 'label': 'OAuth client secret', 'secret': True}]},
    {'id': 'fetch', 'label': 'Web pages (Markdown)', 'blurb': 'Read any page as clean Markdown.',
     'config': {'command': 'uvx', 'args': ['mcp-server-fetch']}, 'needs': 'uv'},
    {'id': 'memory', 'label': 'Memory', 'blurb': 'A small knowledge graph KARG can save facts to and recall across chats.',
     'config': {'command': 'npx', 'args': ['-y', '@modelcontextprotocol/server-memory'], 'env': {'MEMORY_FILE_PATH': os.path.join(SUPPORT, 'memory.jsonl')}},
     'needs': 'Node.js'},
]


def catalog_public():
    return [{k: v for k, v in c.items() if k != 'config'} for c in CATALOG]


def gh_token():
    try:
        return subprocess.run(['gh', 'auth', 'token'], capture_output=True, text=True, timeout=10,
                              env={**os.environ, 'PATH': mcp.env_path()}).stdout.strip()
    except Exception:
        return ''


def from_catalog(cid, values):
    c = next((x for x in CATALOG if x['id'] == cid), None)
    if not c:
        raise ValueError('unknown catalog entry')
    cfg = json.loads(json.dumps(c['config']))
    values = values or {}
    if cid == 'github':
        tok = (values.get('token') or '').strip()
        if not tok and not gh_token():
            raise ValueError('KARG needs a GitHub token. Paste one, or sign in with the GitHub CLI (gh auth login) first.')
        cfg['headers']['Authorization'] = 'Bearer ' + tok if tok else 'gh-cli'     # gh-cli: read the CLI's token at each start
    if cid == 'browser' and values.get('headless'):
        cfg['args'].insert(2, '--headless')
    for f in c.get('fields', []):
        if f['key'] != 'token':
            v = (values.get(f['key']) or '').strip()
            if not v:
                raise ValueError(f'{f["label"]} is needed.')
            cfg.setdefault('env', {})[f['key']] = v
    return c['id'], cfg, c['label'], c.get('tools_on'), c.get('always', [])


def from_command(text):
    """'FOO=1 BAR=2 npx -y pkg --flag' -> name, {command, args, env}. Also takes 'claude mcp add NAME -- cmd ...'."""
    parts = shlex.split(text.strip())
    if parts[:3] == ['claude', 'mcp', 'add']:
        rest = parts[3:]
        if '--' in rest:
            head, parts = rest[:rest.index('--')], rest[rest.index('--') + 1:]
        else:
            head, parts = rest, []
        env = {}
        for i, h in enumerate(head):
            if h in ('-e', '--env') and i + 1 < len(head) and '=' in head[i + 1]:
                k, v = head[i + 1].split('=', 1); env[k] = v
        name = next((h for h in head if not h.startswith('-') and '=' not in h and h not in ('stdio', 'http', 'sse')), 'tool')
        url = next((h for h in head if h.startswith('http')), None)
        if url:
            return name, {'url': url}
        return name, {'command': parts[0], 'args': parts[1:], 'env': env}
    env = {}
    while parts and re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', parts[0]):
        k, v = parts.pop(0).split('=', 1); env[k] = v
    if not parts:
        raise ValueError('That command is empty.')
    if parts[0].startswith('http'):
        return name_from_url(parts[0]), {'url': parts[0]}
    return guess_name(parts), {'command': parts[0], 'args': parts[1:], 'env': env}


def guess_name(parts):
    skip = {'-y', '--yes', 'npx', 'uvx', 'node', 'python', 'python3', 'uv', 'run', 'docker', '-i', '--rm', 'deno', 'bunx', 'pipx'}
    for p in parts:
        if p in skip or p.startswith('-'):
            continue
        n = p.split('/')[-1].split('@')[0] if not p.startswith('@') else p.split('/')[-1].split('@')[0]
        n = re.sub(r'^(mcp-server-|server-|mcp-)|(-mcp-server|-mcp|-server|\.js|\.py)$', '', n)
        if n:
            return n
    return 'tool'


def name_from_url(url):
    h = urllib.parse.urlparse(url).hostname or 'remote'
    h = re.sub(r'^(mcp|api|www)\.', '', h)
    return h.split('.')[0]


def from_json(text):
    """returns [(name, cfg)] from a pasted config"""
    data = json.loads(text)
    if isinstance(data, dict) and 'mcpServers' in data:
        data = data['mcpServers']
    elif isinstance(data, dict) and 'servers' in data and isinstance(data['servers'], dict):
        data = data['servers']                          # VS Code style
    if isinstance(data, dict) and ('command' in data or 'url' in data):
        return [(guess_name([data.get('command', '')] + data.get('args', [])) if 'command' in data else name_from_url(data['url']), data)]
    out = []
    for n, c in (data or {}).items():
        if isinstance(c, dict) and ('command' in c or 'url' in c or 'serverUrl' in c):
            if 'serverUrl' in c:
                c = {**c, 'url': c['serverUrl']}
            c = {k: v for k, v in c.items() if k in ('command', 'args', 'env', 'cwd', 'url', 'headers')}
            out.append((n, c))
    if not out:
        raise ValueError('No servers found in that config.')
    return out


def is_github(url):
    return bool(re.match(r'^(https?://)?(www\.)?github\.com/[\w.-]+/[\w.-]+', url.strip()))


def run(cmd, cwd, say, timeout=900):
    say('$ ' + ' '.join(cmd))
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         env={**os.environ, 'PATH': mcp.env_path(), 'CI': '1', 'npm_config_yes': 'true'})
    tail = []
    for line in p.stdout:
        line = line.rstrip()
        if line:
            tail = (tail + [line])[-30:]; say(line[:200])
    p.wait(timeout)
    if p.returncode != 0:
        raise RuntimeError(f'{cmd[0]} failed (exit {p.returncode}): ' + ' | '.join(tail[-4:])[:500])


def clone(url, say):
    m = re.match(r'^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(?:tree|blob)/([^/]+)(/.*)?)?/?$', url.strip())
    if not m:
        raise ValueError('That does not look like a GitHub repository link.')
    owner, repo, branch, sub = m.groups()
    dest = os.path.join(REPOS, f'{owner}-{repo}'.lower()); os.makedirs(REPOS, exist_ok=True)
    git = shutil.which('git', path=mcp.env_path()) or 'git'
    if os.path.isdir(os.path.join(dest, '.git')):
        run([git, 'pull', '--ff-only'], dest, say)
    else:
        if os.path.exists(dest):
            shutil.rmtree(dest)
        cmd = [git, 'clone', '--depth', '1'] + (['--branch', branch] if branch else []) + [f'https://github.com/{owner}/{repo}.git', dest]
        run(cmd, REPOS, say)
    return dest, repo, (os.path.join(dest, sub.strip('/')) if sub else dest)


def readme_env(root):
    """env variable names a README's config example shows (so the window can ask for them)"""
    for n in ('README.md', 'readme.md', 'README'):
        f = os.path.join(root, n)
        if os.path.exists(f):
            text = open(f, errors='replace').read()
            keys = set()
            for block in re.findall(r'"env"\s*:\s*\{(.*?)\}', text, re.S):
                keys |= set(re.findall(r'"([A-Z][A-Z0-9_]{2,})"\s*:', block))
            return sorted(keys)
    return []


def build_server(root, say):
    """works out how to start an MCP server from a checked-out repo, building it first; returns cfg or None"""
    pj = os.path.join(root, 'package.json'); pp = os.path.join(root, 'pyproject.toml')
    if os.path.exists(pj):
        pkg = json.load(open(pj))
        npm = shutil.which('npm', path=mcp.env_path())
        if not npm:
            raise RuntimeError('This tool needs Node.js. Install it from nodejs.org, then try again.')
        lock = 'pnpm-lock.yaml' in os.listdir(root) and shutil.which('pnpm', path=mcp.env_path())
        run([lock, 'install'] if lock else [npm, 'install', '--no-audit', '--no-fund'], root, say)
        if 'build' in (pkg.get('scripts') or {}):
            run([lock, 'run', 'build'] if lock else [npm, 'run', 'build'], root, say)
        entry = None; b = pkg.get('bin')
        if isinstance(b, str):
            entry = b
        elif isinstance(b, dict) and b:
            entry = next(iter(b.values()))
        entry = entry or pkg.get('main')
        for cand in ([entry] if entry else []) + ['dist/index.js', 'build/index.js', 'index.js', 'dist/server.js']:
            if cand and os.path.exists(os.path.join(root, cand)):
                return {'command': 'node', 'args': [os.path.join(root, cand)]}
        raise RuntimeError('Built the repo, but could not find how to start it (no "bin" or "main" in package.json).')
    if os.path.exists(pp) or os.path.exists(os.path.join(root, 'requirements.txt')):
        uv = shutil.which('uv', path=mcp.env_path())
        if not uv:
            raise RuntimeError('This tool needs uv (Python). Install it with: brew install uv')
        if os.path.exists(pp):
            run([uv, 'sync'], root, say)
            text = open(pp).read()
            m = re.search(r'\[project\.scripts\]\s*\n\s*"?([\w.-]+)"?\s*=', text)
            if m:
                return {'command': uv, 'args': ['run', '--directory', root, m.group(1)]}
        else:
            run([uv, 'venv'], root, say); run([uv, 'pip', 'install', '-r', 'requirements.txt'], root, say)
        for cand in ('server.py', 'main.py', 'src/server.py', 'mcp_server.py'):
            if os.path.exists(os.path.join(root, cand)):
                return {'command': uv, 'args': ['run', '--directory', root, 'python', cand]}
        raise RuntimeError('Installed the repo, but could not find how to start it.')
    if os.path.exists(os.path.join(root, 'go.mod')):
        go = shutil.which('go', path=mcp.env_path())
        if not go:
            raise RuntimeError('This tool is written in Go. Install Go (brew install go), then try again.')
        out = os.path.join(root, 'kern-server')
        cmd_dir = next((os.path.join('cmd', d) for d in sorted(os.listdir(os.path.join(root, 'cmd')))
                        if os.path.isdir(os.path.join(root, 'cmd', d))), '.') if os.path.isdir(os.path.join(root, 'cmd')) else '.'
        run([go, 'build', '-o', out, './' + cmd_dir], root, say)
        return {'command': out, 'args': ['stdio'] if 'github-mcp-server' in root else []}
    return None
