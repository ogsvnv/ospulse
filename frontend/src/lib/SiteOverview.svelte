<script>
  import { onMount, tick } from "svelte";
  import StatusBadge from "./StatusBadge.svelte";
  import { api, labels, percent, stamp, reasons, duration } from "./sites.js";
  import { poll } from "./monitoring.js";
  import { preferences, takeOverviewFullscreen } from "./interface.js";
  export let inventory, openLog;
  let sites = [],
    loaded = false,
    error = "",
    wide = false,
    container, exitButton;
  let native = false;
  async function leaveFullscreen() {
    wide = false;
    container?.parentElement?.classList.remove("wide");
    if (native && document.fullscreenElement === document.documentElement) {
      native = false;
      try { await document.exitFullscreen(); } catch {}
    }
  }
  onMount(() => {
    let active = true;
    const runner = poll(async () => {
      try {
        const rows = [];
        let cursor = 0;
        do {
          const batch = await api("dashboard/?after=" + cursor);
          if (!active) return;
          rows.push(...batch.items);
          cursor = batch.next;
        } while (cursor !== null);
        sites = rows;
        loaded = true;
        error = "";
      } catch (e) {
        if (active) error = e.message;
      }
    });
    const requested = takeOverviewFullscreen();
    if (requested) {
      native = requested.native && document.fullscreenElement === document.documentElement;
      wide = true;
      container.parentElement.classList.add("wide");
      tick().then(() => exitButton?.focus());
    }
    const sync = () => {
      if (native && !document.fullscreenElement) {
        native = false;
        wide = false;
        container?.parentElement?.classList.remove("wide");
      }
    };
    const escape = (event) => {
      if (wide && event.key === "Escape") void leaveFullscreen();
    };
    document.addEventListener("fullscreenchange", sync);
    document.addEventListener("keydown", escape);
    return () => {
      active = false;
      runner.stop();
      document.removeEventListener("fullscreenchange", sync);
      document.removeEventListener("keydown", escape);
      void leaveFullscreen();
    };
  });
  const problem = (s) =>
    ["down", "partial", "incomplete_down"].includes(s.status);
  $: ordered = [...sites].sort(
    (a, b) =>
      ($preferences.problems_first
        ? Number(problem(b)) - Number(problem(a))
        : 0) ||
      a.name.localeCompare(b.name, "ru") ||
      a.id - b.id,
  );
  $: groups = [...new Set(ordered.map((s) => s.hosting))];
  $: measurements = sites
    .flatMap((s) => s.points)
    .filter((p) => p.fresh && !p.error && p.ms != null);
  function activity(p, rows) {
    const assigned = rows.filter(
      (s) => s.enabled && s.points.some((x) => x.probe === p.id),
    );
    const observations = assigned.map((s) =>
      s.points.find((x) => x.probe === p.id),
    );
    const latest = observations
      .map((x) => x.at)
      .filter(Boolean)
      .sort()
      .at(-1);
    let state = p.capability;
    if (state === "enabled")
      state = !assigned.length
        ? "idle"
        : p.worker === "offline"
          ? "offline"
          : p.worker !== "waiting" && observations.some((x) => x.fresh)
            ? "working"
            : latest
              ? "late"
              : "waiting";
    return { state, latest, count: assigned.length };
  }
  const states = {
    late: "Результат устарел",
    idle: "Нет назначений",
    ...labels,
    working: "Выполняет проверки",
    waiting: "Ожидание результата",
  };
  $: known = sites.filter((s) =>
    ["up", "down", "partial", "slow"].includes(s.status),
  );
  $: available = known.filter((s) => ["up", "slow"].includes(s.status)).length;
  const detail = (s) => "/sites/?site=" + s.id;
  const count = (s, states) =>
    s.points.filter((p) => states.includes(p.status)).length;
</script>

<div bind:this={container} data-overview-mode={$preferences.view} class:compact={$preferences.compact}>
  {#if wide}
    <div class="controls">
      <button bind:this={exitButton} on:click={leaveFullscreen}>Выйти из полного экрана</button>
      {#if !native}<small>Полноэкранный обзор внутри страницы</small>{/if}
    </div>
  {/if}
  {#if error}<p role="alert">{error}</p>{/if}
  {#if loaded}
    <div class="site-kpis" aria-label="Состояние сайтов">
      <div><small>Всего сайтов</small><strong>{sites.length}</strong></div>
      {#each ["up","partial","down","slow","unknown","waiting","disabled","incomplete_up","incomplete_down"] as status}
        {#if ["up","partial","down"].includes(status)||sites.some(s=>s.status===status)}
          <div><StatusBadge state={status} label={labels[status]}/><strong>{sites.filter(s=>s.status===status).length}</strong></div>
        {/if}
      {/each}
    </div>
    <h2>Точки проверки</h2>
    <div class="points">
      {#each inventory.points as p (p.id)}{@const a = activity(p, sites)}
        <button on:click={() => openLog({ probe: p.id })}>
          <strong>{p.name}</strong><StatusBadge state={a.state} label={states[a.state]}/><small>
            {states[a.state]} · сайтов {a.count}
          </small><small>{stamp(a.latest)}</small>
        </button>{/each}
    </div>
    {#if $preferences.view === "noc"}
      <h2>Центр мониторинга</h2>
      <p>
        Полностью доступны {known.length
          ? percent((100 * available) / known.length)
          : "Нет данных"} · {available} из {known.length} сайтов с подтверждённым
        состоянием
      </p>
      <p>
        Работающих точек {inventory.points.filter(
          (p) => activity(p, sites).state === "working",
        ).length} · Средний отклик {measurements.length
          ? (
              measurements.reduce((n, p) => n + p.ms, 0) / measurements.length
            ).toFixed(0) + " мс"
          : "Нет данных"} ({measurements.length} последних успешных измерений по парам
        сайт–точка)
      </p>
      <h3>Проблемные сайты</h3>
      {#each ordered.filter(problem) as s}<article>
          <strong>{s.name}</strong> · {labels[s.status]} · {s.host ||
            "Без привязки"} · {duration(
            s.since ? (Date.now() - Date.parse(s.since)) / 1000 : null,
          )}
          {#each s.points.filter((p) => p.status === "down") as p}<small>
              {inventory.points.find((x) => x.id === p.probe)?.name} · {reasons[
                p.error
              ] || "Ошибка проверки"}
            </small>{/each}<a href={detail(s)}>Диагностика →</a>
        </article>{:else}<p>Проблемных сайтов нет</p>{/each}
    {/if}
    {#snippet row(s)}
      <article class:bad={problem(s)} class:good={s.status === "up"}>
        <div class="site-head"><a href={detail(s)}><strong>{s.name}</strong></a><StatusBadge state={s.status} label={labels[s.status]}/>{#if s.maintenance}<StatusBadge state="maintenance"/>{/if}</div>
        <small>{s.address} · {s.host || "Без привязки"}</small>
        <small>
          Точки ↑{count(s, ["up", "slow"])} ↓{count(s, ["down"])} ?{s.points
            .length - count(s, ["up", "slow", "down"])}
        </small>
        {#each ["24h", "30d"] as w}<small>
            Uptime {w === "24h" ? "24 ч" : "30 дн."}
            {percent(s.windows[w].uptime)} · покрытие {percent(
              s.windows[w].coverage,
            )}
          </small>{/each}
        <small>
          Последняя проверка {stamp(
            s.points
              .map((p) => p.at)
              .filter(Boolean)
              .sort()
              .at(-1),
          )}
        </small>
        {#each s.points as p}<details>
            <summary>
              {inventory.points.find((x) => x.id === p.probe)?.name ||
                "#" + p.probe} · HTTP {p.http ?? "—"} · {p.ms ?? "—"} мс
            </summary>{labels[p.status]} · {reasons[p.error] || ""} · TLS {stamp(
              p.tls ? p.tls * 1000 : null,
            )}
          </details>{/each}
        <div class="strip" aria-label="История за сутки">
          {#each s.history as b}<button
              class:ok={b.uptime === 100 &&
                b.coverage >= 99.99 &&
                !b.partial &&
                !b.slow}
              class:mix={b.coverage > 0}
              class:fail={b.downtime > 0}
              aria-label={"Журнал " +
                stamp(b.start) +
                " · " +
                percent(b.uptime)}
              title={stamp(b.start) + " · " + percent(b.uptime)}
              on:click={() =>
                openLog({ site: s.id, start: b.start, end: b.end })}
            ></button>{/each}
        </div>
        {#if $preferences.view === "cards"}<details>
            <summary>
              Отклик за час
              {#if s.latency.length}<svg
                  viewBox="0 0 120 22"
                  width="120"
                  height="22"
                  aria-label="Средний отклик по пятиминутным интервалам"
                >
                  {#each s.latency as sample}<circle
                      cx={Math.max(
                        2,
                        118 - (Date.now() / 1000 - sample.time) / 30,
                      )}
                      cy={20 -
                        (18 * sample.ms) /
                          Math.max(1, ...s.latency.map((x) => x.ms))}
                      r="2"
                      fill="#70bbfc"
                    />{/each}
                </svg>{/if}
            </summary>{#each s.latency as sample}<small>
                {stamp(sample.time * 1000)} · {sample.ms} мс
              </small>{:else}Нет данных{/each}
          </details>{/if}
      </article>
    {/snippet}
    {#if !ordered.length}<p>Сайтов нет</p>
    {:else if $preferences.view === "hosts"}
      {#each groups as id (id)}{@const members = ordered.filter(
          (s) => s.hosting === id,
        )}
        <details open>
          <summary>
            {members[0].host || "Без привязки"} · сайтов {members.length} · проблем
            {members.filter(problem).length}
          </summary>{#if id}<a href={"/servers/" + id + "/"}>
              {inventory.points.find((p) => p.id === id)?.online
                ? "Online"
                : "Offline"} · Открыть узел →
            </a>{/if}
          <div class="cards">
            {#each members as s (s.id)}{@render row(s)}{/each}
          </div>
        </details>{/each}
    {:else if $preferences.view === "noc"}<div class="scroll">
        <table>
          <thead>
            <tr>
              <th>Сайт</th><th>Состояние</th><th>Uptime 24 ч / 30 дн.</th><th>
                Точки и отклик
              </th>
            </tr>
          </thead><tbody>
            {#each ordered as s (s.id)}<tr>
                <td>
                  <a href={detail(s)}>{s.name}</a><small>
                    {s.address} · {s.host || "Без привязки"}
                  </small>
                </td><td>
                  {labels[s.status]}{s.maintenance ? " · Обслуживание" : ""}
                </td><td>
                  {#each ["24h", "30d"] as w}<small>
                      {percent(s.windows[w].uptime)} · покрытие {percent(
                        s.windows[w].coverage,
                      )}
                    </small>{/each}
                </td><td>
                  {#each s.points as p}<small>
                      {inventory.points.find((x) => x.id === p.probe)?.name} · {labels[
                        p.status
                      ]} · {p.ms ?? "—"} мс
                    </small>{/each}
                </td>
              </tr>{/each}
          </tbody>
        </table>
      </div>
    {:else}<div
        class:cards={$preferences.view === "cards"}
        class:rows={$preferences.view !== "cards"}
      >
        {#each ordered as s (s.id)}{@render row(s)}{/each}
      </div>{/if}
  {:else if !error}<p>Загрузка сайтов…</p>{/if}
</div>

<style>
  .site-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,140px),1fr));gap:10px;margin:0 0 16px}.site-kpis>div{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:12px;display:grid;gap:7px;align-content:start}.site-kpis strong{font-size:25px;line-height:1.2}.site-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}.site-head strong{font-size:15px}.points button{display:grid;gap:4px;justify-items:start;min-width:0;flex:1 1 150px}.rows .site-head{min-width:min(100%,180px)}
  .scroll {
    overflow: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    text-align: left;
  }
  td,
  th {
    padding: 8px;
    border-bottom: 1px solid #34465d;
  }
  :global(.overview-frame.wide) {
    position: fixed;
    inset: 0;
    z-index: 20;
    background: #0d1421;
    overflow: auto;
    padding: 20px;
  }
  .controls,
  .points {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
  }
  .points button {
    text-align: left;
  }
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 290px), 1fr));
    gap: 10px;
  }
  .points {
    margin-bottom: 20px;
  }
  .rows article {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
  }
  .rows .strip {
    min-width: min(100%, 180px);
  }
  article {
    border: 1px solid #34465d;
    border-left: 4px solid #708198;
    background: #152136;
    padding: 14px;
    border-radius: 8px;
    margin: 6px 0;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .compact article {
    padding: 6px;
  }
  article.bad {
    border-left-color: #ed7979;
  }
  article.good {
    border-left-color: #4bc69a;
  }
  small {
    display: block;
    color: #b9c9dc;
  }
  summary {
    cursor: pointer;
  }
  i {
    display: inline-block;
    width: 10px;
    height: 10px;
    margin-right: 6px;
    border-radius: 50%;
    background: #8392a5;
  }
  i.working,
  .strip .ok {
    background: #31855d;
  }
  i.offline,
  .strip .fail {
    background: #bb4b58;
  }
  i.late,
  i.waiting {
    background: #cc9039;
  }
  .strip {
    display: flex;
    height: 24px;
    margin: 6px 0;
  }
  .strip button {
    padding: 0;
    min-width: 0;
    flex: 1;
    background: #536177;
    border-radius: 1px;
  }
  .strip .mix {
    background: #b08b43;
  }
  .strip button.ok {
    background: #31855d;
  }
  .strip button.fail {
    background: #bb4b58;
  }
</style>
