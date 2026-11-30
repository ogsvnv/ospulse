from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.decorators import renderer_classes
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from monitor.alert_views import Superuser
from monitor.models import Host, Problem
from .models import Website, WebsiteAudit, WebsiteSettings, MaintenanceWindow, WebsiteDependency
from .operations import config, dependencies, observed_objects
from .reports import history
from .views import invalid, pk_list


def string(value, limit):
    return isinstance(value, str) and 0 < len(value.strip()) <= limit and value.isprintable()


def time_value(value):
    try:
        dt = parse_datetime(value)
        if dt is None or timezone.is_naive(dt):
            raise ValueError
        return dt
    except (TypeError, ValueError):
        invalid("Требуется дата с часовым поясом")


def audit(request, site, action, detail):
    WebsiteAudit.objects.create(
        site=site, actor=request.user.get_username(), action=action, detail=detail
    )


@api_view(["GET", "PUT"])
@permission_classes([Superuser])
def settings_view(request):
    cfg = config()
    if request.method == "PUT":
        d = request.data
        if not isinstance(d, dict):
            invalid("Проверьте параметры")
        with transaction.atomic():
            cfg = WebsiteSettings.objects.select_for_update().get(pk=cfg.pk)
            if d.get("updated") != cfg.updated.isoformat():
                return Response({"error": "Настройки изменились. Обновите страницу."}, status=409)
            for name, lo, hi in [
                ("retention", 1, 365),
                ("correlation_seconds", 1, 1800),
                ("minimum_events", 2, 20),
            ]:
                n = d.get(name)
                if type(n) is not int or not lo <= n <= hi:
                    invalid("Проверьте параметр " + name)
                setattr(cfg, name, n)
            rows = d.get("public_sites")
            if (
                type(d.get("publication")) is not bool
                or not isinstance(rows, list)
                or len(rows) > 100
            ):
                invalid("Проверьте настройки публикации")
            seen = set()
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or set(row) != {"site", "label", "group"}
                    or type(row["site"]) is not int
                    or not 0 < row["site"] < 2**63
                    or row["site"] in seen
                    or not string(row["label"], 100)
                    or not string(row["group"], 80)
                    or not Website.objects.filter(pk=row["site"], archived=False).exists()
                ):
                    invalid("Укажите уникальные сайты, публичные названия и группы")
                seen.add(row["site"])
            cfg.publication, cfg.public_sites = d["publication"], rows
            cfg.save()
            for site in Website.objects.filter(id__in=seen):
                audit(request, site, "publication", {"enabled": cfg.publication})
    return Response(
        {
            k: getattr(cfg, k)
            for k in (
                "retention",
                "correlation_seconds",
                "minimum_events",
                "publication",
                "public_sites",
            )
        }
        | {"updated": cfg.updated.isoformat()}
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def public_status(request):
    from hashlib import sha256

    key = (
        "public-website-rate:"
        + sha256(
            request.META.get("HTTP_X_REAL_IP", request.META.get("REMOTE_ADDR", "")).encode()
        ).hexdigest()
    )
    if not cache.add(key, 1, 60) and cache.incr(key) > 120:
        return Response(status=429)
    cfg = WebsiteSettings.objects.filter(pk=1, publication=True).first()
    if not cfg:
        return Response(status=404)
    sites = Website.objects.in_bulk(r["site"] for r in cfg.public_sites)
    now = timezone.now()
    rows = []
    for row in cfg.public_sites:
        site = sites.get(row["site"])
        if not site or site.archived:
            continue
        key = f"website-public:{site.pk}:{site.revision}:{int(now.timestamp()) // 10}"
        data = cache.get(key)
        if data is None:
            spans = list(
                site.spans.filter(probe=-1, end__gte=now - timedelta(days=1)).order_by("start")
            )
            current = next((s.status for s in reversed(spans) if s.start <= now < s.end), "unknown")
            buckets = history(spans, now, "24h")
            data = {
                "status": current if site.enabled else "disabled",
                "history": [public_bucket(b) for b in buckets],
            }
            cache.set(key, data, 10)
        rows.append({"name": row["label"], "group": row["group"], **data})
    response = Response({"sites": rows})
    response["Cache-Control"] = "no-store"
    return response


def public_bucket(b):
    if b["downtime"] > 0:
        return "partial" if b["uptime"] else "down"
    if b["partial"] > 0:
        return "partial"
    return "up" if b["coverage"] >= 99.99 else "unknown"


@api_view(["GET", "POST"])
def windows(request):
    if request.method == "GET":
        return Response(
            list(
                MaintenanceWindow.objects.order_by("-start").values(
                    "id",
                    "site_id",
                    "site__name",
                    "probes",
                    "start",
                    "zone",
                    "minutes",
                    "repeat",
                    "reason",
                    "exclude_sla",
                    "stopped",
                )[:250]
            )
        )
    d = request.data
    if not isinstance(d, dict) or type(d.get("site")) is not int:
        invalid("Выберите сайт")
    site = get_object_or_404(Website, pk=d["site"], archived=False)
    probes = d.get("probes", [])
    if probes != [] and (not pk_list(probes) or set(probes) - set(site.probes)):
        invalid("Выберите назначенные точки")
    try:
        zone = ZoneInfo(d["zone"])
    except (ValueError, TypeError, KeyError, ZoneInfoNotFoundError):
        invalid("Неизвестный часовой пояс")
    minutes = d.get("minutes")
    if (
        type(minutes) is not int
        or not 1 <= minutes <= 10080
        or not string(d.get("reason"), 180)
        or d.get("repeat") not in ("once", "daily", "weekly")
        or type(d.get("exclude_sla")) is not bool
    ):
        invalid("Проверьте причину, длительность и периодичность")
    start = time_value(d.get("start"))
    with transaction.atomic():
        w = MaintenanceWindow.objects.create(
            site=site,
            probes=probes,
            start=start,
            zone=zone.key,
            minutes=minutes,
            repeat=d["repeat"],
            reason=d["reason"],
            exclude_sla=d["exclude_sla"],
        )
        audit(request, site, "maintenance", {"window": w.pk, "probes": probes})
    return Response({"id": w.pk}, status=201)


@api_view(["POST"])
def stop_window(request, pk):
    with transaction.atomic():
        w = get_object_or_404(MaintenanceWindow.objects.select_for_update(), pk=pk, stopped=None)
        w.stopped = timezone.now()
        w.save(update_fields=["stopped"])
        audit(request, w.site, "stop_window", {"window": w.pk})
    return Response({"ok": True})


@api_view(["GET", "PUT"])
def dependency_view(request, pk):
    now = timezone.now()
    with transaction.atomic():
        site = get_object_or_404(Website.objects.select_for_update(), pk=pk, archived=False)
        inv = [o for h in Host.objects.order_by("name") for o in observed_objects(h, now)]
        if request.method == "PUT":
            rows = request.data
            if not isinstance(rows, list) or len(rows) > 32:
                invalid("До 32 зависимостей")
            known = {(r["host"], r["kind"], r["key"]): r for r in inv}
            existing = {
                (d.host_id, d.kind, d.object_key): d for d in site.websitedependency_set.all()
            }
            keep = []
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or not string(row.get("role"), 80)
                    or type(row.get("critical")) is not bool
                ):
                    invalid("Укажите роль и критичность")
                if (
                    row.get("host") is not None
                    and type(row.get("host")) is not int
                    or not string(row.get("kind"), 16)
                    or not string(row.get("key"), 256)
                ):
                    invalid("Неизвестный объект")
                k = (row["host"], row["kind"], row["key"])
                dep = existing.get(k)
                if not dep:
                    if k not in known:
                        invalid("Объект отсутствует в инвентаре")
                    dep = WebsiteDependency(
                        site=site,
                        host_id=k[0],
                        host_name=Host.objects.get(pk=k[0]).name,
                        kind=k[1],
                        object_key=k[2],
                        label=known[k]["label"],
                    )
                if dep.pk in keep:
                    invalid("Повторяющаяся зависимость")
                dep.role, dep.critical = row["role"], row["critical"]
                dep.save()
                existing[k] = dep
                keep.append(dep.pk)
            site.websitedependency_set.exclude(pk__in=keep).delete()
            audit(request, site, "dependencies", {"ids": keep})
        return Response({"items": dependencies(site, now), "inventory": inv})


@api_view(["GET"])
def incidents(request):
    qs = (
        Problem.objects.filter(rule__startswith="website_")
        .exclude(state="pending")
        .order_by("-since")
    )
    if site := request.GET.get("site"):
        from .views import integer

        qs = qs.filter(site_id=integer(site))
    return Response(
        list(
            qs.values(
                "id",
                "site_id",
                "site__name",
                "probe",
                "rule",
                "title",
                "parent_id",
                "severity",
                "state",
                "since",
                "opened_at",
                "resolved_at",
                "evidence",
                "acknowledged_at",
            )[:250]
        )
    )


@api_view(["GET"])
def overview(request):
    """Fleet totals are independent of pagination in the site directory."""
    from django.db.models import OuterRef, Subquery, Value, Case, When, Exists
    from django.db.models.functions import Coalesce
    from .models import WebsiteSpan

    now = timezone.now()
    spans = WebsiteSpan.objects.filter(site_id=OuterRef("pk"), probe=-1)
    live = spans.filter(start__lte=now, end__gt=now).order_by("-start")
    by_status = (
        Website.objects.filter(archived=False)
        .annotate(
            status=Case(
                When(enabled=False, then=Value("disabled")),
                default=Coalesce(
                    Subquery(live.values("status")[:1]),
                    Case(When(Exists(spans), then=Value("unknown")), default=Value("waiting")),
                ),
            )
        )
        .values("status")
        .annotate(count=Count("pk"))
    )
    alerts = Problem.objects.filter(site__archived=False, state="active")
    return Response(
        {
            "statuses": list(by_status),
            "sla": list(
                alerts.filter(rule="website_sla").values_list("site__name", flat=True)[:50]
            ),
            "tls": list(
                alerts.filter(rule="website_tls")
                .values_list("site__name", flat=True)
                .distinct()[:50]
            ),
            "sites": list(
                Website.objects.filter(archived=False)
                .order_by("name")
                .values("id", "name", "probes")[:2000]
            ),
        }
    )
