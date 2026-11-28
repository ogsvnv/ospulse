from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('monitor', '0006_alerts')]
    operations = [
        # The physical columns have been BigAutoField primary keys since 0001.
        # Only the historical Django field metadata was incomplete.
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(model_name='host', name='id',
                    field=models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                migrations.AlterField(model_name='sample', name='id',
                    field=models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
        ),
    ]
