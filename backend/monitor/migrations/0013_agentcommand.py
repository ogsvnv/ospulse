import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('monitor', '0012_interfacepreference_theme')]

    operations = [
        migrations.AddField(
            model_name='host', name='command_protocol',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.CreateModel(
            name='AgentCommand',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('command_type', models.CharField(choices=[('REFRESH_INVENTORY', 'Обновить инвентаризацию'), ('COLLECT_DIAGNOSTICS', 'Собрать диагностику'), ('RESTART_AGENT', 'Перезапустить агента')], max_length=32)),
                ('params', models.JSONField(blank=True, default=dict)),
                ('status', models.CharField(choices=[('queued', 'В очереди'), ('delivered', 'Доставлена'), ('succeeded', 'Выполнена'), ('failed', 'Ошибка')], db_index=True, default='queued', max_length=12)),
                ('result', models.JSONField(blank=True, default=dict)),
                ('error', models.CharField(blank=True, default='', max_length=256)),
                ('attempts', models.PositiveSmallIntegerField(default=0)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('delivered_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('host', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='commands', to='monitor.host')),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddIndex(
            model_name='agentcommand',
            index=models.Index(fields=['host', 'status', '-created_at'], name='monitor_cmd_host_status_idx'),
        ),
    ]
