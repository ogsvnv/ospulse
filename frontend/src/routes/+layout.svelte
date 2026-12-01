<script lang="ts">
  import { onMount } from "svelte";
  import {
    preferences,
    loadPreferences,
    change,
    tabs,
  } from "$lib/interface.js";
  import { tick } from "svelte";
  import pkg from "../../package.json";
  import { page } from "$app/state";
  import { getSession, signOut, redirectToLogin } from "$lib/auth.js";
  let { children } = $props();
  let isLogin = $derived(page.url.pathname.replace(/\/$/, "") === "/login");
  let isPublic = $derived(page.url.pathname.replace(/\/$/, "") === "/status");
  let session = $state<any>(null),
    error = $state(""),
    busy = $state(false);
  let mounted = true;
  let drawer = $state(false),
    toggle: HTMLButtonElement,
    panel: HTMLElement;
  let sitesOpen = $state(true);
  const links = [
    ["/", "Серверы", "▦"],
    ["/sites/", "Сайты", "◎"],
    ["/alerts/", "Проблемы и уведомления", "⚑"],
    ["/api-tokens/", "API Token", "⚿"],
    ["/settings/", "Настройки", "⚙"],
    ["/admin/", "Администрирование", "◇"],
    ["/about/", "О проекте", "ⓘ"],
  ];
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
    if (isLogin || isPublic) return;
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
      error = "";
    } catch (e) {
      if (mounted)
        error =
          e instanceof Error ? e.message : "Сервис авторизации недоступен.";
    }
  }
  onMount(() => {
    verify();
    const timer = setInterval(verify, 10000);
    window.addEventListener("focus", verify);
    return () => {
      mounted = false;
      clearInterval(timer);
      window.removeEventListener("focus", verify);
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
      ☰ Меню
    </button>
    {#if drawer}<button
        class="backdrop"
        aria-label="Закрыть меню"
        onclick={closeDrawer}
      ></button>{/if}
    <aside class:drawer bind:this={panel}>
      <a class="brand" href="/" title="OSPulse">
        ◉ <span>OSPulse <small>v{pkg.version}</small></span>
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
      <nav data-sveltekit-reload>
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
              <b aria-hidden="true">{icon}</b><span>{title}</span>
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
        <span>{session.username}</span><button
          aria-label="Выйти"
          onclick={exit}
          disabled={busy}
        >
          ↪ <span>Выйти</span>
        </button>
      </footer>
    </aside>
    <main>
      {#if error}<p role="alert">
          {error}
        </p>{/if}{#if session.version && session.version !== pkg.version}<p
          role="alert"
        >
          Версии frontend и backend различаются. Обновите оба компонента.
        </p>{/if}{@render children()}
    </main>
  </div>
{:else}
  <div class="gate">
    <h2>◉ OSPulse</h2>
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
  :global(*) {
    box-sizing: border-box;
  }
  :global(body) {
    margin: 0;
    background: #0d1421;
    color: #e3eaf5;
    font:
      15px system-ui,
      sans-serif;
  }
  :global(a) {
    color: inherit;
    text-decoration: none;
  }
  .shell {
    display: grid;
    grid-template-columns: 244px minmax(0, 1fr);
    min-height: 100dvh;
  }
  .shell.collapsed {
    grid-template-columns: 60px minmax(0, 1fr);
  }
  aside {
    position: sticky;
    top: 0;
    height: 100dvh;
    overflow: auto;
    background: #131e30;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  nav a,
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px;
    min-height: 40px;
    border-radius: 6px;
  }
  nav a[aria-current] {
    background: #244367;
  }
  .brand {
    font-size: 20px;
    font-weight: bold;
  }
  .brand small {
    font-size: 12px;
  }
  .sub {
    padding-left: 18px;
  }
  .sub a {
    font-size: 14px;
  }
  .subtoggle {
    width: 100%;
  }
  footer {
    margin-top: auto;
    display: grid;
    gap: 6px;
  }
  main {
    min-width: 0;
    padding: clamp(12px, 2vw, 32px);
    overflow-wrap: anywhere;
  }
  .menu,
  .close,
  .backdrop {
    display: none;
  }
  @media (min-width: 801px) {
    .collapsed aside span,
    .collapsed .sub,
    .collapsed .subtoggle {
      display: none;
    }
  }
  @media (max-width: 800px) {
    .shell,
    .shell.collapsed {
      display: block;
    }
    .menu,
    .close {
      display: block;
      min-height: 44px;
    }
    .desktop {
      display: none;
    }
    aside {
      display: none;
    }
    .drawer {
      display: flex;
      position: fixed;
      inset: 0 auto 0 0;
      width: min(280px, 85vw);
      z-index: 11;
    }
    .backdrop {
      display: block;
      position: fixed;
      inset: 0;
      width: 100%;
      z-index: 10;
      background: #0009;
    }
    .menu {
      margin: 8px;
    }
  }
  :global(.card) {
    background: #152136;
    border: 1px solid #293b53;
    border-radius: 16px;
    padding: 22px;
  }
  :global(.grid) {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
    gap: 18px;
  }
  :global(.muted) {
    color: #9baac0;
  }
  :global(.online) {
    color: #4adea0;
  }
  :global(.offline) {
    color: #f87171;
  }
  :global(progress) {
    width: 100%;
    height: 9px;
    accent-color: #58a6ff;
  }
  :global(button) {
    background: #243951;
    color: white;
    border: 0;
    border-radius: 8px;
    padding: 10px;
    cursor: pointer;
  }
  .gate {
    min-height: 100dvh;
    display: grid;
    place-content: center;
    text-align: center;
    padding: 24px;
  }
</style>
