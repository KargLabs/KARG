"""Run this whenever a model is added to KARG: can it make websites and graphics? No window, about 5 minutes, saves nothing in KARG's data.
Quit KARG first, because only one model fits in memory.

  KARG's own models:   python backend/tests/model_check.py 35        (or a model id from KARG's catalog)
  any other model:     python backend/tests/model_check.py http://127.0.0.1:11434/v1 MODEL-NAME      (Ollama, LM Studio, llama.cpp)

Use .venv/bin/python, and KERN_ENGINE_DIR=engine for the 35B."""
import os, re, shutil, sys, tempfile, time
real = os.path.expanduser('~/Library/Application Support/KARG'); T = os.path.realpath(tempfile.mkdtemp(prefix='karg-model-check-')); S = os.path.join(T, 'support')
os.makedirs(os.path.join(S, 'models')); os.environ['KERN_SUPPORT'] = S
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import agent, designlook, download, presets, registry
if len(sys.argv) < 2: sys.exit(__doc__)
W = os.path.join(T, 'chat'); os.makedirs(W); strict = 'abliterated' in sys.argv[1]; said = []; a = None
def emit(e):
    if e['type'] == 'text': said.append(e['delta'])
    if e['type'] in ('tool', 'tool_result', 'error'): log.append(e)
    if e['type'] == 'approval': a.approve(e['id'], True)
log = []; reg = registry.Registry(W, lambda *x: None, emit); reg.set_strict(strict)
if strict: reg.cfg['strict_on'] = ['make_design', 'edit_file', 'read_file', 'write_file', 'list_dir']       # what a person turns on under Tools
if sys.argv[1].startswith('http'):
    from apimodel import ApiAgent, ApiModel
    m = ApiModel(sys.argv[1], sys.argv[2]); a = ApiAgent(m, emit, W, os.path.join(T, 'log'), reg)
else:
    from model import EngineModel
    src = os.path.join(real, 'model') if sys.argv[1] == '35' else os.path.join(real, 'models', sys.argv[1]); here = os.path.join(T, 'models', os.path.basename(src)); os.makedirs(here)
    for f in os.listdir(src):                            # links, so the installed copy is never written to
        if f != 'kernels.metal': os.symlink(os.path.join(src, f), os.path.join(here, f))
    m = EngineModel(src=here); a = agent.Agent(m, emit, W, os.path.join(T, 'log'), reg); presets.apply('standard', a, m)
bad = 0
def ask(q):
    said.clear(); log.clear(); t = time.time(); a.send(q); return time.time() - t
def check(what, ok, t=None):
    global bad; bad += not ok; print(('PASS  ' if ok else 'FAIL  ') + what + (f'  ({t:.0f} s)' if t else ''), flush=True)
    if not ok:
        for e in log: print('      ', e['type'], str(e.get('args') or e.get('text'))[:400].replace('\n', ' / '))
        print('       said:', ''.join(said)[:400].replace('\n', ' / '))
def find(end): return [os.path.join(d, f) for d, _, fs in os.walk(W) for f in fs if f.endswith(end)]
def text(fs): return '\n'.join(open(f).read() for f in fs)
t = ask('Make a website for my dog grooming shop, Muddy Paws, in Asheville. We do baths, haircuts and nail trims. Phone 828 555 0119.'); page = text(find('index.html'))
check('makes a website', page.count('<section') >= 3 and 'Muddy Paws' in page, t); check('with the phone number', '555' in page and '0119' in page)
t = ask('Change the headline to: Clean dogs, happy walks home'); check('changes it when asked', re.search(r'<h1[^>]*>[^<]*Clean dogs', text(find('index.html'))), t)
t = ask('Make an Instagram carousel with 3 tips for brushing a long-haired dog.'); pics = [f for f in find('.png') if '/images/' not in f]; check('makes a carousel of 3 or more pictures', len(pics) >= 3, t)
words = text(find('content.md')); site = text(find('index.html')); check('and keeps the website', 'Clean dogs' in site); check('no placeholders left in', not re.search(r'\[[Yy]our ', words))
t = ask('Save my brand for later designs: the name is Muddy Paws and my colors are #0B6E4F and #F7F3E9.'); b = designlook.load_brand(); check('saves a brand', b.get('name') == 'Muddy Paws' and '0B6E4F' in b.get('colors', '').upper(), t)
out = os.path.join(tempfile.gettempdir(), 'karg-model-check'); shutil.rmtree(out, ignore_errors=True); shutil.copytree(W, out); shutil.rmtree(T, ignore_errors=True)
print(f'\n{"This model can design in KARG." if not bad else str(bad) + " checks failed."} Look at what it made: {out}'); sys.stdout.flush(); os._exit(bool(bad))
