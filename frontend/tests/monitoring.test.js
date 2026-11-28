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
