"""Servicios de aplicación y dominio: StockEngine, PurchaseService y BranchTransferService."""

from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from app.excepciones import StockInsuficienteError, TraspasoInvalidoError
from app.modelos import (
    EstadoOC,
    EstadoTraspaso,
    HistorialAuditoria,
    InventarioStock,
    MovimientoInventario,
    OrdenCompra,
    Producto,
    TipoMovimiento,
)
from app.validaciones import validar_cantidad_movimiento


class SistemaInventarioTodoHogar:
    """Motor transaccional en memoria que implementa los flujos CU-03, CU-05, CU-07, CU-08 y CU-11."""

    def __init__(self) -> None:
        self.productos: Dict[int, Producto] = {}
        self.inventarios: Dict[Tuple[int, int], InventarioStock] = {}
        self.movimientos: Dict[int, MovimientoInventario] = {}
        self.ordenes_compra: List[OrdenCompra] = []
        self.historial_auditoria: List[HistorialAuditoria] = []
        self._seq_mov = 1
        self._seq_aud = 1
        self._seq_oc = 1

    def registrar_inventario_inicial(self, inventario: InventarioStock) -> None:
        self.inventarios[(inventario.sucursal_id, inventario.producto_id)] = inventario

    def _obtener_inventario(self, sucursal_id: int, producto_id: int) -> InventarioStock:
        clave = (sucursal_id, producto_id)
        if clave not in self.inventarios:
            raise KeyError(
                f"No existe registro de stock para producto {producto_id} en sucursal {sucursal_id}."
            )
        return self.inventarios[clave]

    def _registrar_auditoria(
        self,
        usuario_id: int,
        movimiento_id: int,
        accion: str,
        saldo_anterior: int,
        saldo_nuevo: int,
    ) -> HistorialAuditoria:
        registro = HistorialAuditoria(
            id=self._seq_aud,
            usuario_id=usuario_id,
            movimiento_id=movimiento_id,
            accion=accion,
            saldo_anterior=saldo_anterior,
            saldo_nuevo=saldo_nuevo,
        )
        self._seq_aud += 1
        self.historial_auditoria.append(registro)
        return registro

    def _verificar_stock_critico_y_sugerir_oc(
        self, inventario: InventarioStock
    ) -> Optional[OrdenCompra]:
        """Secuencia 3 (RF05, RF06): genera borrador OC si stock_fisico <= stock_minimo."""
        if not inventario.es_stock_critico():
            return None

        producto = self.productos.get(inventario.producto_id)
        proveedor_id = producto.proveedor_habitual_id if producto and producto.proveedor_habitual_id else 1
        cantidad_reposicion = max(inventario.stock_minimo * 2 - inventario.stock_fisico, 1)

        oc = OrdenCompra(
            id=self._seq_oc,
            codigo_oc=f"OC-2026-{self._seq_oc:04d}",
            proveedor_id=proveedor_id,
            producto_id=inventario.producto_id,
            cantidad_sugerida=cantidad_reposicion,
            estado=EstadoOC.BORRADOR,
        )
        self._seq_oc += 1
        self.ordenes_compra.append(oc)
        return oc

    def registrar_entrada_mercaderia(
        self,
        usuario_id: int,
        sucursal_destino_id: int,
        producto_id: int,
        cantidad: int,
        costo_unitario: Decimal,
        documento_referencia: str,
    ) -> MovimientoInventario:
        """CU-03 / Secuencia 1: Entrada transaccional a bodega e historial inmutable."""
        validar_cantidad_movimiento(cantidad)
        inventario = self._obtener_inventario(sucursal_destino_id, producto_id)

        saldo_anterior = inventario.stock_fisico
        inventario.stock_fisico += cantidad
        saldo_nuevo = inventario.stock_fisico

        mov = MovimientoInventario(
            id=self._seq_mov,
            tipo_movimiento=TipoMovimiento.ENTRADA_COMPRA,
            usuario_id=usuario_id,
            sucursal_destino_id=sucursal_destino_id,
            producto_id=producto_id,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
            documento_referencia=documento_referencia,
            estado=EstadoTraspaso.COMPLETADO,
        )
        self._seq_mov += 1
        self.movimientos[mov.id] = mov

        self._registrar_auditoria(
            usuario_id=usuario_id,
            movimiento_id=mov.id,
            accion="ENTRADA_COMPRA",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=saldo_nuevo,
        )
        return mov

    def registrar_venta_y_reserva(
        self,
        usuario_id: int,
        sucursal_id: int,
        producto_id: int,
        cantidad: int,
        documento_referencia: str,
    ) -> Tuple[MovimientoInventario, Optional[OrdenCompra]]:
        """CU-07 / Secuencia 2 y 3: Descuenta stock atómicamente o lanza StockInsuficienteError."""
        validar_cantidad_movimiento(cantidad)
        inventario = self._obtener_inventario(sucursal_id, producto_id)

        if inventario.stock_fisico < cantidad:
            raise StockInsuficienteError(
                f"Stock insuficiente (disponible={inventario.stock_fisico}, solicitado={cantidad})."
            )

        saldo_anterior = inventario.stock_fisico
        inventario.stock_fisico -= cantidad
        saldo_nuevo = inventario.stock_fisico

        mov = MovimientoInventario(
            id=self._seq_mov,
            tipo_movimiento=TipoMovimiento.SALIDA_VENTA,
            usuario_id=usuario_id,
            sucursal_origen_id=sucursal_id,
            producto_id=producto_id,
            cantidad=cantidad,
            documento_referencia=documento_referencia,
            estado=EstadoTraspaso.COMPLETADO,
        )
        self._seq_mov += 1
        self.movimientos[mov.id] = mov

        self._registrar_auditoria(
            usuario_id=usuario_id,
            movimiento_id=mov.id,
            accion="SALIDA_VENTA",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=saldo_nuevo,
        )

        oc_sugerida = self._verificar_stock_critico_y_sugerir_oc(inventario)
        return mov, oc_sugerida

    def despachar_traspaso(
        self,
        usuario_id: int,
        sucursal_origen_id: int,
        sucursal_destino_id: int,
        producto_id: int,
        cantidad: int,
        guia_despacho: str,
    ) -> MovimientoInventario:
        """CU-05 / Secuencia 4 (Etapa 1): Descuenta origen y marca EN_TRANSITO sin sumar en destino."""
        validar_cantidad_movimiento(cantidad)
        if sucursal_origen_id == sucursal_destino_id:
            raise TraspasoInvalidoError("La sucursal de origen y destino no pueden ser iguales.")

        inv_origen = self._obtener_inventario(sucursal_origen_id, producto_id)
        self._obtener_inventario(sucursal_destino_id, producto_id)

        if inv_origen.stock_fisico < cantidad:
            raise StockInsuficienteError("Stock insuficiente en sucursal de origen para traspaso.")

        saldo_anterior = inv_origen.stock_fisico
        inv_origen.stock_fisico -= cantidad

        mov = MovimientoInventario(
            id=self._seq_mov,
            tipo_movimiento=TipoMovimiento.TRASPASO,
            usuario_id=usuario_id,
            sucursal_origen_id=sucursal_origen_id,
            sucursal_destino_id=sucursal_destino_id,
            producto_id=producto_id,
            cantidad=cantidad,
            documento_referencia=guia_despacho,
            estado=EstadoTraspaso.EN_TRANSITO,
        )
        self._seq_mov += 1
        self.movimientos[mov.id] = mov

        self._registrar_auditoria(
            usuario_id=usuario_id,
            movimiento_id=mov.id,
            accion="TRASPASO_DESPACHO",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inv_origen.stock_fisico,
        )
        return mov

    def confirmar_recepcion_traspaso(
        self, usuario_receptor_id: int, movimiento_id: int
    ) -> MovimientoInventario:
        """CU-05 / Secuencia 4 (Etapa 2): Valida EN_TRANSITO y suma stock en sucursal destino."""
        mov = self.movimientos.get(movimiento_id)
        if mov is None or mov.tipo_movimiento != TipoMovimiento.TRASPASO:
            raise TraspasoInvalidoError("El movimiento de traspaso no existe.")

        if mov.estado != EstadoTraspaso.EN_TRANSITO:
            raise TraspasoInvalidoError("El traspaso no se encuentra en estado EN_TRANSITO.")

        inv_destino = self._obtener_inventario(mov.sucursal_destino_id, mov.producto_id)
        saldo_anterior = inv_destino.stock_fisico
        inv_destino.stock_fisico += mov.cantidad
        mov.estado = EstadoTraspaso.RECIBIDO

        self._registrar_auditoria(
            usuario_id=usuario_receptor_id,
            movimiento_id=mov.id,
            accion="TRASPASO_RECEPCION",
            saldo_anterior=saldo_anterior,
            saldo_nuevo=inv_destino.stock_fisico,
        )
        return mov
