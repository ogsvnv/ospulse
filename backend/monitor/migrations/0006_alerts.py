from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('monitor', '0005_history')]
    operations = [
        migrations.CreateModel(
            name='AlertSettings',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField(default=False)),
                ('token_encrypted', models.TextField(blank=True, default='')),
                ('proxy_encrypted', models.TextField(blank=True, default='')),
                ('public_url', models.URLField(blank=True, default='', max_length=512)),
                ('recipients', models.JSONField(blank=True, default=list)),
                ('rules', models.JSONField(blank=True, default=dict)),
                ('host_rules', models.JSONField(blank=True, default=dict)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name='Problem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=64)),
                ('rule', models.CharField(max_length=64)),
                ('target', models.CharField(blank=True, default='', max_length=256)),
                ('title', models.CharField(max_length=256)),
                ('severity', models.CharField(max_length=16)),
                ('state', models.CharField(db_index=True, default='pending', max_length=16)),
                ('since', models.DateTimeField()),
                ('opened_at', models.DateTimeField(blank=True, null=True)),
                ('resolved_at', models.DateTimeField(blank=True, null=True)),
                ('last_observed', models.DateTimeField()),
                ('value', models.JSONField(null=True)),
                ('threshold', models.JSONField(null=True)),
                ('acknowledged_at', models.DateTimeField(blank=True, null=True)),
                ('host', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='monitor.host')),
            ],
            options={'indexes': [models.Index(fields=['state','-since'], name='monitor_problem_state_idx')],
                     'constraints': [models.UniqueConstraint(fields=('host','key'), condition=models.Q(state__in=['pending','active']), name='monitor_live_problem_unique')]},
        ),
        migrations.CreateModel(
            name='Notification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(max_length=16)),
                ('recipient', models.CharField(max_length=64)),
                ('thread_id', models.PositiveIntegerField(blank=True, null=True)),
                ('recipient_key', models.CharField(max_length=96)),
                ('text', models.TextField()),
                ('link', models.URLField(blank=True, default='', max_length=768)),
                ('state', models.CharField(db_index=True, default='pending', max_length=16)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('next_attempt', models.DateTimeField(db_index=True)),
                ('lease_until', models.DateTimeField(blank=True, null=True)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('error', models.CharField(blank=True, default='', max_length=128)),
                ('problem', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='monitor.problem')),
            ],
            options={'indexes': [models.Index(fields=['state','next_attempt'], name='monitor_notice_due_idx')],
                     'constraints': [models.UniqueConstraint(fields=('problem','kind','recipient_key'), name='monitor_notification_unique')]},
        ),
    ]
