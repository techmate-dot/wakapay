from django.conf import settings as django_settings

from horilla.settings import env

SQUAD_SECRET_KEY = env("SQUAD_SECRET_KEY", default="sandbox_sk_xxxxx")
SQUAD_BASE_URL = env(
    "SQUAD_BASE_URL", default="https://sandbox-api-d.squadco.com"
)
SQUAD_WEBHOOK_SECRET = env("SQUAD_WEBHOOK_SECRET", default="")
GHOST_TRUST_SCORE_THRESHOLD = float(
    env("GHOST_TRUST_SCORE_THRESHOLD", default="0.65")
)

# Trust score component weights
GHOST_FACE_MATCH_WEIGHT = 0.70
GHOST_BVN_WEIGHT = 0.30

setattr(django_settings, "SQUAD_SECRET_KEY", SQUAD_SECRET_KEY)
setattr(django_settings, "SQUAD_BASE_URL", SQUAD_BASE_URL)
setattr(django_settings, "SQUAD_WEBHOOK_SECRET", SQUAD_WEBHOOK_SECRET)
setattr(django_settings, "GHOST_TRUST_SCORE_THRESHOLD", GHOST_TRUST_SCORE_THRESHOLD)
setattr(django_settings, "GHOST_FACE_MATCH_WEIGHT", GHOST_FACE_MATCH_WEIGHT)
setattr(django_settings, "GHOST_BVN_WEIGHT", GHOST_BVN_WEIGHT)
