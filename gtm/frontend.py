from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@never_cache
@require_safe
def workspace_shell(request, **_route):
    entry = settings.FRONTEND_DIST_ROOT / "index.html"
    try:
        index = entry.open("rb")
    except FileNotFoundError:
        return HttpResponse(
            "The React frontend is not built. Run npm --prefix frontend ci and npm --prefix frontend run build, then restart Django.",
            status=503, content_type="text/plain",
        )
    return FileResponse(index, content_type="text/html")
