from django.urls import path

from . import web_views
from .views import face_clock_in

urlpatterns = [
    path("", web_views.dashboard, name="ghost-detector-dashboard"),
    path("test/", web_views.test_verify, name="ghost-detector-test"),
    path("face-clock-in/", face_clock_in, name="ghost-face-clock-in"),
    path("partials/ai-stat/", web_views.ai_stat_card, name="ghost-ai-stat"),
    path("partials/ai-log/", web_views.ai_log_partial, name="ghost-ai-log-partial"),
]
