import test from 'node:test';
import assert from 'node:assert/strict';
import {isValidVersion, versionsMismatch} from '../src/lib/version.js';

test('matching CalVer build versions do not produce a warning', () => {
    assert.equal(versionsMismatch('26.12.10.2', '26.12.10.2'), false);
});

test('different valid versions produce a warning', () => {
    assert.equal(versionsMismatch('26.12.10.1', '26.12.10.2'), true);
});

test('an outdated frontend bundle is compared using its actual build version', () => {
    const loadedFrontendBuild = '26.12.10.1';
    const currentBackend = '26.12.10.2';
    assert.equal(versionsMismatch(loadedFrontendBuild, currentBackend), true);
});

test('missing or malformed versions do not produce a false warning', () => {
    for (const value of [null, undefined, '', '26.13.10.1', '26.02.30.1', 'v26.12.10.1', '1.2']) {
        assert.equal(isValidVersion(value), false);
        assert.equal(versionsMismatch('26.12.10.2', value), false);
    }
});

test('legacy SemVer remains supported', () => {
    assert.equal(versionsMismatch('0.1.2', '0.1.2'), false);
    assert.equal(versionsMismatch('0.1.2', '0.1.3'), true);
});
