from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('netbox_dependencies', '0002_settings'),
    ]

    operations = [
        migrations.AddField(
            model_name='dependencysettings',
            name='access_links',
            field=models.CharField(default='both', max_length=20),
        ),
    ]
