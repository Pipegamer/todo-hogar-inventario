"""Resolución local de imágenes estáticas compatible con CSP estricta y WhiteNoise."""

from pathlib import Path
import re
import unicodedata

from django import template
from django.conf import settings
from django.templatetags.static import static

register = template.Library()

IMG_DIR = Path(settings.BASE_DIR) / "inventario" / "static" / "inventario" / "img"
EXTS = (".jpg", ".jpeg", ".png", ".webp", ".svg")


def _slug_basico(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")


def _buscar_archivo(candidatos) -> str:
    for base in candidatos:
        for ext in EXTS:
            fname = f"{base}{ext}"
            if (IMG_DIR / fname).exists():
                return static(f"inventario/img/{fname}")
    return static("inventario/img/login_banner.svg")


def _clave_categoria(nombre_categoria: str) -> str:
    slug = _slug_basico(nombre_categoria)
    if "electro" in slug:
        return "cat_electrohogar"
    if "menaje" in slug or "cocina" in slug:
        return "cat_menaje"
    if "mueble" in slug or "organiza" in slug:
        return "cat_muebles"
    return f"cat_{slug}"


@register.simple_tag
def img_local(nombre_base: str) -> str:
    return _buscar_archivo([nombre_base, "hero_hogar", "login_banner"])


@register.simple_tag
def img_categoria(categoria) -> str:
    nombre = getattr(categoria, "nombre", str(categoria))
    clave = _clave_categoria(nombre)
    return _buscar_archivo([clave, f"cat_{_slug_basico(nombre)}", "hero_hogar"])


@register.simple_tag
def img_producto(producto) -> str:
    sku_slug = _slug_basico(getattr(producto, "sku", ""))
    cat_nombre = getattr(getattr(producto, "categoria", None), "nombre", "")
    clave_cat = _clave_categoria(cat_nombre)
    return _buscar_archivo([f"prod_{sku_slug}", clave_cat, "hero_hogar"])