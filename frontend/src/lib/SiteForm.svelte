<script>
    import { api, labels, codeRanges, probePolicies } from './sites.js';
    export let site, inventory, hosting, saved, cancel;
    let form = site
        ? structuredClone(site)
        : {
              name: '',
              url: 'https://',
              hosting: hosting || null,
              probes: [0],
              enabled: true,
              options: structuredClone(inventory.defaults),
          };
    form.options.probe_rules ??= {};
    form.options.budget_percent ??= 100;
    let codes = form.options.codes.map(([a, b]) => (a === b ? a : a + '-' + b)).join(',');
    let busy = false,
        error = '';
    function originHint(value, point) {
        try {
            const url = new URL(value);
            if (!url.port || ['80','443'].includes(url.port)) return '';
            return point.origins?.includes(url.origin) ? ' · origin разрешён' : ' · origin не разрешён или агент требует обновления';
        } catch { return ''; }
    }
    async function submit() {
        if (busy) return;
        busy = true;
        error = '';
        try {
            form.options.codes = codeRanges(codes);
            form.options.probe_rules = Object.fromEntries(
                Object.entries(form.options.probe_rules).filter(([p]) => form.probes.includes(Number(p))),
            );
            await api(site ? site.id + '/' : '', site ? 'PUT' : 'POST', form);
            saved();
        } catch (e) {
            error = e.message;
        } finally {
            busy = false;
        }
    }
</script>

<form class="card" on:submit|preventDefault={submit}>
    <h2>{site ? 'Редактировать сайт' : 'Добавить сайт'}</h2>
    <div class="fields">
        <label>Название <input required maxlength="128" bind:value={form.name} /></label>
        <small>Для нестандартного порта разрешите точный origin на выбранной точке через OSPULSE_WEBSITE_ORIGINS.</small>
        <label>URL <input required type="url" bind:value={form.url} /></label>
        <label>
            Сервер размещения <select bind:value={form.hosting}>
                <option value={null}>
                    Без привязки
                </option>{#each inventory.points.filter((p) => p.id) as p}<option value={p.id}>
                        {p.name}
                    </option>{/each}
            </select>
        </label>
        <label>
            Интервал, с <select bind:value={form.options.interval}>
                {#each [30, 60, 120, 300] as n}<option value={n}>{n}</option>{/each}
            </select>
        </label>
        <label>
            Таймаут, с <input type="number" min="1" max="25" bind:value={form.options.timeout} required />
        </label>
        <label>Ожидаемые HTTP-коды <input bind:value={codes} required /></label>
        <label>Редиректы <input type="number" min="0" max="4" bind:value={form.options.redirects} /></label>
        <label>Искать текст <input maxlength="256" bind:value={form.options.text} /></label>
        <label>Порог задержки, мс <input type="number" min="1" bind:value={form.options.slow_ms} /></label>
        <label>
            Ошибок до открытия инцидента <input
                type="number"
                min="1"
                max="20"
                bind:value={form.options.failures}
            />
        </label>
        <label>
            TLS предупреждение, дней <input type="number" min="1" bind:value={form.options.tls_warning} />
        </label>
        <label>
            TLS критический, дней <input type="number" min="0" bind:value={form.options.tls_critical} />
        </label>
        <label>
            Порог уведомления, % бюджета <input
                type="number"
                min="1"
                max="100"
                bind:value={form.options.budget_percent}
            />
        </label>
        <label>
            Целевой SLA, % <input
                type="number"
                min="0.001"
                max="100"
                step="any"
                bind:value={form.options.sla}
            />
        </label>
    </div>
    <fieldset>
        <legend>Проверять с</legend>
        <p>Публичные точки принимают назначенные здесь сайты. Точки с локальным списком проверяют только разрешённые на узле домены.</p>
        <button
            type="button"
            on:click={() =>
                (form.probes = [
                    ...new Set([
                        ...form.probes,
                        ...inventory.points.filter((p) => p.capability === 'enabled').map((p) => p.id),
                    ]),
                ])}
        >
            Выбрать доступные
        </button>
        <button type="button" on:click={() => (form.probes = [])}>Снять выбор</button>
        {#each inventory.points as p}<label>
                <input
                    type="checkbox"
                    value={p.id}
                    bind:group={form.probes}
                    disabled={p.capability !== 'enabled' && !site?.probes.includes(p.id)}
                />
                {p.name} · {labels[p.capability]}{p.policy ? ` · ${probePolicies[p.policy]}` : ''}{originHint(form.url,p)}
            </label>{/each}
    </fieldset>
    <details>
        <summary>Пороги отдельных точек</summary>
        {#each form.probes as id}<p>
                {inventory.points.find((p) => p.id === id)?.name || id}
                {#if form.options.probe_rules[id]}<label>
                        Ошибок <input
                            type="number"
                            min="1"
                            max="20"
                            bind:value={form.options.probe_rules[id].failures}
                        />
                    </label>
                    <label>
                        Медленный ответ, мс <input
                            type="number"
                            min="1"
                            bind:value={form.options.probe_rules[id].slow_ms}
                        />
                    </label>
                    <button
                        type="button"
                        on:click={() =>
                            (form.options.probe_rules = Object.fromEntries(
                                Object.entries(form.options.probe_rules).filter(([p]) => p !== String(id)),
                            ))}
                    >
                        Сбросить
                    </button>
                {:else}<button
                        type="button"
                        on:click={() =>
                            (form.options.probe_rules = {
                                ...form.options.probe_rules,
                                [id]: { failures: form.options.failures, slow_ms: form.options.slow_ms },
                            })}
                    >
                        Задать пороги
                    </button>{/if}
            </p>{/each}
    </details>
    <label><input type="checkbox" bind:checked={form.enabled} /> Мониторинг включён</label>
    {#if error}<p role="alert">{error}</p>{/if}
    <button disabled={busy || !form.probes.length}>Сохранить</button>
    <button type="button" on:click={cancel}>Отмена</button>
</form>

<style>
    .fields {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr));
        gap: 12px;
    }
    .fields label {
        display: grid;
        gap: 4px;
    }
    fieldset {
        margin: 18px 0;
        border: 1px solid var(--line-strong);
    }
    fieldset label {
        display: block;
        margin: 7px 0;
    }
    form > label {
        display: block;
        margin: 12px 0;
    }
</style>
