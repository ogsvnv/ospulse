from django.db import transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import BasePermission, AllowAny
from rest_framework.response import Response

from .models import AgentCommand, Host
from .tokens import token_digest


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
        'result': command.result, 'error': command.error,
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
        if host.command_protocol < 1:
            return private({'error': 'Сначала обновите агент: он не поддерживает команды.'}, 409)
        if host.commands.filter(status__in=['queued', 'delivered']).exists():
            return private({'error': 'У узла уже есть невыполненная команда.'}, 409)
        command = AgentCommand.objects.create(host=host, command_type=command_type)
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
    if status not in ('succeeded', 'failed'):
        return private({'error': 'Invalid status'}, 400)
    result = data.get('result', {})
    error = data.get('error', '')
    if not isinstance(result, dict) or len(str(result)) > 8192 or not isinstance(error, str) or len(error) > 256:
        return private({'error': 'Invalid result'}, 400)
    with transaction.atomic():
        command = AgentCommand.objects.select_for_update().filter(
            pk=command_id, host=host, status='delivered',
        ).first()
        if command is None:
            return private({'error': 'Command not found or already completed'}, 404)
        command.status = status
        command.result = result
        command.error = error
        command.finished_at = timezone.now()
        command.save(update_fields=['status', 'result', 'error', 'finished_at'])
    return private({'ok': True})
