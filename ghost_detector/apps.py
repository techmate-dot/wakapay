from django.apps import AppConfig


class GhostDetectorConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ghost_detector"
    verbose_name = "Ghost Detector"

    def ready(self):
        from django.urls import include, path

        from horilla.urls import urlpatterns

        urlpatterns.append(
            path("api/ghost-detector/", include("ghost_detector.urls")),
        )
        urlpatterns.append(
            path("ghost-detector/", include("ghost_detector.web_urls")),
        )
        from employee.models import Employee
        from django.db.models.signals import post_save
        from .signals import sync_face_detection_image
        post_save.connect(sync_face_detection_image, sender=Employee)
        super().ready()
