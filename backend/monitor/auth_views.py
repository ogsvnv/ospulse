import json
import ipaddress
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .models import LoginAttempt
from config.version import VERSION

WINDOW = timedelta(minutes=5)
ACCOUNT_LIMIT = 5
IP_LIMIT = 30
INVALID = 'Неверный логин или пароль.'


def response(payload, status=200):
    return JsonResponse(payload, status=status)


def allowed(user):
    return user.is_authenticated and user.is_active and user.is_staff


def session_data(request):
    user = request.user
    return {'authenticated': bool(allowed(user)),
            'username': user.get_username() if allowed(user) else None,
            'can_manage_tokens': bool(allowed(user) and user.is_superuser),
            'csrf_token': get_token(request), 'version': VERSION}


def client_ip(request):
    # The backend is private; the bundled nginx forwards the trusted edge IP.
    value = request.META.get('HTTP_X_REAL_IP', request.META.get('REMOTE_ADDR', ''))
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return 'unknown'


def bucket(kind, value):
    return salted_hmac('ospulse-login-' + kind, value, algorithm='sha256').hexdigest()


def reserve_attempt(request, username):
    now = timezone.now()
    keys = sorted([(bucket('account', username.casefold()), ACCOUNT_LIMIT),
                   (bucket('ip', client_ip(request)), IP_LIMIT)])
    # Shared database, not per-process cache. Serialize concurrent attempts.
    with transaction.atomic():
        rows = []
        for key, limit in keys:
            row, _ = LoginAttempt.objects.select_for_update().get_or_create(
                key=key, defaults={'expires_at': now + WINDOW})
            if row.expires_at <= now:
                row.count = 0
                row.expires_at = now + WINDOW
            if row.count >= limit:
                return None
            rows.append(row)
        for row in rows:
            row.count += 1
            row.save(update_fields=['count', 'expires_at'])
    # Expired buckets contain no plaintext username or IP.
    LoginAttempt.objects.filter(expires_at__lte=now).exclude(key__in=[key for key, _ in keys]).delete()
    return keys


@never_cache
@require_GET
def session(request):
    return response(session_data(request))


@never_cache
@require_POST
@csrf_protect
def sign_in(request):
    try:
        data = json.loads(request.body)
        username, password = data.get('username'), data.get('password')
    except (ValueError, AttributeError):
        return response({'error': INVALID}, 400)
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or len(username) > 150 or not password or len(password) > 4096:
        return response({'error': INVALID}, 400)
    username = username.strip()
    keys = reserve_attempt(request, username)
    if keys is None:
        result = response({'error': 'Слишком много попыток. Повторите через 5 минут.'}, 429)
        result['Retry-After'] = '300'
        return result
    user = authenticate(request, username=username, password=password)
    if user is None or not allowed(user):
        return response({'error': INVALID}, 401)
    login(request, user)
    # Reset only the account bucket. IP rate limit remains shared.
    LoginAttempt.objects.filter(key=bucket('account', username.casefold())).delete()
    return response(session_data(request))


@never_cache
@require_POST
@csrf_protect
def sign_out(request):
    logout(request)
    return response(session_data(request))
