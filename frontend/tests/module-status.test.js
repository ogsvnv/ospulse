import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleStatus,containerUptime} from '../src/lib/module-status.js';
test('module states distinguish unsupported, disabled, unavailable and working',()=>{
    assert.equal(moduleStatus(undefined),'Не поддерживается агентом');
    assert.equal(moduleStatus({status:'disabled'}),'Отключён');
    assert.equal(moduleStatus({status:'unavailable'}),'Недоступен');
    assert.equal(moduleStatus({status:'ok'}),'Доступен');
});
test('uptime is calculated at observation, not current time',()=>{
    assert.equal(containerUptime('2026-01-01T00:00:00Z','running',Date.parse('2026-01-01T01:01:00Z')/1000),'0 дн. 1 ч. 1 мин.');
    assert.equal(containerUptime('2026-01-01T00:00:00Z','exited',Date.parse('2026-01-01T01:01:00Z')/1000),'—');
});
