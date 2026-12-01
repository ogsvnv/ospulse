<script>
    import { onMount } from 'svelte';
    import { labels } from '$lib/sites.js';
    import StatusBadge from '$lib/StatusBadge.svelte';
    import Icon from '$lib/Icon.svelte';
    let rows = [],
        error = '',
        loaded = false;
    onMount(() => {
        let alive = true;
        async function load() {
            try {
                const r = await fetch('/api/sites/public/', { credentials: 'omit', cache: 'no-store' });
                if (!r.ok)
                    throw Error(
                        r.status === 404 ? 'Страница не опубликована.' : 'Не удалось получить статус.',
                    );
                const d = await r.json();
                if (alive) {
                    rows = d.sites;
                    error = '';
                    loaded = true;
                }
            } catch (e) {
                if (alive) {
                    rows = [];
                    error = e.message;
                }
            }
        }
        load();
        const timer = setInterval(load, 30000);
        return () => {
            alive = false;
            clearInterval(timer);
        };
    });
</script>

<svelte:head><title>Статус сервисов</title></svelte:head>
<main>
    <header class="public-heading"><div class="public-brand"><Icon name="activity" size={26}/> OSPulse</div><h1>Статус сервисов</h1><p class="muted">Текущее состояние и история доступности за сутки</p></header>
    {#if error}<p role="alert">{error}</p>{:else if !loaded}<p role="status">Загрузка…</p>{:else if !rows.length}<p class="card">Нет опубликованных сервисов.</p>{:else}
        {#each [...new Set(rows.map((r) => r.group))] as g}<section>
                <h2>{g}</h2>
                {#each rows.filter((r) => r.group === g) as r}<div class="card">
                        <div class="public-row"><strong>{r.name}</strong><StatusBadge state={r.status} label={labels[r.status]}/></div>
                        <div class="strip" aria-label="История за сутки">
                            {#each r.history as s}<span class={s} title={labels[s]}></span>{/each}
                        </div>
                    </div>{/each}
            </section>{/each}{/if}
</main>

<style>
    .public-heading{padding:0 0 18px;border-bottom:1px solid var(--line);margin-bottom:22px}.public-brand{display:flex;align-items:center;gap:8px;font-size:18px;font-weight:700;color:var(--accent);margin-bottom:22px}.public-row{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
    main {
        max-width: 760px;
        margin: 5vh auto;
        padding: 20px;
    }
    .card {
        margin: 12px 0;
    }
    .strip {
        display: flex;
        gap: 1px;
        margin-top: 12px;
    }
    .strip span {
        height: 16px;
        flex: 1;
        background: var(--history-unknown);
    }
    .strip .up {
        background: var(--history-ok);
    }
    .strip .down {
        background: var(--history-down);
    }
    .strip .partial {
        background: var(--history-warn);
    }
</style>
