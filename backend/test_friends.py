"""Work on this with a friend, without a network: the locks, the three words, names and paths, and what waits for a yes. Run: python3 backend/test_friends.py"""
import os, tempfile
os.environ['KERN_SUPPORT'] = tempfile.mkdtemp()
import friends, phone
new, raw = phone.new_key, phone.raw_pub
def fails(f, *a):
    try: f(*a)
    except Exception: return True
h, g, eh, eg = new(), new(), new(), new(); s = b's' * 16
a, b = friends.keys('first', h, raw(g), eh, raw(eg), s, 'host'), friends.keys('first', raw(h), g, raw(eh), eg, s, 'guest')
assert a[2] == b[2] and len(a[2]) == 3 and b[0].open(a[0].close({'x': 1})) == {'x': 1} and a[1].open(b[1].close({'y': 2})) == {'y': 2}; print('ok  both Macs get the same keys and the same three words')
m = new(); c = friends.keys('first', h, raw(m), eh, raw(eg), s, 'host'); d = friends.keys('first', raw(h), g, raw(eh), eg, b'x' * 16, 'guest'); assert c[2] != b[2] and fails(b[0].open, c[0].close({'x': 1})) and fails(d[0].open, a[0].close({'x': 1})); print('ok  someone in between, or another link: other words, and nothing opens')
l = friends.close_late(h, raw(g), {'n': 1}); assert friends.open_late(g, raw(h), l) == {'n': 1} and fails(friends.open_late, g, raw(m), l) and fails(friends.open_late, m, raw(h), l); print('ok  a message for a sleeping Mac opens only there, and only from this friend')
assert friends.safe_rel('art/hero.png') == 'art/hero.png' and all(friends.safe_rel(p) is None for p in ('../x', '/etc/x', 'a/../../x', '.zshrc', 'a/.git/x', '', None, 'a//b', 'x' * 200, 'a\u202eb')); print('ok  a friend\'s file name never leads out of its folder or hides')
assert '/' not in friends.person('Sam/../x') and len(friends.person('y' * 99)) <= 30 and '/Users' not in friends.tidy('see /' + 'Users/someone/work/a.txt'); print('ok  names are plain, and paths of this Mac stay here')
assert friends.secret('key sk-' + 'ant-api03-' + 'Ab3dE5gH' * 6) and not friends.secret('The hero jumps higher now.'); print('ok  a key in an answer is noticed')
assert friends.may('agent:claude') and not friends.may('agent:copilot') and friends.may('kern'); print('ok  only agents that can be kept to one folder may join')
