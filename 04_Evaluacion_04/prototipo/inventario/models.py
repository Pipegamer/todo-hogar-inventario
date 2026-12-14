from decimal import Decimal

from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

SKU_VALIDATOR = RegexValidator(
    regex=r"^[A-Z0-9-]{3,50}$",
    message="El SKU debe contener entre 3 y 50 caracteres alfanuméricos en mayúsculas o guiones.",
)


class RolChoices(models.TextChoices):
    ADMINISTRADOR = "ADMINISTRADOR", "Administrador"
    GERENTE = "GERENTE", "Gerencia"
    BODEGUERO = "BODEGUERO", "Encargado de Bodega"
    VENDEDOR = "VENDEDOR", "Vendedor"


class TipoMovimientoChoices(models.TextChoices):
    ENTRADA_COMPRA = "ENTRADA_COMPRA", "Entrada por Compra"
    SALIDA_VENTA = "SALIDA_VENTA", "Salida por Venta"
    AJUSTE_MERMA = "AJUSTE_MERMA", "Ajuste / Merma"
    TRASPASO = "TRASPASO", "Traspaso Inter-Sucursal"


class EstadoMovimientoChoices(models.TextChoices):
    COMPLETADO = "COMPLETADO", "Completado"
    EN_TRANSITO = "EN_TRANSITO", "En Tránsito"
    RECIBIDO = "RECIBIDO", "Recibido"


class EstadoOCChoices(models.TextChoices):
    BORRADOR = "BORRADOR", "Borrador"
    EMITIDA = "EMITIDA", "Emitida"
    RECIBIDA = "RECIBIDA", "Recibida"
    CANCELADA = "CANCELADA", "Cancelada"


class Sucursal(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    direccion = models.CharField(max_length=255)
    es_bodega_central = models.BooleanField(default=False)
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Sucursal"
        verbose_name_plural = "Sucursales"
        ordering = ["-es_bodega_central", "nombre"]

    def __str__(self):
        return f"{self.nombre} (Central)" if self.es_bodega_central else self.nombre

    def calcular_stock_total(self) -> int:
        return sum(self.inventarios.values_list("stock_fisico", flat=True))


class UsuarioPerfil(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="perfil")
    rol = models.CharField(max_length=20, choices=RolChoices.choices, default=RolChoices.VENDEDOR)
    sucursal_asignada = models.ForeignKey(
        Sucursal, on_delete=models.SET_NULL, null=True, blank=True, related_name="usuarios"
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Perfil de Usuario"
        verbose_name_plural = "Perfiles de Usuario"

    def __str__(self):
        return f"{self.user.username} ({self.get_rol_display()})"


class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, default="")
    activa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Categoría"
        verbose_name_plural = "Categorías"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Proveedor(models.Model):
    rut = models.CharField(max_length=20, unique=True)
    razon_social = models.CharField(max_length=150)
    email = models.EmailField()
    telefono = models.CharField(max_length=30, blank=True, default="")
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Proveedor"
        verbose_name_plural = "Proveedores"
        ordering = ["razon_social"]

    def __str__(self):
        return f"{self.razon_social} ({self.rut})"


class Producto(models.Model):
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="productos")
    proveedor_habitual = models.ForeignKey(
        Proveedor, on_delete=models.SET_NULL, null=True, blank=True, related_name="productos"
    )
    sku = models.CharField(max_length=50, unique=True, db_index=True, validators=[SKU_VALIDATOR])
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True, default="")
    precio_venta = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Producto"
        verbose_name_plural = "Productos"
        ordering = ["sku"]

    def save(self, *args, **kwargs):
        if self.sku:
            self.sku = self.sku.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.sku}] {self.nombre}"


class InventarioStock(models.Model):
    sucursal = models.ForeignKey(Sucursal, on_delete=models.PROTECT, related_name="inventarios")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="inventarios")
    stock_fisico = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    stock_minimo = models.IntegerField(default=5, validators=[MinValueValidator(0)])
    ubicacion_bodega = models.CharField(max_length=60, default="PASILLO-A1")

    class Meta:
        verbose_name = "Stock por Sucursal"
        verbose_name_plural = "Inventarios por Sucursal"
        ordering = ["sucursal__nombre", "producto__sku"]
        constraints = [
            models.UniqueConstraint(
                fields=["sucursal", "producto"], name="unique_sucursal_producto"
            ),
            models.CheckConstraint(
                condition=Q(stock_fisico__gte=0), name="check_stock_fisico_no_negativo"
            ),
            models.CheckConstraint(
                condition=Q(stock_minimo__gte=0), name="check_stock_minimo_no_negativo"
            ),
        ]

    @property
    def es_critico(self) -> bool:
        return self.stock_fisico <= self.stock_minimo

    @property
    def valorizacion(self) -> Decimal:
        return self.producto.precio_venta * Decimal(self.stock_fisico)

    def __str__(self):
        return f"{self.producto.sku} @ {self.sucursal.nombre}: {self.stock_fisico}"


class MovimientoInventario(models.Model):
    usuario = models.ForeignKey(User, on_delete=models.PROTECT, related_name="movimientos")
    sucursal_origen = models.ForeignKey(
        Sucursal, on_delete=models.PROTECT, null=True, blank=True, related_name="movimientos_salida"
    )
    sucursal_destino = models.ForeignKey(
        Sucursal, on_delete=models.PROTECT, null=True, blank=True, related_name="movimientos_entrada"
    )
    tipo_movimiento = models.CharField(max_length=20, choices=TipoMovimientoChoices.choices)
    estado = models.CharField(
        max_length=15,
        choices=EstadoMovimientoChoices.choices,
        default=EstadoMovimientoChoices.COMPLETADO,
    )
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    documento_referencia = models.CharField(max_length=80)
    observacion = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "Movimiento de Inventario"
        verbose_name_plural = "Movimientos de Inventario"
        ordering = ["-fecha", "-id"]

    @property
    def total_movimiento(self) -> Decimal:
        return sum((d.costo_unitario * Decimal(d.cantidad) for d in self.detalles.all()), Decimal("0.00"))

    def __str__(self):
        return f"#{self.id} {self.tipo_movimiento} ({self.documento_referencia})"


class DetalleMovimiento(models.Model):
    movimiento = models.ForeignKey(MovimientoInventario, on_delete=models.CASCADE, related_name="detalles")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="detalles_movimiento")
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    costo_unitario = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        verbose_name = "Detalle de Movimiento"
        verbose_name_plural = "Detalles de Movimiento"
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="check_detalle_mov_cantidad_pos"),
        ]

    @property
    def subtotal(self) -> Decimal:
        return self.costo_unitario * Decimal(self.cantidad)

    def __str__(self):
        return f"{self.producto.sku} x {self.cantidad}"


class OrdenCompra(models.Model):
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="ordenes_compra")
    creado_por = models.ForeignKey(User, on_delete=models.PROTECT, related_name="ordenes_creadas")
    sucursal_destino = models.ForeignKey(
        Sucursal, on_delete=models.PROTECT, related_name="ordenes_destino"
    )
    codigo_oc = models.CharField(max_length=40, unique=True)
    fecha_emision = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(
        max_length=15, choices=EstadoOCChoices.choices, default=EstadoOCChoices.BORRADOR
    )
    total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        verbose_name = "Orden de Compra"
        verbose_name_plural = "Órdenes de Compra"
        ordering = ["-fecha_emision", "-id"]

    def __str__(self):
        return f"{self.codigo_oc} ({self.estado})"


class DetalleOrdenCompra(models.Model):
    orden_compra = models.ForeignKey(OrdenCompra, on_delete=models.CASCADE, related_name="detalles")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="detalles_oc")
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    costo_unitario = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        verbose_name = "Detalle de Orden de Compra"
        verbose_name_plural = "Detalles de Orden de Compra"
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="check_detalle_oc_cantidad_pos"),
        ]

    @property
    def subtotal(self) -> Decimal:
        return self.costo_unitario * Decimal(self.cantidad)


class NotificacionStock(models.Model):
    """Registro persistente de alertas enviadas por correo ante stock crítico (RF05 / CU-08)."""
    sucursal = models.ForeignKey(Sucursal, on_delete=models.PROTECT, related_name="notificaciones")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="notificaciones")
    orden_compra = models.ForeignKey(
        OrdenCompra, on_delete=models.SET_NULL, null=True, blank=True, related_name="notificaciones"
    )
    destinatario_email = models.EmailField()
    asunto = models.CharField(max_length=180)
    mensaje = models.TextField()
    leida = models.BooleanField(default=False)
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Notificación de Stock Crítico"
        verbose_name_plural = "Notificaciones de Stock Crítico"
        ordering = ["-fecha", "-id"]

    def __str__(self):
        return f"{self.asunto} -> {self.destinatario_email}"


class InmutableQuerySet(models.QuerySet):
    """Bloquea modificaciones y borrados masivos en bitácoras forenses (RF08 / Ley 21.459)."""

    def update(self, **kwargs):
        raise PermissionError("Bitácora inmutable: no se permiten actualizaciones (RF08 / Ley 21.459).")

    def delete(self):
        raise PermissionError("Bitácora inmutable: no se permiten eliminaciones (RF08 / Ley 21.459).")


class HistorialAuditoria(models.Model):
    usuario = models.ForeignKey(User, on_delete=models.PROTECT, related_name="auditorias")
    movimiento = models.ForeignKey(
        MovimientoInventario, on_delete=models.PROTECT, related_name="auditorias"
    )
    accion = models.CharField(max_length=60)
    saldo_anterior = models.IntegerField()
    saldo_nuevo = models.IntegerField()
    detalle = models.CharField(max_length=255, blank=True, default="")
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = InmutableQuerySet.as_manager()

    class Meta:
        verbose_name = "Registro de Auditoría"
        verbose_name_plural = "Historial de Auditoría"
        ordering = ["-fecha", "-id"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionError("HistorialAuditoria es inmutable: no se permite modificar registros (RF08).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("HistorialAuditoria es inmutable: no se permite eliminar registros (RF08).")

    def __str__(self):
        return f"[{self.accion}] {self.saldo_anterior} -> {self.saldo_nuevo}"


class EventoSeguridad(models.Model):
    """Bitácora inmutable de accesos y seguridad (OWASP A09 / Ley N° 21.459)."""
    usuario = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="eventos_seguridad"
    )
    username_intento = models.CharField(max_length=150, blank=True, default="")
    tipo_evento = models.CharField(max_length=40)
    ip_origen = models.CharField(max_length=64, blank=True, default="")
    ruta = models.CharField(max_length=200, blank=True, default="")
    detalle = models.CharField(max_length=255, blank=True, default="")
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = InmutableQuerySet.as_manager()

    class Meta:
        verbose_name = "Evento de Seguridad"
        verbose_name_plural = "Eventos de Seguridad"
        ordering = ["-fecha", "-id"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionError("EventoSeguridad es inmutable: no se permite modificar registros (Ley 21.459).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("EventoSeguridad es inmutable: no se permite eliminar registros (Ley 21.459).")

    def __str__(self):
        return f"{self.tipo_evento} ({self.username_intento})"


class EstadoRetiroChoices(models.TextChoices):
    CONFIRMADA = "CONFIRMADA", "Reserva confirmada"
    LISTA_RETIRO = "LISTA_RETIRO", "Lista para retirar en tienda"
    RETIRADA = "RETIRADA", "Retirada por cliente"


class ReservaRetiro(models.Model):
    """Seguimiento de reservas web para retiro en tienda (1:1 con MovimientoInventario)."""
    movimiento = models.OneToOneField(
        MovimientoInventario, on_delete=models.CASCADE, related_name="reserva_retiro"
    )
    nombre_cliente = models.CharField(max_length=100)
    email_cliente = models.EmailField(max_length=120, db_index=True)
    telefono_cliente = models.CharField(max_length=25, blank=True, default="")
    estado_retiro = models.CharField(
        max_length=20,
        choices=EstadoRetiroChoices.choices,
        default=EstadoRetiroChoices.CONFIRMADA,
    )
    fecha_limite_retiro = models.DateTimeField()
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Reserva de Retiro Web"
        verbose_name_plural = "Reservas de Retiro Web"
        ordering = ["-actualizado_en", "-id"]

    @property
    def paso_actual(self) -> int:
        mapa = {
            EstadoRetiroChoices.CONFIRMADA: 1,
            EstadoRetiroChoices.LISTA_RETIRO: 2,
            EstadoRetiroChoices.RETIRADA: 3,
        }
        return mapa.get(self.estado_retiro, 1)

    @property
    def folio_corto(self) -> str:
        return self.movimiento.documento_referencia.split(" | ")[0]

    def __str__(self):
        return f"{self.folio_corto} - {self.nombre_cliente} ({self.estado_retiro})"
