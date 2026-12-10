<script lang="ts">
    import {onMount} from 'svelte';
    import StatusBadge from '$lib/StatusBadge.svelte';
    import Icon from '$lib/Icon.svelte';
    import PageHeader from '$lib/PageHeader.svelte';
    import {redirectToLogin} from '$lib/auth.js';
    import {agentVersionLabel} from '$lib/agent-version.js';
    import {poll,percent,speed,uptime,bytes,statusLabel,finite} from '$lib/monitoring.js';
    let hosts=$state<any[]>([]), error=$state(''), loaded=$state(false);
    let query=$state(''), filter=$state('all'), updated=$state('');
    const hostState=(h:any)=>h.online?'online':h.last_seen?'offline':'waiting';
    let normalizedQuery=$derived(query.trim().toLocaleLowerCase());
    let summary=$derived(hosts.reduce((counts,h)=>{
        if(h.online)counts.online++;
        else if(h.last_seen)counts.offline++;
        else counts.waiting++;
        return counts;
    },{online:0,offline:0,waiting:0}));
    let visible=$derived(hosts.filter(h=>
        (filter==='all'||hostState(h)===filter)
        && h.name.toLocaleLowerCase().includes(normalizedQuery)
    ));
    const labels={cpu:'CPU',ram:'RAM',swap:'Swap',disk:'Диск /'};
    async function refresh(){
        try{
            const r=await fetch('/api/hosts/',{cache:'no-store'});
            if(r.status===401||r.status===403){redirectToLogin();return}
            if(!r.ok)throw Error();
            hosts=await r.json();loaded=true;error='';updated=new Date().toLocaleTimeString('ru-RU');
        }catch{error='Не удалось обновить данные'}
    }
    onMount(()=>poll(refresh).stop);
</script>
<svelte:head><title>Серверы · OSPulse</title></svelte:head>
<PageHeader title="Серверы" subtitle="Состояние и ресурсы подключённых узлов" eyebrow="ИНФРАСТРУКТУРА"><a class="add-host" href="/api-tokens/">＋ Добавить узел</a><span class="muted freshness">{updated?"Обновлено в "+updated:"Ожидание данных"}</span></PageHeader>
<div class="totals">
    <div><small>Всего узлов</small><strong>{hosts.length}</strong></div>
    <div><small>Online</small><strong class="online">{summary.online}</strong></div>
    <div><small>Offline</small><strong class="offline">{summary.offline}</strong></div>
    <div><small>Ожидают</small><strong>{summary.waiting}</strong></div>
</div>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if !loaded&&!error}<p role="status" class="muted">Загрузка серверов…</p>{/if}
<div class="toolbar card"><label class="search"><Icon name="search" size={18}/><input aria-label="Поиск серверов" placeholder="Поиск по имени" bind:value={query}/></label><label>Состояние <select aria-label="Состояние серверов" bind:value={filter}><option value="all">Все</option><option value="online">Online</option><option value="offline">Offline</option><option value="waiting">Ожидание</option></select></label><small class="muted">{loaded?visible.length+" из "+hosts.length:"—"}</small></div>
<div class="grid">
{#each visible as h (h.id)}
    <a class="card host" href={'/servers/'+h.id}>
        <div class="top"><h2><Icon name="servers" size={19}/> {h.name}</h2><StatusBadge state={hostState(h)} label={statusLabel(h)}/></div>
        <div class="meta">{h.ip_address||'IP не определён'}</div>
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
{#if loaded&&!hosts.length}<div class="card">Нет серверов. Добавьте первый узел через API Token.</div>{:else if loaded&&!visible.length}<div class="card">Нет серверов по выбранным фильтрам.</div>{/if}
<style>
.freshness{font-size:12px}
.add-host{display:inline-flex;align-items:center;padding:9px 13px;border-radius:9px;background:var(--primary);color:var(--on-primary);font-weight:600;text-decoration:none}
.add-host:hover{filter:brightness(1.08)}
.totals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:18px 0}.totals div{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px}.totals small{display:block;color:var(--muted);font-size:12px}.totals strong{font-size:29px;font-weight:650;letter-spacing:-.04em}
.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px;padding:10px 12px}.search{display:flex;align-items:center;gap:8px;flex:1 1 200px;color:var(--muted)}.search input{width:100%}.toolbar label{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.host{padding:16px;min-width:0;display:block}.host:hover{border-color:var(--accent);color:var(--text);box-shadow:var(--shadow)}.top,.row,.network{display:flex;align-items:center;justify-content:space-between;gap:8px}.top{margin-bottom:10px;flex-wrap:wrap}.top h2{margin:0;font-size:18px;overflow-wrap:anywhere;display:flex;align-items:center;gap:7px}.meta,.last{font-size:12px;color:var(--muted);overflow-wrap:anywhere;margin:4px 0}.row{margin-top:10px;font-size:13px}.row small{color:var(--muted)}.empty-meter{height:7px;background:var(--surface-raised);border-radius:4px;margin:5px 0}.network{border-top:1px solid var(--line);margin-top:12px;padding-top:10px;flex-wrap:wrap;font-size:13px}.last{margin-top:8px}.grid+.card{margin-top:12px}
@media(max-width:540px){.totals{grid-template-columns:1fr 1fr}.host{padding:13px}.toolbar{align-items:stretch}.toolbar small{flex-basis:100%}}
</style>
