import hashlib
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from .models import Host, Problem, AlertSettings, Notification
from .alert_rules import SPECS, SEVERITIES, SERVER_RULES, defaults, effective_rules, observations, classify
from .postgres_stats import collect as postgres_collect


def settings_row():
    return AlertSettings.objects.get_or_create(pk=1)[0]


def recipient_key(recipient):
    return str(recipient['chat_id'])+':'+str(recipient.get('thread_id') or '')


def matches(recipient, problem, kind):
    delivery_flag = 'opened' if kind.startswith('update') else kind
    hosts = (problem.evidence.get('hosts',[]) if problem.rule=='website_group' else [problem.host_id])
    return (recipient.get('enabled',True) and recipient.get(delivery_flag,True)
            and (not recipient.get('hosts') or any(h in recipient['hosts'] for h in hosts))
            and (not recipient.get('rules') or problem.rule in recipient['rules'])
            and SEVERITIES.index(problem.severity)>=SEVERITIES.index(recipient.get('severity','info')))


def display_value(value, rule):
    if value is None: return '—'
    if rule in ('offline','interface_down','docker_stopped','docker_health','systemd_failed','systemd_inactive','module_unavailable'):
        return 'проблема' if value else 'норма'
    return f'{value:.2f}'.rstrip('0').rstrip('.')+' '+SPECS[rule][1]


def enqueue(problem, kind, settings, now):
    if not settings.enabled or not settings.token_encrypted:
        return
    title = '🔴 OSPulse — ПРОБЛЕМА' if kind=='opened' else '🟢 OSPulse — ВОССТАНОВЛЕНИЕ'
    if kind.startswith('update'):
        title = 'OSPulse — обновление общего инцидента'
    server = problem.host.name if problem.host_id else ('сервер мониторинга' if problem.host is None and problem.rule in SERVER_RULES else 'без привязки')
    lines = [title, '', 'Сервер: '+server, 'Проблема: '+problem.title,
             'Важность: '+problem.severity]
    if problem.target: lines.append('Объект: '+problem.target)
    if problem.rule.startswith('website_'):
        ev = problem.evidence
        lines += [ev.get('origin',''), ', '.join(ev.get('sites',[]))]
        for p in ev.get('points',[]):
            lines.append(f"{p['source']} · {p['error'] or 'OK'} · HTTP {p['http'] or '—'} · {p['ms'] if p['ms'] is not None else '—'} мс")
    else:
        lines += ['Значение: '+display_value(problem.value,problem.rule),
              'Порог: '+display_value(problem.threshold,problem.rule)]
    if kind=='resolved' and problem.opened_at:
        seconds=max(0,int((now-problem.opened_at).total_seconds()))
        lines.append(f'Длительность: {seconds//3600} ч. {seconds%3600//60} мин. {seconds%60} сек.')
    lines.append('Время (UTC): '+now.strftime('%d.%m.%Y %H:%M:%S'))
    link=settings.public_url.rstrip('/')+f'/servers/{problem.host_id}/' if settings.public_url and problem.host_id else ''
    if settings.public_url and problem.rule.startswith('website_'):
        link=settings.public_url.rstrip('/')+'/sites/?log=1&cycle='+str(problem.evidence.get('cycle',''))
    for recipient in settings.recipients:
        recovery_only=(kind=='opened' and not recipient.get('opened',True) and matches(recipient,problem,'resolved'))
        if not recovery_only and not matches(recipient,problem,kind):
            continue
        key=recipient_key(recipient)
        # Recovery is only delivered to recipients that were queued an opening.
        if kind=='resolved' and not Notification.objects.filter(problem=problem,kind='opened',recipient_key=key).exists():
            continue
        Notification.objects.get_or_create(problem=problem,kind=kind,recipient_key=key,defaults={
            'recipient':recipient['chat_id'],'thread_id':recipient.get('thread_id'),'text':'\n'.join(lines)[:4000],
            'link':link,'next_attempt':now,
            'state':'skipped' if recovery_only else 'pending',
            'error':'Открытие отключено получателем' if recovery_only else ''})


def key_for(rule,target):
    return hashlib.sha256((rule+'\0'+target).encode()).hexdigest()


def evaluate(host, settings, now):
    rules=effective_rules(settings,host.pk)
    live={p.key:p for p in Problem.objects.exclude(rule__startswith='website_').filter(host=host,state__in=['pending','active'])}
    seen=set()
    for rule_id,target,value,observed in observations(host,now):
        rule=rules[rule_id]
        if not rule['enabled'] or rule['targets'] and target not in rule['targets']:
            continue
        key=key_for(rule_id,target)
        if key in seen: continue
        seen.add(key)
        p=live.get(key)
        status=classify(rule_id,rule,value)
        if status is None:
            if p and p.state=='pending': p.delete()
            continue
        if not p:
            if status!='bad': continue
            p=Problem.objects.create(host=host,key=key,rule=rule_id,target=target,
                title=SPECS[rule_id][0],severity=rule['severity'],since=observed,
                last_observed=observed,value=value,threshold=rule['threshold'])
        elif observed < p.last_observed:
            continue
        p.value=value
        p.last_observed=observed
        p.threshold=rule['threshold'] if p.state=='pending' else p.threshold
        if p.state=='pending':
            if status!='bad':
                p.delete()
                continue
            if (observed-p.since).total_seconds()>=rule['duration']:
                p.state='active'
                p.opened_at=now
                p.severity=rule['severity']
                p.save()
                enqueue(p,'opened',settings,now)
                continue
        elif status=='good':
            p.state='resolved'
            p.resolved_at=now
            p.threshold=rule['recovery']
            p.save()
            enqueue(p,'resolved',settings,now)
            continue
        p.save(update_fields=['value','last_observed','threshold'])
    for key,p in live.items():
        rule=rules[p.rule]
        if not rule['enabled'] or rule['targets'] and p.target not in rule['targets']:
            if p.state=='pending': p.delete()
            else:
                p.state='cancelled'
                p.resolved_at=now
                p.save(update_fields=['state','resolved_at'])
        elif key not in seen and p.state=='pending':
            p.delete()
        # Missing measurements never close active problems.


def evaluate_server(settings, now):
    """Server-level rules (monitoring database size). Missing data never closes a problem."""
    rules = {key:{**rule,**settings.rules.get(key,{})} for key,rule in defaults().items()}
    rule_id = 'postgres_database_large'
    rule = rules[rule_id]
    live = Problem.objects.filter(host__isnull=True, rule=rule_id, state__in=['pending','active']).order_by('pk').first()
    if not rule['enabled']:
        if live:
            if live.state == 'pending':
                live.delete()
            else:
                live.state = 'cancelled'
                live.resolved_at = now
                live.save(update_fields=['state','resolved_at'])
        return
    stats = postgres_collect()
    if stats['status'] != 'ok':
        return
    value = stats['size_bytes'] / 2**30
    key = key_for(rule_id, stats['database'])
    status = classify(rule_id, rule, value)
    if status is None:
        return
    if not live:
        if status != 'bad':
            return
        live = Problem.objects.create(host=None, key=key, rule=rule_id, target=stats['database'],
            title=SPECS[rule_id][0], severity=rule['severity'], since=now, last_observed=now,
            value=value, threshold=rule['threshold'])
    elif live.key != key:
        live.target = stats['database']
        live.key = key
    if live.state == 'pending':
        if status != 'bad':
            live.delete()
            return
        if (now-live.since).total_seconds() >= rule['duration']:
            live.state = 'active'
            live.opened_at = now
            live.severity = rule['severity']
            live.save()
            enqueue(live,'opened',settings,now)
            return
    elif status == 'good':
        live.state = 'resolved'
        live.resolved_at = now
        live.threshold = rule['recovery']
        live.save()
        enqueue(live,'resolved',settings,now)
        return
    live.value = value
    live.last_observed = now
    live.save(update_fields=['value','last_observed'])


def scan_problems(now=None):
    now=now or timezone.now()
    settings_row()
    for pk in Host.objects.filter(last_seen__isnull=False).values_list('pk',flat=True).iterator():
        with transaction.atomic():
            settings=AlertSettings.objects.select_for_update().get(pk=1)
            host=Host.objects.select_for_update().filter(pk=pk).first()
            if host: evaluate(host,settings,now)
    with transaction.atomic():
        settings=AlertSettings.objects.select_for_update().get(pk=1)
        evaluate_server(settings,now)
