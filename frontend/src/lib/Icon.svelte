<script>
  export let name = "activity";
  export let size = 20;
  const paths = {
    activity:"M3 12h4l3-7 4 14 3-7h4",
    servers:"M4 3h16v7H4z M4 14h16v7H4z M7 6.5h.01 M7 17.5h.01 M11 6.5h6 M11 17.5h6",
    sites:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20 M2 12h20 M12 2c5 5 5 15 0 20 M12 2c-5 5-5 15 0 20",
    alerts:"M12 3 2 20h20L12 3z M12 9v5 M12 17h.01",
    key:"M15 3a6 6 0 1 0 4 10l-7 7H8v-4l4-4 M16 7h.01",
    settings:"M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M9 3h6l1 3 3 1 2 4-2 2v3l-3 3-3-1-3 3-4-2v-3l-3-2v-5l3-1 1-3z",
    admin:"M12 3 3 7v5c0 5 4 8 9 10 5-2 9-5 9-10V7l-9-4z M8 12l3 3 5-6",
    logs:"M4 5h16 M4 12h16 M4 19h10",
    info:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20 M12 11v6 M12 7h.01",
    menu:"M4 6h16 M4 12h16 M4 18h16",
    logout:"M10 4H4v16h6 M9 12h12 M17 8l4 4-4 4",
    search:"M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6",
    user:"M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M4 21v-2a8 8 0 0 1 16 0v2"
  };
</script>
<svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={paths[name]||paths.activity}/></svg>
