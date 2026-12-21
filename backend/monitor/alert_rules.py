"""Known observations only. Missing data must never turn into a zero or recovery."""
import math
from datetime import timedelta

SEVERITIES = ('info', 'warning', 'critical')

# (label, unit, threshold, recovery, dwell seconds, default enabled, severity, direction)
SPECS = {
    'offline': ('Узел недоступен', '', 1, 0, 0, True, 'critical', 'high'),
    'cpu': ('Высокая загрузка CPU', '%', 90, 80, 60, True, 'warning', 'high'),
    'ram': ('Высокая загрузка RAM', '%', 90, 80, 60, True, 'warning', 'high'),
    'swap': ('Высокое использование Swap', '%', 90, 80, 120, True, 'warning', 'high'),
    'disk': ('Заполнение корневого диска', '%', 90, 85, 60, True, 'warning', 'high'),
    'disk_mount': ('Заполнение файловой системы', '%', 90, 85, 60, True, 'warning', 'high'),
    'disk_free': ('Мало свободного места', 'ГиБ', 2, 4, 60, False, 'warning', 'low'),
    'load': ('Высокий Load Average на ядро', '', 2, 1, 120, True, 'warning', 'high'),
    'rx': ('Высокий входящий трафик', 'Мбит/с', 100, 80, 60, False, 'info', 'high'),
    'tx': ('Высокий исходящий трафик', 'Мбит/с', 100, 80, 60, False, 'info', 'high'),
    'uptime': ('Недавний запуск узла', 'с', 120, 300, 0, False, 'info', 'low'),
    'interface_down': ('Интерфейс недоступен', '', 1, 0, 30, False, 'warning', 'high'),
    'interface_rx': ('Входящий трафик интерфейса', 'Мбит/с', 100, 80, 60, False, 'info', 'high'),
    'interface_tx': ('Исходящий трафик интерфейса', 'Мбит/с', 100, 80, 60, False, 'info', 'high'),
    'interface_errors_in': ('Ошибки приёма интерфейса (счётчик)', '', 100, 10, 30, False, 'warning', 'high'),
    'interface_errors_out': ('Ошибки передачи интерфейса (счётчик)', '', 100, 10, 30, False, 'warning', 'high'),
    'interface_errors': ('Ошибки сетевого интерфейса (в секунду)', '', 1, 0, 60, False, 'warning', 'high'),
    'docker_stopped': ('Контейнер не запущен', '', 1, 0, 30, False, 'critical', 'high'),
    'docker_health': ('Docker Healthcheck unhealthy', '', 1, 0, 30, True, 'critical', 'high'),
    'docker_restarts': ('Перезапуски контейнера (счётчик)', '', 5, 0, 30, False, 'warning', 'high'),
    'systemd_failed': ('Служба systemd в состоянии failed', '', 1, 0, 30, True, 'critical', 'high'),
    'systemd_inactive': ('Служба systemd не активна', '', 1, 0, 30, False, 'warning', 'high'),
    'systemd_restarts': ('Перезапуски systemd (счётчик)', '', 5, 0, 30, False, 'warning', 'high'),
    'module_unavailable': ('Модуль мониторинга недоступен', '', 1, 0, 120, False, 'warning', 'high'),
    'temperature_high': ('Высокая температура', '°C', 80, 70, 60, False, 'warning', 'high'),
    'ssh_failed_logins': ('Неудачные попытки входа SSH (счётчик)', '', 50, 0, 60, False, 'warning', 'high'),
    'disk_reallocated': ('Переназначенные секторы накопителя (счётчик)', '', 1, 0, 60, False, 'warning', 'high'),
    'disk_pending': ('Секторы в ожидании переназначения (счётчик)', '', 1, 0, 60, False, 'warning', 'high'),
    'disk_wear_low': ('Износ накопителя', '%', 10, 15, 60, False, 'warning', 'low'),
    'disk_smart_critical': ('Критический статус SMART накопителя', '', 1, 0, 30, False, 'critical', 'high'),
    'os_updates_available': ('Доступные обновления ОС (счётчик)', '', 1, 0, 300, False, 'info', 'high'),
    'battery_low': ('Низкий заряд батареи', '%', 20, 40, 60, True, 'warning', 'low'),
    'power_lost': ('Потеря внешнего питания (переход на батарею)', '', 1, 0, 30, False, 'warning', 'high'),
    'docker_container_memory_high': ('Высокое использование памяти контейнером', '%', 90, 80, 300, False, 'warning', 'high'),
    'postgres_database_large': ('Размер БД мониторинга', 'ГБ', 50, 40, 600, False, 'warning', 'high'),
}
WEBSITE_RULES = {'outage':'Сайт недоступен со всех точек','partial':'Частичная недоступность сайта',
                 'point':'Ошибка проверки сайта','source':'Точка проверки недоступна','slow':'Медленный ответ сайта',
                 'tls':'Проблема сертификата TLS','sla':'Исчерпан бюджет простоя','group':'Общий инцидент сайтов'}
for name,label in WEBSITE_RULES.items():
    severity='critical' if name in ('outage','point','group') else 'warning'
    SPECS['website_'+name]=(label,'',1,0,0,True,severity,'high')
BINARY = {'website_'+name for name in WEBSITE_RULES} | {'offline', 'interface_down', 'docker_stopped', 'docker_health', 'systemd_failed', 'systemd_inactive', 'module_unavailable', 'disk_smart_critical', 'power_lost'}
# Server-level rules: evaluated against the monitoring server itself, not host heartbeats.
SERVER_RULES = {'postgres_database_large'}
TARGET_REQUIRED = {'interface_down','docker_stopped','systemd_inactive','module_unavailable'}


def defaults():
    return {key: dict(enabled=spec[5], threshold=spec[2], recovery=spec[3], duration=spec[4],
                      severity=spec[6], targets=[]) for key,spec in SPECS.items()}


def number(value):
    return type(value) in (int,float) and -1e18 <= value <= 1e18 and math.isfinite(value)


def validate_rules(value, partial=False):
    if not isinstance(value, dict) or set(value)-set(SPECS):
        raise ValueError('Неизвестный триггер')
    result = {}
    for key, raw in value.items():
        if not isinstance(raw,dict) or set(raw)-set(defaults()[key]):
            raise ValueError('Некорректное правило')
        rule = {**defaults()[key], **raw}
        if type(rule['enabled']) is not bool or rule['severity'] not in SEVERITIES:
            raise ValueError('Некорректный статус или важность')
        if type(rule['duration']) is not int or not 0 <= rule['duration'] <= 86400:
            raise ValueError('Длительность должна быть 0–86400 сек.')
        t,r = rule['threshold'],rule['recovery']
        if not number(t) or not number(r) or min(t,r)<0:
            raise ValueError('Некорректные пороги')
        if key in BINARY:
            if (t,r)!=(1,0): raise ValueError('Для статуса пороги фиксированы')
        elif SPECS[key][7]=='high' and r>=t or SPECS[key][7]=='low' and r<=t:
            raise ValueError('Порог восстановления должен отличаться от порога проблемы')
        if SPECS[key][1]=='%' and max(t,r)>100:
            raise ValueError('Процент должен быть 0–100')
        targets=rule['targets']
        if not isinstance(targets,list) or len(targets)>128 or any(not isinstance(x,str) or not 1<=len(x)<=256 or any(ord(c)<32 for c in x) for x in targets):
            raise ValueError('Некорректный список объектов')
        if rule['enabled'] and key in TARGET_REQUIRED and not targets:
            raise ValueError('Выберите наблюдаемые объекты')
        result[key] = raw if partial else rule
    return result


def effective_rules(settings, host_id):
    return {key:{**rule,**settings.rules.get(key,{}),**settings.host_rules.get(str(host_id),{}).get(key,{})}
            for key,rule in defaults().items()}


def observations(host, now):
    """Yield rule, object, value, observation time. No inference from unsupported fields."""
    if not host.last_seen:
        return
    offline=host.last_seen+timedelta(seconds=30)<=now
    yield 'offline','',int(offline),now
    if offline:
        return
    m,at=host.latest,host.last_seen
    for key in ('cpu','ram','swap','disk','uptime'):
        yield key,'',m.get(key),at
    for key in ('rx','tx'):
        v=m.get(key)
        yield key,'',v*8/1e6 if number(v) else None,at
    cores=host.inventory.get('logical_cores')
    load=m.get('load')
    yield 'load','',load/cores if number(load) and number(cores) and cores>0 else None,at
    for row in m.get('disks',[]):
        target=row.get('mount')
        if not target: continue
        if target!='/': yield 'disk_mount',target,row.get('percent'),at
        free=row.get('free')
        yield 'disk_free',target,free/2**30 if number(free) else None,at
    for row in m.get('interfaces',[]):
        target=row.get('name')
        if not target: continue
        up=row.get('up')
        yield 'interface_down',target,int(not up) if type(up) is bool else None,at
        for key in ('rx','tx'):
            v=row.get(key)
            yield 'interface_'+key,target,v*8/1e6 if number(v) else None,at
        for key in ('errors_in','errors_out'):
            yield 'interface_'+key,target,row.get(key),at
    devices=m.get('devices')
    if isinstance(devices,dict):
        for key,row in devices.items():
            if isinstance(key,str) and key.startswith('iface:') and isinstance(row,dict) and 'err' in row:
                yield 'interface_errors',key,row.get('err'),at
    for module, data in m.get('modules',{}).items():
        status=data.get('status')
        if status in ('ok','error','unavailable'):
            yield 'module_unavailable',module,int(status!='ok'),at
        if status!='ok':
            continue
        collected=data.get('collected_at')
        if not number(collected) or abs(now.timestamp()-collected)>180:
            continue
        for row in data.get('rows',[]):
            target=row.get('name')
            if not target: continue
            if module=='docker':
                state=row.get('state')
                yield 'docker_stopped',target,int(state!='running') if state in ('running','exited','dead','created','paused','restarting','removing') else None,at
                health=row.get('health')
                yield 'docker_health',target,int(health=='unhealthy') if health in ('healthy','unhealthy') else None,at
                yield 'docker_restarts',target,row.get('restarts'),at
                yield 'docker_container_memory_high',target,row.get('mem_percent'),at
            elif module=='systemd':
                state=row.get('active')
                yield 'systemd_failed',target,int(state=='failed') if state in ('active','failed','inactive','activating','deactivating','reloading') else None,at
                yield 'systemd_inactive',target,int(state!='active') if state in ('active','failed','inactive') else None,at
                yield 'systemd_restarts',target,row.get('restarts'),at
            elif module=='temperatures':
                yield 'temperature_high',target,row.get('temp'),at
            elif module=='ssh':
                yield 'ssh_failed_logins',target,row.get('failed'),at
            elif module=='smart':
                yield 'disk_reallocated',target,row.get('reallocated'),at
                yield 'disk_pending',target,row.get('pending'),at
                yield 'disk_wear_low',target,row.get('wear'),at
                critical=row.get('critical')
                yield 'disk_smart_critical',target,int(critical) if type(critical) is bool else None,at
            elif module=='updates':
                yield 'os_updates_available',target,row.get('count'),at
            elif module=='power':
                if row.get('type')!='Battery': continue
                yield 'battery_low',target,row.get('percent'),at
                status=row.get('status')
                if status=='Discharging':
                    yield 'power_lost',target,1,at
                elif status in ('Charging','Full','Not charging'):
                    yield 'power_lost',target,0,at


def classify(key, rule, value):
    if not number(value):
        return None
    if SPECS[key][7]=='low':
        return 'bad' if value<=rule['threshold'] else 'good' if value>=rule['recovery'] else 'neutral'
    return 'bad' if value>=rule['threshold'] else 'good' if value<=rule['recovery'] else 'neutral'
