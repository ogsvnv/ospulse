from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Window
from django.db.models.functions import RowNumber
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from website_probe import UNKNOWN, parse_target
from .operations import occurrences
from .models import MaintenanceWindow, Website, WebsiteJob, WebsiteSpan
from .reports import history, windows
from .views import integer


@api_view(["GET"])
def dashboard(request):
    now = timezone.now()
    cursor = integer(request.GET.get("after", "0"))
    sites = list(
        Website.objects.filter(archived=False, pk__gt=cursor)
        .select_related("hosting")
        .order_by("pk")[:26]
    )
    more = len(sites) > 25
    sites = sites[:25]
    ids = [s.pk for s in sites]
    maintained = defaultdict(set)
    for window in MaintenanceWindow.objects.filter(site_id__in=ids, start__lte=now):
        if any(occurrences(window, now, now + timedelta(microseconds=1))):
            maintained[window.site_id].update(window.probes or [-1])
    spans = defaultdict(list)
    for span in WebsiteSpan.objects.filter(
        site_id__in=ids, start__lte=now, end__gt=now - timedelta(days=30)
    ).order_by("start"):
        spans[span.site_id, span.probe].append(span)
    jobs = WebsiteJob.objects.filter(
        cycle__site_id__in=ids,
        cycle__revision=F("cycle__site__revision"),
        cycle__kind="scheduled",
        state="done",
    )
    latest = jobs.annotate(
        rank=Window(
            RowNumber(),
            partition_by=[F("cycle__site_id"), F("probe")],
            order_by=F("received").desc(),
        )
    ).filter(rank=1)
    results = {
        (sid, probe): (at, result)
        for sid, probe, at, result in latest.values_list(
            "cycle__site_id", "probe", "received", "result"
        )
    }
    actual_times = dict()
    from django.db.models import Max

    for row in (
        jobs.exclude(result__error__in=list(UNKNOWN))
        .values("cycle__site_id", "probe")
        .annotate(last=Max("received"))
    ):
        actual_times[row["cycle__site_id"], row["probe"]] = row["last"]
    samples = defaultdict(lambda: defaultdict(list))
    for sid, at, result in (
        jobs.filter(received__gte=now - timedelta(hours=1))
        .values_list("cycle__site_id", "received", "result")
        .iterator()
    ):
        if result.get("ms") is not None and not result.get("error"):
            samples[sid][int(at.timestamp()) // 300].append(result["ms"])
    rows = []
    for site in sites:

        def state(probe):
            group = spans[site.pk, probe]
            if not site.enabled:
                return "disabled"
            return (
                group[-1].status
                if group and group[-1].end > now
                else "unknown" if group else "waiting"
            )

        group = spans[site.pk, -1]
        points = []
        for probe in site.probes:
            at, result = results.get((site.pk, probe), (None, {}))
            actual = at and result.get("error") not in UNKNOWN
            fresh = (
                actual
                and site.enabled
                and (now - at).total_seconds() <= site.options["interval"] * 2
            )
            hop = (result.get("hops") or [{}])[-1]
            points.append(
                dict(
                    probe=probe,
                    status=state(probe),
                    at=actual_times.get((site.pk, probe)),
                    fresh=bool(fresh),
                    http=result.get("http") if fresh else None,
                    ms=result.get("ms") if fresh else None,
                    error=result.get("error"),
                    tls=hop.get("tls_until") if fresh else None,
                )
            )
        bins = history(group, now, "24h")
        rows.append(
            dict(
                id=site.pk,
                name=site.name,
                address=parse_target(site.url).netloc,
                hosting=site.hosting_id,
                host=site.hosting.name if site.hosting else "",
                maintenance=bool(maintained[site.pk]),
                enabled=site.enabled,
                interval=site.options["interval"],
                status=state(-1),
                since=group[-1].start if group and group[-1].end > now else None,
                windows=windows(group, now, site.options["sla"]),
                points=points,
                history=[
                    {
                        k: b[k]
                        for k in (
                            "start",
                            "end",
                            "coverage",
                            "uptime",
                            "partial",
                            "slow",
                            "downtime",
                        )
                    }
                    for b in bins
                ],
                latency=[
                    dict(time=k * 300, ms=round(sum(v) / len(v), 1))
                    for k, v in sorted(samples[site.pk].items())
                ],
            )
        )
    return Response({"items": rows, "next": ids[-1] if more else None})


@api_view(["GET", "PATCH"])
def preferences(request):
    from monitor.models import InterfacePreference
    from .views import invalid

    fields = ("view", "compact", "problems_first", "collapsed", "theme")
    pref, _ = InterfacePreference.objects.get_or_create(user=request.user)
    if request.method == "PATCH":
        data = request.data
        if not isinstance(data, dict) or set(data) - set(fields):
            invalid("Неизвестный параметр интерфейса")
        for key, value in data.items():
            if key == "view" and value not in ("cards", "list", "hosts", "noc"):
                invalid("Неизвестный вариант отображения")
            if key == "theme" and value not in ("dark", "light", "system"):
                invalid("Неизвестная тема оформления")
            if key not in ("view", "theme") and type(value) is not bool:
                invalid("Ожидалось логическое значение")
            setattr(pref, key, value)
        pref.save(update_fields=list(data))
    return Response({key: getattr(pref, key) for key in fields})
