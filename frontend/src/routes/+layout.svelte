<script lang="ts">
  import { onMount } from "svelte";
  import "$lib/design.css";
  import Icon from "$lib/Icon.svelte";
  import {
    preferences,
    loadPreferences,
    change,
    tabs,
  } from "$lib/interface.js";
  import { tick } from "svelte";
  import { versionsMismatch } from "$lib/version.js";
  const version = __OSPULSE_VERSION__;
  import { page } from "$app/state";
  import { getSession, signOut, redirectToLogin } from "$lib/auth.js";
  let { children } = $props();
  let isLogin = $derived(page.url.pathname.replace(/\/$/, "") === "/login");
  let isPublic = $derived(page.url.pathname.replace(/\/$/, "") === "/status");
  let session = $state<any>(null),
    error = $state(""),
    busy = $state(false);
  let mounted = true;
  let checking = false;
  let verifiedAt = $state("");
  let drawer = $state(false),
    toggle: HTMLButtonElement,
    panel: HTMLElement;
  let sitesOpen = $state(true);
  const links = [
    ["/", "Серверы", "servers"],
    ["/dockers/", "Dockers", "docker"],
    ["/logs/", "Logs", "logs"],
    ["/sites/", "Сайты", "sites"],
    ["/alerts/", "Проблемы и уведомления", "alerts"],
    ["/api-tokens/", "API Token", "key"],
    ["/settings/", "Настройки", "settings"],
    ["/admin/", "Администрирование", "admin"],
    ["/about/", "О проекте", "info"],
  ];
  let currentSection = $derived(links.find(([path])=>path === "/" ? page.url.pathname === "/" || page.url.pathname.startsWith("/servers/") : page.url.pathname.startsWith(path))?.[1] || "Рабочая область");
  $effect(() => {
    if (typeof document !== "undefined") document.documentElement.dataset.theme = isLogin || isPublic ? "dark" : $preferences.theme || "dark";
  });
  function closeDrawer() {
    drawer = false;
    toggle?.focus();
  }
  async function openDrawer() {
    drawer = true;
    await tick();
    panel.querySelector<HTMLElement>("button")?.focus();
  }
  function keydown(e: KeyboardEvent) {
    if (!drawer) return;
    if (e.key === "Escape") {
      closeDrawer();
      return;
    }
    if (e.key === "Tab") {
      const nodes = Array.from(
        panel.querySelectorAll<HTMLElement>("a,button"),
      ).filter((n) => n.offsetWidth);
      if (e.shiftKey && document.activeElement === nodes[0]) {
        e.preventDefault();
        nodes.at(-1)?.focus();
      }
      if (!e.shiftKey && document.activeElement === nodes.at(-1)) {
        e.preventDefault();
        nodes[0]?.focus();
      }
    }
  }
  async function collapse() {
    try {
      await change("collapsed", !$preferences.collapsed);
    } catch (e) {
      error = String(e);
    }
  }

  async function verify() {
    if (isLogin || isPublic || checking || document.hidden) return;
    checking = true;
    try {
      const result = await getSession();
      if (!mounted || isLogin || isPublic) return;
      if (!result.authenticated) {
        session = null;
        redirectToLogin();
        return;
      }
      if (session?.username !== result.username) await loadPreferences();
      session = result;
      verifiedAt = new Date().toLocaleTimeString("ru-RU");
      error = "";
    } catch (e) {
      if (mounted)
        error =
          e instanceof Error ? e.message : "Сервис авторизации недоступен.";
    } finally { checking = false; }
  }
  onMount(() => {
    verify();
    const timer = setInterval(verify, 30000);
    const onVisibilityChange = () => {
      if (!document.hidden) verify();
    };
    window.addEventListener("focus", verify);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      mounted = false;
      clearInterval(timer);
      window.removeEventListener("focus", verify);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  });
  async function exit() {
    if (busy) return;
    busy = true;
    error = "";
    try {
      const current = await getSession();
      if (current.authenticated) await signOut(current.csrf_token);
      session = null;
      location.replace("/login/");
    } catch (e) {
      error = e instanceof Error ? e.message : "Не удалось выйти.";
    } finally {
      busy = false;
    }
  }
</script>

<svelte:window onkeydown={keydown} />
{#if isLogin || isPublic}
  {@render children()}
{:else if session?.authenticated}
  <div class="shell" class:collapsed={$preferences.collapsed}>
    <button
      class="menu"
      bind:this={toggle}
      onclick={openDrawer}
      aria-expanded={drawer}
    >
      <Icon name="menu" size={18}/> <span>☰ Меню</span>
    </button>
    {#if drawer}<button
        class="backdrop"
        aria-label="Закрыть меню"
        onclick={closeDrawer}
      ></button>{/if}
    <aside class:drawer bind:this={panel}>
      <a class="brand" href="/" title="OSPulse">
        <span class="brand-mark"><Icon name="activity" size={23}/></span><span class="brand-text">OSPulse <small>v{version}</small></span>
      </a>
      <button
        class="desktop"
        onclick={collapse}
        aria-label={$preferences.collapsed
          ? "Развернуть панель"
          : "Свернуть панель"}
      >
        {$preferences.collapsed ? "»" : "«"}
      </button>
      <button class="close" onclick={closeDrawer}>Закрыть меню</button>
      <nav aria-label="Главное меню" data-sveltekit-reload>
        {#each links as [path, title, icon]}
          {#if path !== "/api-tokens/" || session.can_manage_tokens}
            <a
              href={path}
              aria-label={title}
              {title}
              aria-current={page.url.pathname.replace(/\/$/, "") ===
                path.replace(/\/$/, "") ||
              (path === "/" && page.url.pathname.startsWith("/servers/"))
                ? "page"
                : undefined}
            >
              <Icon name={icon} size={19}/><span>{title}</span>
            </a>
            {#if path === "/sites/" && page.url.pathname.replace(/\/$/, "") === "/sites"}
              <button
                class="subtoggle"
                onclick={() => (sitesOpen = !sitesOpen)}
                aria-expanded={sitesOpen}
              >
                Разделы сайтов {sitesOpen ? "▴" : "▾"}
              </button>
              {#if sitesOpen}<div class="sub">
                  {#each tabs as t}<a
                      href={"/sites/?tab=" + encodeURIComponent(t)}
                      aria-current={(page.url.searchParams.get("tab") ||
                        "Обзор") === t
                        ? "page"
                        : undefined}
                    >
                      {t}
                    </a>{/each}
                </div>{/if}{/if}
          {/if}{/each}
      </nav>
      <footer>
        <div class="account"><Icon name="user" size={18}/><span>{session.username}</span></div><button
          aria-label="Выйти"
          onclick={exit}
          disabled={busy}
        >
          <Icon name="logout" size={18}/> <span>Выйти</span>
        </button>
      </footer>
    </aside>
    <main>
      <header class="workspace-header"><span>OSPulse <span class="slash">/</span> <strong>{currentSection}</strong></span><small title="Время последней проверки авторизованной сессии">{verifiedAt || "—"}</small></header>
      {#if error}<p role="alert">
          {error}
        </p>{/if}{#if versionsMismatch(version, session.version)}<p
          role="alert"
        >
          Версии frontend и backend различаются. Обновите оба компонента.
        </p>{/if}{@render children()}
    </main>
  </div>
{:else}
  <div class="gate">
    <h2><Icon name="activity" size={25}/> OSPulse</h2>
    {#if error}<p role="alert">{error}</p>
      <button onclick={verify}>Повторить</button>{:else}<p
        class="muted"
        role="status"
      >
        Проверка сессии…
      </p>{/if}
  </div>
{/if}

<style>
.shell{display:grid;grid-template-columns:232px minmax(0,1fr);min-height:100dvh}
.shell.collapsed{grid-template-columns:64px minmax(0,1fr)}
aside{position:sticky;top:0;height:100dvh;overflow:auto;background:var(--sidebar);border-right:1px solid var(--line);padding:12px 10px;display:flex;flex-direction:column;gap:8px;min-width:0}
nav{display:grid;gap:3px}
nav a,.brand{display:flex;align-items:center;gap:10px;padding:8px 10px;min-height:38px;border-radius:var(--radius-small);color:var(--muted)}
nav a:hover{background:var(--surface-raised);color:var(--text)}
nav a[aria-current]{background:var(--accent-bg);color:var(--accent);font-weight:600;box-shadow:inset 2px 0 var(--accent)}
.brand{font-size:20px;font-weight:700;color:var(--text);padding:6px 3px 14px;letter-spacing:-.04em}
.brand-mark{width:37px;height:37px;display:grid;place-items:center;flex:none;background:var(--accent-bg);color:var(--accent);border:1px solid var(--line);border-radius:11px}
.brand small{display:block;color:var(--muted);font-size:11px;font-weight:500;letter-spacing:0}
.sub{padding-left:12px;margin:2px 0 6px 16px;border-left:1px solid var(--line)}
.sub a{font-size:12px;min-height:32px;padding:6px 9px}
.subtoggle{width:100%;text-align:left;color:var(--muted);font-size:12px;background:transparent;border:0}
footer{margin-top:auto;display:grid;gap:8px;padding-top:12px;border-top:1px solid var(--line)}
.account,footer button{display:flex;align-items:center;gap:8px;min-width:0;overflow-wrap:anywhere}
.account{padding:5px;color:var(--muted)}
main{min-width:0;padding:16px clamp(12px,2vw,28px) 28px;overflow-wrap:anywhere}
.workspace-header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin:0 0 22px;padding:0 0 12px;border-bottom:1px solid var(--line);color:var(--muted);font-size:12px}
.workspace-header strong{color:var(--text);font-weight:600}.workspace-header small{color:var(--text);font-size:20px;font-weight:750;font-variant-numeric:tabular-nums;letter-spacing:-.03em}.slash{margin:0 5px;color:var(--subtle)}
.menu,.close,.backdrop{display:none}
@media(min-width:801px){.collapsed aside .brand-text,.collapsed aside nav span,.collapsed .sub,.collapsed .subtoggle,.collapsed footer span{display:none}.collapsed nav a{justify-content:center;padding:8px}.collapsed .brand{justify-content:center}}
@media(max-width:800px){.shell,.shell.collapsed{display:block}.menu,.close{display:flex;align-items:center;gap:8px;min-height:44px}.desktop{display:none}aside{display:none}.drawer{display:flex;position:fixed;inset:0 auto 0 0;width:min(280px,85vw);z-index:31;box-shadow:var(--shadow)}.backdrop{display:block;position:fixed;inset:0;width:100%;z-index:30;background:#0009;border:0;border-radius:0}.menu{margin:8px 12px}.workspace-header{margin-bottom:14px}nav a{min-height:44px}}
.gate{min-height:100dvh;display:grid;place-content:center;text-align:center;padding:24px}
</style>
