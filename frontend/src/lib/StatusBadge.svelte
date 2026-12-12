<script>
  export let state="unknown";
  export let label="";
  const tone={up:"ok",online:"ok",working:"ok",running:"ok",down:"danger",offline:"danger",exited:"danger",dead:"danger",restarting:"warning",paused:"warning",partial:"warning",slow:"warning",incomplete_down:"warning",incomplete_up:"warning",maintenance:"warning",late:"warning",waiting:"neutral",disabled:"neutral",unknown:"neutral"};
  const labels={up:"Доступен",online:"Online",working:"Выполняет проверки",running:"Running",down:"Недоступен",offline:"Offline",exited:"Exited",dead:"Dead",restarting:"Restarting",paused:"Paused",partial:"Частично доступен",slow:"Медленный ответ",incomplete_down:"Неполные данные",incomplete_up:"Неполные данные",maintenance:"Обслуживание",waiting:"Ожидание",disabled:"Отключён",unknown:"Нет данных"};
</script>
<span class={"status-badge "+(tone[state]||"neutral")}><i aria-hidden="true"></i>{label||labels[state]||state}</span>
<style>
.status-badge{display:inline-flex;align-items:center;gap:6px;max-width:100%;font-size:12px;font-weight:600;padding:4px 8px;border-radius:99px;background:var(--surface-raised);color:var(--neutral);line-height:1.35;overflow-wrap:anywhere}
i{width:7px;height:7px;border-radius:50%;background:currentColor;flex:none}
.ok{background:var(--ok-bg);color:var(--ok)}.danger{background:var(--danger-bg);color:var(--danger)}.warning{background:var(--warning-bg);color:var(--warning)}
</style>
