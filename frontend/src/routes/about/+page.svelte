<script>
    import {onMount} from 'svelte';
    import Icon from '$lib/Icon.svelte';
    import pkg from '../../../package.json';
    import {getSession} from '$lib/auth.js';
    import {parseHistory,referenceParts} from '$lib/release-history.js';
    const releases = parseHistory(__OSPULSE_CHANGELOG__);
    const revision = __OSPULSE_BUILD_REVISION__;
    let backend = null, error = '';
    onMount(async () => {
        try {
            const session = await getSession();
            backend = session.authenticated ? session.version || null : null;
        } catch {
            error = 'Не удалось получить версию backend.';
        }
    });
</script>
<svelte:head><title>О проекте · OSPulse</title></svelte:head>

<h1>О проекте</h1>
<section class="card project">
    <h2><Icon name="activity" size={28}/> OSPulse <span class="badge">v{pkg.version}</span></h2>
    <p>Система централизованного мониторинга серверов и сайтов.</p>
    <dl>
        <dt>Backend</dt><dd>{backend || 'Нет данных'}</dd>
        <dt>Frontend</dt><dd>{pkg.version}</dd>
        <dt>Поставляемая версия агента</dt><dd>{pkg.version}</dd>
        {#if revision}<dt>Commit сборки frontend</dt><dd><code>{revision}</code></dd>{/if}
    </dl>
    <p class="muted">Установленные версии отдельных агентов отображаются в разделе «Серверы».</p>
    {#if error}<p role="alert">{error}</p>{/if}
    {#if backend && backend !== pkg.version}<p role="alert" class="offline">Версии компонентов не совпадают.</p>{/if}
    <div class="links">
        <a href="https://github.com/ogsvnv/ospulse">GitHub</a>
        <a href="https://github.com/ogsvnv/ospulse/blob/main/README.md">Документация</a>
        <a href="https://github.com/ogsvnv/ospulse/releases">Релизы</a>
    </div>
</section>
<h2>История версий</h2>
{#each releases as release (release.version)}
    <details class="card release" open={release.version === pkg.version}>
        <summary><strong>{release.version}</strong>{#if release.heading}<span class="muted">{release.heading}</span>{/if}{#if release.version === pkg.version}<span class="badge">Текущая версия frontend</span>{/if}</summary>
        {#each release.groups as group}
            <h3>{group.title}</h3>
            {#each group.lines as line}
                <p class:bullet={line.bullet}>
                    {#if line.bullet}<span aria-hidden="true">• </span>{/if}
                    {#each referenceParts(line.text) as part}{#if part.href}<a href={part.href}>{part.text}</a>{:else}{part.text}{/if}{/each}
                </p>
            {/each}
        {/each}
    </details>
{:else}
    <p class="muted">История релизов отсутствует.</p>
{/each}
<style>
    .project{border-top:3px solid var(--accent)}
    .project,.release{margin:0 0 14px;min-width:0;overflow-wrap:anywhere}
    .project h2{margin-top:0;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
    dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:10px 16px}
    dt{color:var(--muted)}dd{margin:0;min-width:0}
    .badge{font-size:12px;border-radius:20px;padding:5px 10px;background:var(--accent-bg)}
    .links{display:flex;gap:14px;flex-wrap:wrap}
    .links a,.release a{color:var(--accent);text-decoration:underline}
    summary{cursor:pointer;min-height:44px;padding:8px 0;line-height:1.6}
    summary span{margin-left:10px}
    .release h3{margin:16px 0 8px;font-size:16px}
    .release p{line-height:1.55;margin:6px 0}
    .bullet{padding-left:12px}
    @media(max-width:480px){dl{grid-template-columns:1fr;gap:5px}dd{margin-bottom:10px}.release,.project{padding:14px}}
</style>
