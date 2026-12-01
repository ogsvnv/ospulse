<script>
  export let title="";
  export let subtitle="";
  export let eyebrow="";
</script>
<header class="page-header">
  <div>{#if eyebrow}<p class="eyebrow">{eyebrow}</p>{/if}<h1>{title}</h1>{#if subtitle}<p class="muted">{subtitle}</p>{/if}</div>
  <div class="actions"><slot/></div>
</header>
<style>
.page-header{display:flex;justify-content:space-between;align-items:end;gap:12px;flex-wrap:wrap;margin-bottom:16px}
h1{margin:0}.page-header p{margin:5px 0}.eyebrow{font-size:10px;font-weight:650;letter-spacing:.13em;color:var(--accent)}
.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
</style>
