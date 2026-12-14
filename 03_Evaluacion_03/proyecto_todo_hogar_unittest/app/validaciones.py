"""Reglas de validación de catálogo y movimientos (RF02, RF03, DER)."""

import re
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional

from app.excepciones import ValidacionCatalogoError

SKU_REGEX = re.compile(r"^[A-Z0-9-]{3,50}$")


def validar_sku_producto(sku: str, skus_existentes: Optional[Iterable[str]] = None) -> str:
    """Valida formato, obligatoriedad y unicidad del código SKU (RF02)."""
    if not isinstance(sku, str):
        raise ValidacionCatalogoError("El SKU debe ser una cadena de texto.")

    sku_limpio = sku.strip().upper()
    if not sku_limpio:
        raise ValidacionCatalogoError("El SKU es obligatorio.")

    if not SKU_REGEX.match(sku_limpio):
        raise ValidacionCatalogoError(
            "El SKU debe tener entre 3 y 50 caracteres alfanuméricos o guiones."
        )

    if skus_existentes is not None:
        existentes_normalizados = {s.strip().upper() for s in skus_existentes}
        if sku_limpio in existentes_normalizados:
            raise ValidacionCatalogoError(f"El SKU '{sku_limpio}' ya existe en el catálogo.")

    return sku_limpio


def validar_categoria_producto(
    categoria_id: Optional[int], categorias_activas: Iterable[int]
) -> int:
    """Valida que el producto tenga una categoría obligatoria y activa (RF02)."""
    if categoria_id is None or not isinstance(categoria_id, int):
        raise ValidacionCatalogoError("La categoría del producto es obligatoria.")

    if categoria_id not in set(categorias_activas):
        raise ValidacionCatalogoError(f"La categoría ID {categoria_id} no existe o está inactiva.")

    return categoria_id


def validar_precio_producto(precio: str) -> Decimal:
    """Valida que el precio de venta sea un Decimal positivo con hasta 2 decimales."""
    if not isinstance(precio, str) or not precio.strip():
        raise ValidacionCatalogoError("El precio del producto es obligatorio.")

    try:
        valor = Decimal(precio.strip())
    except InvalidOperation as exc:
        raise ValidacionCatalogoError("El precio debe ser un número decimal válido.") from exc

    if not valor.is_finite() or valor <= Decimal("0.00"):
        raise ValidacionCatalogoError("El precio debe ser mayor a 0.")

    if valor >= Decimal("100000000"):
        raise ValidacionCatalogoError("El precio excede el máximo permitido.")

    if valor.as_tuple().exponent < -2:
        raise ValidacionCatalogoError("El precio admite como máximo 2 decimales.")

    return valor


def validar_cantidad_movimiento(cantidad: int) -> int:
    """Valida restricción CHECK (cantidad > 0) de detalle_movimientos."""
    if isinstance(cantidad, bool) or not isinstance(cantidad, int) or cantidad <= 0:
        raise ValidacionCatalogoError("La cantidad del movimiento debe ser un entero mayor a 0.")
    return cantidad
