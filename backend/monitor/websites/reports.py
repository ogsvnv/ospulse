from collections import defaultdict
from datetime import timedelta
from django.utils import timezone
from .models import WebsiteJob

PERIODS = {'10m':600,'1h':3600,'24h':86400,'7d':604800,'30d':2592000}
UP = {'up','partial','incomplete_up'}


def durations(spans, start, end):
    times = defaultdict(float)
    for s in spans:
        n = (min(end,s.end)-max(start,s.start)).total_seconds()
        if n>0:
            times[s.status] += n
    return times


def summary(times, period, goal):
    up = sum(times[s] for s in UP)
    down = times['down']
    known = up+down
    budget = period*(1-goal/100)
    return {'uptime':round(100*up/known,2) if known else None,
            'coverage':round(100*known/period,2), 'unknown':max(0,period-known),
            'downtime':down,'full':times['up'],'partial':times['partial'],
            'budget':budget,'remaining':budget-down,
            'sla_status':'exceeded' if down>budget else 'insufficient' if period-known>1 else 'met'}


def windows(spans, now, goal):
    return {k:summary(durations(spans,now-timedelta(seconds=n),now),n,goal)
            for k,n in PERIODS.items() if k in ('24h','7d','30d')}


def history(spans, now, period):
    total = PERIODS[period]
    step = timedelta(seconds=total/60)
    start = now - timedelta(seconds=total)
    buckets = [defaultdict(float) for _ in range(60)]
    for s in spans:
        first = max(0,int((s.start-start)//step))
        last = min(59,int((s.end-start)//step))
        for i in range(first,last+1):
            t = start + i*step
            n = (min(t+step,s.end)-max(t,s.start)).total_seconds()
            if n>0:
                buckets[i][s.status] += n
    return [{'start':start+i*step, 'end':start+(i+1)*step, 'times':dict(values),
             **summary(values,step.total_seconds(),100)} for i,values in enumerate(buckets)]


def job_data(j):
    return {'id':j.pk,'cycle':j.cycle_id,'site':j.cycle.site_id,'name':j.cycle.site.name,
            'source':j.source,'probe':j.probe,'hosting':j.hosting,'origin':j.origin,'version':j.version,
            'kind':j.cycle.kind,'tool':j.cycle.tool,'scheduled':j.cycle.scheduled,
            'started':j.started,'received':j.received,'state':j.state,**j.result}


def site_data(site, now, detail=False, period='24h'):
    spans = defaultdict(list)
    for s in site.spans.filter(end__gt=now-timedelta(days=30)).order_by('start'):
        spans[s.probe].append(s)
    jobs = WebsiteJob.objects.filter(cycle__site=site,cycle__revision=site.revision,
                                     cycle__kind='scheduled',state='done').select_related('cycle__site')
    def item(key):
        group = spans[key]
        latest = group[-1] if group else None
        state = 'disabled' if not site.enabled else (latest.status if latest and latest.end>now
                else 'unknown' if latest else 'waiting')
        data = {'probe':key,'status':state,'since':latest.start if latest and latest.end>now else None,
                'windows':windows(group,now,site.options['sla'])}
        if key>=0:
            j = jobs.filter(probe=key).order_by('-received').first()
            data['last'] = job_data(j) if j else None
        if detail:
            data['history'] = history(group,now,period)
        return data
    probes = [item(p) for p in site.probes]
    return {'id':site.pk,'name':site.name,'url':site.url,'hosting':site.hosting_id,
            'hosting_name':site.hosting.name if site.hosting_id else '', 'points':probes,'probes':site.probes,
            'options':site.options,'enabled':site.enabled,'revision':site.revision,**item(-1)}
