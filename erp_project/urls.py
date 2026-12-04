from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.db import connection
from django.http import FileResponse, Http404, HttpResponse
from django.urls import include, path, re_path
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET


@require_GET
def health_check(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


@ensure_csrf_cookie
def serve_spa_index(request):
    index_path = settings.BASE_DIR / "frontend" / "index.html"
    if not index_path.exists():
        raise Http404("Frontend index.html not found")
    return FileResponse(open(index_path, "rb"), content_type="text/html; charset=utf-8")


def serve_spa_asset(request, filename):
    allowed = {
        "style.css": "text/css; charset=utf-8",
        "app.js": "application/javascript; charset=utf-8",
        "procurement.js": "application/javascript; charset=utf-8",
    }
    if filename not in allowed:
        raise Http404("Asset not found")
    asset_path = settings.BASE_DIR / "frontend" / filename
    if not asset_path.exists():
        raise Http404("Asset not found")
    return FileResponse(open(asset_path, "rb"), content_type=allowed[filename])


urlpatterns = [
    path("healthz/", health_check, name="health-check"),
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
    path("api/procurement/", include("procurement.urls")),
    path("", serve_spa_index, name="spa-index"),
    path("index.html", serve_spa_index, name="spa-index-html"),
    re_path(r"^(?P<filename>style\.css|app\.js|procurement\.js)$", serve_spa_asset, name="spa-asset"),
]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
