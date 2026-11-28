from django.db import models
class Host(models.Model):
    name=models.CharField(max_length=128,unique=True)
    token_hash=models.CharField(max_length=64,unique=True,editable=False)
    token_active=models.BooleanField(default=True)
    token_created_at=models.DateTimeField(null=True,blank=True)
    agent_version=models.CharField(max_length=64,null=True,blank=True)
    last_seen=models.DateTimeField(null=True,blank=True)
    inventory=models.JSONField(default=dict,blank=True)
    latest=models.JSONField(default=dict,blank=True)
    def __str__(self): return self.name
class Sample(models.Model):
    host=models.ForeignKey(Host,on_delete=models.CASCADE)
    timestamp=models.DateTimeField(auto_now_add=True,db_index=True)
    metrics=models.JSONField()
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
