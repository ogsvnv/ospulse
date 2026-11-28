<script lang="ts">
    import {onMount} from 'svelte';
    import {redirectToLogin} from '$lib/auth.js';
    import {agentVersionLabel} from '$lib/agent-version.js';
    import {poll,percent,speed,uptime,bytes,statusLabel,finite} from '$lib/monitoring.js';
    let hosts=$state<any[]>([]), error=$state(''), loaded=$state(false);
    const labels={cpu:'CPU',ram:'RAM',swap:'Swap',disk:'Диск /'};
    async function refresh(){
        try{
            const r=await fetch('/api/hosts/',{cache:'no-store'});
            if(r.status===401||r.status===403){redirectToLogin();return}
            if(!r.ok)throw Error();
            hosts=await r.json();loaded=true;error='';
        }catch{error='Не удалось обновить данные'}
    }
    onMount(()=>poll(refresh).stop);
</script>
<svelte:head><title>Серверы · OSPulse</title></svelte:head>
<div class="heading"><h1>Серверы</h1><p class="muted">Мониторинг инфраструктуры</p></div>
<div class="totals">
    <div><small>Всего узлов</small><strong>{hosts.length}</strong></div>
    <div><small>Online</small><strong class="online">{hosts.filter(h=>h.online).length}</strong></div>
    <div><small>Offline</small><strong class="offline">{hosts.filter(h=>h.last_seen&&!h.online).length}</strong></div>
    <div><small>Ожидают</small><strong>{hosts.filter(h=>!h.last_seen).length}</strong></div>
</div>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if !loaded&&!error}<p role="status" class="muted">Загрузка серверов…</p>{/if}
<div class="grid">
{#each hosts as h (h.id)}
    <a class="card host" href={'/servers/'+h.id}>
        <div class="top"><h2>{h.name}</h2><span class="badge" class:live={h.online} class:down={h.last_seen&&!h.online}>● {statusLabel(h)}</span></div>
        <div class="meta">{h.inventory?.distribution||h.metrics.os||'ОС не определена'}</div>
        <div class="meta">{agentVersionLabel(h.agent_version,h.online)}</div>
        <div class="meta">Uptime: {uptime(h.metrics.uptime)}</div>
        {#each Object.entries(labels) as [key,label]}
            <div class="row"><span>{label}{#if key==='ram'&&finite(h.inventory?.ram_total)} <small>· {bytes(h.inventory.ram_total)}</small>{/if}</span><b>{percent(h.metrics[key])}</b></div>
            {#if finite(h.metrics[key])}<progress aria-label={label} max="100" value={h.metrics[key]}></progress>{:else}<div class="empty-meter"></div>{/if}
        {/each}
        <div class="network"><span>↓ {speed(h.metrics.rx)}</span><span>↑ {speed(h.metrics.tx)}</span></div>
        <div class="last">Последняя связь: {h.last_seen?new Date(h.last_seen).toLocaleString('ru-RU'):'—'}</div>
    </a>
{/each}
</div>
{#if loaded&&!hosts.length}<div class="card">Нет серверов. Администратор может создать токен в разделе API Token.</div>{/if}
<style>
.heading h1{margin-bottom:4px}.heading p{margin-top:0}.totals{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:20px 0}.totals div{background:#152136;border:1px solid #293b53;border-radius:12px;padding:14px}.totals small{display:block;color:#9baac0}.totals strong{font-size:25px}.host{padding:18px;min-width:0}.host:hover{border-color:#58a6ff}.top,.row,.network{display:flex;align-items:center;justify-content:space-between;gap:8px}.top{margin-bottom:12px;flex-wrap:wrap}.top h2{margin:0;font-size:20px;overflow-wrap:anywhere}.badge{font-size:12px;border-radius:20px;background:#293b53;padding:5px 9px;white-space:nowrap}.live{color:#4adea0}.down{color:#f87171}.meta,.last{font-size:12px;color:#9baac0;overflow-wrap:anywhere;margin:5px 0}.row{margin-top:11px;font-size:13px}.row small{color:#9baac0}.empty-meter{height:9px;background:#27354a;border-radius:4px;margin:5px 0}.network{border-top:1px solid #293b53;margin-top:12px;padding-top:12px;flex-wrap:wrap;font-size:13px}.last{margin-top:12px}@media(max-width:540px){.totals{grid-template-columns:1fr 1fr}.host{padding:15px}}
</style>
