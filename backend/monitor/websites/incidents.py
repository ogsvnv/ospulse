from datetime import timedelta
from django.db import transaction
from monitor.alerts import enqueue, key_for, settings_row
from monitor.models import Problem, AlertSettings, Notification
from website_probe import UNKNOWN
from .operations import config, dependencies, under_maintenance

from monitor.alert_rules import WEBSITE_RULES as RULES, effective_rules


def cancel_problems(site, now):
    qs = Problem.objects.filter(site=site, state__in=["pending", "active"])
    Notification.objects.filter(problem__in=qs, state__in=["pending", "retry"]).update(
        state="skipped", error="Монитор изменён"
    )
    qs.update(state="cancelled", resolved_at=now)


def notify(p, kind, cfg, now):
    if kind == "opened" and p.site_id and under_maintenance(p.site, p.probe, now):
        return
    enqueue(p, kind, cfg, now)
    if kind == "opened" and p.rule != "website_group":
        Notification.objects.filter(problem=p, kind="opened", state="pending").update(
            next_attempt=now + timedelta(seconds=config().correlation_seconds)
        )


def change(site, probe, rule, bad, now, evidence, cfg, limit, severity):
    rid = "website_" + rule
    key = key_for(rid, f"{site.pk}/{probe}")
    p = Problem.objects.filter(key=key, state__in=["pending", "active"]).first()
    rule_cfg = effective_rules(cfg, site.hosting_id)[rid]
    if not rule_cfg["enabled"]:
        if p:
            p.state = "cancelled"
            p.resolved_at = now
            p.save(update_fields=["state", "resolved_at"])
        return
    if bad is None or bad is False:
        if p and p.state == "pending":
            p.delete()
        elif p and bad is False:
            p.state = "resolved"
            p.evidence = evidence
            p.resolved_at = p.last_observed = now
            p.save()
            notify(p, "resolved", cfg, now)
        return
    if not p:
        p = Problem(
            site=site,
            host_id=site.hosting_id,
            probe=probe,
            key=key,
            rule=rid,
            since=now,
            title=RULES[rule],
            target=site.name,
            threshold=limit,
        )
    if p.last_observed and now - p.last_observed > timedelta(
        seconds=site.options["interval"] + site.options["timeout"] + 5
    ):
        if p.state == "pending":
            p.streak, p.since = 0, now
    p.streak += 1
    custom = {**cfg.rules.get(rid, {}), **cfg.host_rules.get(str(site.hosting_id), {}).get(rid, {})}
    p.last_observed, p.value, p.evidence, p.severity = (
        now,
        p.streak,
        evidence,
        custom.get("severity", severity),
    )
    opened = (
        p.state == "pending"
        and p.streak >= limit
        and (now - p.since).total_seconds() >= rule_cfg["duration"]
    )
    if opened:
        p.state, p.opened_at = "active", now
    p.save()
    if opened:
        notify(p, "opened", cfg, now)


def evaluate(cycle, site, jobs, state, now):
    settings_row()
    cfg = AlertSettings.objects.select_for_update().get(pk=1)
    overrides = site.options.get("probe_rules", {})
    origins = [
        {
            "source": j.source,
            "probe": j.probe,
            "http": j.result.get("http"),
            "ms": j.result.get("ms"),
            "error": j.result.get("error", "collector_error"),
        }
        for j in jobs
    ]
    evidence = {"cycle": str(cycle.pk), "origin": jobs[0].origin, "points": origins, "state": state}
    failure = site.options["failures"]
    for j, e in zip(jobs, origins):
        opts = {**site.options, **overrides.get(str(j.probe), {})}
        err = e["error"]
        point = {**evidence, "points": [e]}
        known = err not in UNKNOWN
        change(
            site,
            j.probe,
            "point",
            bool(err) if known else None,
            now,
            point,
            cfg,
            opts["failures"],
            "critical",
        )
        change(
            site,
            j.probe,
            "source",
            not known if err != "result_stale" else None,
            now,
            point,
            cfg,
            opts["failures"],
            "warning",
        )
        ms = e["ms"]
        change(
            site,
            j.probe,
            "slow",
            ms > opts["slow_ms"] if known and not err and ms is not None else None,
            now,
            point,
            cfg,
            opts["failures"],
            "warning",
        )
        tls = [h["tls_until"] for h in j.result.get("hops", []) if "tls_until" in h]
        days = (min(tls) - now.timestamp()) / 86400 if tls else None
        bad = (
            True
            if err in ("tls_invalid", "tls_expired")
            else days < opts["tls_warning"]
            if days is not None
            else None
        )
        change(
            site,
            j.probe,
            "tls",
            bad,
            now,
            point,
            cfg,
            1,
            "critical"
            if err.startswith("tls_") or days is not None and days < opts["tls_critical"]
            else "warning",
        )
    certain = state in ("up", "partial", "down")
    if state in ("down", "partial", "incomplete_down"):
        evidence["dependencies"] = [
            {"host": d["host"], "kind": d["kind"], "key": d["key"], "label": d["label"]}
            for d in dependencies(site, now)
            if d["state"] == "down" and d["critical"]
        ]
    change(
        site,
        -1,
        "outage",
        state == "down" if certain else (False if state == "incomplete_up" else None),
        now,
        evidence,
        cfg,
        failure,
        "critical",
    )
    change(
        site,
        -1,
        "partial",
        state == "partial" if certain else None,
        now,
        evidence,
        cfg,
        failure,
        "warning",
    )
    from .reports import site_windows

    window = site_windows(site, -1, None, now)["30d"]
    used = window["sla_downtime"]
    bad = (
        True
        if used > 0 and used >= window["budget"] * site.options.get("budget_percent", 100) / 100
        else None
    )
    if not bad and window["sla_status"] == "met":
        bad = False
    change(site, -1, "sla", bad, now, evidence, cfg, 1, "warning")
    correlate(now, cfg)


def correlate(now, cfg):
    """Serialize group membership with the outbox settings lock held by caller."""
    policy = config()
    if not effective_rules(cfg, None)["website_group"]["enabled"]:
        Problem.objects.filter(rule="website_group", state="active").update(
            state="cancelled", resolved_at=now
        )
        return
    candidates = list(
        Problem.objects.filter(
            state="active",
            site__isnull=False,
            rule__in=["website_outage", "website_partial", "website_point"],
        )
        .select_related("site")
        .order_by("since", "pk")
    )
    buckets = {}
    for p in candidates:
        ev = p.evidence
        keys = []
        if ev.get("state") == "down":
            keys.append(("site", str(p.site_id), "Ошибка сайта со всех точек"))
        if p.rule == "website_point" and ev.get("state") == "partial":
            keys.append(("point", str(p.probe), "Ошибки нескольких сайтов с одной точки"))
        for d in ev.get("dependencies", []):
            keys.append(
                (
                    "dependency",
                    f"{d['host']}/{d['kind']}/{d['key']}",
                    "Общая наблюдаемая зависимость: " + d["label"],
                )
            )
        for kind, ident, reason in keys:
            buckets.setdefault((kind, ident, reason), []).append(p)
    for (kind, ident, reason), items in sorted(buckets.items(), key=lambda entry: entry[0][0]):
        key = key_for("website_group", kind + "/" + ident)
        group = Problem.objects.filter(key=key, state="active").first()
        members = [
            p
            for p in items
            if not p.parent_id
            or group
            and p.parent_id == group.pk
            or kind == "dependency"
            and p.parent.evidence.get("kind") == "site"
        ]
        if not group and members:
            newest = max(p.opened_at for p in members)
            members = [
                p
                for p in members
                if newest - p.opened_at <= timedelta(seconds=policy.correlation_seconds)
                and now - p.last_observed
                <= timedelta(seconds=p.site.options["interval"] + p.site.options["timeout"] + 5)
            ]
        if kind == "site" and any(p.evidence.get("dependencies") for p in members) and not group:
            if now - min(p.opened_at for p in members) < timedelta(
                seconds=policy.correlation_seconds
            ):
                continue
        count = len(members) if kind == "site" else len({p.site_id for p in members})
        if count < policy.minimum_events:
            continue
        fresh = not group
        if fresh:
            group = Problem(
                key=key,
                rule="website_group",
                title=reason[:256],
                severity="critical",
                state="active",
                since=min(p.since for p in members),
                opened_at=now,
            )
        old_ids = set(group.evidence.get("members", []))
        group.last_observed = now
        ids = sorted(old_ids | {p.pk for p in members})
        group.evidence = {
            "members": ids,
            "sites": sorted({p.site.name for p in members}),
            "points": list(
                {
                    (v["source"], v["probe"]): v
                    for p in members
                    for v in p.evidence.get("points", [])
                }.values()
            )[:32],
            "hosts": sorted({p.host_id for p in members if p.host_id}),
            "cycle": members[-1].evidence.get("cycle"),
            "kind": kind,
            "reason": reason,
        }
        group.value = len(members)
        group.save()
        for p in members:
            p.parent_id = group.pk
        Problem.objects.filter(pk__in=[p.pk for p in members]).update(parent=group)
        if fresh:
            notify(group, "opened", cfg, now)
        elif old_ids != set(ids):
            notify(group, "update" + str(len(ids)), cfg, now)
        recipients = (
            Notification.objects.filter(problem=group, kind="opened")
            .exclude(state="skipped")
            .values("recipient_key")
        )
        Notification.objects.filter(
            problem_id__in=ids,
            kind="opened",
            state__in=["pending", "retry"],
            recipient_key__in=recipients,
        ).update(state="skipped", error="Общий инцидент")
    for group in Problem.objects.filter(rule="website_group", state="active"):
        if not group.children.filter(state="active").exists():
            cancelled = (
                not group.children.exists() or group.children.filter(state="cancelled").exists()
            )
            group.state = "cancelled" if cancelled else "resolved"
            group.resolved_at = group.last_observed = now
            group.save(update_fields=["state", "resolved_at", "last_observed"])
            if not cancelled:
                notify(group, "resolved", cfg, now)


def muted(problem, now):
    if problem.site_id:
        if (
            problem.state == "active"
            and problem.last_observed
            + timedelta(
                seconds=problem.site.options["interval"] + problem.site.options["timeout"] + 5
            )
            <= now
        ):
            return True
        return under_maintenance(problem.site, problem.probe, now)
    if problem.rule == "website_group":
        active = problem.children.filter(site__isnull=False, state="active")
        return bool(active) and all(muted(p, now) for p in active)
    return False


@transaction.atomic
def reconcile(now):
    settings_row()
    cfg = AlertSettings.objects.select_for_update().get(pk=1)
    correlate(now, cfg)
    for p in Problem.objects.filter(
        rule__startswith="website_", state="active", parent__isnull=True
    ):
        if not muted(p, now) and not Notification.objects.filter(problem=p, kind="opened").exists():
            notify(p, "opened", cfg, now)
