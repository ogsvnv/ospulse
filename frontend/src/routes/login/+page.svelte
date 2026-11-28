<script lang="ts">
    import {onMount} from 'svelte';
    import pkg from '../../../package.json';
    import {getSession, signIn, safeNext} from '$lib/auth.js';
    let username = $state('');
    let password = $state('');
    let visible = $state(false);
    let csrf = $state('');
    let loading = $state(true);
    let busy = $state(false);
    let error = $state('');
    let target = '/';

    async function prepare() {
        loading = true; error = '';
        try {
            const session = await getSession();
            csrf = session.csrf_token;
            if (session.authenticated) location.replace('/');
        } catch(e) { error = e instanceof Error ? e.message : 'Не удалось подключиться к серверу.'; }
        finally { loading = false; }
    }
    onMount(() => {
        target = safeNext(new URLSearchParams(location.search).get('next'));
        prepare();
    });
    async function submit(event:SubmitEvent) {
        event.preventDefault();
        if (busy || !csrf) return;
        busy = true; error = '';
        try {
            const session = await signIn(username,password,csrf);
            password = '';
            if (!session.authenticated) throw new Error('Вход не выполнен.');
            location.replace(target);
        } catch(e) {
            password = '';
            error = e instanceof Error ? e.message : 'Не удалось войти.';
        } finally { busy = false; }
    }
</script>

<svelte:head><title>Вход · OSPulse</title></svelte:head>
<div class="login-shell">
    <section class="login-card">
        <div class="brand"><svg viewBox="0 0 48 48" aria-hidden="true"><rect x="1" y="1" width="46" height="46" rx="13" fill="#16304b" stroke="#31587b"/><path d="M8 25h8l5-12 7 22 5-10h7" fill="none" stroke="#65bdff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg><span>OSPulse</span></div>
        <p class="eyebrow">LINUX · SERVER MONITORING</p>
        <h1>Вход в систему</h1>
        <p class="muted description">Панель мониторинга вашей инфраструктуры.</p>
        <form onsubmit={submit}>
            <label for="username">Логин</label>
            <input id="username" name="username" autocomplete="username" bind:value={username} required maxlength="150" placeholder="Введите логин" disabled={busy}/>
            <label for="password">Пароль</label>
            <div class="password">
                <input id="password" name="password" type={visible?'text':'password'} autocomplete="current-password" bind:value={password} required maxlength="4096" placeholder="Введите пароль" disabled={busy}/>
                <button type="button" class="toggle" aria-label={visible?'Скрыть пароль':'Показать пароль'} aria-pressed={visible} onclick={()=>visible=!visible}>{visible?'Скрыть':'Показать'}</button>
            </div>
            {#if error}<div class="error" role="alert">{error}</div>{/if}
            <button type="submit" class="primary" disabled={loading || busy || !csrf || !username.trim() || !password}>{busy?'Выполняется вход…':loading?'Подключение…':'Войти'}</button>
            {#if !loading && !csrf}<button type="button" onclick={prepare}>Повторить подключение</button>{/if}
        </form>
        <div class="foot"><span class="dot"></span> Защищённая авторизация</div>
    </section>
    <p class="caption">OSPulse v{pkg.version} · Система мониторинга Linux-серверов</p>
</div>

<style>
    .login-shell{min-height:100dvh;display:flex;flex-direction:column;justify-content:center;align-items:center;padding:24px;background:radial-gradient(ellipse at 50% 20%,#193049 0,transparent 58%)}
    .login-card{width:min(100%,440px);padding:38px;border:1px solid #2e435e;border-radius:22px;background:#131e30;box-shadow:0 20px 80px #0005}
    .brand{display:flex;align-items:center;gap:12px;font-size:28px;font-weight:750;letter-spacing:-.7px}.brand svg{width:48px;height:48px}
    .eyebrow{font-size:10px;letter-spacing:1.9px;color:#7ba9d4;margin:18px 0 30px}
    h1{font-size:27px;letter-spacing:-.6px;margin:0 0 8px}.description{margin:0 0 30px;line-height:1.5}
    form{display:flex;flex-direction:column;gap:10px}label{font-weight:600;font-size:13px;margin-top:8px}
    input{width:100%;border:1px solid #38506b;background:#0d1421;color:#e3eaf5;padding:13px 14px;border-radius:9px;font:inherit;min-width:0}input:focus{outline:2px solid #58a6ff;outline-offset:1px}
    .password{position:relative}.password input{padding-right:90px}.toggle{position:absolute;right:5px;top:5px;bottom:5px;background:transparent;color:#9fc9f5;font-size:12px}
    .primary{margin-top:16px;background:#2878cb;color:white;font-size:15px;font-weight:700;padding:14px}.primary:disabled{opacity:.55;cursor:not-allowed}
    .error{background:#492a36;border:1px solid #714050;color:#ffd2d2;padding:12px;border-radius:9px;overflow-wrap:anywhere}
    .foot{border-top:1px solid #293b53;margin-top:26px;padding-top:20px;color:#9baac0;font-size:12px;display:flex;align-items:center;gap:8px}.dot{width:7px;height:7px;border-radius:50%;background:#4adea0}
    .caption{color:#879ab3;font-size:12px;text-align:center;margin:24px 0 0}
    @media(max-width:480px){.login-card{padding:25px}.login-shell{padding:16px}}
</style>
