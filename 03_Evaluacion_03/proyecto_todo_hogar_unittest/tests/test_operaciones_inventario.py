"""Pruebas unitarias e integración de operaciones de inventario Todo Hogar (CU-03, CU-05, CU-07, CU-08, CU-11)."""

import unittest
from decimal import Decimal

from app.excepciones import StockInsuficienteError
from app.modelos import EstadoOC, EstadoTraspaso, InventarioStock, Producto
from app.servicios import SistemaInventarioTodoHogar


class TestOperacionesInventario(unittest.TestCase):

    def setUp(self):
        self.sistema = SistemaInventarioTodoHogar()
        self.producto = Producto(
            id=1,
            sku="TH-ELC-101",
            nombre="Hervidor Eléctrico Inox 1.7L",
            categoria_id=1,
            precio_venta=Decimal("24990.00"),
            proveedor_habitual_id=10,
        )
        self.sistema.productos[self.producto.id] = self.producto

        # Sucursal 1: Bodega Central (stock=20, stock_minimo=5)
        self.inv_central = InventarioStock(
            id=1, sucursal_id=1, producto_id=1, stock_fisico=20, stock_minimo=5
        )
        # Sucursal 2: Tienda Centro (stock=3, stock_minimo=5)
        self.inv_tienda = InventarioStock(
            id=2, sucursal_id=2, producto_id=1, stock_fisico=3, stock_minimo=5
        )
        self.sistema.registrar_inventario_inicial(self.inv_central)
        self.sistema.registrar_inventario_inicial(self.inv_tienda)

    def test_inv01_entrada_mercaderia_incrementa_stock_y_auditoria(self):
        mov = self.sistema.registrar_entrada_mercaderia(
            usuario_id=100,
            sucursal_destino_id=1,
            producto_id=1,
            cantidad=10,
            costo_unitario=Decimal("14500.00"),
            documento_referencia="FAC-9001",
        )
        self.assertEqual(self.inv_central.stock_fisico, 30)
        self.assertEqual(mov.estado, EstadoTraspaso.COMPLETADO)
        self.assertEqual(len(self.sistema.historial_auditoria), 1)
        aud = self.sistema.historial_auditoria[0]
        self.assertEqual((aud.saldo_anterior, aud.saldo_nuevo), (20, 30))

    def test_inv02_venta_con_stock_suficiente_descuenta_stock(self):
        mov, oc = self.sistema.registrar_venta_y_reserva(
            usuario_id=200,
            sucursal_id=1,
            producto_id=1,
            cantidad=8,
            documento_referencia="BOL-4501",
        )
        self.assertEqual(self.inv_central.stock_fisico, 12)
        self.assertEqual(mov.cantidad, 8)
        self.assertIsNone(oc)

    def test_inv03_venta_sin_stock_suficiente_lanza_error_y_mantiene_saldo(self):
        with self.assertRaises(StockInsuficienteError):
            self.sistema.registrar_venta_y_reserva(
                usuario_id=200,
                sucursal_id=2,
                producto_id=1,
                cantidad=10,
                documento_referencia="BOL-4502",
            )
        self.assertEqual(self.inv_tienda.stock_fisico, 3)
        self.assertEqual(len(self.sistema.historial_auditoria), 0)

    def test_inv04_stock_critico_genera_orden_compra_borrador(self):
        _, oc = self.sistema.registrar_venta_y_reserva(
            usuario_id=200,
            sucursal_id=1,
            producto_id=1,
            cantidad=16,  # 20 - 16 = 4 <= stock_minimo (5)
            documento_referencia="BOL-4503",
        )
        self.assertEqual(self.inv_central.stock_fisico, 4)
        self.assertIsNotNone(oc)
        self.assertEqual(oc.estado, EstadoOC.BORRADOR)
        self.assertEqual(oc.proveedor_id, 10)
        self.assertEqual(oc.cantidad_sugerida, 6)

    def test_inv05_traspaso_inter_sucursal_en_transito_y_confirmacion(self):
        # Etapa 1: Despacho desde Bodega Central (20 -> 15); Tienda Centro sigue en 3
        mov = self.sistema.despachar_traspaso(
            usuario_id=100,
            sucursal_origen_id=1,
            sucursal_destino_id=2,
            producto_id=1,
            cantidad=5,
            guia_despacho="GD-778",
        )
        self.assertEqual(mov.estado, EstadoTraspaso.EN_TRANSITO)
        self.assertEqual(self.inv_central.stock_fisico, 15)
        self.assertEqual(self.inv_tienda.stock_fisico, 3)

        # Etapa 2: Recepción física en Tienda Centro (3 -> 8) y cambio a RECIBIDO
        mov_recibido = self.sistema.confirmar_recepcion_traspaso(
            usuario_receptor_id=105, movimiento_id=mov.id
        )
        self.assertEqual(mov_recibido.estado, EstadoTraspaso.RECIBIDO)
        self.assertEqual(self.inv_tienda.stock_fisico, 8)
        self.assertEqual(len(self.sistema.historial_auditoria), 2)


if __name__ == "__main__":
    unittest.main()
