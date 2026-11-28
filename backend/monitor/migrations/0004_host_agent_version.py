from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('monitor', '0003_login_attempt')]
    operations = [
        migrations.AddField(
            model_name='host',
            name='agent_version',
            field=models.CharField(max_length=64, null=True, blank=True),
        ),
    ]
