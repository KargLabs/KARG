"""Websites and graphics: words from any model, drawing, the person's brand, Undo, Trace and Abliterated mode. No model needed.
python3 tests/test_design.py"""
import json, os, re, shutil, sys, tempfile
T = os.path.realpath(tempfile.mkdtemp()); os.environ['HOME'] = T; os.environ['KERN_SUPPORT'] = os.path.join(T, 'support')
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, '..'))
import agent, calls, design, designlook, designtext, library, registry, tools, trace
n = 0; fails = []
def check(label, cond):
    global n; n += 1
    if not cond: fails.append(label); print('FAIL', label)
W = os.path.join(T, 'w'); os.makedirs(W); b = tools.Tools(W, lambda *a: None); read = lambda *p: open(os.path.join(W, *p)).read()
SITE = '# Fresh bread in Leeds\nBaked daily.\nbutton: Call us\n## Bread\n- Rye: dense and dark\n- White: soft\n## Visit\nphone: 0113 555 0100'

# the many ways a model writes the same words
forms = {'markdown': '# A\nOne.\n---\n# B\nTwo.\n---\n# C\nThree.', 'fence': '```markdown\n# A\nOne.\n---\n# B\nTwo.\n---\n# C\nThree.\n```', 'labels': 'Slide 1: A\nOne.\nSlide 2: B\nTwo.\nSlide 3: C\nThree.',
         'bold labels': '**Slide 1: A**\nOne.\n\n**Slide 2: B**\nTwo.\n\n**Slide 3: C**\nThree.', 'json': json.dumps({'slides': [{'title': 'A', 'text': 'One.'}, {'title': 'B', 'text': 'Two.'}, {'title': 'C', 'text': 'Three.'}]}),
         'escaped': '# A\\nOne.\\n---\\n# B\\nTwo.\\n---\\n# C\\nThree.'}
for k, v in forms.items(): check('three slides from ' + k, [p['title'] for p in designtext.read(v, True)['parts']] == ['A', 'B', 'C'])
p = designtext.read('Slide 1: Works offline. Use it anywhere, any time.', True)['parts'][0]; check('a long headline becomes a headline and a line', p['title'] == 'Works offline' and p['paras'])
check('short lines stay lines', '<br>' in designtext.rich(designtext.read('Sale\nSaturday\n8am\nMain St', True)['parts'][0]['paras'][0]))

# the form, then a design
b.said = 'A site for my bakery in Leeds, phone 0113 555 0100. Bread and cakes.'
check('only a kind gives the form', b.call('make_design', {'kind': 'website'}).startswith('Nothing is made yet'))
check('one line is not a website', b.call('make_design', {'kind': 'website', 'content': 'A bakery in Leeds.'}).startswith('Nothing is made yet'))
check('but it is not refused twice', b.call('make_design', {'kind': 'website', 'name': 'tiny', 'content': 'A bakery in Leeds.'}).startswith('created'))
r = b.call('make_design', {'kind': 'website', 'name': 'Loaf', 'content': SITE}); check('a website', r.startswith('created loaf/') and 'Fresh bread in Leeds' in read('loaf', 'index.html'))
check('its name stays', 'name: Loaf' in read('loaf', 'content.md')); check('nothing from the internet in it', not re.search(r'(?:src|href)="https?://', read('loaf', 'index.html')) and 'http' not in read('loaf', 'style.css').replace('http://www.w3.org', ''))
check('a preview', b.picture and os.path.exists(b.picture)); check('nothing to check', b.check == [])
r = b.call('edit_file', {'path': 'loaf/content.md', 'old': '# Fresh bread in Leeds', 'new': '# Bread worth the walk'}); check('new words are drawn', 'Bread worth the walk' in read('loaf', 'index.html'))
b.undo.restore(b.undo_id); check('Undo brings back words and page', 'Fresh bread in Leeds' in read('loaf', 'index.html') and 'Fresh bread in Leeds' in read('loaf', 'content.md'))
b.call('make_design', {'kind': 'flyer', 'name': 'sale', 'content': '# Sale\nSaturday'}); f = os.path.join(W, 'sale'); check('a flyer with a PDF', {'sale.png', 'sale.pdf'} <= set(os.listdir(f)))
b.undo.restore(b.undo_id); check('Undo of a new design removes it', not os.path.exists(os.path.join(f, 'sale.png')))
b.call('make_design', {'kind': 'instagram carousel', 'name': 'three', 'content': forms['markdown']}); check('three pictures', sum(x.endswith('.png') for x in os.listdir(os.path.join(W, 'three'))) == 3)
os.makedirs(os.path.join(W, 'mine')); open(os.path.join(W, 'mine', 'notes.txt'), 'w').write('x'); b.call('make_design', {'kind': 'post', 'name': 'mine', 'content': '# Hello'}); check("the person's own folder is left alone", os.listdir(os.path.join(W, 'mine')) == ['notes.txt'])
check('HTML is turned down', b.call('make_design', {'kind': 'website', 'content': '<!DOCTYPE html><html><body>x</body></html>'}).startswith('error: content must'))
check('outside the folder is turned down', 'created' not in b.call('make_design', {'kind': 'post', 'name': 'x', 'content': '# Hi\nphoto: /etc/hosts'}) or not b.made or 'hosts' not in ' '.join(b.made))

# the smallest models
b.short = True; b.call('make_design', {'kind': 'carousel', 'name': 'Brushing Tips', 'content': '1. Use a wide comb first.\n2. Mist the coat: a little water is enough.\n3. Go with the hair.\nbutton: Follow for more'}); check('a list of tips becomes a cover and a picture each', len(b.made) == 6)
b.short = True; b.call('make_design', {'kind': 'website', 'name': 'Tiny Paws', 'content': 'Baths, haircuts, nail trims. We are in Leeds. Phone 828 555 0119.'}); h = read('tiny-paws', 'index.html'); check('a one-line site gets a headline and its phone number', re.search(r'<h1[^>]*>Baths, haircuts, nail trims<', h) and 'tel:' in h)

b.short = False; b.call('make_design', {'kind': 'carousel', 'name': 'Loaf', 'content': '# What this is about, as a short headline\nBread tips\n---\n# One idea per picture\nSlice it cold\n---\n# Save this for later\nbutton: Follow for more'})
check('a carousel never replaces the website of the same name', os.path.exists(os.path.join(W, 'loaf', 'index.html')) and len(b.made) == 4 and 'loaf-carousel' in b.made[0])
ps = designtext.read(read('loaf-carousel', 'content.md').split('\n', 1)[1], True)['parts']; check('copied form words are dropped', [p['title'] for p in ps] == ['Bread tips', 'Slice it cold', 'Save this for later'])
check('Tip 1, Tip 2', len(designtext.read('Tip 1: Brush daily\nTip 2: Go slow\nTip 3: Rest', True)['parts']) == 3)

b.short = False; b.call('make_design', {'kind': 'website', 'name': 'Flat', 'content': 'Flat Dogs Grooming Shop\nServices: Baths, Haircuts, Nail Trims\nLocation: Leeds\nPhone: 828 555 0119'}); h = read('flat', 'index.html'); check('a flat list of facts becomes a site with sections', h.count('<section') >= 3 and '<h1' in h and 'Haircuts' in h)
b.said = ''; b.call('make_design', {'kind': 'brand', 'name': 'Flat', 'look': '#0B6E4F #F7F3E9'}); check('brand colors given as the look', '0B6E4F' in designlook.load_brand().get('colors', '')); design.set_brand({'clear': True}); b.said = 'A site for my bakery in Leeds, phone 0113 555 0100. Bread and cakes.'

# things the person never said
b.call('make_design', {'kind': 'website', 'name': 'h', 'content': SITE + '\nhours: Monday to Friday 9am to 5pm\n## Prices\n- Rye | $6\n- Years: 25 years of baking'})
check('made-up hours, prices and years are pointed out', len(b.check) == 3); check('a phone number they gave is not', not any('0113' in x for x in b.check))

b.call('edit_file', {'path': 'h/content.md', 'old': 'Baked daily.', 'new': 'Baked each morning.'}); check('an edit does not repeat the warning', b.check == [])
b.call('edit_file', {'path': 'h/content.md', 'old': 'Baked each morning.', 'new': 'Over 900 customers.'}); check('unless it adds something new', len(b.check) == 1)

for q in ('Make me a photo of a dog', 'draw a realistic lion', 'create an image of a cat on the beach', 'Can you generate a picture of my dog?'): check('a photo is turned down: ' + q, tools.design_photo(q))
for q in ('Make me an image for my sale', 'make an image for our bake sale, cookies $1', 'Make a flyer with a picture of our menu', 'make an image with my photo dog.jpg', 'Make an image that says Closed Monday', 'post about our house painting service'): check('a design is not: ' + q, not tools.design_photo(q))
b.question = 'Make me a photo of a dog'; check('KARG says it plainly', "can't make photos" in b.call('make_design', {'kind': 'image'})); check('and can still make a design after', b.call('make_design', {'kind': 'image'}).startswith('Nothing is made yet')); b.question = ''

# several options, and a kind that is missing or unknown
import design
one = lambda k, q: design.how_many(k, q)
for k, q, num in (('logo', 'Show some options for alternative logos for KARG', 6), ('logo', 'Make a logo for Sunny Loaf', 0), ('logo', 'give me 4 logo ideas', 4), ('flyer', '3 flyer options for my yard sale', 3), ('flyer', 'Make a flyer with our menu options', 0),
                ('post', 'Make 3 posts for Monday, Tuesday and Friday', 0), ('flyer', 'a flyer with 3 ideas for summer', 0), ('post', 'show me a few different versions', 4), ('logo', 'KARG Logo Options', 6), ('website', 'three website options', 0)):
    check(f'{num or "one"}: {q}', one(k, q) == num)
for kind, name, q, last, want in (('', '', 'Show some options for alternative logos for KARG', None, 'logo'), ('', '', 'make it', 'flyer', 'flyer'), ('image', '', 'Make an image with my logo, 20% off', None, 'post'), ('wordmark', '', 'something for KARG', None, 'logo'),
                                  ('graphic design', '', 'Make a poster for the play', None, 'poster'), ('xyz', '', 'hello', None, 'post'), ('website', '', 'a flyer', None, 'website')):
    check(f'kind {kind!r} for {q!r} is {want}', design.guess_kind(kind, name, '', q, last) == want)
head = lambda f: open(os.path.join(W, f, 'content.md')).readline()
b.question = 'Show some options for alternative logos for KARG'
r = b.call('make_design', {'content': 'KARG\nA modern AI assistant for your Mac', 'look': 'modern, minimal, tech-focused'}); f = re.search(r'created ([\w-]+)/', r)
check('no kind: six different logos', bool(f) and r.count('Option ') == 6 and len(set(re.findall(r'Option \d: ([^,]+),', r))) == 6); f = f[1]
check('and it says they are simple', "can't draw custom symbols" in r)
check('the same call again makes nothing more', 'already made' in b.call('make_design', {'content': 'KARG'}))
Ls, ideas = design.option_looks('logo', 6, head(f).split('options, ')[1].replace('-->', '').strip(), {}, 'KARG', f)
b.question = 'I like the second one, in green'; r = b.call('make_design', {'kind': 'logo', 'name': f}); check('one option on its own, in a new color', f'{f}-option-2/' in r and 'option 2 of 6' in head(f + '-option-2'))
L2, i2 = design.option_looks('logo', 6, head(f + '-option-2').split(': ', 2)[2].split(' ~ ')[0], {}, 'KARG', f, 'green'); check('and it is the same idea and lettering', i2 == ideas and L2[1]['font'] == Ls[1]['font'] and L2[1]['accent'] != Ls[1]['accent'])
b.question = 'show me more logo options'; r = b.call('make_design', {'kind': 'logo', 'name': f}); check('more options get their own folder', f'created {f}-2/' in r); b.question = ''

# brand
b.said = 'My name is Loaf and I like bold fonts'; r = b.call('make_design', {'kind': 'brand', 'name': 'Loaf', 'colors': '#112233 #445566', 'font': 'bold', 'handle': '@loaf'})
br = designlook.load_brand(); check('loose arguments still save a brand', br.get('font') == 'bold' and br.get('name') == 'Loaf'); check("colors and handles nobody gave aren't saved", 'colors' not in br and 'handle' not in br)
shutil.copyfile(b.made[0] if b.made and b.made[0].endswith('.png') else os.path.join(W, 'three', 'three-1.png'), os.path.join(W, 'logo.png')); b.call('make_design', {'kind': 'brand', 'logo': 'logo.png'}); br = designlook.load_brand()
check('a logo gives its colors', len(designlook.colors(br.get('colors', ''))) >= 1 and os.path.isfile(br['logo'])); design.set_brand({'clear': True}); check('the brand can be cleared', designlook.load_brand() == {})

# a model that writes the words as its reply
class B: pass
a = agent.Agent.__new__(agent.Agent); a.design = ['website', 2]; check('words as a reply are used', a.take_design(SITE)['kind'] == 'website'); check('a question is not', a.take_design('What is your phone number, and when are you open each day?') is None)
a.design = ['', 0]; check('ordinary headings in other chats are not', a.take_design(SITE) is None)

# Abliterated mode stays in the folder
s = tools.Tools(W, lambda *a: None); s.strict = True
for bad in ('../out', '/tmp/karg-out'): s.call('make_design', {'kind': 'post', 'name': bad, 'content': '# Hi'})
check('strict mode never leaves the folder', not os.path.exists(os.path.join(T, 'out')) and not os.path.exists('/tmp/karg-out'))
check('no design program keeps running', not os.popen('pgrep -x kern-render').read().strip())
shutil.rmtree(T, ignore_errors=True); print(f'{n} checks, {len(fails)} failed'); sys.exit(bool(fails))
