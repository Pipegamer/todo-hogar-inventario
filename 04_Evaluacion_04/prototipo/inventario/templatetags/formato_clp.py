"""Filtro de plantilla para formatear montos en pesos chilenos ($24.990)."""

from decimal import Decimal, InvalidOperation
from django import template

register = template.Library()


@register.filter
def clp(value):
    try:
        entero = int(round(Decimal(str(value))))
        return "$" + f"{entero:,}".replace(",", ".")
    except (InvalidOperation, ValueError, TypeError):
        return "$0"