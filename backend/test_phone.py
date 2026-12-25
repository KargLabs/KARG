"""Phone control without a relay: the locks, the passkey check and what a phone sees of a chat. Run: python3 backend/test_phone.py"""
import json, os, secrets, tempfile
os.environ['KERN_SUPPORT'] = tempfile.mkdtemp()
import phone
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from phonewords import WORDS
def fails(f, *a):
    try: f(*a)
    except Exception: return True
k = secrets.token_bytes(32); a, b = phone.Lock(k), phone.Lock(k); one, two = a.close({'x': 1}), a.close({'x': 'é漢'}); assert b.open(one) == {'x': 1} and fails(b.open, one); b.n = 1; assert b.open(two) == {'x': 'é漢'}; print('ok  a locked message opens once, in its turn')
assert fails(phone.load_pub, b'\4' + b'\1' * 64) and fails(phone.load_pub, phone.raw_pub(phone.new_key())[:-1]); print('ok  a made-up key is refused')
O = 'https://phone.example'; key = phone.new_key(); n = phone.raw_pub(key); cid = secrets.token_bytes(20); rp = phone.sha('phone.example').digest(); cd = lambda t, c, o=O: json.dumps({'type': t, 'challenge': c, 'origin': o}).encode()
new = lambda fl=0x45, o=O: {'cd': phone.b64(cd('webauthn.create', 'c1', o)), 'ad': phone.b64(rp + bytes([fl]) + bytes(20) + bytes([0, 20]) + cid + bytes.fromhex('a5010203262001215820') + n[1:33] + bytes.fromhex('225820') + n[33:])}
cred = phone.passkey_new(new(), 'c1', O); assert phone.unb64(cred['pub']) == n; assert all(fails(phone.passkey_new, *x) for x in ((new(), 'c2', O), (new(0x41), 'c1', O), (new(o='https://evil.example'), 'c1', O), (new(), 'c1', 'https://evil.example')))
def yes(c='q', fl=5, o=O, t='webauthn.get', kk=key): d, ad = cd(t, c, o), rp + bytes([fl]) + bytes(4); return {'id': cred['id'], 'cd': phone.b64(d), 'ad': phone.b64(ad), 'sig': phone.b64(kk.sign(ad + phone.sha(d).digest(), ec.ECDSA(hashes.SHA256())))}
assert phone.passkey_ok(cred, yes(), 'q', O) and not any(phone.passkey_ok(cred, y, 'q', O) for y in (yes('z'), yes(fl=1), yes(fl=4), yes(o='https://evil.example'), yes(t='webauthn.create'), yes(kk=phone.new_key()), {}, {**yes(), 'id': 'x'})); print('ok  only a recognised person, on our address, answering this very question')
c = {'id': 'c1', 'name': 'run'}; L = phone.lines([{'type': 'user', 'text': 'hi', 'files': ['a.pdf']}, {'type': 'switch', 'to_label': 'Scout'}, {'type': 'text', 'delta': 'Hel'}, {'type': 'text', 'delta': 'lo'}, {'type': 'tool', **c, 'args': {'command': 'cat secret'}}, {'type': 'approval', **c}])
assert L == [{'w': 'you', 't': 'hi (1 attached)'}, {'w': 'ai', 'n': 'Scout', 't': 'Hello'}, {'w': 'step', 't': 'Waiting for your OK'}] and 'secret' not in json.dumps(L); r = lambda t: phone.lines([{'type': 'tool', **c}, {'type': 'approval', **c}, {'type': 'tool_result', 'id': 'c1', 'text': t}]); assert r('Denied')[0]['t'] == 'Not allowed' and r('secret') == [{'w': 'step', 't': 'Ran a command'}]
assert sum(len(m['t']) for m in phone.lines([x for i in range(99) for x in ({'type': 'user', 'text': 'w' * 9000}, {'type': 'done'})])) <= phone.ALL; print('ok  a chat reaches the phone short, without what tools gave back')
assert len(set(WORDS)) == 2048 and all(w.isalpha() and w.islower() for w in WORDS); assert not phone.ADDR or phone.ADDR.startswith('https://'); print('all passed')
