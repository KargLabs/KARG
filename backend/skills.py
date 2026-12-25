"""Skills: folders with a SKILL.md (YAML-style front matter with name + description, then instructions), the same layout
Claude skills use. KARG lists each skill's name and one-line description in the system prompt; the model calls
use_skill(name) to load the full instructions only when a task needs them, so skills cost few tokens until used."""
import os, re, shutil

SKILLS_DIR = os.path.expanduser('~/Library/Application Support/KARG/skills')


def parse(path):
    text = open(path, errors='replace').read()
    meta, body = {}, text
    m = re.match(r'^---\s*\n(.*?)\n---\s*\n?(.*)$', text, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            k = re.match(r'^([A-Za-z_-]+)\s*:\s*(.*)$', line)
            if k:
                meta[k.group(1).lower()] = k.group(2).strip().strip('"\'')
    return meta, body


def find_skill_files(root, limit=200):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith('.') and x not in ('node_modules', '__pycache__', 'venv', '.venv')]
        if 'SKILL.md' in files:
            out.append(os.path.join(d, 'SKILL.md'))
            if len(out) >= limit:
                break
    return out


class Skills:
    def __init__(self, root=SKILLS_DIR):
        self.root = root; os.makedirs(root, exist_ok=True)

    def list(self):
        out = []
        for f in sorted(find_skill_files(self.root)):
            meta, _ = parse(f)
            name = meta.get('name') or os.path.basename(os.path.dirname(f))
            out.append({'name': name, 'description': (meta.get('description') or '')[:300], 'dir': os.path.dirname(f)})
        return out

    def get(self, name):
        for s in self.list():
            if s['name'].lower() == (name or '').strip().lower():
                return s
        return None

    def load(self, name):
        s = self.get(name)
        if not s:
            names = ', '.join(x['name'] for x in self.list()) or 'none installed'
            return f'error: no skill named "{name}". Installed skills: {names}'
        _, body = parse(os.path.join(s['dir'], 'SKILL.md'))
        files = []
        for d, dirs, fs in os.walk(s['dir']):
            dirs[:] = [x for x in dirs if not x.startswith('.')]
            files += [os.path.join(d, f) for f in fs if f != 'SKILL.md']
        extra = ('\n\nFiles in this skill (read them with read_file when the instructions point to them):\n' +
                 '\n'.join(files[:40])) if files else ''
        return f'Skill "{s["name"]}" (folder: {s["dir"]})\n\n{body.strip()}{extra}'

    def install_from(self, src):
        """copy every skill folder found under src into the skills folder; returns the installed names"""
        names = []
        for f in find_skill_files(src):
            d = os.path.dirname(f); meta, _ = parse(f)
            name = re.sub(r'[^\w.-]+', '-', meta.get('name') or os.path.basename(d)).strip('-') or 'skill'
            dest = os.path.join(self.root, name)
            if os.path.exists(dest):
                shutil.rmtree(dest)
            shutil.copytree(d, dest, ignore=shutil.ignore_patterns('.git', 'node_modules'))
            names.append(name)
        return names

    def remove(self, name):
        s = self.get(name)
        if s and os.path.realpath(s['dir']).startswith(os.path.realpath(self.root) + os.sep):
            shutil.rmtree(s['dir']); return True
        return False
