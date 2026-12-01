<script lang="ts">
    import {onMount} from 'svelte';
    import {getSession,redirectToLogin} from '$lib/auth.js';
    let config=$state<any>(null), error=$state(''), message=$state(''), busy=$state(false);
    let token=$state(''), proxy=$state(''), clearToken=$state(false), clearProxy=$state(false);
    let scope=$state('global'), testKey=$state(''), csrf='';
    let rulesOpen=$state(false), telegramOpen=$state(false);
    let selectedRules=$derived(config ? (scope==='global'?config.rules:(config.host_rules[scope]??{})) : {});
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
    async function init(){
        try{
            const session=await getSession();
            if(!session.authenticated){redirectToLogin();return}
            if(!session.can_manage_tokens)return;
            csrf=session.csrf_token;
            config=await api('config/');
        }catch(e){error=e instanceof Error?e.message:'Ошибка загрузки'}
    }
    onMount(()=>{
        rulesOpen=location.hash==='#alert-rules';
        telegramOpen=location.hash==='#telegram';
        void init();
    });
    async function save(part:string){
        if(busy)return;
        busy=true;error='';message='';
        try{
            const data:any=part==='rules'
              ? {rules:$state.snapshot(config.rules),host_rules:$state.snapshot(config.host_rules)}
              : {enabled:config.enabled,public_url:config.public_url,recipients:$state.snapshot(config.recipients)};
            if(part==='telegram'){
                if(token||clearToken)data.token=clearToken?'':token;
                if(proxy||clearProxy)data.proxy=clearProxy?'':proxy;
            }
            const result=await api('config/','PUT',data);
            // Do not discard drafts in the other block, or write their stale values.
            if(part==='rules'){
                config.rules=result.rules;config.host_rules=result.host_rules;
            }else{
                for(const field of ['enabled','public_url','recipients','has_token','has_proxy'])config[field]=result[field];
                token='';proxy='';clearToken=false;clearProxy=false;
            }
            message='Настройки сохранены';
        }catch(e){error=e instanceof Error?e.message:'Ошибка сохранения'}
        finally{busy=false}
    }
    async function test(){
        busy=true;error='';message='';
        try{await api('test/','POST',{recipient_key:testKey});message='Тест поставлен в очередь. Результат в истории доставки.'}
        catch(e){error=e instanceof Error?e.message:'Ошибка теста'}
        finally{busy=false}
    }
</script>
{#if error}<p role="alert" class="offline wide-setting">{error}</p>{/if}
{#if message}<p role="status" class="online wide-setting">{message}</p>{/if}
<section class="card setting" class:wide-setting={rulesOpen} id="alert-rules">
    <h2>Триггеры и пороги</h2>
    <details bind:open={rulesOpen}>
        <summary>Правила предупреждений</summary>
        {#if config}<fieldset disabled={busy}>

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
        <button disabled={busy} onclick={()=>save("rules")}>Сохранить правила</button>
        </fieldset>{:else}<p class="muted">Настройки пока недоступны</p>{/if}
    </details>
</section>
<section class="card setting" class:wide-setting={telegramOpen} id="telegram">
    <h2>Telegram и получатели</h2>
    <details bind:open={telegramOpen}>
        <summary>Настроить уведомления</summary>
        {#if config}<fieldset disabled={busy}>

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
        <button disabled={busy} onclick={()=>save("telegram")}>Сохранить Telegram</button>
        <h3>Тестовое сообщение</h3>
        <p class="muted">Сначала сохраните настройки. Тест не требует включения автоматических уведомлений.</p>
        <select bind:value={testKey}><option value="">Выберите получателя</option>{#each config.recipients.filter((r:any)=>r.enabled) as r}<option value={key(r)}>{r.chat_id}{r.thread_id?' / '+r.thread_id:''}</option>{/each}</select>
        <button disabled={busy||!testKey} onclick={test}>Отправить тест</button>
        </fieldset>{:else}<p class="muted">Настройки пока недоступны</p>{/if}
    </details>
</section>
<style>
    summary{cursor:pointer;min-height:32px;padding:4px 0}
    fieldset{margin:0;padding:0;border:0;min-width:0}
    .rule,.recipient{border-top:1px solid var(--line);padding:10px 0}
    .rule{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
    .rule>div{flex:1 1 200px;min-width:0}
    .rule small{display:block}
    .rule label{font-size:13px;display:flex;flex-wrap:wrap;align-items:center;gap:5px}
    .rule input[type=number]{width:90px}
    .fields{margin:8px 0;gap:8px;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr))}
    .fields label{display:grid;gap:4px;min-width:0}
    .recipient>label{margin-right:8px}
    label{line-height:1.55}
    button{margin:3px}
    @media(max-width:800px){summary,button,input:not([type=checkbox]),select{min-height:44px}}
</style>
