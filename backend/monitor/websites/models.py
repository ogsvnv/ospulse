import uuid
from django.db import models
from django.utils import timezone
from monitor.models import Host


class Website(models.Model):
    name = models.CharField(max_length=128)
    url = models.CharField(max_length=1024)
    hosting = models.ForeignKey(Host, null=True, on_delete=models.SET_NULL)
    probes = models.JSONField(default=list)  # 0 = central worker; other IDs are immutable host PKs
    options = models.JSONField(default=dict)
    enabled = models.BooleanField(default=True)
    archived = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(default=timezone.now)
    due = models.DateTimeField(default=timezone.now, db_index=True)


class WebsiteAudit(models.Model):
    site = models.ForeignKey(Website, on_delete=models.CASCADE)
    at = models.DateTimeField(auto_now_add=True)
    actor = models.CharField(max_length=150)
    action = models.CharField(max_length=32)
    detail = models.JSONField(default=dict)


class CheckCycle(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Website, on_delete=models.CASCADE)
    revision = models.PositiveIntegerField()
    scheduled = models.DateTimeField(default=timezone.now, db_index=True)
    expires = models.DateTimeField(db_index=True)
    kind = models.CharField(max_length=16)
    tool = models.CharField(max_length=16, default='http')
    finished = models.BooleanField(default=False)


class WebsiteJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cycle = models.ForeignKey(CheckCycle, on_delete=models.CASCADE, related_name='jobs')
    probe = models.PositiveBigIntegerField()
    source = models.CharField(max_length=128)
    hosting = models.CharField(max_length=128, blank=True)
    hosting_id_snapshot = models.PositiveBigIntegerField(null=True)
    origin = models.CharField(max_length=512)
    version = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=16, default='queued')
    lease = models.UUIDField(null=True)
    started = models.DateTimeField(null=True)
    received = models.DateTimeField(null=True)
    result = models.JSONField(default=dict)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['cycle','probe'], name='website_cycle_probe')]
        indexes = [models.Index(fields=['probe','state']), models.Index(fields=['probe','-received'])]


class WebsiteSpan(models.Model):
    site = models.ForeignKey(Website, on_delete=models.CASCADE, related_name='spans')
    probe = models.BigIntegerField()  # -1 = site aggregate
    status = models.CharField(max_length=20)
    start = models.DateTimeField()
    end = models.DateTimeField()
    class Meta:
        indexes = [models.Index(fields=['site','probe','end'])]
