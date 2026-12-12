const root = '/api/auth/';

// Only known protected app routes are valid return destinations.
export function safeNext(value) {
    if (typeof value !== 'string' || /[\\\u0000-\u0020\u007f]/.test(value)) return '/';
    if (!/^\/(?:servers\/[0-9]+\/?|api-tokens\/?|sites\/?|dockers\/?|alerts\/?|settings\/?|about\/?|)?(?:\?[^#]*)?(?:#.*)?$/.test(value)) return '/';
    return value;
}

export function loginURL(path) {
    return '/login/?next=' + encodeURIComponent(safeNext(path));
}

export function redirectToLogin() {
    location.replace(loginURL(location.pathname + location.search + location.hash));
}

async function request(path, data, csrf, fetcher) {
    const options = {credentials:'same-origin', cache:'no-store'};
    if (data !== undefined) {
        options.method = 'POST';
        options.headers = {'Content-Type':'application/json','X-CSRFToken':csrf};
        options.body = JSON.stringify(data);
    }
    const result = await fetcher(root + path + '/', options);
    const payload = await result.json().catch(()=>({}));
    if (!result.ok) throw new Error(payload.error || (result.status === 403 ? 'Сессия или защитный токен истёк. Обновите страницу.' : 'Сервис авторизации недоступен.'));
    return payload;
}

export const getSession = (fetcher=fetch) => request('session', undefined, '', fetcher);
export const signIn = (username,password,csrf,fetcher=fetch) => request('login',{username,password},csrf,fetcher);
export const signOut = (csrf,fetcher=fetch) => request('logout',{},csrf,fetcher);
