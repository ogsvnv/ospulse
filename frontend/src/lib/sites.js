import { getSession } from './auth.js';

export const labels = {
    up: 'Доступен',
    slow: 'Медленный ответ',
    down: 'Недоступен',
    partial: 'Частично доступен',
    incomplete_up: 'Неполные данные',
    incomplete_down: 'Неполные данные',
    unknown: 'Нет данных',
    waiting: 'Ожидание',
    disabled: 'Отключён',
    enabled: 'Включён',
    unsupported: 'Старый агент',
    offline: 'Точка недоступна',
    removed: 'Узел удалён',
};
export const probePolicies = {
    public: 'Публичные сайты из Web UI',
    allowlist: 'Локальный список доменов',
    disabled: 'Отключено локально',
    invalid: 'Ошибка локальной политики',
};
export const reasons = {
    dns_failed: 'Ошибка DNS',
    connect_timeout: 'Таймаут подключения',
    connection_refused: 'Соединение отклонено',
    network_unreachable: 'Сеть недоступна',
    tls_expired: 'Сертификат истёк',
    tls_invalid: 'Ошибка TLS',
    http_unexpected: 'Неожиданный HTTP-код',
    response_timeout: 'Таймаут ответа',
    content_mismatch: 'Текст не найден',
    redirect_error: 'Ошибка редиректа',
    policy_blocked: 'Запрос запрещён политикой',
    probe_offline: 'Точка недоступна',
    probe_timeout: 'Точка не вернула результат',
    result_stale: 'Задание отменено',
    collector_error: 'Ошибка сборщика',
    tool_unavailable: 'Инструмент недоступен',
};
export const stamp = (t) => (t ? new Date(t).toLocaleString('ru-RU') : '—');
export const percent = (n) => (n == null ? 'Нет данных' : n.toFixed(2) + '%');
export const duration = (n) =>
    n == null
        ? '—'
        : (n >= 3600 ? Math.floor(n / 3600) + ' ч ' : '') +
          Math.floor((n % 3600) / 60) +
          ' мин ' +
          Math.floor(n % 60) +
          ' с';
export async function api(path, method = 'GET', data) {
    const options = { method, cache: 'no-store', credentials: 'same-origin', headers: {} };
    if (method !== 'GET') {
        options.headers = {
            'Content-Type': 'application/json',
            'X-CSRFToken': (await getSession()).csrf_token,
        };
        options.body = JSON.stringify(data);
    }
    const r = await fetch('/api/sites/' + path, options);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(d.error || d.detail || 'Ошибка запроса (' + r.status + ')');
    return d;
}
export function codeRanges(s) {
    return s.split(',').map((part) => {
        const match = /^\s*([1-5]\d\d)(?:-([1-5]\d\d))?\s*$/.exec(part);
        if (!match) throw Error('Коды ответа задаются в формате 200-299,304');
        return [Number(match[1]), Number(match[2] || match[1])];
    });
}
