"""
Suite automatizada de pruebas de integración, reglas de negocio y seguridad OWASP — Todo Hogar.
Ejecutar con: python manage.py test -v 2
"""

from decimal import Decimal
import json

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from inventario.forms import ProductoForm, ProveedorForm
from inventario.models import (
    Categoria,
    EstadoMovimientoChoices,
    EstadoOCChoices,
    EstadoRetiroChoices,
    EventoSeguridad,
    HistorialAuditoria,
    InventarioStock,
    MovimientoInventario,
    NotificacionStock,
    OrdenCompra,
    Producto,
    ReservaRetiro,
    Proveedor,
    RolChoices,
    Sucursal,
    TipoMovimientoChoices,
    UsuarioPerfil,
)
from inventario.services import (
    BranchTransferService,
    OrdenCompraInvalidaError,
    PurchaseService,
    StockEngine,
    StockInsuficienteError,
    TraspasoInvalidoError,
)


class TodoHogarPrototypeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.suc_central = Sucursal.objects.create(
            nombre="Bodega Central", direccion="Av. Caupolicán 1450", es_bodega_central=True
        )
        self.suc_tienda = Sucursal.objects.create(
            nombre="Tienda Centro", direccion="Manuel Montt 820", es_bodega_central=False
        )
        self.cat = Categoria.objects.create(nombre="Electrohogar")
        self.prov = Proveedor.objects.create(
            rut="76.543.210-3", razon_social="Sur Electro", email="ventas@surelectro.cl"
        )
        self.prod = Producto.objects.create(
            sku="TH-ELC-101",
            nombre="Hervidor Inox 1.7L",
            categoria=self.cat,
            proveedor_habitual=self.prov,
            precio_venta=Decimal("24990.00"),
        )
        self.inv_central = InventarioStock.objects.create(
            sucursal=self.suc_central, producto=self.prod, stock_fisico=20, stock_minimo=5
        )
        self.inv_tienda = InventarioStock.objects.create(
            sucursal=self.suc_tienda, producto=self.prod, stock_fisico=3, stock_minimo=5
        )

        self.admin = User.objects.create_user("admin_test", "admin@todohogar.cl", "AdminPass#2026")
        self.perfil_admin = UsuarioPerfil.objects.create(
            user=self.admin, rol=RolChoices.ADMINISTRADOR, sucursal_asignada=self.suc_central
        )

        self.vendedor = User.objects.create_user("vend_test", "vend@todohogar.cl", "VendPass#2026")
        UsuarioPerfil.objects.create(
            user=self.vendedor, rol=RolChoices.VENDEDOR, sucursal_asignada=self.suc_tienda
        )

        self.bodeguero = User.objects.create_user("bod_test", "bod@todohogar.cl", "BodPass#2026")
        UsuarioPerfil.objects.create(
            user=self.bodeguero, rol=RolChoices.BODEGUERO, sucursal_asignada=self.suc_central
        )

        self.gerente = User.objects.create_user("ger_test", "ger@todohogar.cl", "GerPass#2026")
        UsuarioPerfil.objects.create(
            user=self.gerente, rol=RolChoices.GERENTE, sucursal_asignada=self.suc_central
        )

    def test_01_sku_automatico_y_rechazo_duplicado(self):
        form_auto = ProductoForm(
            data={"sku": "", "nombre": "Tostadora", "categoria": self.cat.id, "precio_venta": "19990", "activo": True}
        )
        self.assertTrue(form_auto.is_valid())
        self.assertEqual(form_auto.cleaned_data["sku"], "TH-ELC-102")

        form_dup = ProductoForm(
            data={"sku": "th-elc-101", "nombre": "Duplicado", "categoria": self.cat.id, "precio_venta": "15000", "activo": True}
        )
        self.assertFalse(form_dup.is_valid())
        self.assertIn("sku", form_dup.errors)

    def test_02_validacion_rut_chileno_modulo_11(self):
        form_bad = ProveedorForm(
            data={"rut": "76.543.210-9", "razon_social": "Falso SpA", "email": "x@x.cl", "activo": True}
        )
        self.assertFalse(form_bad.is_valid())
        self.assertIn("rut", form_bad.errors)

        form_ok = ProveedorForm(
            data={"rut": "778901234", "razon_social": "Menaje Austral", "email": "m@a.cl", "activo": True}
        )
        self.assertTrue(form_ok.is_valid())
        self.assertEqual(form_ok.cleaned_data["rut"], "77.890.123-4")

    def test_03_entrada_mercaderia_genera_folio_rec_y_auditoria(self):
        mov = StockEngine.registrar_entrada(
            usuario=self.bodeguero,
            sucursal=self.suc_central,
            producto=self.prod,
            cantidad=10,
            costo_unitario=Decimal("14000.00"),
            documento_referencia="FAC-100",
        )
        self.inv_central.refresh_from_db()
        self.assertEqual(self.inv_central.stock_fisico, 30)
        self.assertTrue(mov.documento_referencia.startswith("REC-"))
        self.assertIn("FAC-100", mov.documento_referencia)
        aud = HistorialAuditoria.objects.first()
        self.assertEqual((aud.saldo_anterior, aud.saldo_nuevo), (20, 30))

    def test_04_venta_sin_stock_bloqueada_sin_alterar_saldo(self):
        with self.assertRaises(StockInsuficienteError):
            StockEngine.registrar_venta(
                usuario=self.vendedor,
                sucursal=self.suc_tienda,
                producto=self.prod,
                cantidad=10,
            )
        self.inv_tienda.refresh_from_db()
        self.assertEqual(self.inv_tienda.stock_fisico, 3)
        self.assertEqual(HistorialAuditoria.objects.count(), 0)

    def test_05_stock_critico_crea_oc_borrador_y_envia_notificacion_correo(self):
        _, oc = StockEngine.registrar_venta(
            usuario=self.vendedor,
            sucursal=self.suc_central,
            producto=self.prod,
            cantidad=16,
        )
        self.inv_central.refresh_from_db()
        self.assertEqual(self.inv_central.stock_fisico, 4)
        self.assertIsNotNone(oc)
        self.assertEqual(oc.estado, EstadoOCChoices.BORRADOR)
        self.assertTrue(NotificacionStock.objects.filter(orden_compra=oc).exists())
        self.assertGreaterEqual(len(mail.outbox), 1)

    def test_06_traspaso_en_transito_y_recepcion_fisica(self):
        mov = BranchTransferService.despachar_traspaso(
            usuario=self.bodeguero,
            sucursal_origen=self.suc_central,
            sucursal_destino=self.suc_tienda,
            producto=self.prod,
            cantidad=5,
        )
        self.inv_central.refresh_from_db()
        self.inv_tienda.refresh_from_db()
        self.assertTrue(mov.documento_referencia.startswith("GD-"))
        self.assertEqual(mov.estado, EstadoMovimientoChoices.EN_TRANSITO)
        self.assertEqual((self.inv_central.stock_fisico, self.inv_tienda.stock_fisico), (15, 3))

        mov_rec = BranchTransferService.confirmar_recepcion(self.bodeguero, mov.id)
        self.inv_tienda.refresh_from_db()
        self.assertEqual(mov_rec.estado, EstadoMovimientoChoices.RECIBIDO)
        self.assertEqual(self.inv_tienda.stock_fisico, 8)

    def test_07_traspaso_misma_sucursal_rechazado(self):
        with self.assertRaises(TraspasoInvalidoError):
            BranchTransferService.despachar_traspaso(
                usuario=self.bodeguero,
                sucursal_origen=self.suc_central,
                sucursal_destino=self.suc_central,
                producto=self.prod,
                cantidad=2,
            )

    def test_08_ciclo_orden_compra_borrador_emitida_recibida(self):
        oc = PurchaseService.crear_orden_manual(
            usuario=self.bodeguero,
            proveedor=self.prov,
            sucursal_destino=self.suc_tienda,
            producto=self.prod,
            cantidad=7,
            costo_unitario=Decimal("15000.00"),
        )
        PurchaseService.emitir_orden(oc)
        PurchaseService.recibir_orden(oc, self.bodeguero)
        oc.refresh_from_db()
        self.inv_tienda.refresh_from_db()
        self.assertEqual(oc.estado, EstadoOCChoices.RECIBIDA)
        self.assertEqual(self.inv_tienda.stock_fisico, 10)

    def test_09_inmutabilidad_auditoria_y_eventos_seguridad_ley_21459(self):
        StockEngine.registrar_entrada(
            usuario=self.admin,
            sucursal=self.suc_central,
            producto=self.prod,
            cantidad=2,
            costo_unitario=Decimal("10000.00"),
        )
        aud = HistorialAuditoria.objects.first()
        with self.assertRaises(PermissionError):
            aud.accion = "ALTERADO"
            aud.save()
        with self.assertRaises(PermissionError):
            aud.delete()
        with self.assertRaises(PermissionError):
            HistorialAuditoria.objects.all().delete()

        ev = EventoSeguridad.objects.create(tipo_evento="LOGIN_OK", username_intento="admin_test")
        with self.assertRaises(PermissionError):
            ev.detalle = "BORRADO"
            ev.save()
        with self.assertRaises(PermissionError):
            ev.delete()

    def test_10_rbac_permisos_lectura_catalogo_y_bloqueo_403(self):
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.get(reverse("catalogo_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("producto_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("usuarios_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("auditoria_list")).status_code, 403)
        self.assertTrue(EventoSeguridad.objects.filter(tipo_evento="ACCESO_DENEGADO").exists())

    def test_11_csp_estricta_owasp_y_bloqueo_fuerza_bruta(self):
        resp = self.client.get(reverse("login"))
        self.assertEqual(resp["X-Frame-Options"], "DENY")
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
        self.assertIn("default-src 'self'", resp["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline", resp["Content-Security-Policy"])

        for _ in range(6):
            self.client.post(reverse("login"), {"username": "admin_test", "password": "wrong"})
        self.assertTrue(EventoSeguridad.objects.filter(tipo_evento="LOGIN_BLOQUEADO").exists())

    def test_12_api_stock_y_reserva_multicanal_200_y_409(self):
        self.client.force_login(self.vendedor)
        r_get = self.client.get(reverse("api_stock_json"), {"sku": "TH-ELC-101"})
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.json()["total_registros"], 2)

        r_ok = self.client.post(
            reverse("api_reserve_order"),
            data=json.dumps({"sku": "TH-ELC-101", "sucursal_id": self.suc_tienda.id, "cantidad": 2}),
            content_type="application/json",
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["stock_restante"], 1)

        r_conflict = self.client.post(
            reverse("api_reserve_order"),
            data=json.dumps({"sku": "TH-ELC-101", "sucursal_id": self.suc_tienda.id, "cantidad": 5}),
            content_type="application/json",
        )
        self.assertEqual(r_conflict.status_code, 409)

    def test_13_reportes_csv_y_pdf_para_gerencia(self):
        self.client.force_login(self.gerente)
        self.assertEqual(self.client.get(reverse("reportes")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reportes_pdf")).status_code, 200)
        r_csv = self.client.get(reverse("exportar_csv"))
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv["Content-Type"])
        self.assertIn("TH-ELC-101", r_csv.content.decode("utf-8-sig"))

    def test_14_recuperacion_y_cambio_de_clave_cu02(self):
        r_reset = self.client.post(reverse("password_reset"), {"email": "vend@todohogar.cl"})
        self.assertEqual(r_reset.status_code, 302)
        self.assertGreaterEqual(len(mail.outbox), 1)

        self.client.force_login(self.vendedor)
        r_chg = self.client.post(
            reverse("cambiar_clave"),
            {
                "old_password": "VendPass#2026",
                "new_password1": "NuevaClave#2026",
                "new_password2": "NuevaClave#2026",
            },
        )
        self.assertEqual(r_chg.status_code, 302)
        self.vendedor.refresh_from_db()
        self.assertTrue(self.vendedor.check_password("NuevaClave#2026"))

    def test_15_portada_publica_sin_autenticacion_y_sin_fuga_datos(self):
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("Hervidor Inox 1.7L", html)
        self.assertIn("Tienda Centro", html)
        self.assertNotIn("Bodega Central", html)
        self.assertNotIn("Sur Electro", html)
        self.assertNotIn("76.543.210-3", html)
        self.assertNotIn("unsafe-inline", resp["Content-Security-Policy"])

    def test_16_intranet_protegida_redirige_a_login(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp["Location"])
        self.assertIn("/intranet/", resp["Location"])

    def test_17_filtros_avanzados_portada_e_intranet(self):
        r_pub = self.client.get(
            reverse("home"),
            {
                "q": "Hervidor",
                "precio_min": "20000",
                "precio_max": "30000",
                "disp": "ULTIMAS",
                "sucursal": str(self.suc_central.id),
                "orden": "precio_asc",
            },
        )
        self.assertEqual(r_pub.status_code, 200)
        html = r_pub.content.decode("utf-8")
        self.assertIn("Hervidor Inox 1.7L", html)
        self.assertNotIn("Bodega Central", html)

        self.client.force_login(self.admin)
        r_cat = self.client.get(
            reverse("catalogo_list"),
            {"categoria": self.cat.id, "proveedor": self.prov.id, "estado": "activos", "orden": "precio_desc"},
        )
        self.assertEqual(r_cat.status_code, 200)
        self.assertIn("TH-ELC-101", r_cat.content.decode("utf-8"))

        r_stk = self.client.get(
            reverse("stock_list"),
            {"categoria": self.cat.id, "orden": "INVALID_DROP_TABLE"},
        )
        self.assertEqual(r_stk.status_code, 200)

    def test_18_reserva_publica_retiro_descuenta_stock_y_rate_limit(self):
        url_res = reverse("reserva_publica", args=[self.prod.id])

        r_get = self.client.get(url_res)
        self.assertEqual(r_get.status_code, 200)
        self.assertNotIn("Bodega Central", r_get.content.decode("utf-8"))

        r_central = self.client.post(
            url_res,
            {
                "sucursal": self.suc_central.id,
                "cantidad": 1,
                "nombre_cliente": "Cliente Prueba",
                "email_cliente": "cliente@ejemplo.cl",
            },
        )
        self.assertEqual(r_central.status_code, 200)
        self.inv_central.refresh_from_db()
        self.assertEqual(self.inv_central.stock_fisico, 20)

        r_ok = self.client.post(
            url_res,
            {
                "sucursal": self.suc_tienda.id,
                "cantidad": 2,
                "nombre_cliente": "Camila González",
                "email_cliente": "camila@ejemplo.cl",
            },
        )
        self.assertRedirects(r_ok, reverse("reserva_confirmada"))
        self.inv_tienda.refresh_from_db()
        self.assertEqual(self.inv_tienda.stock_fisico, 1)
        self.assertTrue(HistorialAuditoria.objects.filter(accion="SALIDA_VENTA").exists())
        self.assertTrue(User.objects.filter(username="canal_web", is_active=False).exists())

        r_rec = self.client.get(reverse("reserva_confirmada"))
        self.assertEqual(r_rec.status_code, 200)
        self.assertIn("WEB-RETIRO", r_rec.content.decode("utf-8"))

        cache.set("pub_reserve:127.0.0.1", 5, 600)
        r_lim = self.client.post(
            url_res,
            {
                "sucursal": self.suc_tienda.id,
                "cantidad": 1,
                "nombre_cliente": "Bot Spam",
                "email_cliente": "bot@ejemplo.cl",
            },
        )
        self.assertEqual(r_lim.status_code, 200)
        self.assertTrue(EventoSeguridad.objects.filter(tipo_evento="RESERVA_WEB_BLOQUEADA").exists())

    def test_19_orden_compra_sin_duplicados_y_sin_doble_recepcion(self):
        _, oc1 = StockEngine.registrar_venta(
            usuario=self.vendedor, sucursal=self.suc_central, producto=self.prod, cantidad=16
        )
        self.assertIsNotNone(oc1)
        PurchaseService.emitir_orden(oc1)

        _, oc2 = StockEngine.registrar_venta(
            usuario=self.vendedor, sucursal=self.suc_central, producto=self.prod, cantidad=1
        )
        self.assertIsNone(oc2)
        self.assertEqual(OrdenCompra.objects.count(), 1)

        oc_stale = OrdenCompra.objects.get(pk=oc1.pk)
        PurchaseService.recibir_orden(oc1, self.bodeguero)
        with self.assertRaises(OrdenCompraInvalidaError):
            PurchaseService.recibir_orden(oc_stale, self.bodeguero)

        oc_cancel = PurchaseService.crear_orden_manual(
            usuario=self.gerente,
            proveedor=self.prov,
            sucursal_destino=self.suc_tienda,
            producto=self.prod,
            cantidad=5,
            costo_unitario=Decimal("12000.00"),
        )
        PurchaseService.cancelar_orden(oc_cancel)
        with self.assertRaises(OrdenCompraInvalidaError):
            PurchaseService.cancelar_orden(oc_cancel)

    def test_20_traspaso_dispara_oc_en_origen_sin_alerta_falsa_en_destino(self):
        suc_norte = Sucursal.objects.create(
            nombre="Sucursal Norte", direccion="Av. Barros Arana 500", es_bodega_central=False
        )
        mov = BranchTransferService.despachar_traspaso(
            usuario=self.bodeguero,
            sucursal_origen=self.suc_central,
            sucursal_destino=suc_norte,
            producto=self.prod,
            cantidad=16,
        )
        self.assertFalse(
            InventarioStock.objects.filter(sucursal=suc_norte, producto=self.prod).exists()
        )
        self.assertIsNotNone(getattr(mov, "oc_sugerida", None))
        self.assertTrue(
            OrdenCompra.objects.filter(
                sucursal_destino=self.suc_central, estado=EstadoOCChoices.BORRADOR
            ).exists()
        )

        BranchTransferService.confirmar_recepcion(self.bodeguero, mov.id)
        inv_norte = InventarioStock.objects.get(sucursal=suc_norte, producto=self.prod)
        self.assertEqual(inv_norte.stock_fisico, 16)

    def test_21_inactivos_excluidos_de_stock_dashboard_api_y_formularios(self):
        cat_inactiva = Categoria.objects.create(nombre="Descontinuada", activa=False)
        prov_inactivo = Proveedor.objects.create(
            rut="77.890.123-4", razon_social="Proveedor Inactivo", email="old@prov.cl", activo=False
        )
        prod_inactivo = Producto.objects.create(
            sku="TH-INA-999",
            nombre="Artículo Inactivo",
            categoria=self.cat,
            proveedor_habitual=self.prov,
            precio_venta=Decimal("9990.00"),
            activo=False,
        )
        InventarioStock.objects.create(
            sucursal=self.suc_central, producto=prod_inactivo, stock_fisico=50, stock_minimo=5
        )

        form_prod = ProductoForm()
        self.assertNotIn(cat_inactiva, form_prod.fields["categoria"].queryset)
        self.assertNotIn(prov_inactivo, form_prod.fields["proveedor_habitual"].queryset)

        self.client.force_login(self.admin)
        self.assertNotIn("TH-INA-999", self.client.get(reverse("stock_list")).content.decode("utf-8"))
        self.assertNotIn("TH-INA-999", self.client.get(reverse("exportar_csv")).content.decode("utf-8-sig"))
        skus_api = [item["sku"] for item in self.client.get(reverse("api_stock_json")).json()["inventario"]]
        self.assertNotIn("TH-INA-999", skus_api)
        resp_dash = self.client.get(reverse("dashboard"))
        self.assertEqual(resp_dash.context["total_unidades"], 23)

    def test_22_reservas_web_visibles_a_vendedor_y_admin_sin_autodegradacion(self):
        self.client.force_login(self.gerente)
        r_res = self.client.post(
            reverse("reserva_publica", args=[self.prod.id]),
            {
                "sucursal": self.suc_tienda.id,
                "cantidad": 1,
                "nombre_cliente": "Pedro Lagos",
                "email_cliente": "pedro@ejemplo.cl",
            },
        )
        self.assertRedirects(r_res, reverse("reserva_confirmada"))
        mov_web = MovimientoInventario.objects.filter(
            tipo_movimiento=TipoMovimientoChoices.SALIDA_VENTA
        ).first()
        self.assertEqual(mov_web.usuario.username, "canal_web")

        self.client.force_login(self.vendedor)
        html_ventas = self.client.get(reverse("venta_despacho")).content.decode("utf-8")
        self.assertIn(mov_web.documento_referencia, html_ventas)

        self.client.force_login(self.admin)
        self.client.post(
            reverse("usuario_edit", args=[self.perfil_admin.pk]),
            {
                "first_name": "Admin",
                "last_name": "Principal",
                "email": "admin@todohogar.cl",
                "rol": RolChoices.VENDEDOR,
                "sucursal_asignada": self.suc_central.id,
                "activo": True,
            },
        )
        self.perfil_admin.refresh_from_db()
        self.assertEqual(self.perfil_admin.rol, RolChoices.ADMINISTRADOR)


    def test_23_seguimiento_publico_antidor_y_flujo_retiro_3_etapas(self):
        r_res = self.client.post(
            reverse("reserva_publica", args=[self.prod.id]),
            {
                "sucursal": self.suc_tienda.id,
                "cantidad": 1,
                "nombre_cliente": "Sofía Morales",
                "email_cliente": "sofia@ejemplo.cl",
            },
        )
        self.assertRedirects(r_res, reverse("reserva_confirmada"))
        reserva = ReservaRetiro.objects.get(email_cliente="sofia@ejemplo.cl")
        self.assertEqual(reserva.estado_retiro, EstadoRetiroChoices.CONFIRMADA)

        # Anti-IDOR: folio correcto con correo ajeno no muestra datos
        r_bad = self.client.post(
            reverse("seguimiento_publico"),
            {"folio": reserva.folio_corto, "email": "intruso@ejemplo.cl"},
        )
        self.assertEqual(r_bad.status_code, 200)
        self.assertNotIn("Sofía Morales", r_bad.content.decode("utf-8"))

        # Consulta valida Folio + Correo muestra etapa 1
        r_ok = self.client.post(
            reverse("seguimiento_publico"),
            {"folio": reserva.folio_corto, "email": "sofia@ejemplo.cl"},
        )
        self.assertEqual(r_ok.status_code, 200)
        html_ok = r_ok.content.decode("utf-8")
        self.assertIn("Sofía Morales", html_ok)
        self.assertIn("Reserva confirmada", html_ok)

        # Vendedor avanza estados: CONFIRMADA -> LISTA_RETIRO -> RETIRADA
        self.client.force_login(self.vendedor)
        r_step2 = self.client.post(reverse("reserva_avanzar_estado", args=[reserva.pk]))
        self.assertRedirects(r_step2, reverse("venta_despacho"))
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_retiro, EstadoRetiroChoices.LISTA_RETIRO)

        r_step3 = self.client.post(reverse("reserva_avanzar_estado", args=[reserva.pk]))
        self.assertRedirects(r_step3, reverse("venta_despacho"))
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado_retiro, EstadoRetiroChoices.RETIRADA)

    def test_24_seguimiento_rate_limit_y_aislamiento_sucursal_vendedor(self):
        cache.set("track_req:127.0.0.1", 15, 300)
        r_lim = self.client.post(
            reverse("seguimiento_publico"),
            {"folio": "BOL-2026-0001", "email": "x@ejemplo.cl"},
        )
        self.assertEqual(r_lim.status_code, 200)
        self.assertTrue(EventoSeguridad.objects.filter(tipo_evento="SEGUIMIENTO_BLOQUEADO").exists())

        suc_otra = Sucursal.objects.create(
            nombre="Sucursal Portal", direccion="Av. Alemania 0671", es_bodega_central=False
        )
        InventarioStock.objects.create(
            sucursal=suc_otra, producto=self.prod, stock_fisico=10, stock_minimo=2
        )
        self.client.post(
            reverse("reserva_publica", args=[self.prod.id]),
            {
                "sucursal": suc_otra.id,
                "cantidad": 1,
                "nombre_cliente": "Luis Vera",
                "email_cliente": "luis@ejemplo.cl",
            },
        )
        res_otra = ReservaRetiro.objects.get(email_cliente="luis@ejemplo.cl")
        self.client.force_login(self.vendedor)
        r_403 = self.client.post(reverse("reserva_avanzar_estado", args=[res_otra.pk]))
        self.assertEqual(r_403.status_code, 403)
