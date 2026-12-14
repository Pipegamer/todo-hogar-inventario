from django.contrib import admin

from inventario.models import (
    Categoria,
    DetalleMovimiento,
    DetalleOrdenCompra,
    EventoSeguridad,
    HistorialAuditoria,
    InventarioStock,
    MovimientoInventario,
    NotificacionStock,
    ReservaRetiro,
    OrdenCompra,
    Producto,
    Proveedor,
    Sucursal,
    UsuarioPerfil,
)

for modelo in (
    Sucursal,
    UsuarioPerfil,
    Categoria,
    Proveedor,
    Producto,
    InventarioStock,
    MovimientoInventario,
    DetalleMovimiento,
    OrdenCompra,
    DetalleOrdenCompra,
    NotificacionStock,
    ReservaRetiro,
):
    admin.site.register(modelo)


class SoloLecturaForenseAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(HistorialAuditoria)
class HistorialAuditoriaAdmin(SoloLecturaForenseAdmin):
    list_display = ("fecha", "accion", "usuario", "saldo_anterior", "saldo_nuevo", "detalle")
    readonly_fields = ("usuario", "movimiento", "accion", "saldo_anterior", "saldo_nuevo", "detalle", "fecha")


@admin.register(EventoSeguridad)
class EventoSeguridadAdmin(SoloLecturaForenseAdmin):
    list_display = ("fecha", "tipo_evento", "username_intento", "ip_origen", "ruta", "detalle")
    readonly_fields = ("usuario", "username_intento", "tipo_evento", "ip_origen", "ruta", "detalle", "fecha")