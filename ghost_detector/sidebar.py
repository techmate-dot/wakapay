from django.urls import reverse
from django.utils.translation import gettext_lazy as _

MENU = _("Ghost Detector")
IMG_SRC = "images/ui/attendance-check.png"

SUBMENUS = [
    {
        "menu": _("Dashboard"),
        "redirect": "/ghost-detector/",
    },
    {
        "menu": _("Test Face Verify"),
        "redirect": "/ghost-detector/test/",
    },
    {
        "menu": _("API Docs"),
        "redirect": "/api/swagger/",
    },
]
