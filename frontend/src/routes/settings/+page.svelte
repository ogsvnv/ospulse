<script>
  import { onMount } from "svelte";
  import { getSession } from "$lib/auth.js";
  import {
    intervals,
    readInterval,
    setIntervalPreference,
  } from "$lib/monitoring.js";
  import InterfaceControls from "$lib/InterfaceControls.svelte";
  import SiteOperations from "$lib/SiteOperations.svelte";
  let category = "Общие",
    seconds = 5,
    admin = false;
  onMount(async () => {
    if (location.search.includes("sites")) category = "Сайты";
    seconds = readInterval();
    admin = (await getSession()).can_manage_tokens;
  });
</script>

<h1>Настройки</h1>
<label>
  Раздел <select bind:value={category}>
    {#each ["Общие", "Сайты", "Проблемы и уведомления"] as name}<option>
        {name}
      </option>{/each}
  </select>
</label>
{#if category === "Общие"}<h2>Интерфейс</h2>
  <label>
    Обновление <select
      bind:value={seconds}
      on:change={() => setIntervalPreference(seconds)}
    >
      {#each intervals as n}<option value={n}>{n} сек.</option>{/each}
    </select>
  </label><InterfaceControls general />
{:else if category === "Сайты"}<h2>Интерфейс обзора</h2>
  <InterfaceControls />
  <p class="muted">
    Карточки показывают метрики каждого сайта. Список подходит для просмотра
    истории. Группы объединяют сайты по серверу размещения. NOC Dashboard
    выделяет текущие сбои.
  </p>
  {#if admin}<h2>Мониторинг</h2>
    <SiteOperations
      tab="Настройки"
      sites={[]}
      inventory={{ points: [] }}
      openLog={() => {}}
    />{/if}
{:else}{#if admin}<p><a href="/alerts/?tab=rules">Триггеры и пороги →</a></p>
    <p><a href="/alerts/?tab=telegram">Telegram и получатели →</a></p>{/if}<a
    href="/alerts/"
  >
    Открыть проблемы →
  </a>{/if}
