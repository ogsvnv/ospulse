from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('monitor', '0011_websiteworkerheartbeat')]

    operations = [
        migrations.AddField(
            model_name='interfacepreference',
            name='theme',
            field=models.CharField(default='dark', max_length=6),
        ),
    ]
