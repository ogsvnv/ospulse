<script>
  import { onMount, tick } from "svelte";
  import { goto } from "$app/navigation";
  import { getSession } from "$lib/auth.js";
  import { intervals, readInterval, setIntervalPreference } from "$lib/monitoring.js";
  import InterfaceControls from "$lib/InterfaceControls.svelte";
  import SiteOperations from "$lib/SiteOperations.svelte";
  import AlertSettings from "$lib/AlertSettings.svelte";
  import { preferences, change, requestOverviewFullscreen, cancelOverviewFullscreen } from "$lib/interface.js";
  let seconds = 5, admin = false, loading = true, error = "", starting = false;
  let themeBusy = false;
  async function setTheme(value) {
    themeBusy = true;
    try { await change("theme", value); error = ""; }
    catch (e) { error = e.message; }
    finally { themeBusy = false; }
  }
  onMount(async () => {
    seconds = readInterval();
    try {
      admin = (await getSession()).can_manage_tokens;
    } catch (e) { error = e.message; }
    finally { loading = false; }
    await tick();
    const anchors = ["general", "site-interface", "site-monitoring", "publication", "alert-rules", "telegram"];
    const hash = location.hash.slice(1);
    const target = anchors.includes(hash) ? hash : new URLSearchParams(location.search).has("sites") ? "site-interface" : "";
    if (target) {
      const section = document.getElementById(target);
      section?.scrollIntoView();
      section?.querySelector("summary")?.focus({preventScroll:true});
    }
  });
  async function fullscreen() {
    if (starting) return;
    starting = true;
    try {
      await requestOverviewFullscreen();
      await goto("/sites/");
    } catch (e) {
      await cancelOverviewFullscreen();
      error = e.message || "Не удалось открыть обзор";
    } finally { starting = false; }
  }
</script>

<svelte:head><title>Настройки · OSPulse</title></svelte:head>
<h1>Настройки</h1>
{#if error}<p role="alert">{error}</p>{/if}
<div class="settings-grid">
  <section class="card setting" id="general">
    <h2>Общие настройки</h2>
    <label class="row">
      <span>Обновление</span>
      <select bind:value={seconds} on:change={() => setIntervalPreference(seconds)}>
        {#each intervals as n}<option value={n}>{n} сек.</option>{/each}
      </select>
    </label>
    <InterfaceControls general />
  </section>
  <section class="card setting" id="appearance">
    <h2>Внешний вид</h2>
    <label class="row"><span>Тема оформления</span><select aria-label="Тема оформления" disabled={themeBusy} value={$preferences.theme} on:change={(e)=>setTheme(e.currentTarget.value)}>
      <option value="dark">Тёмная</option><option value="light">Светлая</option><option value="system">Системная</option>
    </select></label>
    <p class="muted description">Выбор сохраняется в вашем профиле.</p>
  </section>
  <section class="card setting" id="site-interface">
    <h2>Интерфейс обзора сайтов</h2>
    <InterfaceControls />
    <p class="muted description">Выбранный вид применяется в обзоре сайтов и сохраняется в профиле.</p>
    <button disabled={starting} on:click={fullscreen}>Полный экран</button>
    <small class="muted hint">Открыть обзор сайтов во весь экран.</small>
  </section>
  {#if loading}<p role="status">Загрузка настроек…</p>
  {:else if admin}
    <SiteOperations tab="Настройки" sites={[]} inventory={{ points: [] }} openLog={() => {}} />
    <AlertSettings />
  {/if}
  <section class="card setting" id="problems">
    <h2>Проблемы и уведомления</h2>
    <p><a href="/alerts/">Открыть проблемы →</a></p>
    {#if admin}<p><a href="/alerts/?tab=history">История доставки →</a></p>{/if}
  </section>
</div>

<style>
  h1{margin:0 0 16px}
  .settings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:12px;align-items:start}
  .settings-grid :global(.setting){min-width:0;margin:0;padding:14px;overflow-wrap:anywhere;scroll-margin-top:12px}
  .settings-grid :global(.setting h2){font-size:17px;margin:0 0 12px}
  .settings-grid :global(.setting input:not([type=checkbox])),.settings-grid :global(.setting select){min-width:0;max-width:100%;background:var(--field);color:var(--text);border:1px solid var(--line-strong);border-radius:6px;padding:7px}
  .settings-grid :global(.wide-setting){grid-column:1/-1}
  .row{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:36px;flex-wrap:wrap}
  .description,.hint{font-size:13px;line-height:1.45}
  .hint{display:block;margin-top:8px}
  .setting a{color:var(--accent);text-decoration:underline}
  @media(min-width:1450px){.settings-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
  @media(max-width:800px){.settings-grid{grid-template-columns:1fr}.row,.row select,button{min-height:44px}}
</style>
