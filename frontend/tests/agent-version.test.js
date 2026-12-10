import test from 'node:test';
import assert from 'node:assert/strict';
import {agentVersionLabel} from '../src/lib/agent-version.js';

test('version label displays reported CalVer for each host', () => {
    assert.equal(agentVersionLabel('26.12.11.1',true),'Агент: v26.12.11.1');
    assert.equal(agentVersionLabel('26.12.11.2',true),'Агент: v26.12.11.2');
    assert.equal(agentVersionLabel('26.12.10.1',false),'Агент: v26.12.10.1 (последняя известная)');
});
test('hosts without a reported version remain supported', () => {
    for (const version of [null,undefined,'']) {
        assert.equal(agentVersionLabel(version,false),'Агент: не определена');
    }
});
