<script lang="ts">
  import { onMount } from 'svelte';
  import PageHeader from '$lib/PageHeader.svelte';
  import { poll } from '$lib/monitoring.js';
  import { redirectToLogin } from '$lib/auth.js';

  type EventRow = { id:number; time:string; host_id:number|null; host:string; type:string; status:string; message:string; details:Record<string, any> };
  let rows = $state<EventRow[]>([]), hosts = $state<{id:number;name:string}[]>([]);
  let status = $state(''), host = $state(''), type = $state(''), page = $state(1);
  let pages = $state(1), total = $state(0), error = $state(''), loading = $state(true), updated = $state('');
  function date(value:string) { return new Date(value).toLocaleString('ru-RU'); }
  async function refresh() {
    try {
      const params = new URLSearchParams({page:String(page)});
      if (status) params.set('status', status);
      if (host) params.set('host', host);
      if (type) params.set('type', type);
      const response = await fetch('/api/logs/?'+params, {cache:'no-store', credentials:'same-origin'});
      if (response.status === 401 || response.status === 403) { redirectToLogin(); return; }
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(payload.error || 'Не удалось загрузить журнал');
      rows = payload.results; hosts = payload.hosts; pages = payload.pages; total = payload.total;
      updated = new Date().toLocaleTimeString('ru-RU'); error = ''; loading = false;
    } catch (e) { error = e instanceof Error ? e.message : 'Ошибка загрузки'; loading = false; }
  }
  function filterChanged() { page = 1; void refresh(); }
  function reset() { status=''; host=''; type=''; page=1; void refresh(); }
  onMount(() => { void refresh(); const timer = poll(refresh); return () => timer.stop(); });
</script>
<svelte:head><title>Logs · OSPulse</title></svelte:head>
<PageHeader title="Logs" subtitle="История событий и операций OSPulse" eyebrow="ЖУРНАЛ СОБЫТИЙ"><span class="muted">{updated ? `Обновлено в ${updated}` : 'Загрузка…'}</span><button onclick={refresh}>Обновить</button></PageHeader>
<section class="filters card" aria-label="Фильтры журнала">
  <select aria-label="Сервер" bind:value={host} onchange={filterChanged}><option value="">Все серверы</option>{#each hosts as item}<option value={String(item.id)}>{item.name}</option>{/each}</select>
  <select aria-label="Статус" bind:value={status} onchange={filterChanged}><option value="">Все статусы</option><option value="info">Информация</option><option value="running">Выполняется</option><option value="success">Успешно</option><option value="warning">Предупреждение</option><option value="error">Ошибка</option></select>
  <select aria-label="Тип события" bind:value={type} onchange={filterChanged}><option value="">Все события</option><option value="agent_update">Обновление агента</option><option value="agent_command">Команды агента</option><option value="system">Система</option></select>
  <button onclick={reset}>Сбросить</button><span class="muted count">{total} событий</span>
</section>
{#if error}<p role="alert" class="error">{error}</p>{/if}
{#if loading}<p role="status">Загрузка журнала…</p>{:else if !rows.length}<section class="card empty"><strong>Событий пока нет</strong><p class="muted">Здесь будут отображаться обновления клиентов и другие операции.</p></section>{:else}
  <section class="card event-list" aria-label="События">
    {#each rows as item (item.id)}
      <article class="event" data-status={item.status}>
        <span class="marker" aria-hidden="true"></span>
        <time datetime={item.time}>{date(item.time)}</time>
        <div class="content"><div class="meta">{#if item.host_id}<a href={'/servers/'+item.host_id+'/'}>{item.host}</a>{:else}<span>OSPulse</span>{/if}<span class="badge" data-status={item.status}>{({info:'Информация',running:'Выполняется',success:'Успешно',warning:'Предупреждение',error:'Ошибка'} as Record<string,string>)[item.status] || item.status}</span></div>
          <p>{item.message}</p>
          {#if item.details?.error && !item.message.includes(item.details.error)}<small class="muted">{item.details.error}</small>{/if}
          {#if item.details?.reason && !item.message.includes(item.details.reason)}<small class="muted">{item.details.reason}</small>{/if}
        </div>
      </article>
    {/each}
  </section>
  <nav class="pagination" aria-label="Страницы журнала"><button disabled={page<=1} onclick={()=>page--}>← Назад</button><span>Страница {page} из {pages}</span><button disabled={page>=pages} onclick={()=>page++}>Вперёд →</button></nav>
{/if}
<style>
.filters{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin:14px 0}.filters select{min-width:150px}.count{margin-left:auto}.event-list{padding:2px 16px}.event{display:grid;grid-template-columns:10px 155px minmax(0,1fr);gap:12px;padding:14px 0;border-bottom:1px solid var(--line)}.event:last-child{border-bottom:0}.marker{width:8px;height:8px;margin-top:6px;border-radius:50%;background:var(--accent)}.event[data-status=running] .marker{background:var(--accent)}.event[data-status=success] .marker{background:var(--ok)}.event[data-status=warning] .marker{background:var(--warning)}.event[data-status=error] .marker{background:var(--danger)}time,.muted{color:var(--muted);font-size:12px}.content{min-width:0}.meta{display:flex;align-items:center;gap:9px;flex-wrap:wrap}.meta a{font-weight:650;color:var(--accent)}.content p{margin:5px 0;overflow-wrap:anywhere}.badge{padding:2px 7px;border-radius:20px;background:var(--surface-raised);font-size:11px;color:var(--muted)}.badge[data-status=running]{color:var(--accent)}.badge[data-status=success]{color:var(--ok)}.badge[data-status=warning]{color:var(--warning)}.badge[data-status=error]{color:var(--danger)}.empty{text-align:center;padding:32px}.pagination{display:flex;justify-content:center;align-items:center;gap:14px;padding:16px}.error{color:var(--danger)}
@media(max-width:650px){.event{grid-template-columns:10px minmax(0,1fr);gap:8px}.event time{grid-column:2}.content{grid-column:2}.filters select{width:100%}.count{margin-left:0}}
</style>
