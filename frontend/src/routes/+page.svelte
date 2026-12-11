<script lang="ts">
    import {onMount} from 'svelte';
    import StatusBadge from '$lib/StatusBadge.svelte';
    import Icon from '$lib/Icon.svelte';
    import PageHeader from '$lib/PageHeader.svelte';
    import {redirectToLogin} from '$lib/auth.js';
    import {agentVersionLabel} from '$lib/agent-version.js';
    import {tokenAccess} from '$lib/token-api.js';
    import {poll,percent,speed,uptime,bytes,statusLabel,finite} from '$lib/monitoring.js';

    let hosts=$state<any[]>([]), error=$state(''), loaded=$state(false);
    let query=$state(''), filter=$state('all'), updated=$state('');
    let csrf=$state(''), canManage=$state(false), batch=$state<any>(null);
    let bulkBusy=$state(false), bulkError=$state('');
    const hostState=(h:any)=>h.online?'online':h.last_seen?'offline':'waiting';
    let normalizedQuery=$derived(query.trim().toLocaleLowerCase());
    let summary=$derived(hosts.reduce((counts,h)=>{
        if(h.online)counts.online++;
        else if(h.last_seen)counts.offline++;
        else counts.waiting++;
        return counts;
    },{online:0,offline:0,waiting:0}));
    let visible=$derived(hosts.filter(h=>{
        const matchesQuery=[h.name,h.ip_address].some(value=>
            String(value||'').toLocaleLowerCase().includes(normalizedQuery)
        );
        return (filter==='all'||hostState(h)===filter)&&matchesQuery;
    }));
    const metrics=[
        {key:'cpu',label:'CPU'},
        {key:'ram',label:'RAM'},
        {key:'swap',label:'SWAP'},
        {key:'disk',label:'Диск /'},
        {key:'load',label:'Load Average'}
    ];
    async function refresh(){
        try{
            const r=await fetch('/api/hosts/',{cache:'no-store'});
            if(r.status===401||r.status===403){redirectToLogin();return}
            if(!r.ok)throw Error();
            hosts=await r.json();loaded=true;error='';updated=new Date().toLocaleTimeString('ru-RU');
        }catch{error='Не удалось обновить данные'}
    }
    function metricValue(host:any,key:string){
        const value=host.metrics?.[key];
        if(key==='swap'&&!swapConfigured(host))return '—';
        return key==='load'?(finite(value)?value.toFixed(2):'—'):percent(value);
    }
    function swapConfigured(host:any){
        return finite(host.inventory?.swap_total)&&host.inventory.swap_total>0;
    }
    async function loadBatch(){
        if(!canManage)return;
        try{
            const response=await fetch('/api/agent-updates/',{cache:'no-store',credentials:'same-origin'});
            if(!response.ok)throw Error();
            batch=(await response.json()).batch;bulkError='';
        }catch{bulkError='Не удалось получить состояние массового обновления'}
    }
    async function startBulkUpdate(){
        if(!canManage||bulkBusy||batch?.active)return;
        const compatible=hosts.filter(h=>h.online&&h.command_protocol>=2).length;
        if(!window.confirm(`Запустить обновление OSPulse Agent на всех доступных узлах?\n\nПодходящих узлов сейчас: ${compatible}. Недоступные и старые агенты будут отмечены отдельно.`))return;
        bulkBusy=true;bulkError='';
        try{
            const response=await fetch('/api/agent-updates/',{
                method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},
                body:JSON.stringify({}),
            });
            const data=await response.json().catch(()=>({}));
            if(!response.ok)throw Error(data.error||'Не удалось запустить обновление');
            batch=data;
        }catch(e){bulkError=e instanceof Error?e.message:'Ошибка запуска массового обновления'}
        finally{bulkBusy=false}
    }
    const batchDone=$derived(batch?Math.max(0,batch.total-(batch.counts.queued||0)-(batch.counts.delivered||0)-(batch.counts.updating||0)):0);
    const batchPercent=$derived(batch?.total?Math.round(batchDone*100/batch.total):0);
    const commandLabels:Record<string,string>={queued:'Ожидает запуска',delivered:'Команда доставлена',updating:'Обновляется',succeeded:'Успешно обновлён',failed:'Ошибка',unavailable:'Недоступен',unsupported:'Не поддерживается',current:'Уже актуален',busy:'Занят другой командой'};
    onMount(()=>{
        const polling=poll(refresh);
        let timer:number|undefined;
        tokenAccess().then(value=>{
            if(value){csrf=value;canManage=true;loadBatch();timer=window.setInterval(()=>{if(batch?.active)loadBatch()},3000)}
        }).catch(()=>{});
        return ()=>{polling.stop();if(timer)window.clearInterval(timer)};
    });
</script>
<svelte:head><title>Серверы · OSPulse</title></svelte:head>
<PageHeader title="Серверы" subtitle="Состояние и ресурсы подключённых узлов" eyebrow="ИНФРАСТРУКТУРА"><div class="header-actions">{#if canManage}<button class="bulk-update" onclick={startBulkUpdate} disabled={bulkBusy||!!batch?.active||!hosts.length}>{batch?.active?'Обновление выполняется…':'Обновить все клиенты'}</button>{/if}<a class="add-host" href="/api-tokens/">＋ Добавить узел</a><span class="muted freshness">{updated?"Обновлено в "+updated:"Ожидание данных"}</span></div></PageHeader>
{#if bulkError}<p class="bulk-error" role="alert">{bulkError}</p>{/if}
{#if batch}
    <section class="card batch-panel" aria-live="polite">
        <div class="batch-heading"><div><strong>Массовое обновление · {batch.target_version}</strong><small class="muted">{batch.active?'Выполняется':'Завершено'} · {batchDone} из {batch.total}</small></div><strong>{batchPercent}%</strong></div>
        <progress max="100" value={batchPercent} aria-label="Прогресс массового обновления"></progress>
        <div class="batch-counts">
            {#each Object.entries(commandLabels) as [key,label]}
                {#if batch.counts[key]}<span>{label}: <strong>{batch.counts[key]}</strong></span>{/if}
            {/each}
        </div>
        <div class="batch-hosts">
            {#each batch.hosts as item (item.host_id)}
                <div class="batch-host"><strong>{item.host_name}</strong><span class={'batch-status '+item.status}>{commandLabels[item.status]||item.status}</span>{#if item.error}<small class="muted">{item.error}</small>{:else if item.status==='succeeded'}<small class="muted">Версия {item.result?.agent_version||item.agent_version||batch.target_version}</small>{/if}</div>
            {/each}
        </div>
    </section>
{/if}
<div class="totals">
    <div><small>Всего узлов</small><strong>{hosts.length}</strong></div>
    <div><small>Online</small><strong class="online">{summary.online}</strong></div>
    <div><small>Offline</small><strong class="offline">{summary.offline}</strong></div>
    <div><small>Ожидают</small><strong>{summary.waiting}</strong></div>
</div>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if !loaded&&!error}<p role="status" class="muted">Загрузка серверов…</p>{/if}
<div class="toolbar card">
    <label class="search"><Icon name="search" size={18}/><input aria-label="Поиск серверов" placeholder="Поиск по имени или IP" bind:value={query}/></label>
    <label>Состояние <select aria-label="Состояние серверов" bind:value={filter}><option value="all">Все</option><option value="online">Online</option><option value="offline">Offline</option><option value="waiting">Ожидание</option></select></label>
    <small class="muted result-count">{loaded?visible.length+" из "+hosts.length:"—"}</small>
</div>
<div class="grid">
{#each visible as h (h.id)}
    <a class="card host-card" data-server-card class:online={hostState(h)==='online'} class:offline={hostState(h)==='offline'} class:waiting={hostState(h)==='waiting'} href={'/servers/'+h.id} aria-label={'Сервер '+h.name}>
        <div class="host-heading">
            <div class="identity">
                <span class="server-icon"><Icon name="servers" size={20}/></span>
                <div class="host-name">
                    <h2>{h.name}</h2>
                    <span class="host-ip">{h.ip_address||'IP не определён'}</span>
                </div>
            </div>
            <StatusBadge state={hostState(h)} label={statusLabel(h)}/>
        </div>

        <div class="host-system">
            <span>{h.inventory?.distribution||h.metrics.os||'ОС не определена'}</span>
            <span class="agent-version">{agentVersionLabel(h.agent_version,h.online)}</span>
        </div>

        <div class="metric-grid">
            {#each metrics as metric}
                <div class="metric">
                    <div class="metric-label">{metric.label}</div>
                    <strong>{metricValue(h,metric.key)}</strong>
                    {#if metric.key!=='load'&&finite(h.metrics?.[metric.key])&&(metric.key!=='swap'||swapConfigured(h))}
                        <progress aria-label={metric.label} max="100" value={Math.min(100,Math.max(0,h.metrics[metric.key]))}></progress>
                    {:else if metric.key==='ram'&&finite(h.inventory?.ram_total)}
                        <small>{bytes(h.inventory.ram_total)} всего</small>
                    {:else if metric.key==='swap'}
                        <small>{swapConfigured(h)?bytes(h.inventory.swap_total)+' всего':'Не настроен'}</small>
                    {:else}
                        <span class="metric-placeholder"></span>
                    {/if}
                </div>
            {/each}
        </div>

        <div class="host-footer">
            <div class="network">
                <span title="Входящий трафик">↓ {speed(h.metrics.rx)}</span>
                <span title="Исходящий трафик">↑ {speed(h.metrics.tx)}</span>
            </div>
            <div class="host-runtime">
                <span>Uptime · {uptime(h.metrics.uptime)}</span>
                <span>Связь · {h.last_seen?new Date(h.last_seen).toLocaleString('ru-RU'):'—'}</span>
            </div>
            <span class="open-hint">Открыть узел <span aria-hidden="true">→</span></span>
        </div>
    </a>
{/each}
</div>
{#if loaded&&!hosts.length}<div class="card empty-state">Нет серверов. Добавьте первый узел через API Token.</div>{:else if loaded&&!visible.length}<div class="card empty-state">Нет серверов по выбранным фильтрам.</div>{/if}
<style>
.freshness{font-size:12px}
.header-actions{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.bulk-update{display:inline-flex;align-items:center;padding:9px 13px;border:1px solid var(--line);border-radius:9px;background:var(--surface-raised);color:var(--text);font-weight:600;cursor:pointer}
.bulk-update:disabled{opacity:.55;cursor:not-allowed}
.batch-panel{margin:16px 0;padding:16px}
.batch-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}
.batch-heading small{display:block;margin-top:3px}
.batch-heading>strong{font-size:22px}
.batch-panel progress{width:100%;height:8px}
.batch-counts{display:flex;flex-wrap:wrap;gap:8px 16px;margin:12px 0;color:var(--muted);font-size:12px}
.batch-counts strong{color:var(--text)}
.batch-hosts{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:7px}
.batch-host{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 8px;padding:9px 10px;border:1px solid var(--line);border-radius:8px;min-width:0}
.batch-host>strong{overflow-wrap:anywhere}
.batch-host small{grid-column:1/-1}
.batch-status{font-size:11px;color:var(--muted);text-align:right}
.batch-status.succeeded{color:var(--ok)}.batch-status.failed,.batch-status.unavailable{color:var(--danger)}.batch-status.updating,.batch-status.delivered{color:var(--accent)}
.bulk-error{color:var(--danger)}
.add-host{display:inline-flex;align-items:center;padding:9px 13px;border-radius:9px;background:var(--primary);color:var(--on-primary);font-weight:600;text-decoration:none}
.add-host:hover{filter:brightness(1.08)}
.totals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:18px 0}
.totals div{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px}
.totals small{display:block;color:var(--muted);font-size:12px}
.totals strong{font-size:29px;font-weight:650;letter-spacing:-.04em}
.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px;padding:10px 12px}
.search{display:flex;align-items:center;gap:8px;flex:1 1 200px;color:var(--muted)}
.search input{width:100%}
.toolbar label{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.result-count{margin-left:auto}
.host-card{position:relative;padding:17px;min-width:0;display:block;overflow:hidden;transition:border-color .16s ease,box-shadow .16s ease,transform .16s ease}
.host-card::before{content:"";position:absolute;inset:0 auto 0 0;width:3px;background:var(--neutral)}
.host-card.online::before{background:var(--ok)}
.host-card.offline::before{background:var(--danger)}
.host-card.waiting::before{background:var(--neutral)}
.host-card:hover{border-color:var(--accent);color:var(--text);box-shadow:var(--shadow);transform:translateY(-1px)}
.host-heading,.identity,.host-system,.host-footer,.network,.host-runtime{display:flex;align-items:center;justify-content:space-between;gap:9px}
.host-heading{align-items:flex-start}
.identity{justify-content:flex-start;min-width:0}
.server-icon{display:grid;place-items:center;width:39px;height:39px;flex:none;border:1px solid var(--line);border-radius:11px;background:var(--surface-raised);color:var(--accent)}
.host-name{min-width:0}
.host-name h2{margin:0;font-size:17px;overflow-wrap:anywhere}
.host-ip{display:block;margin-top:3px;color:var(--muted);font:12px ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere}
.host-system{justify-content:flex-start;flex-wrap:wrap;margin:13px 0 14px;padding-bottom:12px;border-bottom:1px solid var(--line);color:var(--muted);font-size:12px}
.agent-version{margin-left:auto}
.metric-grid{display:grid;grid-template-columns:1fr;gap:0}
.metric{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:5px 12px;min-width:0;padding:10px 2px;border-bottom:1px solid var(--line)}
.metric:first-child{padding-top:2px}
.metric:last-child{padding-bottom:2px;border-bottom:0}
.metric-label{color:var(--muted);font-size:12px}
.metric strong{grid-column:2;grid-row:1;font-size:16px;font-weight:700;letter-spacing:-.03em;text-align:right}
.metric progress{grid-column:1 / -1;display:block;width:100%;height:6px}
.metric small{grid-column:1 / -1;display:block;color:var(--muted);font-size:11px;overflow-wrap:anywhere}
.metric-placeholder{display:none}
.host-footer{align-items:flex-start;flex-wrap:wrap;margin-top:13px;padding-top:11px;border-top:1px solid var(--line)}
.network{justify-content:flex-start;gap:13px;font-size:12px;font-weight:600}
.host-runtime{align-items:flex-end;flex-direction:column;gap:2px;color:var(--muted);font-size:11px;text-align:right}
.open-hint{display:flex;align-items:center;gap:6px;margin-left:auto;color:var(--accent);font-size:11px;font-weight:600;white-space:nowrap}
.empty-state{margin-top:12px}
@media(max-width:540px){.header-actions{justify-content:flex-start}.freshness{flex-basis:100%}.totals{grid-template-columns:1fr 1fr}.toolbar{align-items:stretch}.result-count{flex-basis:100%;margin-left:0}.host-card{padding:14px}.host-heading{align-items:flex-start}.host-runtime{width:100%;align-items:flex-start;text-align:left}.open-hint{margin-left:0}.host-footer{gap:9px}}
@media(prefers-reduced-motion:reduce){.host-card{transition:none}.host-card:hover{transform:none}}
</style>
