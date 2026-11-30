<script lang="ts">
import {onMount} from 'svelte';
import {intervals,readInterval,setIntervalPreference} from '$lib/monitoring.js';
import pkg from '../../package.json';
import {page} from '$app/state';
import {getSession, signOut, redirectToLogin} from '$lib/auth.js';
let {children}=$props();
let isLogin=$derived(page.url.pathname.replace(/\/$/,'')==='/login');
let isPublic=$derived(page.url.pathname.replace(/\/$/,'')==='/status');
let session=$state<any>(null), error=$state(''), busy=$state(false);
let mounted=true;
let refreshSeconds=$state(5);

async function verify(){
    if (isLogin || isPublic) return;
    try {
        const result=await getSession();
        if(!mounted || isLogin || isPublic) return;
        if(!result.authenticated){session=null;redirectToLogin();return}
        session=result;error='';
    }catch(e){if(mounted)error=e instanceof Error?e.message:'Сервис авторизации недоступен.'}
}
onMount(()=>{
    refreshSeconds=readInterval();
    verify();
    const timer=setInterval(verify,10000);
    window.addEventListener('focus',verify);
    return()=>{mounted=false;clearInterval(timer);window.removeEventListener('focus',verify)};
});
async function exit(){
    if(busy)return;
    busy=true;error='';
    try{
        const current=await getSession();
        if(current.authenticated) await signOut(current.csrf_token);
        session=null;location.replace('/login/');
    }catch(e){error=e instanceof Error?e.message:'Не удалось выйти.'}
    finally{busy=false}
}
</script>
{#if isLogin || isPublic}
    {@render children()}
{:else if session?.authenticated}
    <header><a href="/">◉ OSPulse <small class="muted">v{pkg.version}</small></a><nav><a href="/">Серверы</a><a href="/sites/">Сайты</a><a href="/alerts/">Проблемы и уведомления</a>{#if session.can_manage_tokens}<a href="/api-tokens/">API Token</a>{/if}<a href="/admin/">Администрирование</a><label class="refresh-setting">Обновление <select bind:value={refreshSeconds} onchange={()=>setIntervalPreference(refreshSeconds)}>{#each intervals as seconds}<option value={seconds}>{seconds} сек.</option>{/each}</select></label><span class="muted">{session.username}</span><button onclick={exit} disabled={busy}>Выйти</button></nav></header>
    <main>{#if error}<p role="alert">{error}</p>{/if}{#if session.version && session.version!==pkg.version}<p role="alert">Версии frontend и backend различаются. Обновите оба компонента.</p>{/if}{@render children()}</main>
{:else}
    <div class="gate"><h2>◉ OSPulse</h2>{#if error}<p role="alert">{error}</p><button onclick={verify}>Повторить</button>{:else}<p class="muted" role="status">Проверка сессии…</p>{/if}</div>
{/if}
<style>:global(*){box-sizing:border-box}:global(body){margin:0;background:#0d1421;color:#e3eaf5;font:15px system-ui,sans-serif}:global(a){color:inherit;text-decoration:none}header{display:flex;justify-content:space-between;padding:20px 5%;border-bottom:1px solid #29364a;background:#131e30}header>a:first-child{font-size:22px;font-weight:700} .refresh-setting{font-size:12px;color:#9baac0}.refresh-setting select{background:#243951;color:white;border:1px solid #405672;border-radius:6px;padding:6px}header small{font-size:12px;font-weight:400}nav{display:flex;align-items:center;flex-wrap:wrap;gap:18px}header{flex-wrap:wrap;gap:16px}main{max-width:1400px;margin:auto;padding:28px 5%}:global(.card){background:#152136;border:1px solid #293b53;border-radius:16px;padding:22px}:global(.grid){display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:18px}:global(.muted){color:#9baac0}:global(.online){color:#4adea0}:global(.offline){color:#f87171}:global(progress){width:100%;height:9px;accent-color:#58a6ff}:global(button){background:#243951;color:white;border:0;border-radius:8px;padding:10px;cursor:pointer} .gate{min-height:100dvh;display:grid;place-content:center;text-align:center;padding:24px}</style>