<script lang="ts">
    import StatusBadge from '$lib/StatusBadge.svelte';
    import {onMount} from 'svelte';
    import {page} from '$app/state';
    import {redirectToLogin} from '$lib/auth.js';
    import {tokenAccess, tokenRequest} from '$lib/token-api.js';
    import {agentVersionLabel} from '$lib/agent-version.js';
    import {poll,periods,percent,speed,bytes,uptime,statusLabel} from '$lib/monitoring.js';
    import SitesPanel from '$lib/SitesPanel.svelte';
    import ModulesPanel from '$lib/ModulesPanel.svelte';
    import MetricChart from '$lib/MetricChart.svelte';
    let host=$state<any>(null), graph=$state<any>(null), events=$state<any[]>([]), error=$state(''), tab=$state('Обзор'), period=$state('10m');
    let runner:{trigger:()=>void,stop:()=>void}|undefined;
    let loadedPeriod=$state('');
    let csrf=$state(''), canDelete=$state(false), deleting=$state(false), deleteError=$state('');
    let commands=$state<any[]>([]), commandType=$state('REFRESH_INVENTORY'), commandBusy=$state(false), commandError=$state('');
    let deviceKey=$state('');
    const tabs=['Обзор','Ресурсы','Сеть','Диски','Устройства','Модули','Доступность','Сайты','Инструменты'];
    const charts=[['cpu','CPU','%'],['ram','RAM','%'],['swap','Swap','%'],['disk','Диск /','%'],['load','Load Average',''],['rx','Входящий трафик','Мбит/с'],['tx','Исходящий трафик','Мбит/с']];
    const deviceFields={
        disk:[['rb','Чтение','Мбит/с'],['wb','Запись','Мбит/с'],['r','Операции чтения, /с',''],['w','Операции записи, /с','']],
        iface:[['rx','Входящий трафик','Мбит/с'],['tx','Исходящий трафик','Мбит/с'],['err','Ошибки, в секунду','']]
    };
    const deviceKeys=$derived(Object.keys(host?.metrics?.devices??{}).sort());
    const rate=(value:any)=>typeof value==='number'?value.toFixed(2):'—';
    $effect(()=>{
        if(deviceKey&&!deviceKeys.includes(deviceKey))deviceKey='';
        if(!deviceKey&&deviceKeys.length)deviceKey=deviceKeys[0];
    });
    async function get(url:string){
        const response=await fetch(url,{cache:'no-store'});
        if(response.status===401||response.status===403){redirectToLogin();throw Error('Сессия истекла')}
        if(!response.ok)throw Error('Ошибка API');
        return response.json();
    }
    async function refresh(){
        const id=page.params.id, requested=period;
        const root='/api/hosts/'+id+'/';
        try{
            const [next,history,availability]=await Promise.all([get(root),get(root+'history/?period='+requested),get(root+'availability/')]);
            if(id!==page.params.id)return;
            host=next;events=availability;
            if(tab==='Инструменты'&&canDelete)loadCommands();
            if(requested===period){graph=history;loadedPeriod=requested}
            error='';
        }catch{error='Не удалось обновить данные сервера'}
    }
    onMount(()=>{
        if(page.url.searchParams.has('object'))tab='Модули';
        runner=poll(refresh);
        tokenAccess().then(value=>{csrf=value||'';canDelete=!!value;if(value)loadCommands()}).catch(()=>{});
        return()=>runner?.stop();
    });
    async function loadCommands(){
        if(!host||!canDelete)return;
        try{
            const response=await get('/api/hosts/'+host.id+'/commands/');
            commands=response.commands||[];
        }catch{commandError='Не удалось загрузить историю команд'}
    }
    async function sendCommand(){
        if(!host||!csrf||commandBusy)return;
        commandBusy=true;commandError='';
        try{
            const response=await fetch('/api/hosts/'+host.id+'/commands/',{
                method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},
                body:JSON.stringify({type:commandType}),
            });
            const data=await response.json();
            if(!response.ok)throw Error(data.error||'Не удалось отправить команду');
            await loadCommands();
        }catch(e){commandError=e instanceof Error?e.message:'Ошибка отправки команды'}
        finally{commandBusy=false}
    }
    async function deleteHost(){
        if(!host||!canDelete||deleting)return;
        if(!confirm(`Удалить узел «${host.name}»? Все метрики, история доступности и связанные проблемы будут удалены без возможности восстановления. Связанные сайты сохранятся.`))return;
        deleting=true;deleteError='';
        try{
            await tokenRequest(fetch,{path:host.id+'/delete/',csrf,data:{}});
            location.assign('/');
        }catch(e){deleteError=e instanceof Error?e.message:'Не удалось удалить узел.';deleting=false;}
    }
    function selectPeriod(value:string){if(period!==value){period=value;runner?.trigger()}}
    function outage(index:number){
        const event=events[index],next=events[index+1];
        if(event.online)return '—';
        const end=next?Date.parse(next.time):Date.now();
        return uptime(Math.max(0,(end-Date.parse(event.time))/1000));
    }
</script>
<svelte:head><title>{host?.name??'Сервер'} · OSPulse</title></svelte:head>
<a href="/">← Все серверы</a>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if !host&&!error}<p class="muted" role="status">Загрузка…</p>{/if}
{#if host}
    <div class="node-title"><h1>{host.name}</h1><StatusBadge state={host.online?'online':host.last_seen?'offline':'waiting'} label={statusLabel(host)}/></div>
    {#if canDelete}<button class="danger delete-host" onclick={deleteHost} disabled={deleting}>{deleting?'Удаление…':'Удалить узел'}</button>{/if}
    {#if deleteError}<p class="offline" role="alert">{deleteError}</p>{/if}
    <p class="muted">{statusLabel(host)} · {host.inventory?.distribution||host.metrics.os||'—'} · Uptime: {uptime(host.metrics.uptime)}</p>
    <p class="muted">{agentVersionLabel(host.agent_version)} · Последняя связь: {host.last_seen?new Date(host.last_seen).toLocaleString('ru-RU'):'—'}</p>
    <nav aria-label="Разделы сервера">{#each tabs as t}<button onclick={()=>{tab=t;if(t==='Инструменты'&&canDelete)loadCommands()}} class:active={tab===t}>{t}</button>{/each}</nav>
    {#if tab==='Сайты'}
        {#key host.id}<SitesPanel host={host.id}/>{/key}
    {:else if tab==='Инструменты'}
        <section class="card command-panel">
            <h2>Команды узлу</h2>
            {#if canDelete&&host.command_protocol>=1}
                <div class="command-form">
                    <select aria-label="Команда узлу" bind:value={commandType}>
                        <option value="REFRESH_INVENTORY">Обновить инвентаризацию</option>
                        <option value="COLLECT_DIAGNOSTICS">Собрать диагностику</option>
                        <option value="RESTART_AGENT">Перезапустить агента</option>
                        {#if host.command_protocol>=2}<option value="UPDATE_AGENT">Обновить агент</option>{/if}
                    </select>
                    <button onclick={sendCommand} disabled={commandBusy}>{commandBusy?'Отправка…':'Отправить команду'}</button>
                </div>
                <p class="muted">Команда будет получена при следующем heartbeat, даже если узел сейчас offline. Произвольные shell-команды не поддерживаются.</p>
            {:else if canDelete}
                <p class="muted">Этот агент ещё не поддерживает команды. Сначала обновите его.</p>
            {:else}
                <p class="muted">Отправлять команды могут только администраторы.</p>
            {/if}
            {#if commandError}<p class="offline" role="alert">{commandError}</p>{/if}
            <div class="command-history">
                <div class="item"><strong>Команда</strong><strong>Статус</strong><span>Создана</span></div>
                {#each commands as command (command.id)}
                    <div class="item"><strong>{command.label}</strong><span>{({queued:'В очереди',delivered:'Доставлена',updating:'Обновляется',succeeded:'Выполнена',failed:'Ошибка',unavailable:'Недоступен',unsupported:'Не поддерживается',current:'Уже актуален',busy:'Занят другой командой'} as any)[command.status]||command.status}</span><small>{new Date(command.created_at).toLocaleString('ru-RU')}</small>
                        {#if command.error}<small class="offline">{command.error}</small>{/if}
                        {#if Object.keys(command.result||{}).length}<details><summary>Результат</summary><pre>{JSON.stringify(command.result,null,2)}</pre></details>{/if}
                    </div>
                {:else}
                    <p class="muted">Команд пока нет.</p>
                {/each}
            </div>
            <button class="secondary" onclick={loadCommands}>Обновить историю</button>
        </section>
    {:else if tab==='Модули'}
        <ModulesPanel focusKey={page.url.searchParams.get('object')||''} modules={host.metrics.modules} online={host.online} websiteProbe={host.metrics.website_probe??null} websitePolicy={host.metrics.website_probe_policy??null}/>
    {:else if tab==='Доступность'}
        <section class="card"><h2>Последние 200 переходов</h2>
            {#if !events.length}<p class="muted">Нет зарегистрированных событий.</p>{/if}
            {#each [...events].reverse() as event,i}
                <div class="item"><strong class={event.online?'online':'offline'}>{event.online?'Online':'Offline'}</strong><span>{new Date(event.time).toLocaleString('ru-RU')}</span><span>{outage(events.length-1-i)}</span></div>
            {/each}
        </section>
    {:else}
        {#if tab==='Обзор'||tab==='Ресурсы'}
            <div class="grid inventory">
                <section class="card"><h3>Процессор</h3><p>{host.inventory?.cpu_model||'—'}</p><p class="muted">Ядра: {host.inventory?.physical_cores??'—'} · Потоки: {host.inventory?.logical_cores??'—'}</p></section>
                <section class="card"><h3>Память</h3><p>RAM: {bytes(host.inventory?.ram_total)} · {percent(host.metrics.ram)}</p><p>Swap: {bytes(host.inventory?.swap_total)} · {percent(host.metrics.swap)}</p></section>
                <section class="card"><h3>ОС</h3><p>{host.inventory?.distribution||host.metrics.os||'—'}</p><p class="muted">Ядро: {host.inventory?.kernel||'—'} · {host.inventory?.architecture||'—'}</p></section>
            </div>
        {/if}
        {#if tab==='Сеть'}
            <section class="card"><h2>Сетевые интерфейсы</h2>{#if !host.metrics.interfaces?.length}<p class="muted">Нет данных от агента.</p>{/if}
            {#each host.metrics.interfaces??[] as iface}<div class="item"><strong>{iface.name??'—'}</strong><span>{iface.up===null||iface.up===undefined?'—':iface.up?'Up':'Down'}</span><span>↓ {speed(iface.rx)} · ↑ {speed(iface.tx)}</span><small>Ошибки RX/TX: {iface.errors_in??'—'} / {iface.errors_out??'—'}</small></div>{/each}</section>
        {/if}
        {#if tab==='Диски'}
            <section class="card"><h2>Локальные файловые системы</h2>{#if !host.metrics.disks?.length}<p class="muted">Нет данных от агента.</p>{/if}
            {#each host.metrics.disks??[] as disk}<div class="item"><strong>{disk.mount??'—'}</strong><span>{disk.device??'—'} · {disk.fstype??'—'}</span><span>{bytes(disk.used)} / {bytes(disk.total)} · {percent(disk.percent)}</span><small>Свободно: {bytes(disk.free)}</small></div>{/each}</section>
        {/if}
        {#if tab==='Устройства'}
            <section class="card"><h2>Устройства</h2>{#if !deviceKeys.length}<p class="muted">Нет данных от агента: история по устройствам требует обновлённого агента.</p>{/if}
            {#each deviceKeys as key}
                {@const row=host.metrics.devices[key]??{}}
                <div class="item"><strong>{key}</strong>
                    {#if key.startsWith('disk:')}
                        <span>IOPS: чтение {rate(row.r)} · запись {rate(row.w)}</span>
                        <span>Скорость: ↓ {speed(row.rb)} · ↑ {speed(row.wb)}</span>
                    {:else}
                        <span>Скорость: ↓ {speed(row.rx)} · ↑ {speed(row.tx)}</span>
                        <span>Ошибки: {rate(row.err)} в секунду</span>
                    {/if}
                </div>
            {/each}</section>
        {/if}
        <div class="period"><strong>Период</strong>{#each periods as [value,label]}<button class:active={period===value} onclick={()=>selectPeriod(value)}>{label}</button>{/each}</div>
        {#if loadedPeriod!==period}<p class="muted" role="status">Загрузка истории за выбранный период…</p>{/if}
        {#if graph&&loadedPeriod===period}
            {#if tab==='Устройства'}
                {#if deviceKeys.length}
                    <div class="card device-picker"><label for="device-select">Устройство для графика</label>
                        <select id="device-select" bind:value={deviceKey}>{#each deviceKeys as key}<option value={key}>{key}</option>{/each}</select>
                    </div>
                    <div class="grid">
                        {#each (deviceKey.startsWith('disk:')?deviceFields.disk:deviceFields.iface) as [field,title,unit]}
                            <MetricChart data={graph} metric={field} device={deviceKey} {title} {unit}/>
                        {/each}
                    </div>
                {/if}
            {:else}
                <div class="grid">
                    {#each charts.filter(c=>tab==='Сеть'?['rx','tx'].includes(c[0]):tab==='Диски'?c[0]==='disk':tab==='Ресурсы'?['cpu','ram','swap','load'].includes(c[0]):true) as [key,title,unit]}
                        <MetricChart data={graph} metric={key} {title} {unit}/>
                    {/each}
                </div>
            {/if}
        {/if}
    {/if}
{/if}
<style>
 .command-panel{margin-top:14px}.command-form{display:flex;gap:8px;flex-wrap:wrap}.command-form select{min-width:220px}.command-history{margin:16px 0}.secondary{background:var(--surface-raised);border:1px solid var(--line)}
 .device-picker{margin:0 0 14px;padding:14px}.device-picker label{display:block;margin-bottom:6px;color:var(--muted);font-size:13px}.device-picker select{max-width:100%}
 .danger{background:var(--danger-bg);color:var(--danger);border:1px solid var(--danger)}.delete-host{margin:8px 0 12px}.delete-host:disabled{opacity:.55;cursor:not-allowed}
 .node-title{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.node-title h1{margin:0}nav,.period{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0;align-items:center}.active{background:var(--primary);color:var(--on-primary)}.inventory{margin:12px 0}.inventory h3{margin-top:0}.item{display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;padding:12px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}.item>*{min-width:0}.item small{color:var(--muted)}.card{overflow-wrap:anywhere}
</style>
