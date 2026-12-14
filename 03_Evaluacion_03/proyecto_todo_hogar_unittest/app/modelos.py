"""Entidades del modelo de dominio de Todo Hogar (Capítulo 7 y 8 del Informe)."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional


class TipoMovimiento(str, Enum):
    ENTRADA_COMPRA = "ENTRADA_COMPRA"
    SALIDA_VENTA = "SALIDA_VENTA"
    AJUSTE_MERMA = "AJUSTE_MERMA"
    TRASPASO = "TRASPASO"


class EstadoTraspaso(str, Enum):
    COMPLETADO = "COMPLETADO"
    EN_TRANSITO = "EN_TRANSITO"
    RECIBIDO = "RECIBIDO"


class EstadoOC(str, Enum):
    BORRADOR = "BORRADOR"
    EMITIDA = "EMITIDA"
    RECIBIDA = "RECIBIDA"
    CANCELADA = "CANCELADA"


@dataclass
class Categoria:
    id: int
    nombre: str
    descripcion: str = ""
    activa: bool = True


@dataclass
class Sucursal:
    id: int
    nombre: str
    direccion: str
    es_bodega_central: bool = False
    activa: bool = True


@dataclass
class Proveedor:
    id: int
    rut: str
    razon_social: str
    email: str
    telefono: str = ""
    activo: bool = True


@dataclass
class Producto:
    id: int
    sku: str
    nombre: str
    categoria_id: int
    precio_venta: Decimal
    proveedor_habitual_id: Optional[int] = None
    activo: bool = True


@dataclass
class InventarioStock:
    id: int
    sucursal_id: int
    producto_id: int
    stock_fisico: int
    stock_minimo: int
    ubicacion_bodega: str = "BODEGA-GENERAL"

    def es_stock_critico(self) -> bool:
        return self.stock_fisico <= self.stock_minimo


@dataclass
class MovimientoInventario:
    id: int
    tipo_movimiento: TipoMovimiento
    usuario_id: int
    producto_id: int
    cantidad: int
    documento_referencia: str
    sucursal_origen_id: Optional[int] = None
    sucursal_destino_id: Optional[int] = None
    costo_unitario: Decimal = Decimal("0.00")
    estado: EstadoTraspaso = EstadoTraspaso.COMPLETADO
    fecha: datetime = field(default_factory=datetime.now)


@dataclass
class OrdenCompra:
    id: int
    codigo_oc: str
    proveedor_id: int
    producto_id: int
    cantidad_sugerida: int
    estado: EstadoOC = EstadoOC.BORRADOR
    fecha_emision: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True)
class HistorialAuditoria:
    """Bitácora inmutable exigida por RF08 (frozen=True impide mutación)."""
    id: int
    usuario_id: int
    movimiento_id: int
    accion: str
    saldo_anterior: int
    saldo_nuevo: int
    fecha: datetime = field(default_factory=datetime.now)
