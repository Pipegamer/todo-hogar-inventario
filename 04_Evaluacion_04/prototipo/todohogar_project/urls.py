from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("inventario.urls")),
]

handler403 = "inventario.views.error_403_view"
handler404 = "inventario.views.error_404_view"
handler500 = "inventario.views.error_500_view"