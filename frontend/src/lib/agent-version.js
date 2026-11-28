export function agentVersionLabel(version, online) {
    if (typeof version !== 'string' || !version) return 'Агент: не определена';
    return online ? 'Агент: v' + version : 'Агент: v' + version + ' (последняя известная)';
}
