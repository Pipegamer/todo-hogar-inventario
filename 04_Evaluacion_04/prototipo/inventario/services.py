"""
Servicios de dominio — Todo Hogar:
- FolioService: folios correlativos automáticos (REC, BOL, AJ, GD, OC)
- NotificationService: alertas por correo local + bandeja persistente (RF05 / CU-08)
- AuditoriaService: bitácoras inmutables (RF08 / OWASP A09 / Ley N° 21.459)
- StockEngine, PurchaseService y BranchTransferService: transacciones ACID
"""

from decimal import Decimal
from typing import Optional, Tuple

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from inventario.models import (
    DetalleMovimiento,
    DetalleOrdenCompra,
    EstadoMovimientoChoices,
    EstadoOCChoices,
    EventoSeguridad,
    HistorialAuditoria,
    InventarioStock,
    MovimientoInventario,
    NotificacionStock,
    OrdenCompra,
    Producto,
    Proveedor,
    RolChoices,
    Sucursal,
    TipoMovimientoChoices,
    UsuarioPerfil,
)


class ErrorDominioTodoHogar(Exception):
    """Excepción base de reglas de negocio de Todo Hogar."""


class StockInsuficienteError(ErrorDominioTodoHogar):
    """Bloquea ventas, ajustes o traspasos cuando falta stock físico."""


class TraspasoInvalidoError(ErrorDominioTodoHogar):
    """Bloquea traspasos mal formados o recepciones duplicadas."""


class OrdenCompraInvalidaError(ErrorDominioTodoHogar):
    """Bloquea transiciones de estado inválidas en órdenes de compra."""


class FolioService:
    """Genera folios internos correlativos por año (REC, BOL, AJ, GD, OC)."""

    @staticmethod
    def generar_folio_movimiento(tipo_movimiento: str, ref_externa: str = "") -> str:
        prefijos = {
            TipoMovimientoChoices.ENTRADA_COMPRA: "REC",
            TipoMovimientoChoices.SALIDA_VENTA: "BOL",
            TipoMovimientoChoices.AJUSTE_MERMA: "AJ",
            TipoMovimientoChoices.TRASPASO: "GD",
        }
        prefijo = prefijos.get(tipo_movimiento, "MOV")
        anio = timezone.now().year
        base = f"{prefijo}-{anio}-"
        correlativo = (
            MovimientoInventario.objects.filter(
                tipo_movimiento=tipo_movimiento, documento_referencia__startswith=base
            ).count()
            + 1
        )
        folio = f"{base}{correlativo:04d}"
        while MovimientoInventario.objects.filter(documento_referencia__startswith=folio).exists():
            correlativo += 1
            folio = f"{base}{correlativo:04d}"

        ext = (ref_externa or "").strip()
        if ext:
            return f"{folio} | {ext}"[:80]
        return folio

    @staticmethod
    def generar_codigo_oc() -> str:
        anio = timezone.now().year
        base = f"OC-{anio}-"
        correlativo = OrdenCompra.objects.filter(codigo_oc__startswith=base).count() + 1
        codigo = f"{base}{correlativo:04d}"
        while OrdenCompra.objects.filter(codigo_oc=codigo).exists():
            correlativo += 1
            codigo = f"{base}{correlativo:04d}"
        return codigo


class NotificationService:
    """Despacha alerta por correo (filebased local) y registra en NotificacionStock (RF05)."""

    @staticmethod
    def _obtener_destinatario_compras() -> str:
        perfil = (
            UsuarioPerfil.objects.select_related("user")
            .filter(rol__in=[RolChoices.GERENTE, RolChoices.ADMINISTRADOR], activo=True)
            .exclude(user__email="")
            .first()
        )
        if perfil and perfil.user.email:
            return perfil.user.email
        return "compras@todohogar.cl"

    @classmethod
    def notificar_stock_critico(
        cls, inventario: InventarioStock, orden: Optional[OrdenCompra] = None
    ) -> NotificacionStock:
        destinatario = cls._obtener_destinatario_compras()
        asunto = (
            f"[Alerta Stock Crítico] {inventario.producto.sku} en {inventario.sucursal.nombre}"
        )
        cuerpo = (
            f"El producto {inventario.producto.nombre} ({inventario.producto.sku}) "
            f"en {inventario.sucursal.nombre} alcanzó un nivel crítico de inventario.\n"
            f"- Stock físico actual: {inventario.stock_fisico} unidades\n"
            f"- Stock mínimo configurado: {inventario.stock_minimo} unidades\n"
        )
        if orden:
            cuerpo += (
                f"- Orden de compra sugerida generada: {orden.codigo_oc} (Estado: BORRADOR)\n"
                f"- Proveedor habitual: {orden.proveedor.razon_social}\n"
            )

        notif = NotificacionStock.objects.create(
            sucursal=inventario.sucursal,
            producto=inventario.producto,
            orden_compra=orden,
            destinatario_email=destinatario,
            asunto=asunto,
            mensaje=cuerpo,
        )
        send_mail(
            subject=asunto,
            message=cuerpo,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "notificaciones@todohogar.cl"),
            recipient_list=[destinatario],
            fail_silently=True,
        )
        return notif


class AuditoriaService:
    @staticmethod
    def registrar_movimiento(
        usuario: User,
        movimiento: MovimientoInventario,
        accion: str,
        saldo_anterior: int,
        saldo_nuevo: int,
        detalle: str = "",
    ) -> HistorialAuditoria:
        return HistorialAuditoria.objects.create(
            usuario=usuario,
            movimiento=movimiento,
            accion=accion,
            saldo_anterior=saldo_anterior,
            saldo_nuevo=saldo_nuevo,
            detalle=detalle,
        )

    @staticmethod
    def registrar_evento_seguridad(
        tipo_evento: str,
        username_intento: str = "",
        usuario: Optional[User] = None,
        ip_origen: str = "",
        ruta: str = "",
        detalle: str = "",
    ) -> EventoSeguridad:
        return EventoSeguridad.objects.create(
            usuario=usuario,
            username_intento=username_intento,
            tipo_evento=tipo_evento,
            ip_origen=ip_origen,
            ruta=ruta,
            detalle=detalle,
        )


class PurchaseService:
    @classmethod
    def verificar_y_sugerir_oc(
        cls, inventario: InventarioStock, usuario: User
    ) -> Optional[OrdenCompra]:
        """Si stock_fisico <= stock_minimo genera OC en BORRADOR (si no hay BORRADOR/EMITIDA) y envía alerta."""
        if not inventario.es_critico:
            return None

        existe_pendiente = OrdenCompra.objects.filter(
            sucursal_destino=inventario.sucursal,
            estado__in=[EstadoOCChoices.BORRADOR, EstadoOCChoices.EMITIDA],
            detalles__producto=inventario.producto,
        ).exists()
        if existe_pendiente:
            return None

        proveedor = inventario.producto.proveedor_habitual
        if proveedor is None or not proveedor.activo:
            proveedor = Proveedor.objects.filter(activo=True).first()
        if proveedor is None:
            NotificationService.notificar_stock_critico(inventario, None)
            return None

        cantidad_reposicion = max(inventario.stock_minimo * 2 - inventario.stock_fisico, 5)
        costo_estimado = (
            inventario.producto.precio_venta * Decimal("0.65")
        ).quantize(Decimal("0.01"))
        total = costo_estimado * Decimal(cantidad_reposicion)

        oc = OrdenCompra.objects.create(
            proveedor=proveedor,
            creado_por=usuario,
            sucursal_destino=inventario.sucursal,
            codigo_oc=FolioService.generar_codigo_oc(),
            estado=EstadoOCChoices.BORRADOR,
            total=total,
        )
        DetalleOrdenCompra.objects.create(
            orden_compra=oc,
            producto=inventario.producto,
            cantidad=cantidad_reposicion,
            costo_unitario=costo_estimado,
        )
        NotificationService.notificar_stock_critico(inventario, oc)
        return oc

    @classmethod
    @transaction.atomic
    def crear_orden_manual(
        cls,
        usuario: User,
        proveedor: Proveedor,
        sucursal_destino: Sucursal,
        producto: Producto,
        cantidad: int,
        costo_unitario: Decimal,
    ) -> OrdenCompra:
        if cantidad <= 0:
            raise OrdenCompraInvalidaError("La cantidad solicitada debe ser mayor a 0.")
        if not proveedor.activo or not sucursal_destino.activa or not producto.activo:
            raise OrdenCompraInvalidaError("Proveedor, sucursal y producto deben estar activos.")
        total = costo_unitario * Decimal(cantidad)
        oc = OrdenCompra.objects.create(
            proveedor=proveedor,
            creado_por=usuario,
            sucursal_destino=sucursal_destino,
            codigo_oc=FolioService.generar_codigo_oc(),
            estado=EstadoOCChoices.BORRADOR,
            total=total,
        )
        DetalleOrdenCompra.objects.create(
            orden_compra=oc,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
        )
        return oc

    @classmethod
    @transaction.atomic
    def emitir_orden(cls, orden: OrdenCompra) -> OrdenCompra:
        orden_db = OrdenCompra.objects.select_for_update().get(pk=orden.pk)
        if orden_db.estado != EstadoOCChoices.BORRADOR:
            raise OrdenCompraInvalidaError("Solo se pueden emitir órdenes en estado BORRADOR.")
        orden_db.estado = EstadoOCChoices.EMITIDA
        orden_db.save(update_fields=["estado"])
        orden.estado = orden_db.estado
        return orden_db

    @classmethod
    @transaction.atomic
    def cancelar_orden(cls, orden: OrdenCompra) -> OrdenCompra:
        orden_db = OrdenCompra.objects.select_for_update().get(pk=orden.pk)
        if orden_db.estado == EstadoOCChoices.RECIBIDA:
            raise OrdenCompraInvalidaError("No se puede cancelar una orden que ya fue recibida.")
        if orden_db.estado == EstadoOCChoices.CANCELADA:
            raise OrdenCompraInvalidaError("La orden de compra ya se encuentra cancelada.")
        orden_db.estado = EstadoOCChoices.CANCELADA
        orden_db.save(update_fields=["estado"])
        orden.estado = orden_db.estado
        return orden_db

    @classmethod
    @transaction.atomic
    def recibir_orden(cls, orden: OrdenCompra, usuario: User) -> OrdenCompra:
        orden_db = (
            OrdenCompra.objects.select_for_update()
            .select_related("sucursal_destino")
            .get(pk=orden.pk)
        )
        if orden_db.estado != EstadoOCChoices.EMITIDA:
            raise OrdenCompraInvalidaError("Solo se pueden recibir órdenes en estado EMITIDA.")
        for det in orden_db.detalles.select_related("producto"):
            StockEngine.registrar_entrada(
                usuario=usuario,
                sucursal=orden_db.sucursal_destino,
                producto=det.producto,
                cantidad=det.cantidad,
                costo_unitario=det.costo_unitario,
                documento_referencia=orden_db.codigo_oc,
                observacion=f"Recepción de orden de compra {orden_db.codigo_oc}",
            )
        orden_db.estado = EstadoOCChoices.RECIBIDA
        orden_db.save(update_fields=["estado"])
        orden.estado = orden_db.estado
        return orden_db


class StockEngine:
    @staticmethod
    def _obtener_o_crear_stock_bloqueado(
        sucursal: Sucursal, producto: Producto
    ) -> InventarioStock:
        inventario, _ = InventarioStock.objects.select_for_update().get_or_create(
            sucursal=sucursal,
            producto=producto,
            defaults={"stock_fisico": 0, "stock_minimo": 5, "ubicacion_bodega": "BODEGA-GEN"},
        )
        return inventario

    @classmethod
    @transaction.atomic
    def registrar_entrada(
        cls,
        usuario: User,
        sucursal: Sucursal,
        producto: Producto,
        cantidad: int,
        costo_unitario: Decimal,
        documento_referencia: str = "",
        observacion: str = "",
    ) -> MovimientoInventario:
        if cantidad <= 0:
            raise ErrorDominioTodoHogar("La cantidad de entrada debe ser mayor a 0.")
        if not sucursal.activa or not producto.activo:
            raise ErrorDominioTodoHogar("La sucursal y el producto deben estar activos.")

        doc_final = FolioService.generar_folio_movimiento(
            TipoMovimientoChoices.ENTRADA_COMPRA, documento_referencia
        )

        inventario = cls._obtener_o_crear_stock_bloqueado(sucursal, producto)
        saldo_anterior = inventario.stock_fisico
        inventario.stock_fisico += cantidad
        inventario.save(update_fields=["stock_fisico"])

        mov = MovimientoInventario.objects.create(
            usuario=usuario,
            sucursal_destino=sucursal,
            tipo_movimiento=TipoMovimientoChoices.ENTRADA_COMPRA,
            estado=EstadoMovimientoChoices.COMPLETADO,
            documento_referencia=doc_final,
            observacion=observacion.strip(),
        )
        DetalleMovimiento.objects.create(
            movimiento=mov,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
        )
        AuditoriaService.registrar_movimiento(
            usuario=usuario,
            movimiento=mov,
            accion="ENTRADA_COMPRA",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inventario.stock_fisico,
            detalle=f"{producto.sku} (+{cantidad}) en {sucursal.nombre} [{doc_final}]",
        )
        return mov

    @classmethod
    @transaction.atomic
    def registrar_ajuste_merma(
        cls,
        usuario: User,
        sucursal: Sucursal,
        producto: Producto,
        cantidad: int,
        documento_referencia: str = "",
        observacion: str = "",
    ) -> Tuple[MovimientoInventario, Optional[OrdenCompra]]:
        if cantidad <= 0:
            raise ErrorDominioTodoHogar("La cantidad de merma debe ser mayor a 0.")
        if not sucursal.activa or not producto.activo:
            raise ErrorDominioTodoHogar("La sucursal y el producto deben estar activos.")

        doc_final = FolioService.generar_folio_movimiento(
            TipoMovimientoChoices.AJUSTE_MERMA, documento_referencia
        )

        inventario = cls._obtener_o_crear_stock_bloqueado(sucursal, producto)
        if inventario.stock_fisico < cantidad:
            raise StockInsuficienteError(
                f"Stock insuficiente en {sucursal.nombre} "
                f"(disponible: {inventario.stock_fisico}, solicitado: {cantidad})."
            )

        saldo_anterior = inventario.stock_fisico
        inventario.stock_fisico -= cantidad
        inventario.save(update_fields=["stock_fisico"])

        mov = MovimientoInventario.objects.create(
            usuario=usuario,
            sucursal_origen=sucursal,
            tipo_movimiento=TipoMovimientoChoices.AJUSTE_MERMA,
            estado=EstadoMovimientoChoices.COMPLETADO,
            documento_referencia=doc_final,
            observacion=observacion.strip(),
        )
        DetalleMovimiento.objects.create(
            movimiento=mov,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=producto.precio_venta,
        )
        AuditoriaService.registrar_movimiento(
            usuario=usuario,
            movimiento=mov,
            accion="AJUSTE_MERMA",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inventario.stock_fisico,
            detalle=f"{producto.sku} (-{cantidad}) ajuste/merma en {sucursal.nombre} [{doc_final}]",
        )
        oc = PurchaseService.verificar_y_sugerir_oc(inventario, usuario)
        return mov, oc

    @classmethod
    @transaction.atomic
    def registrar_venta(
        cls,
        usuario: User,
        sucursal: Sucursal,
        producto: Producto,
        cantidad: int,
        documento_referencia: str = "",
        observacion: str = "",
    ) -> Tuple[MovimientoInventario, Optional[OrdenCompra]]:
        if cantidad <= 0:
            raise ErrorDominioTodoHogar("La cantidad vendida debe ser mayor a 0.")
        if not sucursal.activa or not producto.activo:
            raise ErrorDominioTodoHogar("La sucursal y el producto deben estar activos.")

        doc_final = FolioService.generar_folio_movimiento(
            TipoMovimientoChoices.SALIDA_VENTA, documento_referencia
        )

        inventario = cls._obtener_o_crear_stock_bloqueado(sucursal, producto)
        if inventario.stock_fisico < cantidad:
            raise StockInsuficienteError(
                f"Stock insuficiente para {producto.sku} en {sucursal.nombre} "
                f"(disponible: {inventario.stock_fisico}, solicitado: {cantidad})."
            )

        saldo_anterior = inventario.stock_fisico
        inventario.stock_fisico -= cantidad
        inventario.save(update_fields=["stock_fisico"])

        mov = MovimientoInventario.objects.create(
            usuario=usuario,
            sucursal_origen=sucursal,
            tipo_movimiento=TipoMovimientoChoices.SALIDA_VENTA,
            estado=EstadoMovimientoChoices.COMPLETADO,
            documento_referencia=doc_final,
            observacion=observacion.strip(),
        )
        DetalleMovimiento.objects.create(
            movimiento=mov,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=producto.precio_venta,
        )
        AuditoriaService.registrar_movimiento(
            usuario=usuario,
            movimiento=mov,
            accion="SALIDA_VENTA",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inventario.stock_fisico,
            detalle=f"Venta {producto.sku} (-{cantidad}) en {sucursal.nombre} [{doc_final}]",
        )
        oc = PurchaseService.verificar_y_sugerir_oc(inventario, usuario)
        return mov, oc


class BranchTransferService:
    @classmethod
    @transaction.atomic
    def despachar_traspaso(
        cls,
        usuario: User,
        sucursal_origen: Sucursal,
        sucursal_destino: Sucursal,
        producto: Producto,
        cantidad: int,
        guia_despacho: str = "",
        observacion: str = "",
    ) -> MovimientoInventario:
        if cantidad <= 0:
            raise TraspasoInvalidoError("La cantidad a traspasar debe ser mayor a 0.")
        if sucursal_origen.id == sucursal_destino.id:
            raise TraspasoInvalidoError("La sucursal de origen y destino deben ser distintas.")
        if not sucursal_origen.activa or not sucursal_destino.activa or not producto.activo:
            raise TraspasoInvalidoError("Sucursales y producto deben estar activos para despachar.")

        doc_final = FolioService.generar_folio_movimiento(
            TipoMovimientoChoices.TRASPASO, guia_despacho
        )

        inv_origen = StockEngine._obtener_o_crear_stock_bloqueado(sucursal_origen, producto)
        if inv_origen.stock_fisico < cantidad:
            raise StockInsuficienteError(
                f"Stock insuficiente en {sucursal_origen.nombre} "
                f"(disponible: {inv_origen.stock_fisico}, solicitado: {cantidad})."
            )

        saldo_anterior = inv_origen.stock_fisico
        inv_origen.stock_fisico -= cantidad
        inv_origen.save(update_fields=["stock_fisico"])

        mov = MovimientoInventario.objects.create(
            usuario=usuario,
            sucursal_origen=sucursal_origen,
            sucursal_destino=sucursal_destino,
            tipo_movimiento=TipoMovimientoChoices.TRASPASO,
            estado=EstadoMovimientoChoices.EN_TRANSITO,
            documento_referencia=doc_final,
            observacion=observacion.strip(),
        )
        DetalleMovimiento.objects.create(
            movimiento=mov,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=producto.precio_venta,
        )
        AuditoriaService.registrar_movimiento(
            usuario=usuario,
            movimiento=mov,
            accion="TRASPASO_DESPACHO",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inv_origen.stock_fisico,
            detalle=f"Despacho {producto.sku} (-{cantidad}) de {sucursal_origen.nombre} a {sucursal_destino.nombre} [{doc_final}]",
        )
        mov.oc_sugerida = PurchaseService.verificar_y_sugerir_oc(inv_origen, usuario)
        return mov

    @classmethod
    @transaction.atomic
    def confirmar_recepcion(cls, usuario: User, movimiento_id: int) -> MovimientoInventario:
        mov = (
            MovimientoInventario.objects.select_for_update()
            .select_related("sucursal_origen", "sucursal_destino")
            .filter(id=movimiento_id, tipo_movimiento=TipoMovimientoChoices.TRASPASO)
            .first()
        )
        if mov is None:
            raise TraspasoInvalidoError("El traspaso solicitado no existe.")
        if mov.estado != EstadoMovimientoChoices.EN_TRANSITO:
            raise TraspasoInvalidoError("Solo se pueden confirmar traspasos en estado EN TRÁNSITO.")

        for det in mov.detalles.select_related("producto"):
            inv_destino = StockEngine._obtener_o_crear_stock_bloqueado(
                mov.sucursal_destino, det.producto
            )
            saldo_anterior = inv_destino.stock_fisico
            inv_destino.stock_fisico += det.cantidad
            inv_destino.save(update_fields=["stock_fisico"])

            AuditoriaService.registrar_movimiento(
                usuario=usuario,
                movimiento=mov,
                accion="TRASPASO_RECEPCION",
                saldo_anterior=saldo_anterior,
                saldo_nuevo=inv_destino.stock_fisico,
                detalle=f"Recepción {det.producto.sku} (+{det.cantidad}) en {mov.sucursal_destino.nombre}",
            )

        mov.estado = EstadoMovimientoChoices.RECIBIDO
        mov.save(update_fields=["estado"])
        return mov