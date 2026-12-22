from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('posts', '0014_fix_search_links'),
    ]

    operations = [
        migrations.AlterField(
            model_name='page',
            name='notes',
            field=models.TextField(blank=True, help_text='Internal notes about this page (not displayed publicly)'),
        ),
    ]
