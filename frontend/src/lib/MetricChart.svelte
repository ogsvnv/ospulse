<script lang="ts">
    import {chartSegments,percent,speed} from './monitoring.js';
    let {data,metric,title,unit='%',color='var(--chart)',device=undefined}=$props();
    let segments=$derived(chartSegments(data?.points??[],metric,data?.step??10,device));
    let points=$derived(segments.flat());
    let maximum=$derived(unit==='%'?100:Math.max(1,...points.map(p=>p.stats.max)));
    let start=$derived(Date.parse(data?.start??''));
    let end=$derived(Date.parse(data?.end??''));
    let selected=$state(0);
    let active=$derived(points[Math.min(selected,Math.max(0,points.length-1))]);
    const x=(t:number)=>45+Math.max(0,Math.min(1,(t-start)/Math.max(1,end-start)))*535;
    const y=(v:number)=>150-Math.max(0,Math.min(1,v/maximum))*130;
    const fmt=(v:number)=>unit==='%'?percent(v):unit==='Мбит/с'?speed(v):v.toFixed(2);
    function nearest(event:PointerEvent){
        const bounds=(event.currentTarget as SVGElement).getBoundingClientRect();
        const pos=(event.clientX-bounds.left)/bounds.width*600;
        let best=Infinity;
        for(let i=0;i<points.length;i++){
            const distance=Math.abs(x(points[i].t)-pos);
            if(distance<best){best=distance;selected=i}
        }
    }
</script>
<section class="card chart">
    <div class="chart-heading"><h3>{title}</h3>{#if active}<strong>{fmt(active.value)}</strong>{/if}</div>
    {#if points.length}
    <svg viewBox="0 0 600 184" role="img" aria-label={'График '+title} onpointermove={nearest} onpointerdown={nearest}>
        {#each [0,.5,1] as level}
            <line x1="45" x2="580" y1={y(maximum*level)} y2={y(maximum*level)} stroke="var(--chart-grid)" stroke-dasharray="3 4"/>
            <text x="40" y={y(maximum*level)+4} text-anchor="end">{unit==='Мбит/с'?(maximum*level*8/1e6).toFixed(1):(maximum*level).toFixed(0)}</text>
        {/each}
        {#each segments as segment}
            {#if segment.length===1}<circle cx={x(segment[0].t)} cy={y(segment[0].value)} r="3" fill={color}/>
            {:else}<polyline points={segment.map(p=>x(p.t)+','+y(p.value)).join(' ')} fill="none" stroke={color} stroke-width="2.5" vector-effect="non-scaling-stroke"/>{/if}
        {/each}
        {#if active}<line x1={x(active.t)} x2={x(active.t)} y1="20" y2="150" stroke="var(--muted)" stroke-dasharray="4 4"/><circle cx={x(active.t)} cy={y(active.value)} r="4" fill={color}/>{/if}
        <text x="45" y="175">{new Date(start).toLocaleString('ru-RU',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}</text>
        <text x="580" y="175" text-anchor="end">{new Date(end).toLocaleString('ru-RU',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}</text>
    </svg>
    <input type="range" min="0" max={Math.max(0,points.length-1)} bind:value={selected} aria-label={'Выбрать время: '+title}/>
    {#if active}<div class="tooltip"><small>{new Date(active.t).toLocaleString('ru-RU')}</small><strong>{fmt(active.value)}</strong><small>Мин. {fmt(active.stats.min)} · Макс. {fmt(active.stats.max)} · {active.stats.count} изм.</small></div>{/if}
    {:else}<p class="muted">Нет измерений за период</p>{/if}
</section>
<style>
.chart{min-width:0;padding:14px}.chart-heading{display:flex;align-items:baseline;justify-content:space-between;gap:8px}.chart-heading strong{font-size:20px;color:var(--text);font-weight:650}.chart h3{margin:0 0 10px;font-size:16px}.chart svg{width:100%;display:block;background:var(--chart-bg);border-radius:8px;touch-action:pan-y}.chart text{fill:var(--muted);font-size:10px}.chart input{width:100%;accent-color:var(--accent)}.tooltip{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:7px}.tooltip small{color:var(--muted)}.tooltip strong{color:var(--text)}
</style>
