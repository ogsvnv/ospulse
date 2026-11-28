import hashlib
import secrets

from django.db import transaction
from django.utils import timezone
from .models import Host


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_host(name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 128:
        raise ValueError('Invalid host name')
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        host = Host.objects.create(name=name.strip(), token_hash=token_digest(token),
                                   token_active=True, token_created_at=timezone.now())
    return host, token


def rotate_host(host):
    token = secrets.token_urlsafe(32)
    host.token_hash = token_digest(token)
    host.token_active = True
    host.token_created_at = timezone.now()
    host.save(update_fields=['token_hash', 'token_active', 'token_created_at'])
    return token
