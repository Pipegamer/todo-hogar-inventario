"""Excepciones de dominio del Sistema de Gestión de Inventario - Todo Hogar."""


class TodoHogarError(Exception):
    """Excepción base para reglas de negocio de Todo Hogar."""


class ValidacionCatalogoError(TodoHogarError):
    """Se lanza cuando los datos de catálogo o movimiento incumplen RF02/RF03."""


class StockInsuficienteError(TodoHogarError):
    """Se lanza cuando la cantidad solicitada supera el stock físico disponible (CU-07)."""


class TraspasoInvalidoError(TodoHogarError):
    """Se lanza cuando un traspaso inter-sucursal tiene estado o sucursal inválida (CU-05)."""
