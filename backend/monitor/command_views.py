from datetime import timedelta

from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone

from config.version import VERSION
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import BasePermission, AllowAny, IsAdminUser
from rest_framework.response import Response

from .models import AgentCommand, AgentUpdateBatch, Host, LogEvent
from .logs import command_event_message, record_command_event
from .tokens import token_digest
from .versions import valid_agent_version


class CommandAdministrator(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user.is_authenticated and user.is_active and user.is_staff and user.is_superuser)


def private(data, status=200):
    return Response(data, status=status, headers={'Cache-Control': 'no-store'})


def serialize(command):
    return {
        'id': str(command.pk), 'type': command.command_type,
        'label': command.get_command_type_display(), 'status': command.status,
        'params': command.params, 'result': command.result, 'error': command.error,
        'attempts': command.attempts, 'created_at': command.created_at,
        'delivered_at': command.delivered_at, 'finished_at': command.finished_at,
    }


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([CommandAdministrator])
def host_commands(request, pk):
    if request.method == 'GET':
        host = get_object_or_404(Host, pk=pk)
        rows = host.commands.all()[:30]
        return private({'csrf_token': get_token(request), 'commands': [serialize(row) for row in rows]})
    data = request.data if isinstance(request.data, dict) else {}
    command_type = data.get('type')
    allowed = {key for key, _ in AgentCommand.TYPES}
    if command_type not in allowed:
        return private({'error': 'Неизвестная команда.'}, 400)
    with transaction.atomic():
        host = get_object_or_404(Host.objects.select_for_update(), pk=pk)
        if not host.token_active:
            return private({'error': 'У узла отозван токен.'}, 409)
        required_protocol = 2 if command_type == 'UPDATE_AGENT' else 1
        if host.command_protocol < required_protocol:
            return private({'error': 'Сначала обновите агент: он не поддерживает эту команду.'}, 409)
        if host.commands.filter(status__in=['queued', 'delivered', 'updating']).exists():
            return private({'error': 'У узла уже есть невыполненная команда.'}, 409)
        command = AgentCommand.objects.create(
            host=host, command_type=command_type,
            params={'target_version': VERSION} if command_type == 'UPDATE_AGENT' else {},
        )
        record_command_event(command, 'queued', command_event_message(command, 'queued'))
    return private(serialize(command), 201)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def command_result(request, command_id):
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer ') or len(auth) > 256:
        return private({'error': 'Unauthorized'}, 401)
    host = Host.objects.filter(
        token_hash=token_digest(auth[7:]), token_active=True,
    ).first()
    if host is None:
        return private({'error': 'Unauthorized'}, 401)
    data = request.data if isinstance(request.data, dict) else {}
    status = data.get('status')
    if status not in ('updating', 'succeeded', 'failed'):
        return private({'error': 'Invalid status'}, 400)
    result = data.get('result', {})
    error = data.get('error', '')
    if not isinstance(result, dict) or len(str(result)) > 8192 or not isinstance(error, str) or len(error) > 256:
        return private({'error': 'Invalid result'}, 400)
    with transaction.atomic():
        command = AgentCommand.objects.select_for_update().filter(
            pk=command_id, host=host, status__in=['delivered', 'updating'],
        ).first()
        if command is None:
            return private({'error': 'Command not found or already completed'}, 404)
        if status == 'updating' and command.command_type != 'UPDATE_AGENT':
            return private({'error': 'Only agent updates can enter updating state'}, 400)
        if status == 'succeeded' and command.command_type == 'UPDATE_AGENT':
            return private({'error': 'Agent update completion is confirmed by heartbeat'}, 400)
        command.status = status
        command.result = result
        command.error = error
        if status in ('succeeded', 'failed'):
            command.finished_at = timezone.now()
        command.save(update_fields=['status', 'result', 'error', 'finished_at'])
        event_status = 'updating' if status == 'updating' else ('success' if status == 'succeeded' else 'error')
        details = {'error': error} if error else {}
        if command.command_type == 'UPDATE_AGENT' and result.get('agent_version'):
            details['agent_version'] = result['agent_version']
        record_command_event(
            command, event_status, command_event_message(command, event_status), details,
        )
        if command.batch_id:
            from .views import finish_update_batch
            finish_update_batch(command.batch)
    return private({'ok': True})


def serialize_batch(batch):
    now = timezone.now()
    with transaction.atomic():
        for command in batch.commands.select_for_update().select_related('host').filter(
            status='queued', created_at__lt=now - timedelta(minutes=15),
        ):
            command.status = 'unavailable'
            command.error = 'Узел не получил команду за 15 минут.'
            command.finished_at = now
            command.save(update_fields=['status', 'error', 'finished_at'])
            record_command_event(
                command, 'warning', command_event_message(command, 'warning'),
                {'reason': command.error},
            )
        for command in batch.commands.select_for_update().select_related('host').filter(
            status__in=['delivered', 'updating'],
            delivered_at__lt=now - timedelta(minutes=15),
        ):
            command.status = 'failed'
            command.error = 'update_timeout'
            command.finished_at = now
            command.save(update_fields=['status', 'error', 'finished_at'])
            record_command_event(
                command, 'error', command_event_message(command, 'error'),
                {'error': command.error},
            )
        from .views import finish_update_batch
        finish_update_batch(batch)
    rows = []
    for command in batch.commands.select_related('host').order_by('host__name'):
        rows.append({
            'host_id': command.host_id, 'host_name': command.host.name,
            'agent_version': command.host.agent_version,
            'status': command.status, 'error': command.error,
            'result': command.result, 'created_at': command.created_at,
        })
    counts = {}
    for row in rows:
        counts[row['status']] = counts.get(row['status'], 0) + 1
    return {
        'id': str(batch.pk), 'target_version': batch.target_version,
        'active': batch.active, 'created_at': batch.created_at,
        'finished_at': batch.finished_at, 'total': len(rows),
        'counts': counts, 'hosts': rows,
    }


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([CommandAdministrator])
def agent_updates(request):
    if request.method == 'GET':
        batch = AgentUpdateBatch.objects.order_by('-created_at').first()
        return private({'batch': serialize_batch(batch) if batch else None})

    target_version = VERSION
    if not valid_agent_version(target_version):
        return private({'error': 'Некорректная версия агента на сервере.'}, 500)
    parts = tuple(int(part) for part in target_version.split('.'))
    try:
        with transaction.atomic():
            batch = AgentUpdateBatch.objects.create(target_version=target_version)
            now = timezone.now()
            hosts = Host.objects.select_for_update().order_by('name')
            for host in hosts:
                current_parts = (
                    tuple(int(part) for part in host.agent_version.split('.'))
                    if host.agent_version else ()
                )
                if not host.token_active or not host.last_seen or host.last_seen < now - timedelta(seconds=30):
                    status, error = 'unavailable', 'Узел не отвечает или токен отозван.'
                elif host.command_protocol < 2:
                    status, error = 'unsupported', 'Требуется предварительное обновление агента.'
                elif current_parts >= parts:
                    status, error = 'current', ''
                elif host.commands.filter(status__in=['queued', 'delivered', 'updating']).exists():
                    status, error = 'busy', 'У узла уже выполняется другая команда.'
                else:
                    status, error = 'queued', ''
                command = AgentCommand.objects.create(
                    host=host, batch=batch, command_type='UPDATE_AGENT',
                    params={'target_version': target_version}, status=status, error=error,
                    finished_at=now if status not in ('queued',) else None,
                )
                event_status = 'queued' if status == 'queued' else ('success' if status == 'current' else 'warning')
                record_command_event(
                    command, event_status, command_event_message(command, event_status),
                    {'reason': error} if error else {},
                )
            from .views import finish_update_batch
            finish_update_batch(batch)
    except IntegrityError:
        return private({'error': 'Массовое обновление уже выполняется.'}, 409)
    return private(serialize_batch(batch), 201)


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([CommandAdministrator])
def agent_update_detail(request, batch_id):
    batch = get_object_or_404(AgentUpdateBatch, pk=batch_id)
    return private(serialize_batch(batch))


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAdminUser])
def logs(request):
    rows = LogEvent.objects.select_related('host').all()
    host = request.query_params.get('host')
    status = request.query_params.get('status')
    event_type = request.query_params.get('type')
    if host and host.isdigit():
        rows = rows.filter(host_id=int(host))
    if status in {'info', 'running', 'success', 'warning', 'error'}:
        rows = rows.filter(status=status)
    if event_type and len(event_type) <= 32:
        rows = rows.filter(event_type=event_type)
    try:
        page = max(1, int(request.query_params.get('page', '1')))
    except (TypeError, ValueError):
        page = 1
    page_size = 50
    total = rows.count()
    events = rows[(page - 1) * page_size:page * page_size]
    return private({
        'results': [{
            'id': event.pk, 'time': event.created_at, 'host_id': event.host_id,
            'host': event.host.name if event.host else '', 'type': event.event_type,
            'status': event.status, 'message': event.message, 'details': event.details,
        } for event in events],
        'total': total, 'page': page, 'page_size': page_size,
        'pages': max(1, (total + page_size - 1) // page_size),
        'hosts': [{'id': host.pk, 'name': host.name} for host in Host.objects.order_by('name')],
    })
