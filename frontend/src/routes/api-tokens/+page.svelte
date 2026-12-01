<script lang="ts">
    import {onMount} from 'svelte';
    import {tokenAccess, tokenRequest} from '$lib/token-api.js';
    type HostToken = {id:number; name:string; active:boolean; created_at:string|null; last_seen:string|null};
    let rows = $state<HostToken[]>([]);
    let csrf = $state('');
    let name = $state('');
    let busy = $state(true);
    let allowed = $state(false);
    let error = $state('');
    let issued = $state<{name:string;token:string}|null>(null);
    let copied = $state(false);
    let origin = $state('');
    const installer = 'curl -fsSL https://raw.githubusercontent.com/ogsvnv/ospulse/main/install-agent.sh -o ospulse-install-agent.sh && sudo bash ospulse-install-agent.sh';

    async function refresh() {
        rows = await tokenRequest();
    }
    onMount(() => {
        origin = location.origin;
        (async () => {
            try {
                csrf = await tokenAccess() || '';
                allowed = !!csrf;
                if (allowed) await refresh();
                else error = 'Раздел доступен только администратору.';
            } catch (e) { error = e instanceof Error ? e.message : 'Ошибка загрузки.'; }
            finally { busy = false; }
        })();
    });
    function clearSecret() { issued = null; copied = false; }
    async function createToken(event: SubmitEvent) {
        event.preventDefault();
        if (busy || !name.trim()) return;
        busy = true; error = ''; clearSecret();
        try {
            const result = await tokenRequest(fetch, {csrf, data:{name:name.trim()}});
            issued = {name:result.name, token:result.token};
            name = '';
            await refresh();
        } catch(e) { error = e instanceof Error ? e.message : 'Ошибка создания.'; }
        finally { busy = false; }
    }
    async function action(row:HostToken, operation:'rotate'|'revoke') {
        if (busy) return;
        const question = operation === 'rotate'
            ? 'Перевыпустить токен для ' + row.name + '? Старый токен перестанет работать.'
            : 'Отозвать токен для ' + row.name + '? Агент перестанет отправлять метрики. История сохранится.';
        if (!confirm(question)) return;
        busy = true; error = ''; clearSecret();
        try {
            const result = await tokenRequest(fetch, {path:row.id+'/'+operation+'/', csrf, data:{}});
            if (operation === 'rotate') issued = {name:result.name, token:result.token};
            await refresh();
        } catch(e) { error = e instanceof Error ? e.message : 'Ошибка операции.'; }
        finally { busy = false; }
    }
    async function copy(value:string) {
        try { await navigator.clipboard.writeText(value); copied = true; }
        catch { error = 'Не удалось скопировать. Выделите токен и скопируйте вручную.'; }
    }
    function date(value:string|null) { return value ? new Date(value).toLocaleString('ru-RU') : '—'; }
</script>

<svelte:head><title>API Token · OSPulse</title></svelte:head>
<h1>API Token</h1>
<p class="muted">Управление индивидуальными токенами подключения агентов.</p>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if !allowed && !busy}
    <p class="muted">Для управления токенами необходима учётная запись суперпользователя.</p>
{/if}
{#if allowed}
    <form class="card create" onsubmit={createToken}>
        <label for="host-name">Имя нового сервера</label>
        <div class="form-row">
            <input id="host-name" bind:value={name} maxlength="128" required placeholder="park" disabled={busy}/>
            <button type="submit" disabled={busy || !name.trim()}>＋ Создать API Token</button>
        </div>
    </form>
    {#if issued}
        <section class="card secret" aria-label="Новый токен">
            <h2>Токен: {issued.name}</h2>
            <p>Скопируйте сейчас. Повторно посмотреть токен невозможно.</p>
            <div class="form-row">
                <input aria-label="API Token" readonly value={issued.token}/>
                <button onclick={() => copy(issued!.token)}>{copied ? 'Скопировано' : 'Копировать'}</button>
            </div>
            <p>Адрес сервера: <code>{origin}</code></p>
            <p>Установка агента:</p><pre>{installer}</pre>
            <p>Для уже установленного агента: <code>sudo ospulse-agent --configure</code></p>
            <button onclick={clearSecret}>Закрыть токен</button>
        </section>
    {/if}
    <section class="card">
        <h2>Токены серверов</h2>
        {#if busy}<p class="muted" role="status">Обработка…</p>{/if}
        {#if !rows.length && !busy}<p class="muted">Нет зарегистрированных серверов.</p>{/if}
        <div class="tokens">
            {#each rows as row (row.id)}
                <article class="token-row">
                    <div><strong>{row.name}</strong><p class={row.active ? 'online' : 'offline'}>{row.active ? '● Активен' : '● Отозван'}</p></div>
                    <div><small>Создан / перевыпущен</small><p>{date(row.created_at)}</p></div>
                    <div><small>Последнее подключение</small><p>{date(row.last_seen)}</p></div>
                    <div class="actions">
                        <button disabled={busy} onclick={() => action(row,'rotate')}>Перевыпустить</button>
                        <button class="danger" disabled={busy || !row.active} onclick={() => action(row,'revoke')}>Отозвать</button>
                    </div>
                </article>
            {/each}
        </div>
    </section>
{/if}
<style>
    h1 {margin-bottom:8px} h2 {margin-top:0;font-size:19px}
    section,form {margin:20px 0}
    label,small {display:block;color:var(--muted);margin-bottom:8px}
    .form-row,.actions {display:flex;gap:10px;flex-wrap:wrap}
    input {flex:1;min-width:0;background:var(--bg);color:var(--text);border:1px solid var(--line-strong);border-radius:8px;padding:12px;font:inherit;width:100%}
    button:disabled {opacity:.5;cursor:not-allowed}
    .secret {border-color:var(--ok)}
    .danger {background:var(--danger-bg);color:var(--danger)}
    .error {color:var(--danger)}
    pre {white-space:pre-wrap;overflow-wrap:anywhere;background:var(--bg);padding:12px;border-radius:8px}
    .token-row {display:grid;grid-template-columns:1fr 1fr 1fr auto;align-items:center;gap:16px;padding:16px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}
    .token-row p {margin:6px 0}
    @media(max-width:850px){.token-row{grid-template-columns:1fr 1fr}.actions{grid-column:1/-1}}
    @media(max-width:480px){.token-row{grid-template-columns:1fr}.form-row{flex-direction:column}}
</style>
