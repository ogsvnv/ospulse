from collections import defaultdict
from datetime import timedelta
from .models import WebsiteJob

PERIODS = {"10m": 600, "1h": 3600, "24h": 86400, "7d": 604800, "30d": 2592000}
UP = {"up", "slow", "partial", "incomplete_up"}


def durations(spans, start, end):
    times = defaultdict(float)
    for s in spans:
        n = (min(end, s.end) - max(start, s.start)).total_seconds()
        if n > 0:
            times[s.status] += n
    return times


def summary(times, period, goal):
    up = sum(times[s] for s in UP)
    down = times["down"]
    known = up + down
    budget = period * (1 - goal / 100)
    return {
        "uptime": round(100 * up / known, 2) if known else None,
        "coverage": round(100 * known / period, 2),
        "unknown": max(0, period - known),
        "downtime": down,
        "full": times["up"] + times["slow"],
        "slow": times["slow"],
        "partial": times["partial"],
        "budget": budget,
        "remaining": budget - down,
        "sla_status": "exceeded"
        if down > budget
        else "insufficient"
        if period - known > 1
        else "met",
    }


def windows(spans, now, goal):
    return {
        k: summary(durations(spans, now - timedelta(seconds=n), now), n, goal)
        for k, n in PERIODS.items()
        if k in ("24h", "7d", "30d")
    }


def history(spans, now, period):
    total = PERIODS[period]
    step = timedelta(seconds=total / 60)
    start = now - timedelta(seconds=total)
    buckets = [defaultdict(float) for _ in range(60)]
    for s in spans:
        first = max(0, int((s.start - start) // step))
        last = min(59, int((s.end - start) // step))
        for i in range(first, last + 1):
            t = start + i * step
            n = (min(t + step, s.end) - max(t, s.start)).total_seconds()
            if n > 0:
                buckets[i][s.status] += n
    return [
        {
            "start": start + i * step,
            "end": start + (i + 1) * step,
            "times": dict(values),
            **summary(values, step.total_seconds(), 100),
        }
        for i, values in enumerate(buckets)
    ]


def decorate_history(site, probe, bins, now):
    from django.db.models import (
        Count,
        Avg,
        Max,
        F,
        Value,
        IntegerField,
        Func,
        DurationField,
        FloatField,
        ExpressionWrapper,
    )
    from django.db.models.functions import Cast, Floor, NullIf
    from django.db.models.fields.json import KT
    from .operations import window_ranges

    start = bins[0]["start"]

    class EpochDelta(Func):
        template = "EXTRACT(EPOCH FROM %(expressions)s)"
        output_field = FloatField()

        def as_sqlite(self, compiler, connection, **kw):
            return self.as_sql(compiler, connection, template="(%(expressions)s / 1000000.0)", **kw)

    qs = WebsiteJob.objects.filter(
        cycle__site=site,
        cycle__kind="scheduled",
        received__gte=start,
        received__lt=now,
        state="done",
    )
    if probe >= 0:
        qs = qs.filter(probe=probe)
    delta = ExpressionWrapper(F("received") - Value(start), output_field=DurationField())
    step = (bins[0]["end"] - start).total_seconds()
    stats = (
        qs.annotate(bucket=Cast(Floor(EpochDelta(delta) / Value(step)), IntegerField()))
        .values("bucket")
        .annotate(
            count=Count("pk"),
            ms=Avg(Cast(NullIf(KT("result__ms"), Value("null")), FloatField())),
            http=Max(Cast(NullIf(KT("result__http"), Value("null")), IntegerField())),
        )
    )
    for r in stats:
        if 0 <= r["bucket"] < len(bins):
            bins[r["bucket"]].update(count=r["count"], mean_ms=r["ms"], max_http=r["http"])
    windows = window_ranges(site, probe, start, now)
    toggles = list(
        site.websiteaudit_set.filter(action__in=["create", "update"])
        .order_by("at")
        .values_list("at", "detail")
    )
    disabled = []
    for i, (at, change) in enumerate(toggles):
        if change.get("enabled") is False:
            disabled.append((at, toggles[i + 1][0] if i + 1 < len(toggles) else now))
    for b in bins:
        for key, ranges in [("maintenance", windows), ("disabled", disabled)]:
            b[key] = sum(
                max(0, (min(b["end"], y) - max(b["start"], x)).total_seconds()) for x, y in ranges
            )
        b.setdefault("count", 0)
    return bins


def job_data(j):
    return {
        "id": j.pk,
        "cycle": j.cycle_id,
        "site": j.cycle.site_id,
        "name": j.cycle.site.name,
        "source": j.source,
        "probe": j.probe,
        "hosting": j.hosting,
        "origin": j.origin,
        "version": j.version,
        "kind": j.cycle.kind,
        "tool": j.cycle.tool,
        "scheduled": j.cycle.scheduled,
        "started": j.started,
        "received": j.received,
        "state": j.state,
        **j.result,
    }


def job_origin(url):
    from urllib.parse import urlsplit
    p = urlsplit(url)
    return p.scheme + "://" + p.netloc


def site_data(site, now, detail=False, period="24h"):
    spans = defaultdict(list)
    for s in site.spans.filter(end__gt=now - timedelta(days=30)).order_by("start"):
        spans[s.probe].append(s)
    jobs = WebsiteJob.objects.filter(
        cycle__site=site, cycle__revision=site.revision, cycle__kind="scheduled", state="done"
    ).select_related("cycle__site")

    def item(key):
        group = spans[key]
        latest = next((s for s in reversed(group) if s.start <= now), None)
        state = (
            "disabled"
            if not site.enabled
            else (
                latest.status if latest and latest.end > now else "unknown" if latest else "waiting"
            )
        )
        data = {
            "probe": key,
            "status": state,
            "since": latest.start if latest and latest.end > now else None,
            "windows": site_windows(site, key, group, now),
        }
        if key >= 0:
            j = jobs.filter(probe=key).order_by("-received").first()
            data["last"] = job_data(j) if j else None
            if detail:
                data["last_success"] = (
                    jobs.filter(probe=key, result__error="")
                    .order_by("-received")
                    .values_list("received", flat=True)
                    .first()
                )
        if detail:
            data["history"] = decorate_history(site, key, history(group, now, period), now)
            if key >= 0:
                data["timings"] = timings(site, key, now, period)
            data["incidents"] = (
                site.problem_set.filter(probe=key)
                .exclude(state="pending")
                .order_by("-since")
                .values("id", "title", "state", "since", "resolved_at", "evidence")[:20]
            )
        return data

    probes = [item(p) for p in site.probes]
    if detail:
        previous = set(spans) - set(site.probes) - {-1}
    else:
        previous = set()
    return {
        "former_points": [item(p) for p in sorted(previous)],
        "id": site.pk,
        "name": site.name,
        "url": job_origin(site.url),
        "hosting": site.hosting_id,
        "hosting_name": site.hosting.name if site.hosting_id else "",
        "points": probes,
        "probes": site.probes,
        "options": site.options,
        "enabled": site.enabled,
        "revision": site.revision,
        **item(-1),
    }


def site_windows(site, probe, spans, now):
    from .operations import window_ranges

    start = now - timedelta(days=30)
    if spans is None:
        spans = list(site.spans.filter(probe=probe, end__gt=start))
    ranges = window_ranges(site, probe, start, now, sla=True)
    # Goal changes apply from their audited effective times.
    goals = [
        (a.at, a.detail["sla"])
        for a in site.websiteaudit_set.filter(action__in=["create", "update"]).order_by("at")
        if "sla" in a.detail
    ]
    result = windows(spans, now, site.options["sla"])
    for k, row in result.items():
        seconds = PERIODS[k]
        a = max(now - timedelta(seconds=seconds), site.created)
        applicable = max(0, (now - a).total_seconds())
        cut = [(max(a, x), y) for x, y in ranges if y > a]
        excluded = sum((y - x).total_seconds() for x, y in cut)
        observed = durations(spans, a, now)
        for x, y in cut:
            for state, n in durations(spans, x, y).items():
                observed[state] -= n
        goal = next(
            (v for t, v in reversed(goals) if t <= a), goals[0][1] if goals else site.options["sla"]
        )
        budget = 0
        for t, v in [*(g for g in goals if a < g[0] < now), (now, goal)]:
            overlap = sum(max(0, (min(t, y) - max(a, x)).total_seconds()) for x, y in cut)
            budget += max(0, (t - a).total_seconds() - overlap) * (1 - goal / 100)
            a, goal = t, v
        downtime = max(0, observed["down"])
        known = sum(observed[s] for s in UP) + downtime
        row.update(
            budget=budget,
            remaining=budget - downtime,
            excluded=excluded,
            sla_downtime=downtime,
            incidents=site.problem_set.filter(
                probe=probe,
                opened_at__isnull=False,
                since__lte=now,
                last_observed__gte=now - timedelta(seconds=seconds),
            ).count(),
            sla_status="exceeded"
            if downtime > budget
            else "insufficient"
            if seconds - applicable > 1 or applicable - excluded - known > 1 or known <= 0
            else "met",
        )
    return result


def timings(site, probe, now, period):
    from math import ceil

    start = now - timedelta(seconds=PERIODS[period])
    jobs = WebsiteJob.objects.filter(
        cycle__site=site, cycle__kind="scheduled", probe=probe, received__gte=start, state="done"
    ).order_by("-received")
    rows = []
    samples = defaultdict(list)
    for received, result in jobs.values_list("received", "result")[:300]:
        phases = defaultdict(float)
        for hop in result.get("hops", []):
            for phase, ms in hop.get("phases", {}).items():
                phases[phase] += ms
        if result.get("ms") is not None:
            phases["total"] = result["ms"]
        for k, v in phases.items():
            samples[k].append(v)
        rows.append(
            {
                "time": received,
                "metrics": {
                    k: {"min": v, "max": v, "avg": v, "count": 1} for k, v in phases.items()
                },
            }
        )
    return {
        "points": list(reversed(rows)),
        "step": site.options["interval"] + site.options["timeout"] + 5,
        "start": start,
        "end": now,
        "stats": {
            k: {
                "avg": sum(v) / len(v),
                "n": len(v),
                "p95": sorted(v)[ceil(0.95 * len(v)) - 1] if len(v) >= 20 else None,
            }
            for k, v in samples.items()
        },
    }
