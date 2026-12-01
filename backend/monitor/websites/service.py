"""Website scheduling and leases. Writers lock the site before changing a cycle."""

import os
import math
import uuid
from datetime import timedelta
from django.db import transaction
from monitor.availability import TIMEOUT
from monitor.models import Host
from website_probe import DOMAIN, ERRORS, UNKNOWN, PHASES, public_ip, safe_headers, parse_target, local_origins
from .models import CheckCycle, Website, WebsiteJob, WebsiteSpan

CENTRAL = "Центральный сервер"
DEFAULTS = {
    "interval": 60,
    "timeout": 10,
    "codes": [[200, 299]],
    "text": "",
    "redirects": 3,
    "failures": 3,
    "slow_ms": 2000,
    "tls_warning": 14,
    "tls_critical": 3,
    "sla": 99.9,
    "budget_percent": 100,
    "probe_rules": {},
}
AGGREGATE = -1


def capability(host, now):
    if host is None:
        return "removed"
    if not host.token_active or not host.last_seen or host.last_seen + TIMEOUT <= now:
        return "offline"
    return host.latest.get("website_probe", "unsupported")


def origin_allowed(url, probe, host):
    if url.port in (None, 80, 443):
        return True
    origin = url.scheme + "://" + url.netloc.lower()
    if probe:
        return bool(host and origin in host.latest.get("website_probe_origins", []))
    hosts = [h.strip().lower() for h in os.getenv("OSPULSE_WEBSITE_HOSTS", "").split(",") if h.strip()]
    return origin in local_origins() and (not hosts or url.hostname in hosts)


def spec_for(site, tool):
    return {
        "url": site.url,
        "tool": tool,
        **{k: site.options[k] for k in ("timeout", "codes", "text", "redirects")},
    }


def classify(statuses):
    statuses = list(statuses)
    up, down = statuses.count("up") + statuses.count("slow"), statuses.count("down")
    if up and down:
        return "partial"
    if up:
        return ("slow" if "slow" in statuses else "up") if up == len(statuses) else "incomplete_up"
    if down:
        return "down" if down == len(statuses) else "incomplete_down"
    return "unknown"


def cut_spans(site, now):
    site.spans.filter(start__gte=now).delete()
    site.spans.filter(end__gt=now).update(end=now)


def add_span(site, probe, state, at, until):
    previous = site.spans.filter(probe=probe).order_by("-end", "-id").first()
    if previous and previous.end >= at and previous.status == state:
        previous.end = until
        previous.save(update_fields=["end"])
    else:
        if previous and previous.end > at:
            previous.end = at
            previous.save(update_fields=["end"])
        WebsiteSpan.objects.create(site=site, probe=probe, status=state, start=at, end=until)


def job_status(j):
    error = j.result.get("error")
    return "unknown" if error in UNKNOWN or error is None else ("down" if error else "up")


def observe(cycle, site, jobs, now):
    if cycle.kind != "scheduled" or site.revision != cycle.revision or not jobs:
        return
    until = min(
        now + timedelta(seconds=site.options["interval"] + site.options["timeout"]),
        cycle.scheduled + timedelta(seconds=site.options["interval"] + site.options["timeout"] + 5),
    )
    if until <= now:
        return
    for j in jobs:
        state = job_status(j)
        threshold = (
            site.options.get("probe_rules", {})
            .get(str(j.probe), {})
            .get("slow_ms", site.options["slow_ms"])
        )
        if state == "up" and (j.result.get("ms") or 0) > threshold:
            state = "slow"
        add_span(site, j.probe, state, now, until)
    # Materialize only until each observation expires. A later result replaces
    # future projections, preserving the already elapsed part of each interval.
    aggregate = site.spans.filter(probe=AGGREGATE)
    aggregate.filter(start__gte=now).delete()
    active = list(site.spans.filter(probe__in=site.probes, start__lte=now, end__gt=now))
    start = now
    for end in sorted({s.end for s in active}):
        by_probe = {s.probe: s.status for s in active if s.end > start}
        state = classify(by_probe.get(p, "unknown") for p in site.probes)
        add_span(site, AGGREGATE, state, start, end)
        start = end


def close_cycle(cycle, site, now):
    jobs = list(cycle.jobs.all())
    if any(j.state in ("queued", "leased") for j in jobs):
        return
    cycle.finished = True
    cycle.save(update_fields=["finished"])
    if (
        cycle.kind != "scheduled"
        or site.revision != cycle.revision
        or not site.enabled
        or site.archived
    ):
        return
    if now >= cycle.scheduled + timedelta(
        seconds=site.options["interval"] + site.options["timeout"] + 5
    ):
        return
    state = classify(job_status(j) for j in jobs)
    from .incidents import evaluate

    evaluate(cycle, site, jobs, state, now)


def invalidate(site, now):
    from .incidents import cancel_problems

    cancel_problems(site, now)
    cut_spans(site, now)
    open_cycles = CheckCycle.objects.filter(site=site, finished=False)
    WebsiteJob.objects.filter(cycle__in=open_cycles, state__in=["queued", "leased"]).update(
        state="done", received=now, result={"error": "result_stale"}
    )
    open_cycles.update(finished=True)


def schedule(site, now, kind="scheduled", tool="http", probes=None):
    """Caller owns the site's row lock."""
    selected = site.probes if probes is None else probes
    hosts = Host.objects.in_bulk(p for p in selected if p)
    cycle = CheckCycle.objects.create(
        site=site,
        revision=site.revision,
        kind=kind,
        tool=tool,
        scheduled=now,
        expires=now
        + timedelta(seconds=min(site.options["interval"] - 1, site.options["timeout"] + 10)),
    )
    url = parse_target(site.url)
    jobs = []
    for p in selected:
        host = hosts.get(p)
        offline = p and capability(host, now) != "enabled"
        blocked = not origin_allowed(url, p, host)
        unavailable = offline or blocked
        jobs.append(
            WebsiteJob(
                cycle=cycle,
                probe=p,
                source=host.name if host else (f"#{p}" if p else CENTRAL),
                hosting=site.hosting.name if site.hosting_id else "",
                hosting_id_snapshot=site.hosting_id,
                origin=url.scheme + "://" + url.netloc,
                version=(host.agent_version or "") if host else "",
                state="done" if unavailable else "queued",
                received=now if unavailable else None,
                result={"error": "policy_blocked" if blocked else "probe_offline"} if unavailable else {},
            )
        )
    WebsiteJob.objects.bulk_create(jobs)
    observe(cycle, site, [j for j in jobs if j.state == "done"], now)
    if kind == "scheduled":
        site.due = now + timedelta(seconds=site.options["interval"])
        site.save(update_fields=["due"])
    close_cycle(cycle, site, now)
    return cycle


def tick(now):
    for site_id in (
        Website.objects.filter(enabled=True, archived=False, due__lte=now)
        .order_by("due")
        .values_list("id", flat=True)[:64]
    ):
        with transaction.atomic():
            site = (
                Website.objects.select_for_update()
                .filter(pk=site_id, enabled=True, archived=False, due__lte=now)
                .first()
            )
            if site:
                expire(site, now)
                schedule(site, now)
    for site_id in (
        CheckCycle.objects.filter(finished=False, expires__lte=now)
        .values_list("site_id", flat=True)
        .distinct()[:64]
    ):
        with transaction.atomic():
            expire(Website.objects.select_for_update().get(pk=site_id), now)


def expire(site, now):
    for cycle in CheckCycle.objects.filter(site=site, finished=False, expires__lte=now).order_by(
        "scheduled"
    ):
        pending = cycle.jobs.filter(state__in=["queued", "leased"])
        ids = list(pending.values_list("pk", flat=True))
        pending.update(state="done", received=now, result={"error": "probe_timeout"})
        observe(cycle, site, list(cycle.jobs.filter(pk__in=ids)), now)
        close_cycle(cycle, site, now)


def claim(probe, now):
    pending = WebsiteJob.objects.filter(
        probe=probe, state="queued", cycle__expires__gt=now, cycle__finished=False
    ).order_by("cycle__scheduled")
    with transaction.atomic():
        job = (
            pending.select_related("cycle__site")
            .select_for_update(of=("self",), skip_locked=True)
            .first()
        )
        if job is None:
            return None
        lease = uuid.uuid4()
        job.lease, job.started, job.state = lease, now, "leased"
        job.save(update_fields=["lease", "started", "state"])
        return {
            "id": str(job.pk),
            "lease": str(lease),
            "expires": job.cycle.expires.timestamp(),
            "spec": spec_for(job.cycle.site, job.cycle.tool),
        }


def numeric(v, high):
    return type(v) in (float, int) and math.isfinite(v) and 0 <= v <= high


def clean_result(d):
    required = {"error", "http", "ms", "hops"}
    if not isinstance(d, dict) or not required <= set(d) <= required | {
        "actual_start",
        "actual_end",
    }:
        raise ValueError
    if not isinstance(d["error"], str) or d["error"] not in ERRORS | {""}:
        raise ValueError
    if d["http"] is not None and (type(d["http"]) is not int or not 100 <= d["http"] <= 599):
        raise ValueError
    if d["ms"] is not None and not numeric(d["ms"], 60000):
        raise ValueError
    if not isinstance(d["hops"], list) or len(d["hops"]) > 5:
        raise ValueError
    for key in ("actual_start", "actual_end"):
        if key in d and not numeric(d[key], 4102444800):
            raise ValueError
    clean = []
    for h in d["hops"]:
        if not isinstance(h, dict) or set(h) - {
            "origin",
            "phases",
            "ips",
            "peer",
            "http",
            "tls_until",
            "issuer",
            "route",
            "headers",
            "matched",
            "canonical",
        }:
            raise ValueError
        p = parse_target(h["origin"])
        phases = h["phases"]
        if (
            not isinstance(phases, dict)
            or set(phases) - set(PHASES)
            or any(not numeric(v, 60000) for v in phases.values())
        ):
            raise ValueError
        row = {"origin": p.scheme + "://" + p.netloc, "phases": phases}
        if "canonical" in h:
            if not isinstance(h["canonical"], str) or not DOMAIN.fullmatch(h["canonical"]):
                raise ValueError
            row["canonical"] = h["canonical"]
        for k in ("ips", "route"):
            if k in h:
                if not isinstance(h[k], list) or len(h[k]) > 8:
                    raise ValueError
                row[k] = [public_ip(ip) for ip in h[k] if isinstance(ip, str)]
        if "peer" in h:
            row["peer"] = public_ip(h["peer"])
        if "tls_until" in h:
            if type(h["tls_until"]) is not int or not 0 <= h["tls_until"] <= 4102444800:
                raise ValueError
            row["tls_until"] = h["tls_until"]
            row["issuer"] = str(h.get("issuer", ""))[:100].strip()
        if "http" in h and type(h["http"]) is int and 100 <= h["http"] <= 599:
            row["http"] = h["http"]
        if "matched" in h and type(h["matched"]) is bool:
            row["matched"] = h["matched"]
        if "headers" in h:
            if not isinstance(h["headers"], dict):
                raise ValueError
            row["headers"] = safe_headers(h["headers"])
        clean.append(row)
    return {**d, "hops": clean}


def finish(probe, job_id, lease, result, now):
    result = clean_result(result)
    lookup = WebsiteJob.objects.filter(pk=job_id, probe=probe, state="leased", lease=lease)
    with transaction.atomic():
        site_id = lookup.values_list("cycle__site_id", flat=True).first()
        if not site_id:
            return False
        site = Website.objects.select_for_update().get(pk=site_id)
        j = (
            lookup.select_related("cycle")
            .filter(cycle__expires__gt=now, cycle__revision=site.revision, cycle__finished=False)
            .first()
        )
        if not j or site.archived or not site.enabled:
            return False
        if not result["error"] and j.cycle.tool in ("http", "headers") and result["http"] is None:
            raise ValueError
        j.state, j.received, j.result = "done", now, result
        j.save(update_fields=["state", "received", "result"])
        observe(j.cycle, site, [j], now)
        close_cycle(j.cycle, site, now)
        return True
