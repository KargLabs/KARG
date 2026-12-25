"""Every way a model has been seen to write a tool call. Run before every install (build.sh does):  python3 tests/test_calls.py"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import calls

W = ('write_file', {'path': 'press.txt', 'content': 'FOR IMMEDIATE RELEASE\nHarbor Arena turns 75.'})
S = ('web_search', {'query': 'Harbor Arena 1952'})
J = json.dumps
CASES = [   # (name, text, expected (tool, args))
 ('qwen xml', '<tool_call>\n<function=write_file>\n<parameter=path>\npress.txt\n</parameter>\n<parameter=content>\nFOR IMMEDIATE RELEASE\nHarbor Arena turns 75.\n</parameter>\n</function>\n</tool_call>', W),
 ('xml without wrapper', '<function=web_search>\n<parameter=query>\nHarbor Arena 1952\n</parameter>\n</function>', S),
 ('xml, wrapper never closed', '<tool_call>\n<function=web_search>\n<parameter=query>\nHarbor Arena 1952\n</parameter>\n</function>', S),
 ('hermes json in tags', '<tool_call>\n' + J({'name': W[0], 'arguments': W[1]}) + '\n</tool_call>', W),
 ('json in tags, no close tag', '<tool_call>\n' + J({'name': S[0], 'arguments': S[1]}), S),
 ('bare json name/arguments', J({'name': W[0], 'arguments': W[1]}), W),
 ('pretty bare json', J({'name': W[0], 'arguments': W[1]}, indent=2), W),
 ('fenced json', '```json\n' + J({'name': S[0], 'arguments': S[1]}) + '\n```', S),
 ('fenced, no language', '```\n' + J({'name': S[0], 'arguments': S[1]}) + '\n```', S),
 ('tool/args keys', J({'tool': 'web_search', 'args': {'query': 'Harbor Arena 1952'}}), S),
 ('action/query (the 80B)', '{\n"action": "search",\n"query": "Harbor Arena 1952"\n}', S),
 ('openai style', J({'type': 'function', 'function': {'name': 'web_search', 'arguments': J(S[1])}}), S),
 ('arguments as a string', J({'name': 'web_search', 'arguments': J(S[1])}), S),
 ('parameters key', J({'name': 'web_search', 'parameters': S[1]}), S),
 ('mistral list', '[TOOL_CALLS] [' + J({'name': 'web_search', 'arguments': S[1]}) + ']', S),
 ('list of calls, first used', J([{'name': 'web_search', 'arguments': S[1]}, {'name': 'quick', 'arguments': {'q': 'x'}}]), S),
 ('words before the call', 'Let me look that up.\n<tool_call>\n' + J({'name': 'web_search', 'arguments': S[1]}) + '\n</tool_call>', S),
 ('words before a fenced call', 'I will search now.\n```json\n' + J({'name': 'web_search', 'arguments': S[1]}) + '\n```', S),
 ('name then json', '<tool_call>write_file\n' + J(W[1]) + '\n</tool_call>', W),
 ('function key as name', J({'function': 'web_search', 'query': 'Harbor Arena 1952'}), S),
 ('python style', 'write_file(path="press.txt", content="FOR IMMEDIATE RELEASE\\nHarbor Arena turns 75.")', W),
 ('alias names', J({'name': 'search', 'arguments': {'q': 'Harbor Arena 1952'}}), S),
 ('braces inside the content', J({'name': 'write_file', 'arguments': {'path': 'a.json', 'content': '{"x": [1, 2]}'}}), ('write_file', {'path': 'a.json', 'content': '{"x": [1, 2]}'})),
 ('long content with quotes', J({'name': 'write_file', 'arguments': {'path': 'a.txt', 'content': 'He said "hi" ' * 200}}), ('write_file', {'path': 'a.txt', 'content': 'He said "hi" ' * 200})),
]
NOT_CALLS = ['Here is your answer.', 'The set {1, 2, 3} has three members.', 'Use `ls` to list files.', '```python\nprint("hi")\n```',
             'JSON looks like {"a": 1}, with braces.', '[1] See the first source.', 'a < b and the <b>tag</b>']
BROKEN = [('cut off json', '{"name": "write_file", "arguments": {"path": "press.txt", "content": "FOR IMMEDIATE REL'),
          ('cut off xml', '<tool_call>\n<function=write_file>\n<parameter=path>\npress')]
bad = 0
def check(ok, label):
    global bad
    print(('ok    ' if ok else 'FAIL  ') + label); bad += (not ok)

for name, text, want in CASES:
    c = calls.extract(text)
    check(bool(c) and not c.get('broken') and (c['name'], c['args']) == want, 'extract: ' + name + ('' if c else '  -> nothing') )
    # while it streams, no prefix of the reply may ever show any part of the call
    leaks = [i for i in range(1, len(text) + 1) if any(t in calls.visible(text[:i])[0] for t in ('<tool_call', '<function', '"name"', '"arguments"', '"action"', '"tool"', '{"', '```json', '[TOOL_CALLS]'))]
    check(not leaks, 'stream hides: ' + name + (f'  leaked at {leaks[:3]}' if leaks else ''))
for text in NOT_CALLS:
    full = calls.visible(text)[0]
    check(calls.extract(text) is None and text.startswith(full) and len(text) - len(full) <= 3, 'plain text untouched (a closing fence may wait a moment): ' + text[:40].replace('\n', ' '))
for name, text in BROKEN:
    c = calls.extract(text); check(bool(c) and c.get('broken') and calls.visible(text)[0] == '', 'broken call caught, nothing shown: ' + name)
c = calls.extract('Let me look.\n<tool_call>\n{"name": "web_search", "arguments": {"query": "x"}}\n</tool_call>')
check(calls.visible('Let me look.\n<tool_call>\n{"na')[0] == 'Let me look.', 'words before a call stay visible')
print(f'\n{len(CASES) * 2 + len(NOT_CALLS) + len(BROKEN) + 1} checks, {bad} failed'); sys.exit(1 if bad else 0)
