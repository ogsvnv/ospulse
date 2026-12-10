import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {parseHistory,referenceParts} from '../src/lib/release-history.js';

test('release history includes installed and previous versions, not unreleased headings',()=>{
    const version=JSON.parse(readFileSync(new URL('../package.json',import.meta.url))).version;
    const history=parseHistory(readFileSync(new URL('../../CHANGELOG.md',import.meta.url),'utf8'));
    assert.equal(history[0].version,version);
    assert.ok(history.some(x=>x.version==='0.1.0'));
    assert.ok(history.some(x=>x.version==='0.1.1'));
    assert.equal(new Set(history.map(x=>x.version)).size,history.length);
});
test('unreleased headings are excluded and unsafe text is not turned into links',()=>{
    const result=parseHistory('## В разработке (9.0.0)\n- pending\n## 1.0.0\n### Новое\n- <script>bad</script> #42 PR #9');
    assert.equal(result.length,1);
    assert.equal(result[0].groups[0].lines[0].text,'<script>bad</script> #42 PR #9');
    const parts=referenceParts(result[0].groups[0].lines[0].text);
    assert.deepEqual(parts.filter(p=>p.href).map(p=>p.href),['https://github.com/ogsvnv/ospulse/issues/42','https://github.com/ogsvnv/ospulse/pull/9']);
    assert.ok(parts.some(p=>p.text.includes('<script>')&&!p.href));
});

test('release history accepts CalVer tags', () => {
    const releases = parseHistory('## 26.12.10.1\\n### Изменения\\n- deployed\\n');
    assert.equal(releases.length, 1);
    assert.equal(releases[0].version, '26.12.10.1');
});
