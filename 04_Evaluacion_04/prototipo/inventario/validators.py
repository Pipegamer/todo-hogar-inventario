"""Validadores de dominio y generadores automáticos (RUT chileno Módulo 11 y SKU)."""

import re
import unicodedata
from django.core.exceptions import ValidationError


def calcular_dv_rut(cuerpo: str) -> str:
    suma = 0
    multiplicador = 2
    for digito in reversed(cuerpo):
        suma += int(digito) * multiplicador
        multiplicador = 2 if multiplicador == 7 else multiplicador + 1
    resto = 11 - (suma % 11)
    if resto == 11:
        return "0"
    if resto == 10:
        return "K"
    return str(resto)


def validar_y_formatear_rut(valor: str) -> str:
    """Valida RUT chileno (Módulo 11) y lo devuelve en formato XX.XXX.XXX-K."""
    if not valor or not isinstance(valor, str):
        raise ValidationError("El RUT es obligatorio.")

    limpio = re.sub(r"[.\-\s]", "", valor.strip().upper())
    if len(limpio) < 8 or len(limpio) > 9:
        raise ValidationError("El RUT debe tener entre 7 y 8 dígitos más dígito verificador.")

    cuerpo, dv = limpio[:-1], limpio[-1]
    if not cuerpo.isdigit() or dv not in "0123456789K":
        raise ValidationError("Formato de RUT inválido. Ejemplo válido: 76.543.210-3.")

    if calcular_dv_rut(cuerpo) != dv:
        raise ValidationError("El dígito verificador del RUT no es válido.")

    cuerpo_formateado = f"{int(cuerpo):,}".replace(",", ".")
    return f"{cuerpo_formateado}-{dv}"


def generar_siguiente_sku(categoria) -> str:
    """Genera un SKU correlativo único reutilizando el prefijo existente de la categoría."""
    from inventario.models import Producto

    prefijo = None
    ultimo_sku = (
        Producto.objects.filter(categoria=categoria)
        .order_by("-id")
        .values_list("sku", flat=True)
        .first()
    )
    if ultimo_sku:
        match = re.match(r"^([A-Z0-9-]+-)(\d+)$", ultimo_sku)
        if match:
            prefijo = match.group(1)

    if not prefijo:
        nombre_norm = unicodedata.normalize("NFKD", categoria.nombre).encode("ascii", "ignore").decode("ascii")
        letras = re.sub(r"[^A-Z]", "", nombre_norm.upper())
        prefijo_cat = (letras[:3] or "GEN").ljust(3, "X")
        prefijo = f"TH-{prefijo_cat}-"

    existentes = Producto.objects.filter(sku__startswith=prefijo).values_list("sku", flat=True)
    max_num = 100
    for sku in existentes:
        sufijo = sku[len(prefijo):]
        if sufijo.isdigit():
            max_num = max(max_num, int(sufijo))

    siguiente = max_num + 1
    candidato = f"{prefijo}{siguiente:03d}"
    while Producto.objects.filter(sku=candidato).exists():
        siguiente += 1
        candidato = f"{prefijo}{siguiente:03d}"
    return candidato
