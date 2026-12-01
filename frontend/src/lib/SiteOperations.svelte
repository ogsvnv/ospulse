<script>
    import SiteOverview from './SiteOverview.svelte';
    import { onMount } from 'svelte';
    import { api, labels, stamp, duration } from './sites.js';
    export let tab, sites, inventory, openLog;
    let totals = { statuses: [], tls: [], sla: [] },
        catalog = sites;
    let data = null,
        error = '',
        busy = false,
        site = sites[0]?.id,
        start = '',
        zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    let minutes = 60,
        reason = '',
        repeat = 'once',
        exclude = false,
        points = [],
        items = [],
        pub = [],
        cfg = null,
        siteChoice = site,
        publicName = '',
        group = 'Сервисы';
    async function read() {
        if (['Обзор', 'Периоды обслуживания', 'Status Page', 'Настройки'].includes(tab)) {
            totals = await api('overview/');
            catalog = totals.sites;
            if (siteChoice == null || !catalog.some(s => s.id === siteChoice)) siteChoice = catalog[0]?.id;
        }
        if (tab === 'Периоды обслуживания') items = await api('windows/');
        if (tab === 'Инциденты' || tab === 'Обзор') items = await api('incidents/');
        if (tab === 'Настройки' || tab === 'Status Page') {
            cfg = await api('settings/');
            pub = cfg.public_sites;
        }
        data = true;
    }
    onMount(() => {
        const refresh = () => read().catch((e) => (error = e.message));
        refresh();
        if (tab === 'Обзор' || tab === 'Инциденты') {
            const timer = setInterval(refresh, 15000);
            return () => clearInterval(timer);
        }
    });
    async function act(fn) {
        if (busy) return;
        busy = true;
        try {
            await fn();
            error = '';
            await read();
        } catch (e) {
            error = e.message;
        } finally {
            busy = false;
        }
    }
    function save() {
        act(() => api('settings/', 'PUT', { ...cfg, public_sites: pub }));
    }
    function addWindow() {
        act(() =>
            api('windows/', 'POST', {
                site,
                probes: points,
                start: new Date(start).toISOString(),
                zone,
                minutes,
                reason,
                repeat,
                exclude_sla: exclude,
            }),
        );
    }
    async function ack(p) {
        const { getSession } = await import('./auth.js');
        const r = await fetch('/api/alerts/problems/' + p.id + '/acknowledge/', {
            method: 'POST',
            headers: { 'X-CSRFToken': (await getSession()).csrf_token },
        });
        if (!r.ok) throw Error('Для подтверждения нужны права администратора');
    }
</script>

{#snippet publication()}
        <section class="card setting" id="publication">
            <h2>Status Page</h2>
            <div class="fields">
                <label>
                    Сайт <select bind:value={siteChoice}>
                        {#each catalog as s}<option value={s.id}>{s.name}</option>{/each}
                    </select>
                </label>
                <label>Публичное название <input bind:value={publicName} maxlength="100" /></label><label>
                    Группа <input bind:value={group} maxlength="80" />
                </label>
            </div>
            <button
                disabled={busy || siteChoice == null || !publicName.trim() || !group.trim() || pub.some((r) => r.site === siteChoice)}
                on:click={() => {
                    pub = [...pub, { site: siteChoice, label: publicName.trim(), group: group.trim() }];
                    publicName = '';
                }}
            >
                Добавить на страницу
            </button>
            {#each pub as row}<p>
                    {row.group} / {row.label}
                    <button on:click={() => (pub = pub.filter((r) => r !== row))}>Скрыть</button>
                </p>{/each}
            <label>
                <input type="checkbox" bind:checked={cfg.publication} /> Опубликовать выбранные названия и статусы
            </label> <button disabled={busy} on:click={save}>{tab === 'Настройки' ? 'Сохранить настройки сайтов' : 'Сохранить'}</button>
            <a href="/status/">Открыть страницу</a>
        </section>
{/snippet}
{#snippet monitoringSettings()}
        <section class="card setting" id="site-monitoring">
            <h2>Мониторинг сайтов</h2>
            <div class="fields">
                <label>
                    Хранение журнала, суток <input
                        type="number"
                        min="1"
                        max="365"
                        bind:value={cfg.retention}
                    />
                </label>
                <label>
                    Окно корреляции, с <input
                        type="number"
                        min="1"
                        max="1800"
                        bind:value={cfg.correlation_seconds}
                    />
                </label>
                <label>
                    Минимум событий <input type="number" min="2" max="20" bind:value={cfg.minimum_events} />
                </label>
            </div>
            <button disabled={busy} on:click={save}>Сохранить настройки сайтов</button>
            <p>
                Интервалы 30, 60, 120 и 300 с. Таймаут до 25 с. До 4 редиректов. HTTP(S) на публичных адресах,
                порты 80/443 или явно разрешённый origin.
            </p>
        </section>
{/snippet}

{#if error}<p role="alert">{error}</p>{/if}
{#if data}
    {#if tab === 'Обзор'}
        <div class="overview-frame"><SiteOverview {inventory} {openLog}/>
        <div class="grid">
            <section class="card">
                <h3>Активные инциденты</h3>
                {#each items.filter((i) => i.state === 'active' && !i.parent_id).slice(0, 8) as i}<p>
                        {i.title} · {i.site__name || i.evidence.sites?.join(', ')}
                        <button on:click={() => openLog({ cycle: i.evidence.cycle })}>Журнал</button>
                    </p>{:else}Открытых инцидентов нет{/each}
            </section>
            <section class="card">
                <h3>Бюджет SLA исчерпан</h3>
                {#each totals.sla as name}<p>{name}</p>{:else}Нет зарегистрированных нарушений{/each}
            </section>
            <section class="card">
                <h3>Скоро истекает TLS</h3>
                {#each totals.tls as name}<p>{name}</p>{:else}Нет предупреждений{/each}
            </section>
        </div>
        </div>
    {:else if tab === 'Инциденты'}
        {#each items as i}<details class="card">
                <summary>
                    #{i.id} · {i.title} · {i.site__name || i.evidence.sites?.join(', ')} · {i.state} · {i.severity}
                </summary>
                <p>
                    {stamp(i.since)} · {duration(
                        ((i.resolved_at ? Date.parse(i.resolved_at) : Date.now()) - Date.parse(i.since)) /
                            1000,
                    )} · {i.parent_id ? 'Общий инцидент #' + i.parent_id : ''}
                </p>
                {#if i.evidence.members}<p>Связанные события {i.evidence.members.join(', ')}</p>{/if}
                {#each i.evidence.points || [] as p}<p>
                        {p.source} · {p.error || 'OK'} · HTTP {p.http ?? '—'} · {p.ms ?? '—'} мс
                    </p>{/each}
                {#each i.evidence.dependencies || [] as d}<p>
                        Возможная причина · {d.label} · <a href={'/servers/' + d.host + '/'}>Узел</a>
                    </p>{/each}
                <button on:click={() => openLog({ cycle: i.evidence.cycle })}>Журнал цикла</button>
                {#if i.state === 'active' && !i.acknowledged_at}<button
                        disabled={busy}
                        on:click={() => act(() => ack(i))}
                    >
                        Подтвердить
                    </button>{/if}
            </details>
        {:else}<p>Инцидентов нет.</p>{/each}
    {:else if tab === 'Периоды обслуживания'}
        <form class="card" on:submit|preventDefault={addWindow}>
            <div class="fields">
                <label>
                    Сайт <select required bind:value={site} on:change={() => (points = [])}>
                        {#each catalog as s}<option value={s.id}>{s.name}</option>{/each}
                    </select>
                </label>
                <label>
                    Начало по времени браузера <input type="datetime-local" bind:value={start} required />
                </label>
                <label>Часовой пояс повторений <input bind:value={zone} required /></label>
                <label>Минут <input type="number" min="1" max="10080" bind:value={minutes} required /></label>
                <label>
                    Повторять <select bind:value={repeat}>
                        <option value="once">Однократно</option><option value="daily">
                            Ежедневно
                        </option><option value="weekly">Еженедельно</option>
                    </select>
                </label>
                <label>Причина <input bind:value={reason} maxlength="180" required /></label>
            </div>
            <fieldset>
                <legend>
                    Точки (пусто — весь сайт)
                </legend>{#each catalog.find((s) => s.id === site)?.probes || [] as p}<label>
                        <input type="checkbox" value={p} bind:group={points} />{inventory.points.find(
                            (x) => x.id === p,
                        )?.name || p}
                    </label>
                {/each}
            </fieldset>
            <label><input type="checkbox" bind:checked={exclude} /> Исключить из SLA</label>
            <button disabled={busy}>Добавить окно</button>
        </form>
        {#each items as w}<p>
                {w.site__name} · {stamp(w.start)} · {w.zone} · {w.minutes} мин · {w.repeat} · {w.reason}
                {#if w.stopped}
                    · Отключено{:else}<button
                        disabled={busy}
                        on:click={() => act(() => api('windows/' + w.id + '/stop/', 'POST', {}))}
                    >
                        Отключить
                    </button>{/if}
            </p>{/each}
    {:else if tab === 'Status Page'}
        {@render publication()}
    {:else if tab === 'Настройки'}
        {@render monitoringSettings()}
        {@render publication()}
    {/if}
{/if}

<style>
    .card {
        margin: 12px 0;
    }
    .setting .fields { display:grid; gap:8px; }
    .setting .fields label { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px; }
    .setting input,.setting select {min-width:0;max-width:100%;}
    .setting input[type=number]{width:90px;}
    .setting p{font-size:13px;}
    .setting a{color:var(--accent);text-decoration:underline;}
    @media(max-width:800px){.setting button,.setting input:not([type=checkbox]),.setting select{min-height:44px}}
    .fields {
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        margin: 12px 0;
    }
    .fields label {
        display: grid;
        gap: 4px;
    }
    fieldset {
        margin: 12px 0;
    }
    summary {
        cursor: pointer;
    }
</style>
