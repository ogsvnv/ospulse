export function agentVersionLabel(version) {
    if (typeof version !== 'string' || !version) return 'Агент: не определена';
    return 'Агент: v' + version;
}
