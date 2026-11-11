"""Root URL configuration for StudyMate AI."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from django.http import HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from pathlib import Path

from apps.core.views import health_check

def service_worker(request):
    path = settings.BASE_DIR / "static" / "sw.js"
    return HttpResponse(path.read_text(), content_type="application/javascript")

def offline_view(request):
    path = settings.BASE_DIR / "static" / "offline.html"
    return HttpResponse(path.read_text(), content_type="text/html")

@ensure_csrf_cookie
def spa_view(request):
    # ensure_csrf_cookie: the SPA sends X-CSRFToken from this cookie on every
    # write, so the shell must (re)issue it even when only the session survived.
    path = settings.BASE_DIR / "static" / "spa" / "index.html"
    html = path.read_text()
    nonce = getattr(request, "csp_nonce", "")
    if nonce:
        # Add nonce to ALL inline <script> tags (those without a src attribute)
        import re
        html = re.sub(r'<script(?![^>]*\bsrc=)(?![^>]*\bnonce=)', f'<script nonce="{nonce}"', html)
    return HttpResponse(html, content_type="text/html")


urlpatterns = [
    path("sw.js", service_worker, name="sw"),
    path("offline.html", offline_view, name="offline"),
    path("app/", spa_view, name="spa"),
    path("app/<path:path>", spa_view, name="spa-path"),
    path("", spa_view, name="spa-root"),
    path("admin/", admin.site.urls),
    # ``/api/`` stays as a working alias so that the clients written
    # before the versioning do not break.
    path("api/v1/", include(("apps.api.urls", "api"), namespace="api-v1")),
    path("api/", include("apps.api.urls")),
    path("", include("apps.dashboard.urls")),
    path("planner/", include("apps.planner.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("courses/", include("apps.courses.urls")),
    path("documents/", include("apps.documents.urls")),
    path("chat/", include("apps.chat.urls")),
    path("quizzes/", include("apps.quizzes.urls")),
    path("export/", include("apps.exports.urls")),
    path("health/", health_check, name="health"),
]

if settings.DEBUG:
    # Only the *static* assets are published in development.  Uploaded study
    # material lives outside ``MEDIA_ROOT`` (see ``PRIVATE_UPLOAD_ROOT``) and
    # is streamed through an authenticated view, so it is never reachable
    # without logging in as its owner.
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

admin.site.site_header = "StudyMate AI Administration"
admin.site.site_title = "StudyMate AI"
admin.site.index_title = "Platform management"
