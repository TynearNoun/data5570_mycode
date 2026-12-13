from django.apps import AppConfig


class DailyChallengeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "dailychallenge"
    verbose_name = "Daily Dare"
    # The Python package moved. Existing databases still use this label,
    # so the applied migration history still matches. Table names are set on each model.
    label = "rally"

    def ready(self):
        from django.conf import settings
        from django.contrib import admin

        admin.site.site_header = "Daily Dare"
        admin.site.site_title = "Daily Dare admin"
        admin.site.index_title = "Daily dares"
        admin.site.site_url = settings.SITE_URL
