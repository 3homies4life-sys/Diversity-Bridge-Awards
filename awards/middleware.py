import re
from .errors import recovery_response
from django.utils.cache import patch_cache_control
class AwardsPrivacyMiddleware:
    def __init__(self,get_response):
        self.get_response=get_response
    def __call__(self,request):
        if request.path=="/manage/login/" and request.method=="POST":
            from .services import rate_allowed
            if not rate_allowed(request,"admin-login",10):
                response=recovery_response(429, template="recovery_status.html", detail="Too many login attempts. Try again in an hour.")
                return self.private_headers(request,response)
        response=self.get_response(request)
        return self.private_headers(request,response)

    def private_headers(self,request,response):
        if request.path.startswith(("/nominee/","/judge/","/staff/","/manage/","/editor/")):
            response["X-Robots-Tag"]="noindex, nofollow"
            # no-referrer on HTML POST forms can make Chromium send Origin:null,
            # which Django correctly rejects. Same-origin preserves CSRF origin
            # checking while suppressing referrers on cross-origin navigation.
            attachment=response.get("Content-Disposition","").lower().startswith("attachment")
            response["Referrer-Policy"]="no-referrer" if attachment else "same-origin"
            patch_cache_control(response,private=True,no_store=True,no_cache=True,must_revalidate=True)
        return response
