import test from 'node:test';
import assert from 'node:assert/strict';
import {percent,speed,uptime,bytes,normalizeInterval,statusLabel,chartSegments} from '../src/lib/monitoring.js';
test('missing values differ from zero',()=>{
    assert.equal(percent(undefined),'—');assert.equal(percent(0),'0.0%');
    assert.equal(speed(null),'—');assert.equal(speed(0),'0.00 Мбит/с');
    assert.equal(bytes(1024),'1.0 КиБ');assert.equal(uptime(null),'—');
    assert.equal(statusLabel({last_seen:null,online:false}),'Ожидает');
});
test('interval validation',()=>{assert.equal(normalizeInterval('30'),30);assert.equal(normalizeInterval('0'),5)});
test('chart preserves gaps',()=>{
    const point=(sec,avg)=>({time:new Date(sec*1000).toISOString(),metrics:{cpu:{avg}}});
    const result=chartSegments([point(0,0),point(10,20),point(30,40),point(40,null),point(50,50)],'cpu',10);
    assert.deepEqual(result.map(s=>s.map(p=>p.value)),[[0,20],[40],[50]]);
});
test('device charts read per-device series and tolerate missing devices',()=>{
    const point=(sec,devices)=>({time:new Date(sec*1000).toISOString(),metrics:{cpu:{avg:1}},devices});
    const points=[point(0,{'disk:sda':{rb:{avg:100}}}),point(10),point(20,{'disk:sda':{rb:{avg:300}},'iface:eth0':{rx:{avg:7}}})];
    assert.deepEqual(chartSegments(points,'rb',10,'disk:sda').map(s=>s.map(p=>p.value)),[[100],[300]]);
    assert.deepEqual(chartSegments(points,'rx',10,'iface:eth0').map(s=>s.map(p=>p.value)),[[7]]);
    assert.deepEqual(chartSegments(points,'rb',10,'disk:missing'),[]);
    // Legacy points without a devices field keep working for metric charts.
    assert.deepEqual(chartSegments([point(0,undefined)],'cpu',10).map(s=>s.length),[1]);
});

test('polling pauses while the document is hidden and resumes on visibility', async () => {
    const listeners = new Map();
    const previousWindow = globalThis.window;
    const previousDocument = globalThis.document;
    let calls = 0;
    globalThis.window = {
        addEventListener: (name, fn) => listeners.set('window:' + name, fn),
        removeEventListener: (name) => listeners.delete('window:' + name),
    };
    globalThis.document = {
        hidden: true,
        addEventListener: (name, fn) => listeners.set('document:' + name, fn),
        removeEventListener: (name) => listeners.delete('document:' + name),
    };
    try {
        const {poll} = await import('../src/lib/monitoring.js');
        const runner = poll(() => { calls += 1; });
        await new Promise((resolve) => setTimeout(resolve, 0));
        assert.equal(calls, 0);
        document.hidden = false;
        listeners.get('document:visibilitychange')();
        await new Promise((resolve) => setTimeout(resolve, 0));
        assert.equal(calls, 1);
        document.hidden = true;
        listeners.get('document:visibilitychange')();
        runner.stop();
        assert.equal(listeners.size, 0);
    } finally {
        globalThis.window = previousWindow;
        globalThis.document = previousDocument;
    }
});
