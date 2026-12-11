import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {parseHistory,referenceParts} from '../src/lib/release-history.js';

test('release history includes current CalVer and archived notes, not unreleased headings',()=>{
    const history=parseHistory(readFileSync(new URL('../../CHANGELOG.md',import.meta.url),'utf8'));
    assert.equal(history[0].version,'26.12.11.3');
    assert.ok(history.some(x=>x.version==='До CalVer'));
    assert.equal(new Set(history.map(x=>x.version)).size,history.length);
});
test('unreleased headings are excluded and unsafe text is not turned into links',()=>{
    const result=parseHistory('## В разработке (not-a-version)\n- pending\n## not-a-calver\n### Новое\n- <script>bad</script> #42 PR #9');
    assert.equal(result.length,0);
    const parts=referenceParts('<script>bad</script> #42 PR #9');
    assert.deepEqual(parts.filter(p=>p.href).map(p=>p.href),['https://github.com/ogsvnv/ospulse/issues/42','https://github.com/ogsvnv/ospulse/pull/9']);
    assert.ok(parts.some(p=>p.text.includes('<script>')&&!p.href));
});
test('release history accepts CalVer tags', () => {
    const releases = parseHistory('## 26.12.10.1\n### Изменения\n- deployed\n');
    assert.equal(releases.length, 1);
    assert.equal(releases[0].version, '26.12.10.1');
});
