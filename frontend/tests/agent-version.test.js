import test from 'node:test';
import assert from 'node:assert/strict';
import {agentVersionLabel} from '../src/lib/agent-version.js';

test('version label displays reported version for each host', () => {
    assert.equal(agentVersionLabel('0.1.1',true),'Агент: v0.1.1');
    assert.equal(agentVersionLabel('0.2.0',true),'Агент: v0.2.0');
    assert.equal(agentVersionLabel('0.2.0-rc.1',false),'Агент: v0.2.0-rc.1 (последняя известная)');
});
test('legacy hosts without version remain supported', () => {
    for (const version of [null,undefined,'']) assert.equal(agentVersionLabel(version,false),'Агент: не определена');
});
