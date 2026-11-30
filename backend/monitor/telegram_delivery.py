"""Durable outbox; no Telegram network access from ingest or the problem scanner."""
import base64
import hashlib
import os
from datetime import timedelta
from urllib.parse import urlsplit
from cryptography.fernet import Fernet, InvalidToken
import requests
from django.conf import settings as django_settings
from django.db import transaction
from django.utils import timezone
from .models import AlertSettings, Notification
from .alerts import recipient_key, matches

MAX_ATTEMPTS=8
TTL=timedelta(hours=24)
LEASE=timedelta(seconds=90)


def cipher():
    key=os.environ.get('OSPULSE_NOTIFICATION_KEY') or django_settings.SECRET_KEY
    derived=hashlib.sha256(('ospulse-telegram-v1:'+key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt(value):
    return cipher().encrypt(value.encode()).decode() if value else ''


def decrypt(value):
    return cipher().decrypt(value.encode()).decode() if value else ''


def validate_proxy(value):
    if not value: return ''
    if not isinstance(value,str) or len(value)>512 or any(c.isspace() or ord(c)<32 for c in value):
        raise ValueError('Некорректный SOCKS5 URL')
    parsed=urlsplit(value)
    if parsed.scheme not in ('socks5','socks5h') or not parsed.hostname or not parsed.port or parsed.path not in ('','/') or parsed.query or parsed.fragment:
        raise ValueError('Требуется socks5://host:port или socks5h://host:port')
    return value


def send(token, proxy, notice):
    # Plain text, no parse_mode; dynamic names cannot inject Markdown or HTML.
    payload={'chat_id':notice.recipient,'text':notice.text,'disable_web_page_preview':True}
    if notice.thread_id: payload['message_thread_id']=notice.thread_id
    if notice.link:
        payload['reply_markup']={'inline_keyboard':[[{'text':'Журнал проверок' if '/sites/' in notice.link else 'Открыть сервер','url':notice.link}]]}
    try:
        with requests.Session() as session:
            session.trust_env=False
            proxies={'https':proxy} if proxy else {}
            response=session.post('https://api.telegram.org/bot'+token+'/sendMessage',json=payload,
                                  timeout=(5,10),proxies=proxies,allow_redirects=False)
            try: body=response.json()
            except ValueError: body={}
            if not isinstance(body,dict): body={}
            if response.status_code==200 and body.get('ok') is True:
                return 'sent','',0
            code=response.status_code
            if code==429:
                params=body.get('parameters')
                delay=params.get('retry_after',60) if isinstance(params,dict) else 60
                if type(delay) is not int: delay=60
                return 'retry','Telegram HTTP 429',max(1,min(delay,86400))
            if code>=500 or code in (408,):
                return 'retry',f'Telegram HTTP {code}',0
            return 'failed',f'Telegram HTTP {code}',0
    except requests.RequestException:
        return 'retry','Ошибка соединения Telegram',0


def claim(now):
    with transaction.atomic():
        cfg=AlertSettings.objects.select_for_update().filter(pk=1).first()
        if cfg is None:
            return None
        Notification.objects.filter(state__in=['pending','retry'],created_at__lt=now-TTL).update(state='skipped',error='Срок доставки истёк')
        Notification.objects.filter(state='sending',lease_until__lte=now).update(state='retry',lease_until=None,next_attempt=now)
        if not cfg.enabled or not cfg.token_encrypted:
            Notification.objects.filter(state__in=['pending','retry']).exclude(kind='test').update(state='skipped',error='Интеграция отключена')
        # Serialize claim across workers; at most one network call at a time for this bot.
        if Notification.objects.filter(state='sending',lease_until__gt=now).exists():
            return None
        if Notification.objects.filter(sent_at__gt=now-timedelta(seconds=2)).exists():
            return None
        if Notification.objects.filter(state='retry',error='Telegram HTTP 429',next_attempt__gt=now).exists():
            return None
        allowed={recipient_key(r):r for r in cfg.recipients if r.get('enabled',True)}
        for notice in Notification.objects.filter(state__in=['pending','retry'],next_attempt__lte=now).order_by('created_at','pk')[:100]:
            if (notice.kind!='test' and not cfg.enabled) or not cfg.token_encrypted or notice.recipient_key not in allowed or notice.attempts>=MAX_ATTEMPTS or notice.created_at<now-TTL:
                notice.state='skipped';notice.error='Доставка отключена или истёк срок'
                notice.save(update_fields=['state','error']);continue
            if notice.problem_id and not matches(allowed[notice.recipient_key],notice.problem,notice.kind):
                notice.state='skipped';notice.error='Фильтр получателя изменён'
                notice.save(update_fields=['state','error']);continue
            if notice.problem_id and notice.problem.rule.startswith('website_'):
                from .websites.incidents import muted
                if muted(notice.problem,now):
                    notice.next_attempt=now+timedelta(seconds=30)
                    notice.save(update_fields=['next_attempt'])
                    continue
                if notice.kind=='opened' and notice.problem.state!='active':
                    notice.state='skipped'
                    notice.error='Инцидент уже завершён'
                    notice.save(update_fields=['state','error'])
                    continue
            if notice.kind=='resolved' or notice.kind.startswith('update'):
                previous=Notification.objects.filter(problem=notice.problem,kind='opened',recipient_key=notice.recipient_key).first()
                if previous and previous.state in ('pending','retry','sending'):
                    continue
                if not previous or (previous.state!='sent' and not (notice.problem and not notice.problem.rule.startswith('website_') and previous.state=='skipped' and previous.error=='Открытие отключено получателем')):
                    notice.state='skipped';notice.error='Первичное уведомление не доставлено'
                    notice.save(update_fields=['state','error']);continue
            notice.state='sending'
            notice.attempts+=1
            notice.lease_until=now+LEASE
            notice.save(update_fields=['state','attempts','lease_until'])
            return notice,cfg.token_encrypted,cfg.proxy_encrypted
        return None


def deliver_once(now=None):
    now=now or timezone.now()
    item=claim(now)
    if item is None:return False
    notice,token,proxy=item
    try:
        outcome,error,delay=send(decrypt(token),decrypt(proxy),notice)
    except (InvalidToken,ValueError,TypeError):
        outcome,error,delay='failed','Не удалось расшифровать настройки',0
    finished=timezone.now()
    if outcome=='retry' and notice.attempts>=MAX_ATTEMPTS:
        outcome='failed'
    updates={'state':outcome,'error':error,'lease_until':None}
    if outcome=='sent': updates['sent_at']=finished
    elif outcome=='retry':
        updates['next_attempt']=finished+timedelta(seconds=max(delay,min(3600,15*2**(notice.attempts-1))))
    # Compare attempt number so a late worker cannot overwrite a reclaimed task.
    Notification.objects.filter(pk=notice.pk,state='sending',attempts=notice.attempts).update(**updates)
    return True


def cleanup(now=None):
    now=now or timezone.now()
    Notification.objects.filter(state__in=['sent','failed','skipped'],created_at__lt=now-timedelta(days=30)).exclude(problem__state__in=['pending','active']).delete()
