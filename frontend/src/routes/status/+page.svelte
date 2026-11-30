<script>
    import { onMount } from 'svelte';
    import { labels } from '$lib/sites.js';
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
    <h1>Статус сервисов</h1>
    {#if error}<p>{error}</p>{:else if !loaded}<p>Загрузка…</p>{:else}
        {#each [...new Set(rows.map((r) => r.group))] as g}<section>
                <h2>{g}</h2>
                {#each rows.filter((r) => r.group === g) as r}<div class="card">
                        <strong>{r.name}</strong> · {labels[r.status]}
                        <div class="strip" aria-label="История за сутки">
                            {#each r.history as s}<span class={s} title={labels[s]}></span>{/each}
                        </div>
                    </div>{/each}
            </section>{/each}{/if}
</main>

<style>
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
        background: #536177;
    }
    .strip .up {
        background: #267b61;
    }
    .strip .down {
        background: #c44852;
    }
    .strip .partial {
        background: #c38d31;
    }
</style>
