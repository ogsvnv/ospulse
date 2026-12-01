<script>
    import { onMount } from 'svelte';
    import { api, labels, stamp } from './sites.js';
    export let id, name;
    let data = null,
        rows = [],
        key = 0,
        error = '',
        busy = false;
    async function load() {
        data = await api(id + '/dependencies/');
        rows = data.items;
    }
    onMount(() => {
        load().catch((e) => (error = e.message));
    });
    function add() {
        const r = data.inventory[key];
        if (!r || rows.some((x) => x.host === r.host && x.kind === r.kind && x.key === r.key)) return;
        rows = [...rows, { ...r, role: r.kind, critical: true }];
    }
    async function save() {
        if (busy) return;
        busy = true;
        try {
            await api(id + '/dependencies/', 'PUT', rows);
            await load();
            error = '';
        } catch (e) {
            error = e.message;
        } finally {
            busy = false;
        }
    }
</script>

<details class="card">
    <summary>Зависимости инфраструктуры</summary>
    {#if error}<p role="alert">{error}</p>{/if}
    {#if data}
        {#if rows.length}<figure aria-label="Схема зависимостей">
                <figcaption>{name}</figcaption>
                <ul>
                    {#each [...new Set(rows.map((r) => r.host))] as h}<li>
                            {rows.find((r) => r.host === h)?.host_name || h}
                            <ul>
                                {#each rows.filter((r) => r.host === h) as r}<li>
                                        {r.label} · {r.role} · {labels[r.state] || 'Нет данных'}
                                    </li>{/each}
                            </ul>
                        </li>{/each}
                </ul>
            </figure>{/if}
        <label>
            Обнаруженный объект <select bind:value={key}>
                {#each data.inventory as o, i}<option value={i}>
                        #{o.host} · {o.kind} · {o.label}
                    </option>{/each}
            </select>
        </label> <button on:click={add}>Добавить связь</button>
        {#each rows as row}<div>
                <a
                    href={'/servers/' +
                        row.host +
                        '/' +
                        (row.kind === 'host' ? '' : '?object=' + encodeURIComponent(row.key))}
                >
                    {row.host_name || row.host} / {row.label}
                </a>
                · {labels[row.state] || 'Нет данных'} · {stamp(row.at)}
                <label>Роль <input bind:value={row.role} /></label>
                <label><input type="checkbox" bind:checked={row.critical} /> Критичная</label>
                <button on:click={() => (rows = rows.filter((r) => r !== row))}>Убрать</button>
                {#each row.problems || [] as p}<p>
                        <a href={'/alerts/?problem=' + p.id}>{p.title} · {stamp(p.since)}</a>
                    </p>{/each}
            </div>{/each}
        <button disabled={busy} on:click={save}>Сохранить зависимости</button>{/if}
</details>

<style>
    summary {
        cursor: pointer;
    }
    div {
        padding: 10px 0;
        border-bottom: 1px solid var(--line);
    }
    label {
        display: inline-block;
        margin: 5px;
    }
    figure {
        border-left: 3px solid var(--line-strong);
        padding: 10px 14px;
        margin: 12px 0;
    }
    figcaption {
        font-weight: bold;
    }
    ul {
        padding-left: 20px;
        margin: 4px;
    }
    li {
        padding: 3px;
    }
</style>
