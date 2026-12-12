import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('monitor', '0014_alter_agentcommand_command_type_and_more')]

    operations = [
        migrations.CreateModel(
            name='LogEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('event_key', models.CharField(max_length=96, unique=True)),
                ('event_type', models.CharField(db_index=True, default='system', max_length=32)),
                ('status', models.CharField(choices=[('info', 'Информация'), ('running', 'Выполняется'), ('success', 'Успешно'), ('warning', 'Предупреждение'), ('error', 'Ошибка')], db_index=True, default='info', max_length=12)),
                ('message', models.CharField(max_length=512)),
                ('details', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('host', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='log_events', to='monitor.host')),
            ],
            options={'ordering': ['-created_at', '-pk'], 'indexes': [models.Index(fields=['host', 'status', '-created_at'], name='monitor_log_host_status_idx')]},
        ),
    ]
