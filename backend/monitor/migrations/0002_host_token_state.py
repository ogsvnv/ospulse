from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('monitor', '0001_initial')]
    operations = [
        migrations.AddField(model_name='host', name='token_active',
                            field=models.BooleanField(default=True)),
        migrations.AddField(model_name='host', name='token_created_at',
                            field=models.DateTimeField(null=True, blank=True)),
    ]
