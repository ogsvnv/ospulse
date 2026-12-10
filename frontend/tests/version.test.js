import test from 'node:test';
import assert from 'node:assert/strict';
import {isValidVersion, versionsMismatch} from '../src/lib/version.js';

test('matching CalVer build versions do not produce a warning', () => {
    assert.equal(versionsMismatch('26.12.11.2', '26.12.11.2'), false);
});
test('different valid CalVer versions produce a warning', () => {
    assert.equal(versionsMismatch('26.12.11.1', '26.12.11.2'), true);
});
test('an outdated frontend bundle is compared using its actual build version', () => {
    assert.equal(versionsMismatch('26.12.10.1', '26.12.11.2'), true);
});
test('missing, invalid and pre-CalVer versions are rejected', () => {
    for (const value of [null, undefined, '', '26.13.11.1', '26.02.30.1', 'v26.12.11.2', '26.12.11']) {
        assert.equal(isValidVersion(value), false);
        assert.equal(versionsMismatch('26.12.11.2', value), false);
    }
});
