"""Presentation only: never pass request paths, exceptions or POST data to errors.

Render without RequestContext, as Django's default server_error does. Recovery
must work even when database-backed site context or authentication is unavailable.
"""
from django.conf import settings
from django.http import HttpResponse
from django.template.loader import get_template


def recovery_response(status, *, template=None, detail=""):
    response = HttpResponse(get_template(template or f"{status}.html").render({
        "is_local_preview": settings.DEBUG, "recovery_status": status,
        "recovery_detail": detail,
    }), status=status)
    response._awards_recovery = True
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Cache-Control"] = "no-store"
    if status == 429:
        # Existing buckets expire one hour after their start. Conservative upper
        # bound; do not promise the exact reset time without consulting the bucket.
        response["Retry-After"] = "3600"
    return response


def not_found(request, exception):
    return recovery_response(404)


def forbidden(request, exception):
    return recovery_response(403)


def bad_request(request, exception):
    return recovery_response(400, template="recovery_status.html")


def server_error(request):
    return recovery_response(500)


def csrf_failure(request, reason=""):
    return recovery_response(403, template="403_csrf.html")


class PreviewErrorPresentationMiddleware:
    """Replace DEBUG HTML diagnostics only after Django logs/signals the failure.

    DEBUG remains on: autoreload and server-side exception reporting are intact.
    Do not interfere with static/media, exports, health or attachment responses.
    Production uses the explicit URL handlers instead.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Failed private downloads/exports can be HTML diagnostics; exempt actual
        # downloads below, never their request URL.
        excluded = request.path.startswith((settings.STATIC_URL, "/art/", "/logos/", "/health/"))
        if (settings.DEBUG and not excluded and not getattr(response, "_awards_recovery", False) and not response.streaming
                and not response.has_header("Content-Disposition")
                and response.get("Content-Type", "").startswith("text/html")
                and response.status_code in {400, 404, 500}):
            template = "recovery_status.html" if response.status_code == 400 else None
            safe = recovery_response(response.status_code, template=template)
            response.content = safe.content
            for header in ("X-Robots-Tag", "Cache-Control"):
                response[header] = safe[header]
            if response.has_header("Content-Length"):
                response["Content-Length"] = str(len(response.content))
        return response
