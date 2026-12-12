import test from 'node:test';
import assert from 'node:assert/strict';
import {safeNext,loginURL,getSession,signIn,signOut} from '../src/lib/auth.js';

test('safe internal return destinations',()=>{
    for(const path of ['/','/servers/42','/servers/42/','/api-tokens/','/dockers/','/about/','/settings/','/servers/7?tab=net#history']) assert.equal(safeNext(path),path);
    for(const path of [null,'//evil.example','https://evil.example','/\\evil.example','/%2f%2fevil.example','/login/','/admin/','/servers/../login','/\n/evil.example']) assert.equal(safeNext(path),'/');
    assert.equal(loginURL('/servers/42'),'/login/?next=%2Fservers%2F42');
});
test('session requests use same origin, no storage, and CSRF for mutations',async()=>{
    const mock=async(url,options)=>{
        assert.equal(options.cache,'no-store');
        assert.equal(options.credentials,'same-origin');
        if(url.endsWith('/session/')) assert.equal(options.method,undefined);
        else {
            assert.equal(options.method,'POST');
            assert.equal(options.headers['X-CSRFToken'],'csrf');
            assert.deepEqual(JSON.parse(options.body),url.endsWith('/login/')?{username:'admin',password:'password'}:{});
        }
        return Response.json({authenticated:true,csrf_token:'next'});
    };
    await getSession(mock);
    await signIn('admin','password','csrf',mock);
    await signOut('csrf',mock);
});
test('login error messages',async()=>{
    await assert.rejects(signIn('admin','wrong','csrf',async()=>Response.json({error:'Неверный логин или пароль.'},{status:401})),/Неверный логин/);
});
