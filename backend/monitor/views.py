import hashlib
import ipaddress
import math
from datetime import timedelta
from django.utils import timezone
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view,permission_classes,authentication_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from .models import AgentCommand, Host,Sample,AvailabilityEvent
from .logs import command_event_message, record_command_event
from .history import history, PERIODS
from .availability import observe_ingest
from .extended import extended, clean_devices
from .postgres_stats import collect as collect_postgres_stats
from .versions import valid_agent_version
def summary(h):
    return {'id':h.pk,'name':h.name,'ip_address':h.latest.get('ip_address'),'agent_version':h.agent_version,'command_protocol':h.command_protocol,'last_seen':h.last_seen,'status':'waiting' if not h.last_seen else ('online' if h.last_seen>timezone.now()-timedelta(seconds=30) else 'offline'),'online':bool(h.last_seen and h.last_seen>timezone.now()-timedelta(seconds=30)),'metrics':h.latest,'inventory':h.inventory}
@api_view(['GET'])
def hosts(request): return Response([summary(h) for h in Host.objects.order_by('name')])
@api_view(['GET'])
def detail(request,pk):
    h=get_object_or_404(Host,pk=pk)
    rows=Sample.objects.filter(host=h).order_by('-timestamp')[:120]
    return Response({**summary(h),'history':[{'time':s.timestamp,**s.metrics} for s in reversed(list(rows))]})
@api_view(['GET'])
def host_history(request,pk):
    host=get_object_or_404(Host,pk=pk)
    period=request.query_params.get('period','10m')
    if period not in PERIODS:
        return Response({'error':'Invalid period'},status=400)
    return Response(history(host,period))

@api_view(['GET'])
def availability(request,pk):
    host=get_object_or_404(Host,pk=pk)
    events=list(AvailabilityEvent.objects.filter(host=host).order_by('-timestamp','-pk')[:200])
    return Response([{'time':e.timestamp,'online':e.online} for e in reversed(events)])

def finish_update_batch(batch):
    pending = batch.commands.filter(status__in=['queued', 'delivered', 'updating']).exists()
    if not pending and batch.active:
        batch.active = False
        batch.finished_at = timezone.now()
        batch.save(update_fields=['active', 'finished_at'])


def update_command_progress(host, agent_version, now):
    # The nullable batch relation cannot be included in PostgreSQL FOR UPDATE.
    # Load the batch lazily only when a command actually belongs to a batch.
    commands = AgentCommand.objects.select_for_update().filter(
        host=host, command_type='UPDATE_AGENT', status__in=['queued', 'delivered', 'updating'],
    )
    for command in commands:
        target = command.params.get('target_version', '')
        current = tuple(int(part) for part in agent_version.split('.')) if agent_version else ()
        expected = tuple(int(part) for part in target.split('.')) if target else ()
        if expected and current >= expected:
            command.status = 'succeeded'
            command.result = {'agent_version': agent_version}
            command.finished_at = now
            command.save(update_fields=['status', 'result', 'finished_at'])
            record_command_event(
                command, 'success', command_event_message(command, 'success'),
                {'agent_version': agent_version},
            )
            if command.batch_id:
                finish_update_batch(command.batch)
        elif command.delivered_at and command.delivered_at < now - timedelta(minutes=15):
            command.status = 'failed'
            command.error = 'update_timeout'
            command.finished_at = now
            command.save(update_fields=['status', 'error', 'finished_at'])
            record_command_event(
                command, 'error', command_event_message(command, 'error'),
                {'error': command.error},
            )
            if command.batch_id:
                finish_update_batch(command.batch)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def ingest(request):
    auth=request.headers.get('Authorization','')
    if not auth.startswith('Bearer ') or len(auth)>256: return Response(status=401)
    h=Host.objects.filter(token_hash=hashlib.sha256(auth[7:].encode()).hexdigest(),token_active=True).first()
    if not h: return Response(status=401)
    d=request.data
    if not isinstance(d,dict): return Response(status=400)
    if 'command_protocol' in d and (type(d['command_protocol']) is not int or d['command_protocol'] not in (0, 1, 2)):
        return Response({'error': 'command_protocol'}, status=400)
    if 'agent_version' in d and not valid_agent_version(d['agent_version']):
        return Response(
            {'error': 'agent_version', 'detail': 'Expected CalVer YY.MM.DD.N (max 64 characters).'},
            status=400,
        )
    metrics={}
    for k in ('cpu','ram','swap','disk','rx','tx','uptime','load'):
        v=d.get(k)
        if type(v) not in (int,float) or v<0 or v>1e18 or not math.isfinite(v) or (k in ('cpu','ram','swap','disk') and v>100): return Response({'error':k},status=400)
        metrics[k]=v
    metrics['os']=str(d.get('os',''))[:128]
    try:
        extra=extended(d)
    except ValueError:
        return Response({'error':'extended_metrics'},status=400)
    try:
        devices=clean_devices(d.get('devices'))
    except ValueError:
        return Response({'error':'devices'},status=400)
    if devices:
        metrics['devices']=devices
    client_ip=request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR', '')
    try:
        client_ip=str(ipaddress.ip_address(client_ip.strip()))
    except ValueError:
        client_ip=None
    latest={**metrics,**{k:v for k,v in extra.items() if k!='inventory'}}
    if client_ip:
        latest['ip_address']=client_ip
    updates={'latest':latest,'last_seen':timezone.now()}
    if 'inventory' in extra:
        updates['inventory']=extra['inventory']
    if 'agent_version' in d:
        updates['agent_version']=d['agent_version']
    if 'command_protocol' in d:
        updates['command_protocol']=d['command_protocol']
    with transaction.atomic():
        locked=Host.objects.select_for_update().filter(pk=h.pk,token_hash=h.token_hash,token_active=True).first()
        if locked is None:
            return Response(status=401)
        updates['last_seen']=timezone.now()
        observe_ingest(locked,updates['last_seen'])
        Host.objects.filter(pk=h.pk).update(**updates)
        Sample.objects.create(host=h,metrics=metrics)
        now = timezone.now()
        AgentCommand.objects.filter(
            host=locked, status='delivered', delivered_at__lt=now - timedelta(minutes=2),
            attempts__lt=3,
        ).update(status='queued', delivered_at=None)
        expired_commands = AgentCommand.objects.select_for_update().filter(
            host=locked, status='delivered', delivered_at__lt=now - timedelta(minutes=2),
            attempts__gte=3,
        )
        for command in expired_commands:
            command.status = 'failed'
            command.error = 'delivery_timeout'
            command.finished_at = now
            command.save(update_fields=['status', 'error', 'finished_at'])
            record_command_event(
                command, 'error', command_event_message(command, 'error'),
                {'error': command.error},
            )
        update_command_progress(locked, d.get('agent_version', locked.agent_version or ''), now)
        commands = list(AgentCommand.objects.select_for_update().filter(
            host=locked, status='queued', attempts__lt=3,
        ).order_by('created_at')[:5]) if locked.command_protocol >= 1 else []
        for command in commands:
            command.status = 'delivered'
            command.delivered_at = now
            command.attempts += 1
            command.save(update_fields=['status', 'delivered_at', 'attempts'])
    return Response({'ok':True, 'commands':[{
        'id':str(command.pk), 'type':command.command_type, 'params':command.params,
    } for command in commands]})


@api_view(['GET'])
def postgres_stats(request):
    """Read-only size statistics of the monitoring server's own PostgreSQL database."""
    return Response(collect_postgres_stats())


@api_view(['GET'])
def dockers(request):
    """Return the latest Docker inventory without querying remote Docker daemons."""
    now = timezone.now()
    result = []
    for host in Host.objects.order_by('name'):
        module = (host.latest.get('modules') or {}).get('docker') or {}
        result.append({'id': host.pk, 'name': host.name,
                       'online': bool(host.last_seen and host.last_seen > now - timedelta(seconds=30)),
                       'last_seen': host.last_seen, 'docker': module})
    return Response(result)
