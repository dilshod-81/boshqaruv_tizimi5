from django.conf import settings


class SecurityHeadersMiddleware:
    """HTTP xavfsizlik sarlavhalari (CSP, Permissions-Policy, CORP)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        response.setdefault(
            "Permissions-Policy",
            "camera=(self), microphone=(), geolocation=(), payment=(), usb=()",
        )
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")

        # Django Admin ichki shablonlari inline script/style ishlatgani uchun qat'iy CSP sayt qismiga qo'llanadi
        if not request.path.startswith("/admin/"):
            csp_parts = [
                "default-src 'self'",
                "script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net",
                "style-src 'self'",
                "img-src 'self' data: blob:",
                "media-src 'self' blob:",
                "connect-src 'self' https://cdn.jsdelivr.net",
                "font-src 'self'",
                "object-src 'none'",
                "base-uri 'self'",
                "form-action 'self'",
                "frame-ancestors 'none'",
            ]
            if not settings.DEBUG:
                csp_parts.append("upgrade-insecure-requests")
            response.setdefault("Content-Security-Policy", "; ".join(csp_parts))

        return response
