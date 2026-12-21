from rest_framework.throttling import UserRateThrottle


class PreviewRateThrottle(UserRateThrottle):
    scope = "preview"


class CVImportRateThrottle(UserRateThrottle):
    scope = "cv_import"
