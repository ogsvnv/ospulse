import csv
from datetime import timedelta
from uuid import UUID
from django.db import transaction
from django.http import HttpResponse
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ValidationError, Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from monitor.tokens import token_digest
from monitor.models import Host
from website_probe import TOOLS, UNKNOWN, check_spec, parse_target
from .models import Website, WebsiteJob, WebsiteAudit
from .reports import PERIODS, job_data, site_data
from .service import CENTRAL, DEFAULTS, capability, claim, finish, invalidate, schedule, spec_for, origin_allowed


def invalid(msg):
    raise ValidationError({"error": msg})


def pk_list(values):
    return (
        isinstance(values, list)
        and 1 <= len(values) <= 32
        and all(type(v) is int and 0 <= v < 2**63 for v in values)
        and len(set(values)) == len(values)
    )


def save_site(site, data, actor):
    if not isinstance(data, dict):
        invalid("Ожидался объект настроек")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 128 or not name.isprintable():
        invalid("Укажите название сайта, до 128 символов")
    local = data.get("options", {})
    if not isinstance(local, dict) or set(local) - set(DEFAULTS):
        invalid("Неизвестный параметр проверки")
    opts = {**DEFAULTS, **local}
    if type(opts["interval"]) is not int or opts["interval"] not in (30, 60, 120, 300):
        invalid("Допустимые интервалы — 30, 60, 120 и 300 секунд")
    for key, lo, hi in [
        ("failures", 1, 20),
        ("slow_ms", 1, 60000),
        ("budget_percent", 1, 100),
        ("tls_warning", 1, 365),
        ("tls_critical", 0, 365),
    ]:
        if type(opts[key]) is not int or not lo <= opts[key] <= hi:
            invalid("Проверьте порог " + key)
    if (
        opts["tls_critical"] > opts["tls_warning"]
        or type(opts["sla"]) not in (int, float)
        or not 0 < opts["sla"] <= 100
    ):
        invalid("Проверьте SLA и пороги TLS")
    site.url, site.options = data.get("url", site.url), opts
    try:
        url = parse_target(site.url)
    except (ValueError, TypeError):
        invalid("Укажите допустимый публичный HTTP(S)-адрес без логина, query и фрагмента")
    try:
        check_spec(spec_for(site, "http"))
    except (ValueError, TypeError):
        invalid("Проверьте HTTP(S)-адрес, таймаут, коды ответа, редиректы и текст")
    probes = data.get("probes", [0])
    if not pk_list(probes):
        invalid("Выберите от 1 до 32 разных точек")
    overrides = opts["probe_rules"]
    if not isinstance(overrides, dict) or set(overrides) - {str(p) for p in probes}:
        invalid("Проверьте параметры точек")
    for ov in overrides.values():
        if not isinstance(ov, dict) or set(ov) - {
            "failures",
            "slow_ms",
            "tls_warning",
            "tls_critical",
        }:
            invalid("Неизвестный параметр точки")
        for k, hi in [
            ("failures", 20),
            ("slow_ms", 60000),
            ("tls_warning", 365),
            ("tls_critical", 365),
        ]:
            if k in ov and (
                type(ov[k]) is not int or not (0 if k == "tls_critical" else 1) <= ov[k] <= hi
            ):
                invalid("Проверьте порог точки " + k)
        if ov.get("tls_critical", opts["tls_critical"]) > ov.get(
            "tls_warning", opts["tls_warning"]
        ):
            invalid("Проверьте пороги TLS точки")
    now = timezone.now()
    existing = site.probes if site.pk else []
    hosts = Host.objects.in_bulk(p for p in probes if p)
    if any(p and p not in existing and capability(hosts.get(p), now) != "enabled" for p in probes):
        invalid("Новая точка должна быть на связи с включённым website_probe")
    if not any(origin_allowed(url, p, hosts.get(p)) for p in probes):
        invalid("Ни одна выбранная точка не разрешает этот origin. Настройте OSPULSE_WEBSITE_ORIGINS на исполнителе.")
    host_id = data.get("hosting")
    if host_id is not None and (
        type(host_id) is not int
        or not 0 < host_id < 2**63
        or not Host.objects.filter(pk=host_id).exists()
    ):
        invalid("Неизвестный сервер размещения")
    enabled = data.get("enabled", True)
    if type(enabled) is not bool:
        invalid("Проверьте переключатель мониторинга")
    if site.pk:
        invalidate(site, now)
        site.revision += 1
    site.name, site.hosting_id, site.enabled, site.probes, site.due = (
        name.strip(),
        host_id,
        enabled,
        probes,
        now,
    )
    site.save()
    WebsiteAudit.objects.create(
        site=site,
        actor=actor,
        action="update" if existing else "create",
        detail={
            "probes": probes,
            "previous_probes": existing,
            "revision": site.revision,
            "sla": opts["sla"],
            "enabled": enabled,
        },
    )


@api_view(["GET"])
def inventory(request):
    now = timezone.now()
    rows = [{"id": 0, "name": CENTRAL, "capability": "enabled", "last_seen": None}]
    from .models import WebsiteWorkerHeartbeat
    pulse = WebsiteWorkerHeartbeat.objects.filter(pk=1).values_list("seen", flat=True).first()
    from website_probe import local_origins
    rows[0]["origins"] = [value for value in local_origins() if origin_allowed(parse_target(value), 0, None)]
    rows[0]["worker"] = "waiting" if not pulse else "offline" if pulse + timedelta(seconds=60) < now else "enabled"
    for h in Host.objects.order_by("name"):
        rows.append(
            {
                "id": h.pk,
                "name": h.name,
                "capability": capability(h, now),
                "online": capability(h, now) != "offline",
                "origins": h.latest.get("website_probe_origins", []),
                "module": h.latest.get("website_probe", "unsupported"),
                "policy": h.latest.get("website_probe_policy"),
                "last_seen": h.last_seen,
                "version": h.agent_version,
            }
        )
    from django.db.models import Count, Max

    stats = {
        r["probe"]: r
        for r in WebsiteJob.objects.filter(cycle__scheduled__gte=now - timedelta(hours=1))
        .values("probe")
        .annotate(
            count=Count("pk"),
            last=Max("received"),
            queued=Count("pk", filter=Q(state__in=["queued", "leased"])),
            errors=Count("pk", filter=Q(state="done") & ~Q(result__error="")),
        )
    }
    for r in rows:
        r["stats"] = stats.get(r["id"], {"count": 0, "queued": 0, "last": None, "errors": 0})
    return Response({"points": rows, "defaults": DEFAULTS})


@api_view(["GET", "POST"])
def sites(request):
    if request.method == "POST":
        with transaction.atomic():
            site = Website()
            save_site(site, request.data, request.user.get_username())
        return Response({"id": site.pk}, status=201)
    qs = Website.objects.filter(archived=False).select_related("hosting").order_by("name", "pk")
    if request.GET.get("host"):
        qs = qs.filter(hosting_id=integer(request.GET["host"]))
    source = request.GET.get("probe")
    node = request.GET.get("node")
    if source or node:
        probe = integer(source or node)
        # Portable membership test for the bounded JSON array on SQLite and PostgreSQL.
        ids = [
            pk
            for pk, host, probes in qs.values_list("pk", "hosting_id", "probes")
            if probe in probes or (node and host == probe)
        ]
        qs = qs.filter(pk__in=ids)
    if q := request.GET.get("q"):
        qs = qs.filter(name__icontains=q[:128])
    offset = integer(request.GET.get("offset", "0"))
    now = timezone.now()
    status = request.GET.get("status")
    if status or request.GET.get("problems") == "1":
        from django.db.models import OuterRef, Subquery, Value, Case, When, Exists
        from django.db.models.functions import Coalesce
        from .models import WebsiteSpan

        spans = WebsiteSpan.objects.filter(site_id=OuterRef("pk"), probe=-1)
        latest = spans.filter(start__lte=now, end__gt=now).order_by("-start")
        qs = qs.annotate(
            live_state=Case(
                When(enabled=False, then=Value("disabled")),
                default=Coalesce(
                    Subquery(latest.values("status")[:1]),
                    Case(When(Exists(spans), then=Value("unknown")), default=Value("waiting")),
                ),
            )
        )
        if status:
            qs = qs.filter(live_state=status)
        if request.GET.get("problems") == "1":
            qs = qs.filter(live_state__in=["down", "partial", "incomplete_down"])
    return Response(
        {"items": [site_data(s, now) for s in qs[offset : offset + 50]], "total": qs.count()}
    )


def integer(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 12:
        invalid("Некорректный номер")
    return int(value)


@api_view(["GET", "PUT", "DELETE"])
def site_detail(request, pk):
    if request.method == "GET":
        if request.GET.get("edit") == "1":
            site = get_object_or_404(Website, pk=pk, archived=False)
            return Response({"id": site.pk, "revision": site.revision, "url": site.url,
                             "name": site.name, "enabled": site.enabled, "options": site.options,
                             "hosting": site.hosting_id, "probes": site.probes})
        period = request.GET.get("period", "24h")
        if period not in PERIODS:
            invalid("Неизвестный период")
        return Response(
            site_data(
                get_object_or_404(Website, pk=pk, archived=False), timezone.now(), True, period
            )
        )
    with transaction.atomic():
        site = get_object_or_404(Website.objects.select_for_update(), pk=pk, archived=False)
        if not isinstance(request.data, dict) or request.data.get("revision") != site.revision:
            return Response({"error": "Настройки изменились. Обновите форму."}, status=409)
        if request.method == "DELETE":
            if request.data.get("name") != site.name:
                invalid("Для архивирования укажите название сайта")
            invalidate(site, timezone.now())
            site.archived, site.enabled = True, False
            site.save(update_fields=["archived", "enabled"])
            WebsiteAudit.objects.create(
                site=site,
                actor=request.user.get_username(),
                action="archive",
                detail={"probes": site.probes},
            )
        else:
            save_site(site, request.data, request.user.get_username())
    return Response({"id": pk})


@api_view(["POST"])
def run_now(request, pk):
    with transaction.atomic():
        site = get_object_or_404(
            Website.objects.select_for_update(), pk=pk, archived=False, enabled=True
        )
        if not isinstance(request.data, dict):
            invalid("Проверьте параметры")
        points = request.data.get("probes", site.probes)
        tool = request.data.get("tool", "http")
        if not pk_list(points) or set(points) - set(site.probes) or tool not in TOOLS:
            invalid("Неизвестная точка или инструмент")
        now = timezone.now()
        if site.checkcycle_set.filter(
            kind="manual", scheduled__gt=now - timedelta(seconds=10)
        ).exists():
            raise Throttled(10)
        actor = request.user.get_username()
        if (
            WebsiteAudit.objects.filter(
                actor=actor, action="manual", at__gt=now - timedelta(minutes=1)
            ).count()
            >= 10
        ):
            raise Throttled(60)
        cycle = schedule(site, now, "manual", tool, points)
        WebsiteAudit.objects.create(
            site=site, actor=actor, action="manual", detail={"probes": points, "tool": tool}
        )
        return Response({"cycle": cycle.pk}, status=202)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def agent(request, action):
    auth = request.headers.get("Authorization", "")
    if not request.is_secure() or not auth.startswith("Bearer ") or len(auth) > 256:
        return Response(status=401)
    with transaction.atomic():
        host = (
            Host.objects.select_for_update()
            .filter(token_hash=token_digest(auth[7:]), token_active=True)
            .first()
        )
        if host is None or capability(host, timezone.now()) != "enabled":
            return Response(status=403)
        if action == "claim" and request.data == {}:
            return Response(claim(host.pk, timezone.now()) or {})
        d = request.data
        if action != "result" or not isinstance(d, dict) or set(d) != {"id", "lease", "result"}:
            return Response(status=400)
        try:
            ok = finish(host.pk, UUID(d["id"]), UUID(d["lease"]), d["result"], timezone.now())
        except (ValueError, TypeError, KeyError, AttributeError):
            return Response(status=400)
        return Response({"ok": ok}, status=200 if ok else 409)


def log_query(params):
    qs = WebsiteJob.objects.select_related("cycle__site").order_by(
        "-cycle__scheduled", "cycle_id", "probe"
    )
    for key, field in [
        ("site", "cycle__site_id"),
        ("probe", "probe"),
        ("host", "hosting_id_snapshot"),
    ]:
        if params.get(key):
            qs = qs.filter(**{field: integer(params[key])})
    if params.get("cycle"):
        try:
            qs = qs.filter(cycle_id=UUID(params["cycle"]))
        except ValueError:
            invalid("Некорректный цикл")
    for key, field in [("reason", "result__error"), ("kind", "cycle__kind"), ("state", "state")]:
        if params.get(key):
            qs = qs.filter(**{field: params[key][:64]})
    for key, op in [("start", "gte"), ("end", "lt")]:
        if params.get(key):
            try:
                at = parse_datetime(params[key])
                if at is None or timezone.is_naive(at):
                    raise ValueError
            except ValueError:
                invalid("Укажите дату с часовым поясом")
            qs = qs.filter(**{"cycle__scheduled__" + op: at})
    if q := params.get("q"):
        from django.db.models import Q

        qs = qs.filter(
            Q(cycle__site__name__icontains=q[:128])
            | Q(source__icontains=q[:128])
            | Q(origin__icontains=q[:128])
        )
    outcome = params.get("outcome")
    if outcome == "up":
        qs = qs.filter(state="done", result__error="")
    elif outcome == "unknown":
        qs = qs.filter(state="done", result__error__in=list(UNKNOWN))
    elif outcome == "down":
        qs = qs.filter(state="done").exclude(result__error__in=["", *UNKNOWN])
    if params.get("errors") == "1":
        qs = qs.filter(state="done").exclude(result__error="")
    return qs


@api_view(["GET"])
def journal(request):
    qs = log_query(request.GET)
    if request.GET.get("format_csv") == "1":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="website-checks.csv"'
        writer = csv.writer(resp)
        cols = (
            "scheduled",
            "name",
            "origin",
            "hosting",
            "source",
            "cycle",
            "id",
            "kind",
            "state",
            "http",
            "ms",
            "error",
        )
        writer.writerow(cols)
        for j in qs[:5000]:
            row = job_data(j)
            values = [str(row.get(k) if row.get(k) is not None else "") for k in cols]
            writer.writerow(
                [
                    "'" + v
                    if v.lstrip().startswith(("=", "+", "-", "@"))
                    or v.startswith(("\t", "\r", "\n"))
                    else v
                    for v in values
                ]
            )
        return resp
    offset = integer(request.GET.get("offset", "0"))
    return Response({"items": [job_data(j) for j in qs[offset : offset + 50]], "total": qs.count()})
