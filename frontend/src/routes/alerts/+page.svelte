<script lang="ts">
    import {onMount} from 'svelte';
    import {getSession,redirectToLogin} from '$lib/auth.js';
    let config=$state<any>(null), problems=$state<any[]>([]), notices=$state<any[]>([]);
    let admin=$state(false), tab=$state('problems'), error=$state(''), message=$state(''), busy=$state(false);
    let token=$state(''), proxy=$state(''), clearToken=$state(false), clearProxy=$state(false);
    let scope=$state('global'), problemState=$state('active'), noticeState=$state(''), hostFilter=$state(''), recipientFilter=$state('');
    let testKey=$state(''), csrf='';
    let timer:ReturnType<typeof setInterval>;
    let selectedRules=$derived(config ? (scope==='global'?config.rules:(config.host_rules[scope]??{})) : {});
    function date(value:any){return value?new Date(value).toLocaleString('ru-RU'):'—'}
    function value(v:any){return typeof v==='number'?v.toLocaleString('ru-RU',{maximumFractionDigits:2}):'—'}
    function duration(p:any){
        if(!p.opened_at)return '—';
        const s=Math.max(0,Math.floor((Date.parse(p.resolved_at||new Date().toISOString())-Date.parse(p.opened_at))/1000));
        return Math.floor(s/3600)+' ч. '+Math.floor(s%3600/60)+' мин. '+s%60+' сек.';
    }
    function key(r:any){return r.chat_id+':'+(r.thread_id||'')}
    function list(text:string){return [...new Set(text.split(',').map(s=>s.trim()).filter(Boolean))]}
    function setRule(k:string,field:string,v:any){
        if(scope==='global')config.rules[k][field]=v;
        else {
            if(!config.host_rules[scope])config.host_rules[scope]={};
            config.host_rules[scope][k]={...(config.host_rules[scope][k]??config.rules[k]),[field]:v};
        }
    }
    function resetRule(k:string){if(scope!=='global'&&config.host_rules[scope])delete config.host_rules[scope][k]}
    function addRecipient(){
        config.recipients.push({chat_id:'',thread_id:null,hosts:[],rules:[],severity:'info',enabled:true,opened:true,resolved:true});
    }
    async function api(path:string,method='GET',data:any=undefined){
        const res=await fetch('/api/alerts/'+path,{method,cache:'no-store',credentials:'same-origin',
            headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRFToken':csrf},body:data===undefined?undefined:JSON.stringify(data)});
        const payload=await res.json().catch(()=>({}));
        if(res.status===401){redirectToLogin();throw Error('Сессия истекла')}
        if(!res.ok)throw Error(payload.error||'Ошибка API ('+res.status+')');
        return payload;
    }
    async function refresh(){
        try{
            if(tab==='problems')problems=await api('problems/?state='+encodeURIComponent(problemState)+'&host='+encodeURIComponent(hostFilter));
            if(tab==='history'&&admin)notices=await api('notifications/?state='+encodeURIComponent(noticeState)+'&host='+encodeURIComponent(hostFilter)+'&recipient='+encodeURIComponent(recipientFilter));
        }catch(e){error=e instanceof Error?e.message:'Ошибка загрузки'}
    }
    async function init(){
        try{
            const session=await getSession();
            if(!session.authenticated){redirectToLogin();return}
            csrf=session.csrf_token;admin=!!session.can_manage_tokens;
            if(admin){config=await api('config/');const initial=new URLSearchParams(location.search).get('tab');if(initial==='rules'||initial==='telegram')tab=initial}
            if(new URLSearchParams(location.search).has('problem'))problemState='';
            await refresh();
        }catch(e){error=e instanceof Error?e.message:'Ошибка загрузки'}
    }
    onMount(()=>{void init();timer=setInterval(refresh,10000);return()=>clearInterval(timer)});
    async function save(){
        busy=true;error='';message='';
        try{
            const data:any={enabled:config.enabled,public_url:config.public_url,recipients:$state.snapshot(config.recipients),rules:$state.snapshot(config.rules),host_rules:$state.snapshot(config.host_rules)};
            if(token||clearToken)data.token=clearToken?'':token;
            if(proxy||clearProxy)data.proxy=clearProxy?'':proxy;
            config=await api('config/','PUT',data);
            token='';proxy='';clearToken=false;clearProxy=false;message='Настройки сохранены';
        }catch(e){error=e instanceof Error?e.message:'Ошибка сохранения'}
        finally{busy=false}
    }
    async function test(){
        busy=true;error='';message='';
        try{await api('test/','POST',{recipient_key:testKey});message='Тест поставлен в очередь. Результат в истории доставки.'}
        catch(e){error=e instanceof Error?e.message:'Ошибка теста'}
        finally{busy=false}
    }
    async function ack(id:number){
        try{await api('problems/'+id+'/acknowledge/','POST',{});await refresh()}
        catch(e){error=e instanceof Error?e.message:'Ошибка подтверждения'}
    }
    function switchTab(t:string){tab=t;error='';message='';void refresh()}
</script>
<svelte:head><title>Проблемы и уведомления · OSPulse</title></svelte:head>
<h1>Проблемы и уведомления</h1>
<nav class="tabs">
    <button class:active={tab==='problems'} onclick={()=>switchTab('problems')}>Проблемы</button>
    {#if admin}
        <button class:active={tab==='rules'} onclick={()=>switchTab('rules')}>Триггеры</button>
        <button class:active={tab==='telegram'} onclick={()=>switchTab('telegram')}>Telegram</button>
        <button class:active={tab==='history'} onclick={()=>switchTab('history')}>История доставки</button>
    {/if}
</nav>
{#if error}<p role="alert" class="offline">{error}</p>{/if}
{#if message}<p role="status" class="online">{message}</p>{/if}
{#if tab==='problems'}
    <div class="filters"><label>Состояние <select bind:value={problemState} onchange={refresh}><option value="active">Активные</option><option value="resolved">Решённые</option><option value="cancelled">Отменённые правила</option><option value="">Все</option></select></label>
    {#if config}<label>Сервер <select bind:value={hostFilter} onchange={refresh}><option value="">Все</option>{#each config.hosts as h}<option value={String(h.id)}>{h.name}</option>{/each}</select></label>{/if}</div>
    {#if !problems.length}<p class="muted">Нет проблем с выбранным статусом.</p>{/if}
    <div class="grid">
        {#each problems as p (p.id)}
            <section class="card problem" class:focus={String(p.id)===new URLSearchParams(location.search).get('problem')}>
                <small class={p.state==='active'?'offline':'muted'}>{p.state==='active'?'● Активна':p.state==='resolved'?'● Восстановление':'● Отменена'} · {p.severity}</small>
                <h3>{p.title}</h3>{#if p.host_id}<a href={'/servers/'+p.host_id+'/'}>🖥 {p.host}</a>{/if} {#if p.evidence?.cycle}<a href={'/sites/?log=1&cycle='+p.evidence.cycle}>Журнал цикла</a>{/if}{#if p.target}<p>{p.target}</p>{/if}
                <p>Значение: {value(p.value)} {p.unit} · Порог: {value(p.threshold)} {p.unit}</p>
                <p class="muted">Начало: {date(p.opened_at)} · Длительность: {duration(p)}<br/>Последнее наблюдение: {date(p.last_observed)}</p>
                {#if admin&&p.state==='active'&&!p.acknowledged_at}<button onclick={()=>ack(p.id)}>Подтвердить</button>{:else if p.acknowledged_at}<small class="muted">Подтверждена: {date(p.acknowledged_at)}</small>{/if}
            </section>
        {/each}
    </div>
{:else if config&&tab==='rules'}
    <section class="card">
        <h2>Правила предупреждений</h2>
        <p class="muted">Пороги восстановления предотвращают повторные уведомления. Отсутствие данных не означает восстановление. Для счётчиков ошибок и перезапусков используется накопленное значение, не скорость.</p>
        <label>Область <select bind:value={scope}><option value="global">Общие правила</option>{#each config.hosts as h}<option value={String(h.id)}>{h.name}</option>{/each}</select></label>
        {#each Object.entries(config.specs) as [k,specRaw]}
            {@const spec=specRaw as any}
            {@const rule=selectedRules[k]??config.rules[k]}
            <div class="rule">
                <div><label><input type="checkbox" checked={rule.enabled} onchange={(e)=>setRule(k,'enabled',e.currentTarget.checked)}/> <strong>{spec.label}</strong></label><small class="muted">{k}{scope!=='global'&&!selectedRules[k]?' · наследуется':''}</small></div>
                {#if !spec.binary}
                    <label>Порог {spec.unit}<input type="number" min="0" step="any" value={rule.threshold} onchange={(e)=>setRule(k,'threshold',Number(e.currentTarget.value))}/></label>
                    <label>Восстановление {spec.unit}<input type="number" min="0" step="any" value={rule.recovery} onchange={(e)=>setRule(k,'recovery',Number(e.currentTarget.value))}/></label>
                {/if}
                <label>Задержка, с<input type="number" min="0" max="86400" value={rule.duration} onchange={(e)=>setRule(k,'duration',Number(e.currentTarget.value))}/></label>
                <label>Важность<select value={rule.severity} onchange={(e)=>setRule(k,'severity',e.currentTarget.value)}><option value="info">info</option><option value="warning">warning</option><option value="critical">critical</option></select></label>
                {#if k.startsWith('disk_')||k.startsWith('interface_')||k.startsWith('docker_')||k.startsWith('systemd_')||k==='module_unavailable'}
                    <label>Объекты через запятую{spec.target_required?' (обязательно)':''}<input value={rule.targets.join(', ')} onchange={(e)=>setRule(k,'targets',list(e.currentTarget.value))} placeholder="eth0, nginx.service"/></label>
                {/if}
                {#if scope!=='global'&&selectedRules[k]}<button onclick={()=>resetRule(k)}>Наследовать</button>{/if}
            </div>
        {/each}
        <button disabled={busy} onclick={save}>Сохранить правила</button>
    </section>
{:else if config&&tab==='telegram'}
    <section class="card">
        <h2>Telegram Bot API</h2>
        <label><input type="checkbox" bind:checked={config.enabled}/> Включить уведомления</label>
        <div class="grid fields">
            <label>Токен бота<input type="password" bind:value={token} placeholder={config.has_token?'Сохранён; пусто — оставить':'Введите токен'} autocomplete="new-password"/></label>
            <label>SOCKS5 прокси (необязательно)<input type="password" bind:value={proxy} placeholder={config.has_proxy?'Сохранён; пусто — оставить':'socks5h://user:pass@host:port'} autocomplete="new-password"/></label>
            <label>Публичный HTTPS-адрес OSPulse<input type="url" bind:value={config.public_url} placeholder="https://ospulse.example.com"/></label>
        </div>
        <label><input type="checkbox" bind:checked={clearToken}/> Удалить сохранённый токен</label>
        <label><input type="checkbox" bind:checked={clearProxy}/> Удалить прокси (прямое соединение)</label>
        <h2>Получатели</h2>
        {#each config.recipients as r,i}
            <div class="recipient">
                <div class="grid fields">
                    <label>Chat ID<input bind:value={r.chat_id} placeholder="-1001234567890"/></label>
                    <label>ID темы<input type="number" min="1" value={r.thread_id??''} onchange={(e)=>r.thread_id=e.currentTarget.value?Number(e.currentTarget.value):null}/></label>
                    <label>Важность<select bind:value={r.severity}><option value="info">Все</option><option value="warning">Warning и critical</option><option value="critical">Только critical</option></select></label>
                    <label>Узлы (ID через запятую, пусто — все)<input value={r.hosts.join(', ')} onchange={(e)=>r.hosts=list(e.currentTarget.value).map(Number)}/></label>
                    <label>Коды триггеров (пусто — все)<input value={r.rules.join(', ')} onchange={(e)=>r.rules=list(e.currentTarget.value)}/></label>
                </div>
                <label><input type="checkbox" bind:checked={r.enabled}/> Активен</label>
                <label><input type="checkbox" bind:checked={r.opened}/> Проблемы</label>
                <label><input type="checkbox" bind:checked={r.resolved}/> Восстановления</label>
                <button onclick={()=>config.recipients.splice(i,1)}>Удалить</button>
            </div>
        {/each}
        <p class="muted">ID узлов: {config.hosts.map((h:any)=>h.id+' — '+h.name).join(', ')}</p>
        <button onclick={addRecipient}>Добавить получателя</button>
        <button disabled={busy} onclick={save}>Сохранить настройки</button>
        <h3>Тестовое сообщение</h3>
        <p class="muted">Сначала сохраните настройки. Тест не требует включения автоматических уведомлений.</p>
        <select bind:value={testKey}><option value="">Выберите получателя</option>{#each config.recipients.filter((r:any)=>r.enabled) as r}<option value={key(r)}>{r.chat_id}{r.thread_id?' / '+r.thread_id:''}</option>{/each}</select>
        <button disabled={busy||!testKey} onclick={test}>Отправить тест</button>
    </section>
{:else if tab==='history'&&admin}
    <div class="filters"><label>Статус <select bind:value={noticeState} onchange={refresh}><option value="">Все</option>{#each ['pending','retry','sending','sent','failed','skipped'] as s}<option value={s}>{s}</option>{/each}</select></label>
    <label>Получатель <input bind:value={recipientFilter} onchange={refresh}/></label>
    {#if config}<label>Узел <select bind:value={hostFilter} onchange={refresh}><option value="">Все</option>{#each config.hosts as h}<option value={String(h.id)}>{h.name}</option>{/each}</select></label>{/if}
    <button onclick={refresh}>Обновить</button></div>
    {#if !notices.length}<p class="muted">Нет уведомлений.</p>{/if}
    <div class="card">
        {#each notices as n (n.id)}
            <div class="notice"><strong class={n.state==='sent'?'online':n.state==='failed'?'offline':'muted'}>{n.state}</strong><span>#{n.id} · {n.host||'Тест'} · {n.kind}</span><span>{n.recipient}</span><span>{date(n.created_at)}</span><span>Попыток: {n.attempts}</span><span>{n.error||''}</span><span>{n.state==='sent'?date(n.sent_at):n.state==='retry'?date(n.next_attempt):''}</span></div>
        {/each}
    </div>
{/if}
<style>
.tabs,.filters{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0;align-items:center}.active{background:#1765ad}.rule,.notice{display:flex;align-items:center;gap:12px;flex-wrap:wrap;border-top:1px solid #293b53;padding:14px 0}.rule>div{flex:1 1 200px}.rule small{display:block;margin:4px 0}.rule label{font-size:13px}.rule input:not([type=checkbox]){width:120px}.fields{margin:12px 0}.fields label{display:grid;gap:6px}.recipient{padding:14px 0;border-top:1px solid #293b53}.recipient>label{margin-right:12px}.problem h3{margin:8px 0}.problem a{text-decoration:underline}.notice>*{overflow-wrap:anywhere}input:not([type=checkbox]),select{max-width:100%;background:#102034;color:#e3eaf5;border:1px solid #405672;border-radius:6px;padding:8px}button{margin:3px}label{line-height:1.6}section{overflow-wrap:anywhere}
.focus{outline:2px solid #65bdff}</style>
