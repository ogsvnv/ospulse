<script>
    import { onMount } from 'svelte';
    import { poll, periods } from './monitoring.js';
    import { api, labels, percent, duration, stamp, reasons , probePolicies} from './sites.js';
    import SiteOperations from './SiteOperations.svelte';
    import SiteDependencies from './SiteDependencies.svelte';
    import MetricChart from './MetricChart.svelte';
    import SiteForm from './SiteForm.svelte';
    import SiteJournal from './SiteJournal.svelte';
    export let host = null;
    let tab = host ? 'Все сайты' : 'Обзор',
        sites = [],
        inventory = null,
        detail = null,
        id = null,
        form = null,
        adding = false;
    let error = '',
        busy = false,
        selectedProbe = '',
        selectedHost = '',
        status = '',
        search = '',
        onlyProblems = false,
        period = '24h',
        logFilter = {},
        runner;
    let offset = 0,
        total = 0;
    import {tabs} from './interface.js';
    const pointName = (p) => inventory?.points.find((x) => x.id === p)?.name || '#' + p;
    const openLog = (f) => {
        if (!host && !new URLSearchParams(location.search).has('log')) { location.assign('/sites/?'+new URLSearchParams({log:'1',...f})); return; }
        logFilter = f;
        tab = 'Журнал проверок';
        id = null;
        detail = null;
    };
    async function load() {
        let key = id;
        try {
            const [inv, list, site] = await Promise.all([
                api('inventory/'),
                !host && tab==='Обзор' ? {items:[],total:0} : api(
                    '?' +
                        new URLSearchParams({
                            offset,
                            q: search,
                            host: selectedHost,
                            probe: selectedProbe,
                            status,
                            problems: onlyProblems ? '1' : '',
                            node: host || '',
                        }),
                ),
                key ? api(key + '/?period=' + period) : null,
            ]);
            if (key !== id) return;
            inventory = inv;
            sites = list.items;
            total = list.total;
            detail = site;
            error = '';
        } catch (e) {
            error = e.message;
        }
    }
    onMount(() => {
        const params = new URLSearchParams(location.search);
        if (!host && params.get('tab')==='Настройки') location.replace('/settings/?sites');
        if (!host && tabs.includes(params.get('tab'))) tab=params.get('tab');
        if (!host && params.has('log'))
            openLog(
                Object.fromEntries(
                    [...params].filter(([k]) => ['site', 'probe', 'cycle', 'start', 'end'].includes(k)),
                ),
            );
        if (!host && !params.has('log') && params.has('site')) id = Number(params.get('site'));
        runner = poll(load);
        return runner.stop;
    });
    function view(t) {
        if (!host) {location.assign('/sites/?tab='+encodeURIComponent(t));return}
        id = null;
        detail = null;
        adding = false;
        form = null;
        tab = t;
        runner.trigger();
    }
    function openSite(i) {
        if (!host) {location.assign('/sites/?site='+i);return}
        id = i;
        detail = null;
        form = null;
        adding = false;
        runner.trigger();
    }
    async function act(fn) {
        if (busy) return;
        busy = true;
        try {
            await fn();
            await load();
        } catch (e) {
            error = e.message;
        } finally {
            busy = false;
        }
    }
    async function run(s, tool = 'http', probes = s.probes) {
        await act(async () => {
            let r = await api(s.id + '/run/', 'POST', { tool, probes });
            openLog({ cycle: r.cycle });
        });
    }
    function archive(s) {
        if (prompt('Введите название сайта «' + s.name + '» для архивирования монитора') === s.name)
            act(async () => {
                await api(s.id + '/', 'DELETE', { name: s.name, revision: s.revision });
                view('Все сайты');
            });
    }
    function hours(s, w) {
        return percent(s.windows[w].uptime);
    }
    function missed(s, w) {
        let x = s.windows[w];
        return (
            'Покрытие ' +
            percent(x.coverage) +
            ' · нет данных ' +
            duration(x.unknown) +
            ' · простой ' +
            duration(x.downtime)
        );
    }
    function formSaved() {
        adding = false;
        form = null;
        runner.trigger();
    }
    $: filtered = sites.filter(
        (s) =>
            (!selectedHost || s.hosting === Number(selectedHost)) &&
            (!status || s.status === status) &&
            (!selectedProbe || s.probes.includes(Number(selectedProbe))) &&
            (!onlyProblems || ['down', 'partial', 'incomplete_down'].includes(s.status)),
    );
    let tool = 'http',
        phase = 'total',
        chosen = {};
    function bucketLabel(b) {
        return (
            stamp(b.start) +
            ' · ' +
            (b.maintenance ? 'Обслуживание · ' : '') +
            (b.disabled ? 'Отключено · ' : '') +
            'Uptime ' +
            percent(b.uptime) +
            ' · покрытие ' +
            percent(b.coverage) +
            ' · HTTP (макс.) ' +
            (b.max_http ?? '—') +
            ' · отклик ' +
            (b.mean_ms?.toFixed(1) ?? '—') +
            ' мс · проверок ' +
            b.count
        );
    }
    function column(sites, id) {
        const assigned = sites.flatMap((s) =>
            s.points.filter((p) => p.probe === id).map((p) => ({ ...p, site: s })),
        );
        const up = assigned.filter((p) => ['up', 'slow'].includes(p.status)).length;
        const down = assigned.filter((p) => p.status === 'down').length;
        const common = assigned.filter((p) => p.status === 'down' && p.site.status === 'partial').length >= 2;
        return {
            up,
            down,
            unknown: assigned.length - up - down,
            rate: up + down ? Math.round((down * 100) / (up + down)) + '%' : '—',
            common,
        };
    }
</script>

{#if !host}<h1>Сайты</h1>{/if}
{#if error}<p class="offline" role="alert">{error}</p>{/if}
{#if inventory}
    {#if adding || form}
        {#key form?.id}<SiteForm
                site={form}
                {inventory}
                hosting={host}
                saved={formSaved}
                cancel={() => {
                    adding = false;
                    form = null;
                }}
            />{/key}
    {:else if id}
        <button on:click={() => view('Все сайты')}>← Все сайты</button>
        {#if detail}
            <h2>{detail.name} · {labels[detail.status]}</h2>
            <p>
                {new URL(detail.url).host} · {#if detail.hosting}<a href={'/servers/' + detail.hosting + '/'}>
                        {detail.hosting_name}
                    </a>{:else}Без привязки{/if}
            </p>
            <p>
                Состояние с {stamp(detail.since)} · Uptime 24 ч {hours(detail, '24h')} · 7 дн. {hours(
                    detail,
                    '7d',
                )} · 30 дн. {hours(detail, '30d')}
            </p>
            <p>
                {detail.status === 'partial'
                    ? 'Возможна проблема маршрута, DNS или настроек отдельной точки.'
                    : detail.status === 'down'
                      ? 'Все точки подтвердили ошибку. Возможен общий сбой сайта или его инфраструктуры.'
                      : ''}
            </p>
            <button on:click={() => act(async()=>{form=await api(detail.id+'/?edit=1')})}>Редактировать</button>
            <button disabled={busy || !detail.enabled} on:click={() => run(detail)}>
                Проверить все точки
            </button> <button on:click={() => openLog({ site: id })}>Журнал сайта</button>
            <SiteDependencies id={detail.id} name={detail.name} />
            <h3>История доступности</h3>
            <label>
                График отклика <select bind:value={phase}>
                    {#each ['total', 'dns', 'tcp', 'tls', 'ttfb', 'read'] as v}<option value={v}>
                            {v.toUpperCase()}
                        </option>{/each}
                </select>
            </label>
            <div class="tools">
                {#each periods as [v, title]}<button
                        class:active={period === v}
                        on:click={() => {
                            period = v;
                            runner.trigger();
                        }}
                    >
                        {title}
                    </button>{/each}
            </div>
            <p class="muted">
                Зелёный — доступен · красный — простой · жёлтый — замедление или частичная доступность · серый
                — нет данных · штриховка — неполное покрытие или обслуживание
            </p>
            {#each [detail, ...detail.points, ...detail.former_points] as row}<section class="card">
                    <strong>{row === detail ? 'Общий статус' : pointName(row.probe)}</strong>
                    {row !== detail && !detail.probes.includes(row.probe) ? '· Бывшая точка' : ''} · {labels[
                        row.status
                    ]} · Uptime 24 ч {hours(row, '24h')} · 30 дн. {hours(row, '30d')}
                    <div class="strip">
                        {#each row.history || [] as b}<button
                                class:down={b.downtime > 0}
                                class:partial={b.partial > 0 || (b.uptime > 0 && b.uptime < 100)}
                                class:up={b.uptime === 100 && !b.partial && !b.slow}
                                class:slow={b.slow > 0 && b.downtime === 0}
                                class:gaps={(b.coverage > 0 && b.coverage < 99.99) ||
                                    b.maintenance > 0 ||
                                    b.disabled > 0}
                                title={bucketLabel(b)}
                                aria-label={'Журнал с ' + stamp(b.start)}
                                on:click={() =>
                                    openLog({
                                        site: id,
                                        ...(row === detail ? {} : { probe: row.probe }),
                                        start: b.start,
                                        end: b.end,
                                    })}
                            ></button>{/each}
                    </div>
                    {#if row.last}<p>
                            HTTP {row.last.http ?? '—'} · {row.last.ms ?? '—'} мс · {reasons[
                                row.last.error
                            ] || 'Успех'} · {stamp(row.last.received)} · Последний успех {stamp(
                                row.last_success,
                            )}
                        </p>{/if}
                    {#if row.timings}<MetricChart
                            data={row.timings}
                            metric={phase}
                            title={pointName(row.probe) + ' · ' + phase.toUpperCase()}
                            unit="мс"
                        />
                        <p>
                            Среднее {row.timings.stats[phase]?.avg.toFixed(1) ?? '—'} мс · p95 {row.timings.stats[
                                phase
                            ]?.p95?.toFixed(1) ?? '—'} мс · {row.timings.stats[phase]?.n ?? 0} измерений (до 300
                            последних)
                        </p>{/if}
                    {#if row.incidents?.length}<details>
                            <summary>История инцидентов</summary>{#each row.incidents as i}<p>
                                    {stamp(i.since)} · {i.title} · {i.state}
                                    <button on:click={() => openLog({ cycle: i.evidence.cycle })}>
                                        Журнал
                                    </button>
                                </p>{/each}
                        </details>{/if}
                    {#if row !== detail && detail.probes.includes(row.probe)}<button
                            disabled={busy || !detail.enabled}
                            on:click={() => run(detail, 'http', [row.probe])}
                        >
                            Проверить с этой точки
                        </button>{/if}
                </section>{/each}
        {:else}<p>Загрузка…</p>{/if}
    {:else if ['Обзор', 'Настройки', 'Периоды обслуживания', 'Status Page', 'Инциденты'].includes(tab) && !host}
        {#key tab}<SiteOperations {tab} {sites} {inventory} {openLog} />{/key}
    {:else if tab === 'Журнал проверок'}
        {#key JSON.stringify(logFilter)}<SiteJournal {inventory} initial={logFilter} />{/key}
    {:else}
        <div class="tools">
            <label>
                Поиск сайта <input
                    bind:value={search}
                    on:input={() => {
                        offset = 0;
                        runner.trigger();
                    }}
                />
            </label>
            <label>
                Размещение <select
                    bind:value={selectedHost}
                    on:change={() => {
                        offset = 0;
                        runner.trigger();
                    }}
                >
                    <option value="">Все</option>{#each inventory.points.filter((p) => p.id) as p}<option
                            value={String(p.id)}
                        >
                            {p.name}
                        </option>{/each}
                </select>
            </label>
            <label>
                Точка <select
                    bind:value={selectedProbe}
                    on:change={() => {
                        offset = 0;
                        runner.trigger();
                    }}
                >
                    <option value="">Все</option>{#each inventory.points as p}<option value={String(p.id)}>
                            {p.name}
                        </option>{/each}
                </select>
            </label>
            <label>
                Статус <select
                    bind:value={status}
                    on:change={() => {
                        offset = 0;
                        runner.trigger();
                    }}
                >
                    <option value="">
                        Все
                    </option>{#each ['up', 'slow', 'down', 'partial', 'incomplete_up', 'incomplete_down', 'unknown', 'waiting', 'disabled'] as s}<option
                            value={s}
                        >
                            {labels[s]}{s.startsWith('incomplete')
                                ? s.endsWith('up')
                                    ? ' (+)'
                                    : ' (−)'
                                : ''}
                        </option>{/each}
                </select>
            </label>
            <label>
                <input
                    type="checkbox"
                    bind:checked={onlyProblems}
                    on:change={() => {
                        offset = 0;
                        runner.trigger();
                    }}
                /> Только проблемные
            </label>
            <button on:click={() => (adding = true)}>+ Добавить сайт</button>
        </div>
        {#if tab === 'Все сайты' || host}
            {#each host ? ['Размещены на сервере', 'Проверяются с сервера'] : [''] as group}
                {#if group}<h3>{group}</h3>{/if}
                <div class="scroll site-list">
                    <table>
                        <thead>
                            <tr>
                                <th>Сайт</th><th>Статус</th><th>Uptime 24 ч</th><th>Uptime 30 дн.</th><th>
                                    Управление
                                </th>
                            </tr>
                        </thead><tbody>
                            {#each filtered.filter((s) => !host || (group.startsWith('Размещены') ? s.hosting === host : s.probes.includes(host))) as s}
                                <tr>
                                    <td>
                                        <button on:click={() => openSite(s.id)}>{s.name}</button><small>
                                            {new URL(s.url).host} · {s.hosting_name || 'Без привязки'}
                                        </small>
                                    </td>
                                    <td>
                                        <details>
                                            <summary>
                                                {labels[s.status]} · ↑{s.points.filter((p) =>
                                                    ['up', 'slow'].includes(p.status),
                                                ).length} ↓{s.points.filter((p) => p.status === 'down')
                                                    .length} ?{s.points.filter(
                                                    (p) => !['up', 'slow', 'down'].includes(p.status),
                                                ).length}
                                            </summary>{#each s.points as p}<p>
                                                    {pointName(p.probe)} · {labels[p.status]} с {stamp(
                                                        p.since,
                                                    )} · TLS {p.last?.hops?.at(-1)?.tls_until
                                                        ? stamp(p.last.hops.at(-1).tls_until * 1000)
                                                        : '—'} · HTTP {p.last?.http ?? '—'} · {p.last?.ms ??
                                                        '—'} мс · {stamp(p.last?.received)}
                                                </p>{/each}
                                        </details>
                                    </td>
                                    {#each ['24h', '30d'] as w}<td
                                            data-label={w === '24h' ? 'Uptime 24 ч' : 'Uptime 30 дн.'}
                                            title={missed(s, w)}
                                        >
                                            {hours(s, w)}
                                        </td>{/each}
                                    <td>
                                        <details>
                                            <summary>Действия</summary><button on:click={() => act(async()=>{form=await api(s.id+'/?edit=1')})}>
                                                Редактировать
                                            </button>
                                            <button disabled={busy || !s.enabled} on:click={() => run(s)}>
                                                Проверить сейчас
                                            </button>
                                            <button
                                                disabled={busy}
                                                on:click={() =>
                                                    act(() =>
                                                        api(s.id + '/', 'PUT', { ...s, url: undefined, enabled: !s.enabled }),
                                                    )}
                                            >
                                                {s.enabled ? 'Приостановить' : 'Возобновить'}
                                            </button>
                                            <button disabled={busy} on:click={() => archive(s)}>
                                                Удалить
                                            </button>
                                        </details>
                                    </td>
                                </tr>
                            {:else}<tr><td colspan="5">Сайтов нет</td></tr>{/each}
                        </tbody>
                    </table>
                </div>{/each}
        {:else if tab === 'Матрица доступности'}
            <div class="scroll">
                <table>
                    <thead>
                        <tr>
                            <th>Сайт</th>{#each inventory.points as p}{@const c = column(filtered, p.id)}<th>
                                    {p.name}<small>
                                        ↑{c.up} ↓{c.down} ?{c.unknown} · ошибок {c.rate}
                                    </small>{#if c.common}<small>Возможна проблема точки</small>{/if}
                                </th>{/each}
                        </tr>
                    </thead><tbody>
                        {#each filtered as s}<tr>
                                <th>{s.name}</th>{#each inventory.points as p}{@const x = s.points.find(
                                        (x) => x.probe === p.id,
                                    )}<td>
                                        {#if x}<button
                                                class:bad={x.status === 'down'}
                                                title={'HTTP ' +
                                                    (x.last?.http ?? '—') +
                                                    ' · ' +
                                                    (x.last?.ms ?? '—') +
                                                    ' мс · ' +
                                                    stamp(x.last?.received) +
                                                    ' ' +
                                                    (reasons[x.last?.error] || '')}
                                                on:click={() => openLog({ site: s.id, probe: p.id })}
                                            >
                                                {x.status === 'up' && x.last?.ms > s.options.slow_ms
                                                    ? 'Медленно'
                                                    : labels[x.status]}
                                            </button>{:else}Не назначена{/if}
                                    </td>{/each}
                            </tr>{/each}
                    </tbody>
                </table>
            </div>
        {:else if tab === 'Точки проверки'}
            {#each inventory.points as p}<section class="card">
                    <h3>{p.name}</h3>
                    {labels[p.capability]}{p.policy ? ` · ${probePolicies[p.policy]}` : ''} · {stamp(p.last_seen)} · {p.version || '—'} · В очереди {p.stats
                        .queued} · Проверок за час {p.stats.count} · Ошибок {p.stats.errors} · Получено {stamp(
                        p.stats.last,
                    )} <button on:click={() => openLog({ probe: p.id })}>Журнал точки</button>
                </section>{/each}
        {:else if tab === 'SLA'}
            {#each filtered as s}<section class="card">
                    <h3>{s.name} · цель {s.options.sla}%</h3>
                    {#each ['24h', '7d', '30d'] as w}{@const x = s.windows[w]}
                        <p>
                            {w} · {hours(s, w)} · {missed(s, w)} · инцидентов {x.incidents} · исключено обслуживание
                            {duration(x.excluded)} · бюджет {duration(x.budget)} · {x.remaining < 0
                                ? 'превышение'
                                : 'остаток'}
                            {duration(Math.abs(x.remaining))} · {x.sla_status === 'exceeded'
                                ? 'Превышен бюджет'
                                : x.sla_status === 'met'
                                  ? 'Цель достигнута'
                                  : 'Недостаточно данных'}
                        </p>{/each}
                </section>{/each}
        {:else if tab === 'Инструменты'}
            <label>
                Операция <select bind:value={tool}>
                    {#each ['http', 'dns', 'tcp', 'ssl', 'headers', 'ping', 'traceroute'] as t}<option
                            value={t}
                        >
                            {t.toUpperCase()}
                        </option>{/each}
                </select>
            </label>
            {#each filtered as s}<section class="card">
                    <h3>{s.name}</h3>
                    <button disabled={busy || !s.enabled} on:click={() => run(s, tool)}>
                        Сравнить все точки
                    </button>
                    {#each s.probes as p}<label>
                            <input
                                type="checkbox"
                                checked={chosen[s.id]?.includes(p)}
                                on:change={(e) =>
                                    (chosen = {
                                        ...chosen,
                                        [s.id]: e.currentTarget.checked
                                            ? [...(chosen[s.id] || []), p]
                                            : (chosen[s.id] || []).filter((v) => v !== p),
                                    })}
                            />{pointName(p)}
                        </label>
                    {/each}
                    <button
                        disabled={busy || !s.enabled || !chosen[s.id]?.length}
                        on:click={() => run(s, tool, chosen[s.id])}
                    >
                        Проверить выбранные
                    </button>
                </section>{/each}
        {:else}
            {#each filtered as s}<section class="card">
                    <h3>{s.name} · {new URL(s.url).hostname}</h3>
                    {#each s.points as p}<p>
                            <b>{pointName(p.probe)}</b>
                            {#each p.last?.hops || [] as h}{tab === 'Домены'
                                    ? (h.ips || []).join(', ')
                                    : h.tls_until
                                      ? stamp(h.tls_until * 1000) +
                                        ' · ' +
                                        Math.floor((h.tls_until * 1000 - Date.now()) / 86400000) +
                                        ' дн. · ' +
                                        h.issuer
                                      : '—'}
                            {:else}Нет данных{/each}
                        </p>{/each}
                </section>{/each}
        {/if}
        {#if total > 50}<button
                disabled={!offset}
                on:click={() => {
                    offset -= 50;
                    runner.trigger();
                }}
            >
                Назад
            </button>
            {offset + 1}–{Math.min(offset + 50, total)} из {total}
            <button
                disabled={offset + 50 >= total}
                on:click={() => {
                    offset += 50;
                    runner.trigger();
                }}
            >
                Далее
            </button>{/if}
    {/if}{:else if !error}<p>Загрузка…</p>{/if}

<style>
    .tools {
        display: flex;
        align-items: end;
        flex-wrap: wrap;
        gap: 8px;
        margin: 16px 0;
    }
    .tools label {
        display: grid;
        gap: 4px;
    }
    .active {
        background: var(--primary); color: var(--on-primary);
    }
    .scroll {
        overflow: auto;
        max-height: 70vh;
    }
    table {
        width: 100%;
        border-collapse: collapse;
        text-align: left;
    }
    td,
    th {
        padding: 9px;
        border-bottom: 1px solid var(--line);
    }
    th {
        position: sticky;
        top: 0;
        background: var(--surface);
    }
    td small {
        display: block;
        overflow-wrap: anywhere;
        color: var(--muted);
    }
    .card {
        margin: 10px 0;
    }
    .bad {
        color: var(--danger);
    }
    .strip {
        display: flex;
        gap: 1px;
        margin: 12px 0;
    }
    .strip button {
        min-height:0;
        border:0;
        flex: 1;
        padding: 0;
        min-width: 0;
        height: 22px;
        border-radius: 1px;
        background: var(--history-unknown);
    }
    .strip .up {
        background: var(--history-ok);
    }
    .strip .down {
        background: var(--history-down);
    }
    .strip .partial,
    .strip .slow {
        background: var(--history-warn);
    }
    .strip .gaps {
        background-image: repeating-linear-gradient(45deg, transparent 0 3px, #ffffff40 3px 4px);
    }
    th small {
        display: block;
        color: var(--muted);
        font-weight: 400;
    }
    summary {
        cursor: pointer;
    }
    :global(select),
    :global(input:not([type='checkbox'])) {
        max-width: 100%;
    }
    @media (max-width: 680px) {
        .site-list {
            overflow: visible;
            max-height: none;
        }
        .site-list table,
        .site-list tbody,
        .site-list td {
            display: block;
        }
        .site-list tr {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            border: 1px solid var(--line);
            border-radius: 12px;
            padding: 8px;
            margin: 10px 0;
            background: var(--surface);
        }
        .site-list td {
            border: 0;
        }
        .site-list td:first-child,
        .site-list td:nth-child(2),
        .site-list td:last-child {
            grid-column: span 2;
        }
        .site-list thead {
            display: none;
        }
        .site-list td[data-label]::before {
            content: attr(data-label);
            display: block;
            font-size: 0.8rem;
            color: var(--muted);
        }
    }
</style>
