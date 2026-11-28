from django.db import migrations,models
import django.db.models.deletion
class Migration(migrations.Migration):
    initial=True
    dependencies=[]
    operations=[
        migrations.CreateModel(name='Host',fields=[('id',models.BigAutoField(primary_key=True,serialize=False)),('name',models.CharField(max_length=128,unique=True)),('token_hash',models.CharField(max_length=64,unique=True,editable=False)),('last_seen',models.DateTimeField(null=True,blank=True)),('latest',models.JSONField(default=dict,blank=True))]),
        migrations.CreateModel(name='Sample',fields=[('id',models.BigAutoField(primary_key=True,serialize=False)),('timestamp',models.DateTimeField(auto_now_add=True,db_index=True)),('metrics',models.JSONField()),('host',models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,to='monitor.host'))],options={'indexes':[models.Index(fields=['host','-timestamp'],name='monitor_sample_host_time_idx')]}),
    ]
