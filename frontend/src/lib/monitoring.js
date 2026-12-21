export const intervals=[5,10,15,30,60];
export const periods=[['10m','10 мин'],['1h','1 час'],['24h','24 часа'],['7d','7 дней'],['30d','30 дней']];
export function normalizeInterval(value){
    const n=Number(value);
    return intervals.includes(n)?n:5;
}
export function readInterval(){
    try{return normalizeInterval(localStorage.getItem('ospulse.refreshSeconds'))}catch{return 5}
}
export function setIntervalPreference(value){
    try{localStorage.setItem('ospulse.refreshSeconds',String(normalizeInterval(value)))}catch{}
    window.dispatchEvent(new Event('ospulse-refresh-change'));
}
export function poll(task){
    let stopped=false, running=false, pending=false, timer;
    function schedule(){
        if(!stopped&&!document.hidden)timer=setTimeout(trigger,readInterval()*1000);
    }
    function trigger(){
        clearTimeout(timer);
        if(stopped||document.hidden)return;
        if(running){pending=true;return}
        running=true;
        Promise.resolve().then(task).catch(()=>{}).finally(()=>{
            running=false;
            if(stopped||document.hidden)return;
            if(pending){pending=false;trigger()}
            else schedule();
        });
    }
    function visibilityChanged(){
        if(document.hidden){
            clearTimeout(timer);
            pending=false;
        }else{
            trigger();
        }
    }
    function stop(){
        stopped=true;
        clearTimeout(timer);
        window.removeEventListener('ospulse-refresh-change',trigger);
        document.removeEventListener('visibilitychange',visibilityChanged);
    }
    window.addEventListener('ospulse-refresh-change',trigger);
    document.addEventListener('visibilitychange',visibilityChanged);
    trigger();
    return {trigger,stop};
}
export function finite(v){return typeof v==='number' && Number.isFinite(v)}
export function percent(v){return finite(v)?v.toFixed(1)+'%':'—'}
export function bytes(v){
    if(!finite(v))return '—';
    const units=['Б','КиБ','МиБ','ГиБ','ТиБ'];
    let i=0;
    while(v>=1024&&i<units.length-1){v/=1024;i++}
    return v.toFixed(i?1:0)+' '+units[i];
}
export function speed(v){return finite(v)?(v*8/1e6).toFixed(2)+' Мбит/с':'—'}
export function uptime(v){
    if(!finite(v))return '—';
    const m=Math.floor(v/60);
    return Math.floor(m/1440)+' дн. '+Math.floor(m%1440/60)+' ч. '+m%60+' мин.';
}
export function statusLabel(host){return host.status==='waiting'||!host.last_seen?'Ожидает':host.online?'Online':'Offline'}
export function chartSegments(points,key,step,device){
    const result=[];
    let segment=[],previous=null;
    for(const point of points){
        const t=Date.parse(point.time);
        const stats=device?(point.devices?.[device]?.[key]):point.metrics?.[key];
        const value=stats?.avg;
        if(!finite(t)||!finite(value)){
            if(segment.length)result.push(segment);
            segment=[];previous=null;continue;
        }
        if(previous!==null && t-previous>step*1000){
            if(segment.length)result.push(segment);
            segment=[];
        }
        segment.push({t,value,stats});previous=t;
    }
    if(segment.length)result.push(segment);
    return result;
}
