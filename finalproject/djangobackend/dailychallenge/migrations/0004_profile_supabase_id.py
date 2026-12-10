from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rally", "0003_rename_remaining_tables"),
    ]

    operations = [
        migrations.AddField(
            model_name="profile",
            name="supabase_id",
            field=models.CharField(blank=True, max_length=36, null=True, unique=True),
        ),
    ]
