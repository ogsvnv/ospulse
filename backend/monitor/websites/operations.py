from datetime import timedelta, timezone as utc
from zoneinfo import ZoneInfo
from django.db.models import Q
from django.utils import timezone
from monitor.availability import TIMEOUT
from monitor.models import Problem
from .models import WebsiteSettings, WebsiteSpan, CheckCycle, MaintenanceWindow


def config():
    return WebsiteSettings.objects.get_or_create(pk=1)[0]


def occurrences(window, start, end):
    """Repeat at the operator's wall time. Measure duration in elapsed minutes."""
    zone = ZoneInfo(window.zone)
    initial = window.start.astimezone(zone)
    duration = timedelta(minutes=window.minutes)
    end = min(end, window.stopped) if window.stopped else end
    start = max(start, window.created)
    if start >= end:
        return
    step = {"daily": 1, "weekly": 7}.get(window.repeat)
    n = (
        max(0, ((start - duration).astimezone(zone).date() - initial.date()).days // step)
        if step
        else 0
    )
    while True:
        t = (initial + timedelta(days=(step or 0) * n)).astimezone(utc.utc)
        if t >= end:
            return
        if t + duration > start:
            yield max(start, t), min(end, t + duration)
        if not step:
            return
        n += 1


def window_ranges(site, probe, start, end, sla=False):
    intervals = []
    qs = MaintenanceWindow.objects.filter(site=site, start__lte=end).filter(
        Q(stopped=None) | Q(stopped__gte=start)
    )
    if sla:
        qs = qs.filter(exclude_sla=True)
    for w in qs:
        if w.probes and probe not in w.probes:
            continue
        intervals.extend(occurrences(w, start, end))
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def under_maintenance(site, probe, at):
    return bool(window_ranges(site, probe, at, at + timedelta(microseconds=1)))


def observed_objects(host, now):
    fresh = bool(host.last_seen and host.last_seen + TIMEOUT > now)
    yield {
        "kind": "host",
        "key": str(host.pk),
        "label": host.name,
        "state": "up" if fresh else "down" if host.last_seen else "unknown",
        "at": host.last_seen,
        "host": host.pk,
    }
    for kind, module in host.latest.get("modules", {}).items():
        if kind not in ("docker", "systemd"):
            continue
        t = module.get("collected_at", 0)
        valid = fresh and module.get("status") == "ok" and abs(now.timestamp() - t) < 180
        for row in module.get("rows", []):
            key = row.get("id" if kind == "docker" else "name")
            if not key:
                continue
            if kind == "docker":
                value = row.get("state")
                state = (
                    "down"
                    if row.get("health") == "unhealthy" or value in ("dead", "exited", "restarting")
                    else "up"
                    if value == "running"
                    else "unknown"
                )
            else:
                value = row.get("active")
                state = (
                    "down"
                    if value in ("inactive", "failed")
                    else "up"
                    if value == "active"
                    else "unknown"
                )
            yield {
                "kind": kind,
                "key": key,
                "label": row["name"],
                "state": state if valid else "unknown",
                "at": timezone.datetime.fromtimestamp(t, utc.utc),
                "host": host.pk,
            }


def dependencies(site, now):
    items = []
    for d in site.websitedependency_set.select_related("host"):
        obj = (
            next(
                (
                    o
                    for o in observed_objects(d.host, now)
                    if (o["kind"], o["key"]) == (d.kind, d.object_key)
                ),
                {},
            )
            if d.host
            else {}
        )
        alerts = Problem.objects.filter(
            host_id=d.host_id, site__isnull=True, state="active"
        ).exclude(rule__startswith="website_")
        if d.kind != "host":
            alerts = alerts.filter(target=d.label)
        items.append(
            {
                "id": d.pk,
                "host": d.host_id,
                "host_name": d.host_name,
                "kind": d.kind,
                "key": d.object_key,
                "label": d.label,
                "critical": d.critical,
                "role": d.role,
                "state": obj.get("state", "unknown"),
                "at": obj.get("at"),
                "problems": list(alerts.values("id", "title", "since")[:12]) if d.host_id else [],
            }
        )
    return items


def cleanup(now):
    retention = config().retention
    for model, query in [
        (
            CheckCycle,
            CheckCycle.objects.filter(finished=True, scheduled__lt=now - timedelta(days=retention)),
        ),
        (WebsiteSpan, WebsiteSpan.objects.filter(end__lt=now - timedelta(days=max(32, retention)))),
    ]:
        ids = list(query.order_by("pk").values_list("pk", flat=True)[:500])
        if ids:
            model.objects.filter(pk__in=ids).delete()
