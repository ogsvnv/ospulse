from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from .models import Host
from .websites.models import Website
from .tokens import create_host, rotate_host


class TokenAdministrator(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.is_active
                    and request.user.is_staff and request.user.is_superuser)


def metadata(host):
    return {'id': host.pk, 'name': host.name, 'active': host.token_active,
            'created_at': host.token_created_at, 'last_seen': host.last_seen}


def private_response(data, status=200):
    return Response(data, status=status, headers={'Cache-Control': 'no-store'})


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([TokenAdministrator])
def capability(request):
    return private_response({'csrf_token': get_token(request)})


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([TokenAdministrator])
def tokens(request):
    if request.method == 'GET':
        return private_response([metadata(host) for host in Host.objects.order_by('name')])
    name = request.data.get('name') if isinstance(request.data, dict) else None
    try:
        host, token = create_host(name)
    except ValueError:
        return private_response({'error': 'Укажите имя узла (1–128 символов).'}, 400)
    except IntegrityError:
        return private_response({'error': 'Узел с таким именем уже существует.'}, 409)
    return private_response({**metadata(host), 'token': token}, 201)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([TokenAdministrator])
def token_action(request, pk, action):
    if action not in ('rotate', 'revoke', 'delete'):
        return private_response({'error': 'Неизвестная операция.'}, 404)
    with transaction.atomic():
        host = get_object_or_404(Host.objects.select_for_update(), pk=pk)
        if action == 'delete':
            # Website probe IDs are stored in JSON, so SET_NULL cannot clean them.
            for site in Website.objects.only('pk', 'probes').iterator():
                if pk in site.probes:
                    site.probes = [probe for probe in site.probes if probe != pk]
                    site.save(update_fields=['probes'])
            host.delete()
            return private_response({'deleted': True, 'id': pk})
        if action == 'revoke':
            host.token_active = False
            host.save(update_fields=['token_active'])
            return private_response(metadata(host))
        token = rotate_host(host)
        return private_response({**metadata(host), 'token': token})
