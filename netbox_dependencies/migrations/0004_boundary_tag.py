import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('extras', '0001_initial'),
        ('netbox_dependencies', '0003_access_links'),
    ]

    operations = [
        migrations.AddField(
            model_name='dependencysettings',
            name='boundary_tag',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                                    to='extras.tag'),
        ),
    ]
