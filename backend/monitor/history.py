import math
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone as utc
from django.db import connection, transaction
from django.utils import timezone
from .models import Sample, Rollup

METRICS = ('cpu','ram','swap','disk','rx','tx','uptime','load')
PERIODS = {'10m':(600,10), '1h':(3600,30), '24h':(86400,300),
           '7d':(604800,900), '30d':(2592000,3600)}


def bucket_time(ts, seconds):
    return datetime.fromtimestamp(int(ts.timestamp()) // seconds * seconds, tz=utc.utc)


def policy():
    raw = int(os.getenv('OSPULSE_RAW_HOURS','24'))
    minute = int(os.getenv('OSPULSE_MINUTE_DAYS','7'))
    long = int(os.getenv('OSPULSE_ROLLUP_DAYS','30'))
    if not 24 <= raw <= minute*24 or not 7 <= minute <= long or long < 30:
        raise ValueError('Retention requires raw >=24h, minute >=7d, rollup >=30d, ordered')
    return raw, minute, long


def add(target, metrics):
    for key in METRICS:
        v = metrics.get(key)
        if type(v) not in (int,float) or not 0 <= v <= 1e18 or not math.isfinite(v):
            continue
        merge(target, {key:{'sum':v,'count':1,'min':v,'max':v}})
    devices = metrics.get('devices')
    if isinstance(devices, dict):
        stats = {}
        for key, row in devices.items():
            if not isinstance(row, dict):
                continue
            entry = {}
            for field, value in row.items():
                if type(value) not in (int,float) or not 0 <= value <= 1e18 or not math.isfinite(value):
                    continue
                entry[field] = {'sum':value,'count':1,'min':value,'max':value}
            if entry:
                stats[key] = entry
        if stats:
            merge_device_stats(target.setdefault('devices', {}), stats)


def merge_device_stats(target, source):
    for key, fields in source.items():
        row = target.setdefault(key, {})
        for field, value in fields.items():
            if field not in row:
                row[field] = dict(value)
            else:
                entry = row[field]
                entry['sum'] += value['sum']
                entry['count'] += value['count']
                entry['min'] = min(entry['min'], value['min'])
                entry['max'] = max(entry['max'], value['max'])


def merge(target, source):
    for key, value in source.items():
        if key == 'devices':
            merge_device_stats(target.setdefault('devices', {}), value)
        elif key not in target:
            target[key] = dict(value)
        else:
            row = target[key]
            row['sum'] += value['sum']
            row['count'] += value['count']
            row['min'] = min(row['min'],value['min'])
            row['max'] = max(row['max'],value['max'])


@transaction.atomic
def compact_batch(now=None, limit=2000):
    now = now or timezone.now()
    raw, minute, long = policy()
    # PostgreSQL transaction-level lock prevents concurrent compaction.
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_xact_lock(%s)', [27182020])
            if not cursor.fetchone()[0]:
                return None
    cutoff = bucket_time(now-timedelta(hours=raw),300)
    rows = list(Sample.objects.filter(timestamp__lt=cutoff).order_by('timestamp','pk')[:limit])
    groups = defaultdict(dict)
    for row in rows:
        for seconds in (60,300):
            add(groups[(row.host_id,seconds,bucket_time(row.timestamp,seconds))],row.metrics)
    for (host_id,seconds,bucket), stats in groups.items():
        rollup, _ = Rollup.objects.select_for_update().get_or_create(
            host_id=host_id,seconds=seconds,bucket=bucket,defaults={'stats':{}})
        merge(rollup.stats,stats)
        rollup.save(update_fields=['stats'])
    # Rollup and deletion commit together; a failed batch cannot double count.
    if rows:
        Sample.objects.filter(pk__in=[row.pk for row in rows]).delete()
    for seconds,days in ((60,minute),(300,long)):
        expired = list(Rollup.objects.filter(seconds=seconds,bucket__lt=bucket_time(now-timedelta(days=days),seconds)).values_list('pk',flat=True)[:limit])
        if expired:
            Rollup.objects.filter(pk__in=expired).delete()
    return len(rows)


def history(host, period, now=None):
    now = now or timezone.now()
    duration, step = PERIODS[period]
    start = bucket_time(now-timedelta(seconds=duration),step)
    groups = defaultdict(dict)
    # A consistent snapshot prevents a concurrent compactor from moving rows
    # between the raw and aggregate reads. Same lock as the compactor.
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock_shared(%s)', [27182020])
        for ts,metrics in Sample.objects.filter(host=host,timestamp__gte=start,timestamp__lte=now).values_list('timestamp','metrics').iterator(chunk_size=2000):
            add(groups[bucket_time(ts,step)],metrics)
        # 10m and 1h are within minimum raw retention. Longer periods use
        # only one rollup resolution, never both, to avoid double counting.
        if step >= 300:
            for ts,stats in Rollup.objects.filter(host=host,seconds=60 if period in ('24h','7d') else 300,bucket__gte=start,bucket__lte=now).values_list('bucket','stats').iterator(chunk_size=1000):
                merge(groups[bucket_time(ts,step)],stats)
    points=[]
    for ts,stats in sorted(groups.items()):
        point={'time':ts, 'metrics':{key:{'avg':v['sum']/v['count'],'min':v['min'],'max':v['max'],'count':v['count']} for key,v in stats.items() if key!='devices'}}
        devices=stats.get('devices')
        if devices:
            point['devices']={key:{field:{'avg':v['sum']/v['count'],'min':v['min'],'max':v['max'],'count':v['count']} for field,v in fields.items()} for key,fields in devices.items()}
        points.append(point)
    return {'period':period,'step':step,'start':start,'end':now,'points':points}
