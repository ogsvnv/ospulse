<script lang="ts">
    import {moduleStatus,containerUptime} from './module-status.js';
    import {probePolicies, labels} from './sites.js';
    let {modules,online,focusKey='',websiteProbe=null,websitePolicy=null}=$props();
    const names=['docker','systemd','temperatures','ssh','smart','updates','power'];
    const titles:any={docker:'Docker-контейнеры',systemd:'Службы systemd',temperatures:'Температуры',ssh:'Неудачные попытки SSH',smart:'SMART накопителей',updates:'Обновления ОС',power:'Аккумулятор/ИБП'};
    function label(value:any){return value===null||value===undefined||value===''?'—':value}
    function tempClass(temp:any){return typeof temp!=='number'?'muted':temp>=80?'offline':temp>=70?'warn':'online'}
</script>
<div class="modules">
{#if !online}<p class="muted">Узел Offline. Показаны последние полученные сведения.</p>{/if}
<section class="card">
    <header><h2>Проверка сайтов</h2><span class={online&&websiteProbe==='enabled'?'online':'muted'}>{websiteProbe?labels[websiteProbe]:'Старый агент'}</span></header>
    <p>{websitePolicy?probePolicies[websitePolicy]:'Режим не передан агентом'}</p>
    <p class="muted">Управление назначением сайтов — в разделе «Сайты». Локальная политика: sudo ospulse-agent --website-probe.</p>
</section>
{#each names as name}
    {@const module=modules?.[name]}
    <section class="card">
        <header><h2>{titles[name]}</h2><span class={module?.status==='ok'?'online':module?.status==='error'?'offline':'muted'}>{moduleStatus(module)}</span></header>
        {#if module?.collected_at}<p class="muted">Собрано: {new Date(module.collected_at*1000).toLocaleString('ru-RU')}</p>{/if}
        {#if module?.status==='ok'&&!module.rows?.length}<p class="muted">Нет объектов мониторинга.</p>{/if}
        {#if module?.rows?.length}
            <div class="rows">
                {#each module.rows as row}
                    <div class="entry" class:focus={focusKey===(name==='docker'?row.id:row.name)}>
                        <div><strong>{label(row.name)}</strong>
                            {#if name==='docker'}<small>{label(row.image)}</small>{/if}
                            {#if name==='ssh'}<small>С момента загрузки узла; сырые логи и адреса не передаются</small>{/if}
                            {#if name==='smart'}<small>{label(row.model)}</small>{/if}
                            {#if name==='updates'}<small>Только проверка доступных обновлений; установка агентом недоступна</small>{/if}
                            {#if name==='power'}<small>Источник: {label(row.type)}; состояние: {label(row.status)}</small>{/if}
                        </div>
                        {#if name==='docker'}
                            <span class={row.state==='running'?'online':row.state==='exited'||row.state==='dead'?'offline':'muted'}>{label(row.state)}</span>
                            <span>Health: {label(row.health)}</span>
                            <span>Uptime: {containerUptime(row.started_at,row.state,module.collected_at)}</span>
                            {#if typeof row.cpu_percent==='number'}<span>CPU: {row.cpu_percent.toFixed(1)} %</span>{/if}
                            {#if typeof row.mem_percent==='number'}<span class={row.mem_percent>=90?'offline':''}>Память: {row.mem_percent.toFixed(1)} %</span>{/if}
                        {:else if name==='temperatures'}
                            <span class={tempClass(row.temp)}>{typeof row.temp==='number'?row.temp+' °C':'—'}</span>
                        {:else if name==='ssh'}
                            <span>Неудачных попыток: {label(row.failed)}</span>
                        {:else if name==='updates'}
                            <span class={row.count>0?'warn':'online'}>Доступно обновлений: {label(row.count)}</span>
                        {:else if name==='power'}
                            {#if typeof row.percent==='number'}
                                <span class={row.percent<=20?'offline':row.percent<=40?'warn':'online'}>Заряд: {row.percent} %</span>
                            {/if}
                            {#if typeof row.online==='boolean'}
                                <span class={row.online?'online':'offline'}>{row.online?'Внешнее питание':'От внешнего питания'}</span>
                            {/if}
                        {:else if name==='smart'}
                            <span class={row.critical?'offline':'online'}>{row.critical?'КРИТИЧНО':'OK'}</span>
                            <span>Переназначено: {label(row.reallocated)}</span>
                            <span>Ожидают: {label(row.pending)}</span>
                            <span>Ресурс: {typeof row.wear==='number'?row.wear+' %':'—'}</span>
                        {:else}
                            <span class={row.active==='active'?'online':row.active==='failed'?'offline':'muted'}>{label(row.active)} / {label(row.sub)}</span>
                            <span>Load: {label(row.load)}</span>
                            <span>Перезапуски: {label(row.restarts)}</span>
                        {/if}
                        {#if name==='docker'}<span>Перезапуски: {label(row.restarts)}</span>{/if}
                    </div>
                {/each}
            </div>
        {/if}
    </section>
{/each}
</div>
<style>
.modules{display:grid;gap:14px}.modules header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}.modules h2{margin:0;font-size:18px}.entry{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;border-top:1px solid var(--line);padding:12px 0;font-size:13px}.entry>div{flex:1 1 200px;min-width:0;overflow-wrap:anywhere}.entry small{display:block;color:var(--muted);margin-top:4px}.entry span{overflow-wrap:anywhere}
.focus{outline:2px solid var(--accent)}.warn{color:var(--warning)}</style>
