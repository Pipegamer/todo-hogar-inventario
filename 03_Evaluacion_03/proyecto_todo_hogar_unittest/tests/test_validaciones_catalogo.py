"""Pruebas unitarias de validaciones de catálogo y movimientos (RF02, RF03)."""

import unittest
from decimal import Decimal

from app.excepciones import ValidacionCatalogoError
from app.validaciones import (
    validar_cantidad_movimiento,
    validar_categoria_producto,
    validar_precio_producto,
    validar_sku_producto,
)


class TestValidacionesCatalogo(unittest.TestCase):

    def test_val01_sku_valido_limpia_espacios_y_normaliza(self):
        sku = validar_sku_producto("  th-men-001  ", skus_existentes=["TH-ELC-002"])
        self.assertEqual(sku, "TH-MEN-001")

    def test_val02_sku_vacio_o_duplicado_rechazado(self):
        with self.assertRaises(ValidacionCatalogoError):
            validar_sku_producto("   ")
        with self.assertRaises(ValidacionCatalogoError):
            validar_sku_producto("TH-MEN-001", skus_existentes=["th-men-001"])

    def test_val03_producto_sin_categoria_rechazado(self):
        with self.assertRaises(ValidacionCatalogoError):
            validar_categoria_producto(None, categorias_activas=[1, 2, 3])
        with self.assertRaises(ValidacionCatalogoError):
            validar_categoria_producto(99, categorias_activas=[1, 2, 3])

    def test_val04_precio_producto_decimal_positivo_y_rechazo_invalidos(self):
        self.assertEqual(validar_precio_producto("19990.50"), Decimal("19990.50"))
        for precio_invalido in ("", "0", "-500", "12.345", "NaN", "abc"):
            with self.subTest(precio=precio_invalido):
                with self.assertRaises(ValidacionCatalogoError):
                    validar_precio_producto(precio_invalido)

    def test_val05_cantidad_movimiento_debe_ser_mayor_a_cero(self):
        self.assertEqual(validar_cantidad_movimiento(15), 15)
        for cant_invalida in (0, -3, False):
            with self.subTest(cantidad=cant_invalida):
                with self.assertRaises(ValidacionCatalogoError):
                    validar_cantidad_movimiento(cant_invalida)


if __name__ == "__main__":
    unittest.main()
