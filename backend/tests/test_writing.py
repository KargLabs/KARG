"""browser_type in real pages: a field, a page's own editor, CodeMirror 5 and 6 and Monaco, in a hidden Chrome with the real Browser tool.
Needs Node.js, Chrome and the internet the first time (npm). Run: python3 backend/tests/test_writing.py"""
import http.server, json, os, re, shutil, subprocess, sys, tempfile, threading, time
T = os.path.realpath(tempfile.mkdtemp()); os.environ['KERN_SUPPORT'] = T; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import browserview, installer, mcp, registry
if not shutil.which('npm', path=mcp.env_path()): print('no Node.js here, not tested'); sys.exit(0)
registry.SUPPORT = T; registry.CONFIG = T + '/tools.json'; n = 0; fails = []
def check(label, cond, more=''):
    global n; n += 1; print('ok  ' if cond else 'FAIL', label, '' if cond else str(more)[:500])
    if not cond: fails.append(label)
env = {**os.environ, 'PATH': mcp.env_path()}; E = os.environ.get('KARG_EDITORS') or T + '/ed'; os.makedirs(E, exist_ok=True)
if not os.path.exists(E + '/cm6.js'):
    open(E + '/package.json', 'w').write('{}'); open(E + '/in.js', 'w').write("import {basicSetup, EditorView} from 'codemirror'; import {html} from '@codemirror/lang-html'; window.v = new EditorView({extensions: [basicSetup, html()], parent: document.body});")
    subprocess.run(['npm', 'i', '--silent', 'codemirror@6', '@codemirror/lang-html', 'esbuild', 'monaco-editor@0.52', 'cm5@npm:codemirror@5'], cwd=E, env=env, check=True); subprocess.run([E + '/node_modules/.bin/esbuild', 'in.js', '--bundle', '--outfile=cm6.js', '--log-level=error'], cwd=E, env=env, check=True)
P = {'form.html': '<label>Name <input id="i" value="old"></label><label>Note <textarea id="t"></textarea></label><div contenteditable="true" role="textbox" aria-label="Mail" id="d">hi</div><button>Go</button>', 'cm6.html': '<script src="cm6.js"></script>',
     'cm5.html': '<link rel="stylesheet" href="node_modules/cm5/lib/codemirror.css"><script src="node_modules/cm5/lib/codemirror.js"></script><script src="node_modules/cm5/addon/edit/closebrackets.js"></script><script>v = CodeMirror(document.body, {autoCloseBrackets: true, lineNumbers: true})</script>',
     'monaco.html': '<div id="m" style="height:400px"></div><script src="node_modules/monaco-editor/min/vs/loader.js"></script><script>require.config({paths: {vs: "node_modules/monaco-editor/min/vs"}}); require(["vs/editor/editor.main"], () => { v = monaco.editor.create(document.getElementById("m"), {language: "html"}); document.title = "ready"; })</script>',
     'frame.html': '<iframe src="cm6.html" width="600" height="400"></iframe>'}
for k, v in P.items(): open(f'{E}/{k}', 'w').write('<!DOCTYPE html><meta charset="utf-8"><title>x</title><body>' + v)
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(s, *a): super().__init__(*a, directory=E)
    def log_message(s, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); srv.daemon_threads = True; threading.Thread(target=srv.serve_forever, daemon=True).start(); at = f'http://127.0.0.1:{srv.server_port}/'
r = registry.Registry(T, lambda *a: None); cfg = json.loads(json.dumps(installer.CATALOG[0]['config'])); cfg['args'] += ['--headless'] + os.environ.get('KARG_CHROME_ARGS', '').split(); r.cfg['servers'] = {'browser': cfg}
r.connect('browser'); assert 'browser' in r.servers, r.status; js = lambda f: json.loads(re.search(r'### Result\n(.*?)\n(?:###|$)', r.servers['browser'].call('browser_evaluate', {'function': f}) + '\n', re.S)[1])
CODE = '<!DOCTYPE html>\n<html>\n  <body>\n    <h1 class="a">KARG "é" \\ </h1>\n    <script>\n      function f(a) {\n        return [a, `x`];\n      }\n    </script>\n  </body>\n</html>\n'
ref = lambda s, what: re.search(r'\[(\w+)\] ' + what, s)[1]
try:
    s = r.call('browser_navigate', {'url': at + 'form.html'}); check('a new page: nothing has the cursor, and it says so', 'no field has the cursor' in r.call('browser_type', {'text': 'x'}))
    r.call('browser_type', {'target': ref(s, 'textbox "Name'), 'text': 'new'}); check('a field is replaced', js('() => i.value') == 'new')
    r.call('browser_type', {'target': ref(s, 'textbox "Note'), 'text': CODE}); r.call('browser_type', {'text': 'more'}); check('a text box takes many lines, then goes on at the cursor', js('() => t.value') == CODE + 'more', js('() => t.value'))
    r.call('browser_type', {'target': ref(s, 'textbox "Mail'), 'text': 'one two'}); check('a mail box is replaced', js('() => d.innerText').strip() == 'one two', js('() => d.innerText'))
    check('a field that is not there: an error, soon', r.call('browser_type', {'target': 'e999', 'text': 'x'}).startswith('error'))
    for page, get, focus in (('cm6.html', '() => v.state.doc.toString()', 'v.focus()'), ('cm5.html', '() => v.getValue()', 'v.focus()'), ('monaco.html', '() => v.getValue()', 'v.focus()')):
        s = r.call('browser_navigate', {'url': at + page}); time.sleep(3 if page[0] == 'm' else .3); js('() => { ' + focus + '; return 1; }'); t0 = time.time(); a = r.call('browser_type', {'text': CODE}); dt = time.time() - t0
        got = js(get); check(f'{page}: the whole text exactly, in {dt:.1f} s', got == CODE, (a, got)); r.call('browser_type', {'text': 'short', 'replace': 'true'}); check(f'{page}: replaced', js(get) == 'short', js(get))
    s = r.call('browser_snapshot', {}); m = re.search(r'\[(\w+)\] textbox', s)
    if m: r.call('browser_type', {'target': m[1], 'text': CODE}); check('monaco.html: by its [ref]', js('() => v.getValue()') == CODE, js('() => v.getValue()'))
    s = r.call('browser_navigate', {'url': at + 'frame.html'}); time.sleep(.5); s = r.call('browser_snapshot', {}); a = r.call('browser_type', {'target': ref(s, 'textbox'), 'text': CODE}); check('an editor inside a frame', js('() => frames[0].v.state.doc.toString()') == CODE, a)
finally: r.close()
print(f'{n} checks, {len(fails)} failed'); sys.exit(bool(fails))
