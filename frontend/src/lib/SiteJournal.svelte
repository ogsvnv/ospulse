<script>
    import { onMount } from 'svelte';
    import { poll } from './monitoring.js';
    import { api, stamp, reasons } from './sites.js';
    export let inventory,
        initial = {};
    let filters = {
        site: '',
        probe: '',
        host: '',
        cycle: '',
        kind: '',
        reason: '',
        start: '',
        end: '',
        state: '',
        outcome: '',
        q: '',
        ...initial,
    };
    let errors = false,
        offset = 0,
        items = [],
        total = 0,
        error = '',
        runner;
    function params() {
        const p = new URLSearchParams();
        for (const [k, v] of Object.entries(filters))
            if (v != null && v !== '')
                p.set(k, ['start', 'end'].includes(k) ? new Date(v).toISOString() : String(v));
        if (errors) p.set('errors', '1');
        return p;
    }
    async function load() {
        const q = params().toString(),
            i = offset;
        try {
            const r = await api('log/?' + q + '&offset=' + i);
            if (q === params().toString() && i === offset) {
                items = r.items;
                total = r.total;
                error = '';
            }
        } catch (e) {
            error = e.message;
        }
    }
    function refresh() {
        offset = 0;
        runner?.trigger();
    }
    onMount(() => {
        runner = poll(load);
        return runner.stop;
    });
</script>

<div class="filters">
    <label>Поиск <input bind:value={filters.q} on:input={refresh} /></label>
    <label>Сайт № <input type="number" min="1" bind:value={filters.site} on:input={refresh} /></label>
    {#each [['host', 'Размещение'], ['probe', 'Точка']] as [k, title]}
        <label>
            {title}
            <select bind:value={filters[k]} on:change={refresh}>
                <option value="">
                    Все
                </option>{#each inventory.points.filter((p) => k === 'probe' || p.id) as p}<option
                        value={String(p.id)}
                    >
                        {p.name}
                    </option>{/each}
            </select>
        </label>{/each}
    <label>Цикл <input bind:value={filters.cycle} on:change={refresh} /></label>
    <label>
        Запуск <select bind:value={filters.kind} on:change={refresh}>
            <option value="">Все</option><option value="manual">Ручной</option><option value="scheduled">
                Плановый
            </option>
        </select>
    </label>
    <label>
        Причина <select bind:value={filters.reason} on:change={refresh}>
            <option value="">Все</option>{#each Object.entries(reasons) as [v, n]}<option value={v}>
                    {n}
                </option>{/each}
        </select>
    </label>
    <label>
        Результат <select bind:value={filters.outcome} on:change={refresh}>
            <option value="">Все</option><option value="up">Успех</option><option value="down">
                Ошибка проверки
            </option><option value="unknown">Нет данных</option>
        </select>
    </label>
    <label>
        Состояние задания <select bind:value={filters.state} on:change={refresh}>
            <option value="">Все</option><option value="done">Завершено</option><option value="queued">
                Ожидает
            </option><option value="leased">В работе</option>
        </select>
    </label>
    <label>С <input type="datetime-local" bind:value={filters.start} on:change={refresh} /></label><label>
        По <input type="datetime-local" bind:value={filters.end} on:change={refresh} />
    </label>
    <label><input type="checkbox" bind:checked={errors} on:change={refresh} /> Только ошибки</label>
    <a href={'/api/sites/log/?format_csv=1&' + params()}>Скачать CSV</a>
</div>
{#if error}<p role="alert">{error}</p>{/if}
{#each items as j}
    <details>
        <summary>
            {stamp(j.scheduled)} · {j.name} · <strong>{j.source}</strong> · {j.state === 'done'
                ? reasons[j.error] || 'Успех'
                : j.state === 'leased'
                  ? 'В работе'
                  : 'Ожидает'} · HTTP {j.http ?? '—'} · {j.ms ?? '—'} мс
        </summary>
        <p>{j.origin} · Размещение {j.hosting || '—'} · {j.version || '—'} · {j.kind} / {j.tool}</p>
        <p>
            Цикл <button
                on:click={() => {
                    filters.cycle = j.cycle;
                    refresh();
                }}
            >
                {j.cycle}
            </button>
            · Задание {j.id}
        </p>
        <p>
            Выдано {stamp(j.started)} · На точке {stamp(j.actual_start * 1000)} – {stamp(j.actual_end * 1000)} ·
            Получено {stamp(j.received)}
        </p>
        {#each j.hops ?? [] as h}<h4>{h.origin} · {h.peer || '—'}</h4>
            <table>
                <tbody>
                    {#each ['dns', 'tcp', 'tls', 'ttfb', 'read'] as phase}<tr>
                            <th>{phase.toUpperCase()}</th><td>{h.phases[phase] ?? '—'} мс</td><td>
                                {#if h.phases[phase] != null}<meter
                                        min="0"
                                        max={Math.max(1, j.ms || 1)}
                                        value={h.phases[phase]}
                                    ></meter>{/if}
                            </td>
                        </tr>{/each}
                </tbody>
            </table>
            <p>
                DNS {h.ips?.join(', ') || '—'}
                {h.canonical ? ' · ' + h.canonical : ''} · TLS {h.tls_until ? stamp(h.tls_until * 1000) : '—'}
                {h.issuer || ''} · HTTP {h.http ?? '—'}
            </p>
            {#if h.matched != null}<p>Текст {h.matched ? 'найден' : 'отсутствует'}</p>{/if}
            {#if h.headers}<p>
                    Заголовки {Object.entries(h.headers)
                        .map(([k, v]) => k + ' ' + v)
                        .join(', ')}
                </p>{/if}{#if h.route}<p>Публичные узлы {h.route.join(', ')}</p>{/if}
        {/each}
    </details>
{:else}<p class="muted">Записей нет.</p>{/each}
<p>
    <button
        disabled={!offset}
        on:click={() => {
            offset -= 50;
            runner.trigger();
        }}
    >
        Назад
    </button>
    {total ? offset + 1 : 0}–{Math.min(offset + 50, total)} из {total}
    <button
        disabled={offset + 50 >= total}
        on:click={() => {
            offset += 50;
            runner.trigger();
        }}
    >
        Далее
    </button>
</p>

<style>
    .filters {
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        align-items: end;
    }
    .filters label {
        display: grid;
        gap: 4px;
    }
    details {
        padding: 12px 0;
        border-bottom: 1px solid var(--line);
        overflow-wrap: anywhere;
    }
    summary {
        cursor: pointer;
    }
    th {
        text-align: left;
    }
    td,
    th {
        padding: 3px 8px;
    }
</style>
