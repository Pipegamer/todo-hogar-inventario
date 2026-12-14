from django.views.generic.base import RedirectView
from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from inventario import views

urlpatterns = [
    path("favicon.ico", RedirectView.as_view(url="/static/inventario/img/favicon.svg", permanent=False)),
    # Sitio Público Todo Hogar
    path("", views.home_view, name="home"),
    path("reservar/<int:pk>/", views.reserva_publica_view, name="reserva_publica"),
    path("reserva-confirmada/", views.reserva_confirmada_view, name="reserva_confirmada"),
    path("seguimiento/", views.seguimiento_publico_view, name="seguimiento_publico"),
    # Acceso Colaboradores y Recuperación de Contraseña (CU-02)
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path(
        "cuenta/recuperar/",
        auth_views.PasswordResetView.as_view(
            template_name="inventario/password_reset_form.html",
            email_template_name="registration/password_reset_email.txt",
            subject_template_name="registration/password_reset_subject.txt",
            success_url=reverse_lazy("password_reset_done"),
        ),
        name="password_reset",
    ),
    path(
        "cuenta/recuperar/enviado/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="inventario/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "cuenta/recuperar/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="inventario/password_reset_confirm.html",
            success_url=reverse_lazy("password_reset_complete"),
        ),
        name="password_reset_confirm",
    ),
    path(
        "cuenta/recuperar/completado/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="inventario/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
    # Intranet Operativa Todo Hogar (/intranet/...)
    path("intranet/", views.dashboard_view, name="dashboard"),
    path("intranet/cuenta/cambiar-clave/", views.cambiar_clave_view, name="cambiar_clave"),
    path("intranet/catalogo/", views.catalogo_list_view, name="catalogo_list"),
    path("intranet/catalogo/nuevo/", views.producto_create_view, name="producto_create"),
    path("intranet/catalogo/<int:pk>/editar/", views.producto_edit_view, name="producto_edit"),
    path("intranet/maestros/categorias/", views.categorias_list_view, name="categorias_list"),
    path("intranet/maestros/categorias/<int:pk>/editar/", views.categoria_edit_view, name="categoria_edit"),
    path("intranet/maestros/proveedores/", views.proveedores_list_view, name="proveedores_list"),
    path("intranet/maestros/proveedores/<int:pk>/editar/", views.proveedor_edit_view, name="proveedor_edit"),
    path("intranet/maestros/sucursales/", views.sucursales_list_view, name="sucursales_list"),
    path("intranet/maestros/sucursales/<int:pk>/editar/", views.sucursal_edit_view, name="sucursal_edit"),
    path("intranet/stock/", views.stock_list_view, name="stock_list"),
    path("intranet/stock/<int:pk>/configurar/", views.stock_config_view, name="stock_config"),
    path("intranet/bodega/entrada/", views.entrada_mercaderia_view, name="entrada_mercaderia"),
    path("intranet/bodega/ajuste/", views.ajuste_merma_view, name="ajuste_merma"),
    path("intranet/ventas/registrar/", views.venta_despacho_view, name="venta_despacho"),
    path("intranet/ventas/reserva/<int:pk>/estado/", views.reserva_avanzar_estado_view, name="reserva_avanzar_estado"),
    path("intranet/traspasos/", views.traspasos_list_view, name="traspasos_list"),
    path("intranet/traspasos/nuevo/", views.traspaso_create_view, name="traspaso_create"),
    path("intranet/traspasos/<int:pk>/confirmar/", views.traspaso_confirmar_view, name="traspaso_confirmar"),
    path("intranet/ordenes/", views.ordenes_list_view, name="ordenes_list"),
    path("intranet/ordenes/nueva/", views.orden_create_view, name="orden_create"),
    path("intranet/ordenes/<int:pk>/<str:accion>/", views.orden_accion_view, name="orden_accion"),
    path("intranet/comprobantes/movimiento/<int:pk>/", views.comprobante_movimiento_view, name="comprobante_movimiento"),
    path("intranet/comprobantes/orden/<int:pk>/", views.comprobante_oc_view, name="comprobante_oc"),
    path("intranet/auditoria/", views.auditoria_list_view, name="auditoria_list"),
    path("intranet/auditoria/notificaciones/<int:pk>/leer/", views.notificacion_leer_view, name="notificacion_leer"),
    path("intranet/reportes/", views.reportes_view, name="reportes"),
    path("intranet/reportes/pdf/", views.reportes_pdf_view, name="reportes_pdf"),
    path("intranet/reportes/exportar-csv/", views.exportar_reporte_csv_view, name="exportar_csv"),
    path("intranet/usuarios/", views.usuarios_list_view, name="usuarios_list"),
    path("intranet/usuarios/<int:pk>/editar/", views.usuario_edit_view, name="usuario_edit"),
    path("intranet/usuarios/<int:pk>/estado/", views.usuario_toggle_view, name="usuario_toggle"),
    # API Multicanal (se mantiene en /api/ para integración y live-stock)
    path("api/stock/", views.api_stock_json_view, name="api_stock_json"),
    path("api/orders/reserve/", views.api_reserve_order_view, name="api_reserve_order"),
]