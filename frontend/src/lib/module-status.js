import {uptime} from './monitoring.js';
export function moduleStatus(module){
    return ({disabled:'Отключён',pending:'Ожидание данных',ok:'Доступен',unavailable:'Недоступен',error:'Ошибка'})[module?.status]??'Не поддерживается агентом';
}
export function containerUptime(started,state,collectedAt){
    const t=Date.parse(started);
    if(state!=='running'||!Number.isFinite(t)||t<=0||typeof collectedAt!=='number'||collectedAt*1000<t)return '—';
    return uptime((collectedAt*1000-t)/1000);
}
