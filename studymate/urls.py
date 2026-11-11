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

SPA_INDEX = settings.BASE_DIR / "static" / "spa" / "dist" / "index.html"


@ensure_csrf_cookie
def spa_view(request):
    """Serve the built single-page app (``frontend/`` -> ``static/spa/dist``).

    ensure_csrf_cookie: the SPA sends X-CSRFToken from this cookie on every
    write, so the shell must (re)issue it even when only the session survived.
    The response is marked ``csp_strict`` so the CSP middleware sends a policy
    without 'unsafe-eval' and without third-party origins.
    """
    try:
        html = SPA_INDEX.read_text(encoding="utf-8")
    except FileNotFoundError:
        return HttpResponse(
            "The StudyMate frontend has not been built. Run `npm ci && npm run build` "
            "in the frontend/ directory (or `python run.py`).",
            status=503,
            content_type="text/plain",
        )
    nonce = getattr(request, "csp_nonce", "")
    if nonce:
        # Inline <script> tags (there are none in the Vite build today) get the nonce.
        import re
        html = re.sub(r'<script(?![^>]*\bsrc=)(?![^>]*\bnonce=)', f'<script nonce="{nonce}"', html)
    response = HttpResponse(html, content_type="text/html")
    response.csp_strict = True
    response["Cache-Control"] = "no-cache"
    return response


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
