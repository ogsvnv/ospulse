import re
from urllib.parse import urlsplit
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from .models import Host, Problem, Notification, AlertSettings
from .alert_rules import SPECS, SEVERITIES, BINARY, TARGET_REQUIRED, defaults, validate_rules
from .alerts import settings_row, recipient_key
from .telegram_delivery import encrypt, validate_proxy


class Superuser(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.is_active and request.user.is_superuser)


def validate_recipients(data):
    if not isinstance(data,list) or len(data)>32: raise ValueError('До 32 получателей')
    result=[];seen=set()
    for item in data:
        if not isinstance(item,dict): raise ValueError('Некорректный получатель')
        chat=item.get('chat_id')
        if not isinstance(chat,str) or not re.fullmatch(r'-?[1-9][0-9]{0,19}',chat):
            raise ValueError('Chat ID должен быть числовой строкой')
        thread=item.get('thread_id')
        if thread is not None and (type(thread) is not int or not 1<=thread<=2147483647):
            raise ValueError('Некорректный ID темы')
        hosts=item.get('hosts',[])
        rules=item.get('rules',[])
        severity=item.get('severity','info')
        if not isinstance(hosts,list) or len(hosts)>1000 or any(type(h) is not int or h<=0 or h>2**63-1 for h in hosts):
            raise ValueError('Некорректные узлы')
        if not isinstance(rules,list) or any(not isinstance(r,str) or r not in SPECS for r in rules):
            raise ValueError('Некорректные типы событий')
        if severity not in SEVERITIES: raise ValueError('Некорректная важность')
        r=dict(chat_id=chat,thread_id=thread,hosts=list(dict.fromkeys(hosts)),rules=list(dict.fromkeys(rules)),severity=severity)
        for flag in ('enabled','opened','resolved'):
            r[flag]=item.get(flag,True)
            if type(r[flag]) is not bool: raise ValueError('Некорректный переключатель')
        key=recipient_key(r)
        if key in seen: raise ValueError('Получатели не должны повторяться')
        seen.add(key);result.append(r)
    return result


def public_url(value):
    if not value:return ''
    if not isinstance(value,str) or len(value)>512 or '\\' in value or any(c.isspace() or ord(c)<32 for c in value):
        raise ValueError('Некорректный HTTPS адрес')
    p=urlsplit(value)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.path not in ('','/'):
        raise ValueError('Требуется HTTPS origin OSPulse')
    _=p.port
    return value.rstrip('/')


def config_data(cfg):
    return {'enabled':cfg.enabled,'has_token':bool(cfg.token_encrypted),'has_proxy':bool(cfg.proxy_encrypted),
            'public_url':cfg.public_url,'recipients':cfg.recipients,
            'rules':{key:{**r,**cfg.rules.get(key,{})} for key,r in defaults().items()},
            'host_rules':cfg.host_rules,
            'specs':{k:{'label':v[0],'unit':v[1],'direction':v[7],'binary':k in BINARY,'target_required':k in TARGET_REQUIRED} for k,v in SPECS.items()},
            'hosts':list(Host.objects.order_by('name').values('id','name'))}


@api_view(['GET','PUT'])
@permission_classes([Superuser])
def configuration(request):
    if request.method=='GET':return Response(config_data(settings_row()))
    data=request.data
    if not isinstance(data,dict): return Response({'error':'Некорректные настройки'},status=400)
    try:
        with transaction.atomic():
            settings_row()
            cfg=AlertSettings.objects.select_for_update().get(pk=1)
            old_token=cfg.token_encrypted
            if 'enabled' in data:
                if type(data['enabled']) is not bool: raise ValueError('Некорректный статус')
                cfg.enabled=data['enabled']
            if 'token' in data:
                token=data['token']
                if not isinstance(token,str) or token and not re.fullmatch(r'[0-9]{5,20}:[A-Za-z0-9_-]{20,128}',token):
                    raise ValueError('Некорректный токен бота')
                cfg.token_encrypted=encrypt(token)
            if 'proxy' in data: cfg.proxy_encrypted=encrypt(validate_proxy(data['proxy']))
            if 'public_url' in data:cfg.public_url=public_url(data['public_url'])
            if 'recipients' in data:cfg.recipients=validate_recipients(data['recipients'])
            if 'rules' in data:cfg.rules=validate_rules(data['rules'])
            if 'host_rules' in data:
                overrides=data['host_rules']
                if not isinstance(overrides,dict) or len(overrides)>1000:raise ValueError('Некорректные правила узлов')
                checked={}
                for pk,rules in overrides.items():
                    if not isinstance(pk,str) or not re.fullmatch(r'[1-9][0-9]{0,18}',pk) or int(pk)>2**63-1 or not Host.objects.filter(pk=int(pk)).exists():
                        raise ValueError('Неизвестный узел')
                    checked[pk]=validate_rules(rules)
                cfg.host_rules=checked
            if cfg.enabled and (not cfg.token_encrypted or not cfg.recipients):
                raise ValueError('Укажите токен и получателей')
            cfg.save()
            if not cfg.enabled or old_token!=cfg.token_encrypted:
                Notification.objects.filter(state__in=['pending','retry']).update(state='skipped',error='Настройки доставки изменены')
            return Response(config_data(cfg))
    except (ValueError,TypeError):
        return Response({'error':'Проверьте токен, прокси, получателей и параметры правил'},status=400)


@api_view(['GET'])
def problems(request):
    qs=Problem.objects.exclude(state='pending').select_related('host').order_by('-since','-pk')
    state=request.query_params.get('state')
    if state in ('active','resolved','cancelled'):qs=qs.filter(state=state)
    host=request.query_params.get('host')
    if host and host.isdigit() and len(host)<19:qs=qs.filter(host_id=int(host))
    return Response([{'id':p.pk,'host_id':p.host_id,'host':p.host.name if p.host_id else '', 'site':p.site_id, 'parent':p.parent_id, 'evidence':p.evidence,'rule':p.rule,'target':p.target,
                      'title':p.title,'severity':p.severity,'state':p.state,'value':p.value,'threshold':p.threshold,
                      'unit':SPECS.get(p.rule,('', ''))[1],'since':p.since,'opened_at':p.opened_at,
                      'resolved_at':p.resolved_at,'last_observed':p.last_observed,'acknowledged_at':p.acknowledged_at}
                     for p in qs[:500]])


@api_view(['POST'])
@permission_classes([Superuser])
def acknowledge(request,pk):
    if not Problem.objects.filter(pk=pk,state='active').update(acknowledged_at=timezone.now()):
        return Response(status=404)
    return Response({'ok':True})


@api_view(['GET'])
@permission_classes([Superuser])
def notifications(request):
    qs=Notification.objects.select_related('problem__host').order_by('-created_at','-pk')
    state=request.query_params.get('state')
    if state in ('pending','retry','sending','sent','failed','skipped'):qs=qs.filter(state=state)
    host=request.query_params.get('host')
    if host and host.isdigit() and len(host)<19:qs=qs.filter(problem__host_id=int(host))
    recipient=request.query_params.get('recipient')
    if recipient:qs=qs.filter(recipient=recipient[:64])
    return Response([{'id':n.pk,'host':n.problem.host.name if n.problem and n.problem.host_id else '', 'kind':n.kind,
                      'recipient':n.recipient,'state':n.state,'attempts':n.attempts,'created_at':n.created_at,
                      'next_attempt':n.next_attempt,'sent_at':n.sent_at,'error':n.error}
                     for n in qs[:500]])


@api_view(['POST'])
@permission_classes([Superuser])
def test_notification(request):
    with transaction.atomic():
        settings_row()
        cfg=AlertSettings.objects.select_for_update().get(pk=1)
        if not cfg.token_encrypted:return Response({'error':'Сначала сохраните токен'},status=400)
        key=request.data.get('recipient_key') if isinstance(request.data,dict) else None
        r=next((r for r in cfg.recipients if recipient_key(r)==key and r.get('enabled',True)),None)
        if not r:return Response({'error':'Выберите получателя'},status=400)
        now=timezone.now()
        from datetime import timedelta
        if Notification.objects.filter(kind='test',created_at__gt=now-timedelta(seconds=10)).exists():
            return Response({'error':'Повторите через 10 секунд'},status=429)
        n=Notification.objects.create(kind='test',recipient=r['chat_id'],thread_id=r.get('thread_id'),
            recipient_key=key,text='✅ OSPulse — тестовое уведомление',next_attempt=now)
        return Response({'id':n.pk,'state':n.state},status=202)
