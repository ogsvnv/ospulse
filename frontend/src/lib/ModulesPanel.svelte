<script lang="ts">
    import {moduleStatus,containerUptime} from './module-status.js';
    import {probePolicies, labels} from './sites.js';
    let {modules,online,focusKey='',websiteProbe=null,websitePolicy=null}=$props();
    const names=['docker','systemd'];
    function label(value:any){return value===null||value===undefined||value===''?'—':value}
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
        <header><h2>{name==='docker'?'Docker-контейнеры':'Службы systemd'}</h2><span class={module?.status==='ok'?'online':module?.status==='error'?'offline':'muted'}>{moduleStatus(module)}</span></header>
        {#if module?.collected_at}<p class="muted">Собрано: {new Date(module.collected_at*1000).toLocaleString('ru-RU')}</p>{/if}
        {#if module?.status==='ok'&&!module.rows?.length}<p class="muted">Нет объектов мониторинга.</p>{/if}
        {#if module?.rows?.length}
            <div class="rows">
                {#each module.rows as row}
                    <div class="entry" class:focus={focusKey===(name==='docker'?row.id:row.name)}>
                        <div><strong>{label(row.name)}</strong>
                            {#if name==='docker'}<small>{label(row.image)}</small>{/if}
                        </div>
                        {#if name==='docker'}
                            <span class={row.state==='running'?'online':row.state==='exited'||row.state==='dead'?'offline':'muted'}>{label(row.state)}</span>
                            <span>Health: {label(row.health)}</span>
                            <span>Uptime: {containerUptime(row.started_at,row.state,module.collected_at)}</span>
                        {:else}
                            <span class={row.active==='active'?'online':row.active==='failed'?'offline':'muted'}>{label(row.active)} / {label(row.sub)}</span>
                            <span>Load: {label(row.load)}</span>
                        {/if}
                        <span>Перезапуски: {label(row.restarts)}</span>
                    </div>
                {/each}
            </div>
        {/if}
    </section>
{/each}
</div>
<style>
.modules{display:grid;gap:14px}.modules header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}.modules h2{margin:0;font-size:18px}.entry{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;border-top:1px solid var(--line);padding:12px 0;font-size:13px}.entry>div{flex:1 1 200px;min-width:0;overflow-wrap:anywhere}.entry small{display:block;color:var(--muted);margin-top:4px}.entry span{overflow-wrap:anywhere}
.focus{outline:2px solid var(--accent)}</style>
