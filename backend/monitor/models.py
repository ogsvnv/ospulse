import uuid
from django.db import models
class Host(models.Model):
    name=models.CharField(max_length=128,unique=True)
    token_hash=models.CharField(max_length=64,unique=True,editable=False)
    token_active=models.BooleanField(default=True)
    token_created_at=models.DateTimeField(null=True,blank=True)
    agent_version=models.CharField(max_length=64,null=True,blank=True)
    command_protocol=models.PositiveSmallIntegerField(default=0)
    last_seen=models.DateTimeField(null=True,blank=True)
    inventory=models.JSONField(default=dict,blank=True)
    latest=models.JSONField(default=dict,blank=True)
    def __str__(self): return self.name
class Sample(models.Model):
    host=models.ForeignKey(Host,on_delete=models.CASCADE)
    timestamp=models.DateTimeField(auto_now_add=True,db_index=True)
    metrics=models.JSONField()
    # Set only for measurements replayed from an agent's offline buffer; lets the
    # backend deduplicate a re-sent batch. Null for all live ingests.
    buffer_id=models.CharField(max_length=32,null=True,blank=True,db_index=True)
    class Meta:
        indexes=[models.Index(fields=['host','-timestamp'],name='monitor_sample_host_time_idx')]

class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

class Rollup(models.Model):
    host = models.ForeignKey(Host, on_delete=models.CASCADE)
    bucket = models.DateTimeField(db_index=True)
    seconds = models.PositiveIntegerField()
    stats = models.JSONField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['host','seconds','bucket'], name='monitor_rollup_unique')]


class AvailabilityEvent(models.Model):
    host = models.ForeignKey(Host, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()
    online = models.BooleanField()
    class Meta:
        indexes = [models.Index(fields=['host','-timestamp'],name='monitor_event_host_time_idx')]

class AlertSettings(models.Model):
    # Singleton; defaults are supplied by the rule engine.
    enabled = models.BooleanField(default=False)
    token_encrypted = models.TextField(blank=True, default='')
    proxy_encrypted = models.TextField(blank=True, default='')
    public_url = models.URLField(max_length=512, blank=True, default='')
    recipients = models.JSONField(default=list, blank=True)
    rules = models.JSONField(default=dict, blank=True)
    host_rules = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class Problem(models.Model):
    site = models.ForeignKey('Website', on_delete=models.CASCADE, null=True, blank=True)
    probe = models.BigIntegerField(null=True, blank=True)
    parent = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='children')
    evidence = models.JSONField(default=dict, blank=True)
    streak = models.PositiveIntegerField(default=0)
    host = models.ForeignKey(Host, on_delete=models.CASCADE, null=True, blank=True)
    key = models.CharField(max_length=64)
    rule = models.CharField(max_length=64)
    target = models.CharField(max_length=256, blank=True, default='')
    title = models.CharField(max_length=256)
    severity = models.CharField(max_length=16)
    state = models.CharField(max_length=16, default='pending', db_index=True)
    since = models.DateTimeField()
    opened_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    last_observed = models.DateTimeField()
    value = models.JSONField(null=True)
    threshold = models.JSONField(null=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['host','key'],
            condition=models.Q(state__in=['pending','active']), name='monitor_live_problem_unique'),
            models.UniqueConstraint(fields=['key'], condition=models.Q(rule__startswith='website_',state__in=['pending','active']), name='website_live_problem_unique')]
        indexes = [models.Index(fields=['state','-since'], name='monitor_problem_state_idx')]


class Notification(models.Model):
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, null=True, blank=True)
    kind = models.CharField(max_length=16)
    recipient = models.CharField(max_length=64)
    thread_id = models.PositiveIntegerField(null=True, blank=True)
    recipient_key = models.CharField(max_length=96)
    text = models.TextField()
    link = models.URLField(max_length=768, blank=True, default='')
    state = models.CharField(max_length=16, default='pending', db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    next_attempt = models.DateTimeField(db_index=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=128, blank=True, default='')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['problem','kind','recipient_key'], name='monitor_notification_unique')]
        indexes = [models.Index(fields=['state','next_attempt'], name='monitor_notice_due_idx')]

# Register the website domain with the existing monitor app and migration chain.
from .websites.models import Website, WebsiteAudit, WebsiteJob, WebsiteSpan, CheckCycle, WebsiteSettings, MaintenanceWindow, WebsiteDependency


class InterfacePreference(models.Model):
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE)
    view = models.CharField(max_length=12, default="cards")
    compact = models.BooleanField(default=False)
    problems_first = models.BooleanField(default=True)
    collapsed = models.BooleanField(default=False)
    theme = models.CharField(max_length=6, default="dark")


class AgentUpdateBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    target_version = models.CharField(max_length=64)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['active'], condition=models.Q(active=True),
            name='monitor_one_active_agent_update',
        )]


class AgentCommand(models.Model):
    TYPES = [
        ('REFRESH_INVENTORY', 'Обновить инвентаризацию'),
        ('COLLECT_DIAGNOSTICS', 'Собрать диагностику'),
        ('RESTART_AGENT', 'Перезапустить агента'),
        ('UPDATE_AGENT', 'Обновить агент'),
    ]
    STATUSES = [
        ('queued', 'В очереди'), ('delivered', 'Доставлена'),
        ('updating', 'Обновляется'), ('succeeded', 'Выполнена'),
        ('failed', 'Ошибка'), ('unavailable', 'Недоступен'),
        ('unsupported', 'Не поддерживается'), ('current', 'Актуален'),
        ('busy', 'Занят другой командой'),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    host = models.ForeignKey(Host, on_delete=models.CASCADE, related_name='commands')
    batch = models.ForeignKey(AgentUpdateBatch, on_delete=models.CASCADE, null=True, blank=True, related_name='commands')
    command_type = models.CharField(max_length=32, choices=TYPES)
    params = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default='queued', db_index=True)
    result = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=256, blank=True, default='')
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['host', 'status', '-created_at'], name='monitor_cmd_host_status_idx')]


class LogEvent(models.Model):
    STATUSES = [
        ('info', 'Информация'), ('running', 'Выполняется'),
        ('success', 'Успешно'), ('warning', 'Предупреждение'), ('error', 'Ошибка'),
    ]
    event_key = models.CharField(max_length=96, unique=True)
    host = models.ForeignKey(
        Host, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='log_events',
    )
    event_type = models.CharField(max_length=32, default='system', db_index=True)
    status = models.CharField(max_length=12, choices=STATUSES, default='info', db_index=True)
    message = models.CharField(max_length=512)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [
            models.Index(
                fields=['host', 'status', '-created_at'],
                name='monitor_log_host_status_idx',
            ),
        ]
