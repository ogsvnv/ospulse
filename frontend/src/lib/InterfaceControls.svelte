<script>
  import { preferences, modes, change } from "./interface.js";
  export let general = false;
  let error = "",
    busy = false;
  async function save(key, value) {
    busy = true;
    try {
      await change(key, value);
      error = "";
    } catch (e) {
      error = e.message;
    } finally {
      busy = false;
    }
  }
</script>

<fieldset disabled={busy}>
  {#if general}
    <label>
      <input
        type="checkbox"
        checked={$preferences.collapsed}
        on:change={(e) => save("collapsed", e.target.checked)}
      /> Свернуть левую панель
    </label>
  {:else}
    <label>
      Вариант отображения информации <select
        value={$preferences.view}
        on:change={(e) => save("view", e.target.value)}
      >
        {#each Object.entries(modes) as [key, title]}<option value={key}>
            {title}
          </option>{/each}
      </select>
    </label>
    <label>
      <input
        type="checkbox"
        checked={$preferences.compact}
        on:change={(e) => save("compact", e.target.checked)}
      /> Компактный режим
    </label>
    <label>
      <input
        type="checkbox"
        checked={$preferences.problems_first}
        on:change={(e) => save("problems_first", e.target.checked)}
      /> Проблемные сайты сверху
    </label>
  {/if}
</fieldset>
{#if error}<p role="alert">{error}</p>{/if}

<style>
  fieldset {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    border: 0;
    padding: 0;
    min-width: 0;
  }
  label {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    min-height: 44px;
    gap: 6px;
  }
  select {
    max-width: 100%;
    min-height: 44px;
  }
</style>
