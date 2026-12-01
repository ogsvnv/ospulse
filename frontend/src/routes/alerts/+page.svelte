<script lang="ts">
    import {onMount} from 'svelte';
    import {getSession,redirectToLogin} from '$lib/auth.js';
    let config=$state<any>(null), problems=$state<any[]>([]), notices=$state<any[]>([]);
    let admin=$state(false), tab=$state('problems'), error=$state(''), message=$state(''), busy=$state(false);
    let problemState=$state('active'), noticeState=$state(''), hostFilter=$state(''), recipientFilter=$state('');
    let csrf='';
    let timer:ReturnType<typeof setInterval>;
    function date(value:any){return value?new Date(value).toLocaleString('ru-RU'):'—'}
    function value(v:any){return typeof v==='number'?v.toLocaleString('ru-RU',{maximumFractionDigits:2}):'—'}
    function duration(p:any){
        if(!p.opened_at)return '—';
        const s=Math.max(0,Math.floor((Date.parse(p.resolved_at||new Date().toISOString())-Date.parse(p.opened_at))/1000));
        return Math.floor(s/3600)+' ч. '+Math.floor(s%3600/60)+' мин. '+s%60+' сек.';
    }
    async function api(path:string,method='GET',data:any=undefined){
        const res=await fetch('/api/alerts/'+path,{method,cache:'no-store',credentials:'same-origin',
            headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRFToken':csrf},body:data===undefined?undefined:JSON.stringify(data)});
        const payload=await res.json().catch(()=>({}));
        if(res.status===401){redirectToLogin();throw Error('Сессия истекла')}
        if(!res.ok)throw Error(payload.error||'Ошибка API ('+res.status+')');
        return payload;
    }
    async function refresh(){
        try{
            if(tab==='problems')problems=await api('problems/?state='+encodeURIComponent(problemState)+'&host='+encodeURIComponent(hostFilter));
            if(tab==='history'&&admin)notices=await api('notifications/?state='+encodeURIComponent(noticeState)+'&host='+encodeURIComponent(hostFilter)+'&recipient='+encodeURIComponent(recipientFilter));
        }catch(e){error=e instanceof Error?e.message:'Ошибка загрузки'}
    }
    async function init(){
        try{
            const session=await getSession();
            if(!session.authenticated){redirectToLogin();return}
            csrf=session.csrf_token;admin=!!session.can_manage_tokens;
            if(admin){const initial=new URLSearchParams(location.search).get('tab');if(initial==='rules'||initial==='telegram'){location.replace('/settings/#'+(initial==='rules'?'alert-rules':'telegram'));return} config=await api('config/');if(initial==='history')tab='history'}
            if(new URLSearchParams(location.search).has('problem'))problemState='';
            await refresh();
        }catch(e){error=e instanceof Error?e.message:'Ошибка загрузки'}
    }
    onMount(()=>{void init();timer=setInterval(refresh,10000);return()=>clearInterval(timer)});
    async function ack(id:number){
        try{await api('problems/'+id+'/acknowledge/','POST',{});await refresh()}
        catch(e){error=e instanceof Error?e.message:'Ошибка подтверждения'}
    }
    function switchTab(t:string){tab=t;error='';message='';void refresh()}
</script>
<svelte:head><title>Проблемы и уведомления · OSPulse</title></svelte:head>
<h1>Проблемы и уведомления</h1><p class="muted">События инфраструктуры, состояние проблем и история доставки.</p>
<nav class="tabs">
    <button class:active={tab==='problems'} onclick={()=>switchTab('problems')}>Проблемы</button>
    {#if admin}
        <a class="tab-link" href="/settings/#alert-rules">Триггеры</a>
        <a class="tab-link" href="/settings/#telegram">Telegram</a>
        <button class:active={tab==='history'} onclick={()=>switchTab('history')}>История доставки</button>
    {/if}
</nav>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if message}<p role="status" class="online">{message}</p>{/if}
{#if tab==='problems'}
    <div class="filters"><label>Состояние <select bind:value={problemState} onchange={refresh}><option value="active">Активные</option><option value="resolved">Решённые</option><option value="cancelled">Отменённые правила</option><option value="">Все</option></select></label>
    {#if config}<label>Сервер <select bind:value={hostFilter} onchange={refresh}><option value="">Все</option>{#each config.hosts as h}<option value={String(h.id)}>{h.name}</option>{/each}</select></label>{/if}</div>
    {#if !problems.length}<p class="muted">Нет проблем с выбранным статусом.</p>{/if}
    <div class="grid">
        {#each problems as p (p.id)}
            <section class="card problem" data-severity={p.severity} class:focus={String(p.id)===new URLSearchParams(location.search).get('problem')}>
                <small class={p.state==='active'?'offline':'muted'}>{p.state==='active'?'● Активна':p.state==='resolved'?'● Восстановление':'● Отменена'} · {p.severity}</small>
                <h3>{p.title}</h3>{#if p.host_id}<a href={'/servers/'+p.host_id+'/'}>🖥 {p.host}</a>{/if} {#if p.evidence?.cycle}<a href={'/sites/?log=1&cycle='+p.evidence.cycle}>Журнал цикла</a>{/if}{#if p.target}<p>{p.target}</p>{/if}
                <p>Значение: {value(p.value)} {p.unit} · Порог: {value(p.threshold)} {p.unit}</p>
                <p class="muted">Начало: {date(p.opened_at)} · Длительность: {duration(p)}<br/>Последнее наблюдение: {date(p.last_observed)}</p>
                {#if admin&&p.state==='active'&&!p.acknowledged_at}<button onclick={()=>ack(p.id)}>Подтвердить</button>{:else if p.acknowledged_at}<small class="muted">Подтверждена: {date(p.acknowledged_at)}</small>{/if}
            </section>
        {/each}
    </div>
{:else if tab==='history'&&admin}
    <div class="filters"><label>Статус <select bind:value={noticeState} onchange={refresh}><option value="">Все</option>{#each ['pending','retry','sending','sent','failed','skipped'] as s}<option value={s}>{s}</option>{/each}</select></label>
    <label>Получатель <input bind:value={recipientFilter} onchange={refresh}/></label>
    {#if config}<label>Узел <select bind:value={hostFilter} onchange={refresh}><option value="">Все</option>{#each config.hosts as h}<option value={String(h.id)}>{h.name}</option>{/each}</select></label>{/if}
    <button onclick={refresh}>Обновить</button></div>
    {#if !notices.length}<p class="muted">Нет уведомлений.</p>{/if}
    <div class="card">
        {#each notices as n (n.id)}
            <div class="notice"><strong class={n.state==='sent'?'online':n.state==='failed'?'offline':'muted'}>{n.state}</strong><span>#{n.id} · {n.host||'Тест'} · {n.kind}</span><span>{n.recipient}</span><span>{date(n.created_at)}</span><span>Попыток: {n.attempts}</span><span>{n.error||''}</span><span>{n.state==='sent'?date(n.sent_at):n.state==='retry'?date(n.next_attempt):''}</span></div>
        {/each}
    </div>
{/if}
<style>
.tabs,.filters{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0;align-items:center}.active{background:var(--primary);color:var(--on-primary)}.rule,.notice{display:flex;align-items:center;gap:12px;flex-wrap:wrap;border-top:1px solid var(--line);padding:14px 0}.rule>div{flex:1 1 200px}.rule small{display:block;margin:4px 0}.rule label{font-size:13px}.rule input:not([type=checkbox]){width:120px}.fields{margin:12px 0}.fields label{display:grid;gap:6px}.recipient{padding:14px 0;border-top:1px solid var(--line)}.recipient>label{margin-right:12px}.problem{border-left:3px solid var(--line-strong)}.problem[data-severity=critical]{border-left-color:var(--danger)}.problem[data-severity=warning]{border-left-color:var(--warning)}.problem[data-severity=info]{border-left-color:var(--accent)}.problem h3{margin:8px 0}.problem a{text-decoration:underline}.notice>*{overflow-wrap:anywhere}input:not([type=checkbox]),select{max-width:100%;background:var(--field);color:var(--text);border:1px solid var(--line-strong);border-radius:6px;padding:8px}button{margin:3px}label{line-height:1.6}section{overflow-wrap:anywhere}
.tab-link{background:var(--surface-raised);border-radius:8px;padding:10px}.focus{outline:2px solid var(--accent)}</style>
