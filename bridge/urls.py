from django.contrib import admin
from django.urls import include, path

handler400 = "awards.errors.bad_request"
handler403 = "awards.errors.forbidden"
handler404 = "awards.errors.not_found"
handler500 = "awards.errors.server_error"
urlpatterns = [path("manage/", admin.site.urls), path("", include("awards.urls"))]
