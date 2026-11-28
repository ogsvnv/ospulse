from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('monitor', '0004_host_agent_version')]
    operations = [
        migrations.AddField(model_name='host',name='inventory',field=models.JSONField(default=dict,blank=True)),
        migrations.CreateModel(name='Rollup', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('bucket', models.DateTimeField(db_index=True)),
            ('seconds', models.PositiveIntegerField()),
            ('stats', models.JSONField()),
            ('host', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='monitor.host')),
        ], options={'constraints':[models.UniqueConstraint(fields=['host','seconds','bucket'], name='monitor_rollup_unique')]}),
        migrations.CreateModel(name='AvailabilityEvent', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('timestamp', models.DateTimeField()),
            ('online', models.BooleanField()),
            ('host', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='monitor.host')),
        ], options={'indexes':[models.Index(fields=['host','-timestamp'], name='monitor_event_host_time_idx')]}),
    ]
