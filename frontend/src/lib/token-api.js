const root = '/api/api-tokens/';

export async function tokenAccess(fetcher = fetch) {
    const response = await fetcher(root + 'access/', {cache: 'no-store', credentials: 'same-origin'});
    if (response.status === 401 || response.status === 403) return null;
    if (!response.ok) throw new Error('Не удалось проверить доступ.');
    return (await response.json()).csrf_token;
}

export async function tokenRequest(fetcher = fetch, {path = '', csrf = '', data} = {}) {
    const options = {cache: 'no-store', credentials: 'same-origin'};
    if (data !== undefined) {
        options.method = 'POST';
        options.headers = {'Content-Type': 'application/json', 'X-CSRFToken': csrf};
        options.body = JSON.stringify(data);
    }
    const response = await fetcher(root + path, options);
    if (response.status === 401 || response.status === 403) throw new Error('Доступ запрещён или сессия истекла.');
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || 'Не удалось выполнить операцию.');
    return payload;
}
