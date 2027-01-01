"""What an attribute can do through static/js/actions.js, and that a name on a map is text. Run in Node, with a small page made by hand."""
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

pytestmark = [pytest.mark.guard, pytest.mark.skipif(not shutil.which('node'), reason='needs Node')]
ROOT = pathlib.Path(__file__).resolve().parent.parent

_PAGE = r"""
const src = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const on = {}, did = [];
console.error = () => {};
const proto = { aForm: { submit: () => did.push('form by its id') } };          // as the browser finds an element by its id
globalThis.window = Object.create(proto);
window.hello = (...a) => did.push(['hello', ...a]);
window.HWMap = { go: () => did.push('go') };
window.location = { reload: () => did.push('reload') };
globalThis.document = { addEventListener: (k, f) => { (on[k] = on[k] || []).push(f); }, querySelectorAll: () => [], readyState: 'complete' };
globalThis.Element = function () {};
new Function('window', 'document', src.js)(window, document);
const out = src.calls.map(([kind, text]) => {
  did.length = 0;
  const el = { value: 'v', remove: () => did.push('removed'), form: { submit: () => did.push('own form') },
               parentNode: { remove: () => did.push('parent') }, ownerDocument: { location: { reload: () => did.push('document') } },
               getAttribute: a => a === 'data-' + kind ? text : null, hasAttribute: a => a === 'data-' + kind };
  el.closest = s => s.includes('data-' + kind) ? el : null;
  const ev = { target: el, type: kind, preventDefault() {}, stopPropagation() {} };
  (on[kind] || []).forEach(f => { try { f(ev); } catch (e) {} });
  return JSON.parse(JSON.stringify(did));
});
process.stdout.write(JSON.stringify(out));
"""


def _did(*calls):
    js = (ROOT / 'static/js/actions.js').read_text(encoding='utf-8')
    r = subprocess.run(['node', '-e', _PAGE], input=json.dumps({'js': js, 'calls': calls}), capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_calls_that_pages_make_work():
    assert _did(('click', "hello(1, 'a', this.value)"), ('click', 'location.reload()'), ('click', 'HWMap.go()'), ('change', 'this.form.submit()'),
                ('error', 'this.remove()'), ('error', 'hello()')) == [[['hello', 1, 'a', 'v']], ['reload'], ['go'], ['own form'], ['removed'], [['hello']]]


def test_an_attribute_gets_to_no_other_element():
    assert _did(('click', 'aForm.submit()'), ('click', 'this.parentNode.remove()'), ('click', 'this.ownerDocument.location.reload()'),
                ('error', 'location.reload()'), ('error', 'this.form.submit()'), ('error', 'aForm.submit()')) == [[]] * 6


def test_a_name_in_the_layers_control_is_text():
    js = (ROOT / 'static/js/maps.js').read_text(encoding='utf-8')
    assert re.findall(r'overlayNames\[(.*?)\] =', js)[-1] == 'text(x.name)'


def test_the_dashboard_of_home_assistant_escapes_names():
    sys.path.insert(0, str(ROOT / 'docs' / 'ha'))
    try:
        import build_dashboard
    finally:
        sys.path.pop(0)
    run = "const states = {a: {state: '<img src=x onerror=1>'}, b: {state: '5'}};" + build_dashboard.PRELUDE + \
        "process.stdout.write(JSON.stringify([esc('<b \"x\" \\'y\\'>&'), s('a'), s('b'), s('none') == null]))"
    r = subprocess.run(['node', '-e', run], capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ['&#60;b &#34;x&#34; &#39;y&#39;&#62;&#38;', '&#60;img src=x onerror=1&#62;', '5', True]
    source = (ROOT / 'docs/ha/build_dashboard.py').read_text(encoding='utf-8')
    assert not re.findall(r'\$\{(?:A|r|e)\.(?:name|n)\b', source)
