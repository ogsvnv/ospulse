import test from 'node:test';
import assert from 'node:assert/strict';
import {tokenAccess, tokenRequest} from '../src/lib/token-api.js';

test('admin capability and non-admin access', async () => {
    assert.equal(await tokenAccess(async () => new Response(null,{status:403})),null);
    assert.equal(await tokenAccess(async () => Response.json({csrf_token:'csrf'})),'csrf');
});
test('mutations use same-origin session and CSRF, never secret in URL', async () => {
    const result = await tokenRequest(async (url, opts) => {
        assert.equal(url,'/api/api-tokens/');
        assert.equal(opts.credentials,'same-origin');
        assert.equal(opts.cache,'no-store');
        assert.equal(opts.method,'POST');
        assert.equal(opts.headers['X-CSRFToken'],'csrf');
        assert.deepEqual(JSON.parse(opts.body),{name:'park'});
        return Response.json({name:'park',token:'new-token'},{status:201});
    },{csrf:'csrf',data:{name:'park'}});
    assert.equal(result.token,'new-token');
});
test('permission and validation failures', async () => {
    await assert.rejects(tokenRequest(async()=>new Response(null,{status:403})), /Доступ запрещён/);
    await assert.rejects(tokenRequest(async()=>Response.json({error:'duplicate'},{status:409})), /duplicate/);
});


test('delete action uses authenticated POST with CSRF and handles errors', async () => {
    const result = await tokenRequest(async (url, opts) => {
        assert.equal(url, '/api/api-tokens/42/delete/');
        assert.equal(opts.method, 'POST');
        assert.equal(opts.credentials, 'same-origin');
        assert.equal(opts.headers['X-CSRFToken'], 'csrf');
        return Response.json({deleted: true, id: 42});
    }, {path: '42/delete/', csrf: 'csrf', data: {}});
    assert.deepEqual(result, {deleted: true, id: 42});
    await assert.rejects(
        tokenRequest(async () => Response.json({error: 'missing'}, {status: 404})),
        /missing/,
    );
});
