import test from 'node:test';
import assert from 'node:assert/strict';
import {requestOverviewFullscreen,takeOverviewFullscreen,cancelOverviewFullscreen} from '../src/lib/interface.js';

test('fullscreen intent is consumed once and works without native fullscreen',async()=>{
    globalThis.document={fullscreenElement:null,documentElement:{}};
    try {
        await requestOverviewFullscreen();
        assert.deepEqual(takeOverviewFullscreen(),{native:false});
        assert.equal(takeOverviewFullscreen(),null);
        document.documentElement.requestFullscreen=async()=>{throw Error('denied')};
        await requestOverviewFullscreen();
        assert.deepEqual(takeOverviewFullscreen(),{native:false});
    } finally {delete globalThis.document}
});

test('native fullscreen is requested by the action and released on cancellation',async()=>{
    const root={requestFullscreen:async()=>{document.fullscreenElement=root}};
    globalThis.document={documentElement:root,fullscreenElement:null,exitFullscreen:async()=>{document.fullscreenElement=null}};
    try {
        await requestOverviewFullscreen();
        assert.equal(document.fullscreenElement,root);
        await cancelOverviewFullscreen();
        assert.equal(document.fullscreenElement,null);
        assert.equal(takeOverviewFullscreen(),null);
    } finally {delete globalThis.document}
});
