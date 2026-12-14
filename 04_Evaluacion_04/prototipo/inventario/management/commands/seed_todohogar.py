from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from inventario.models import (
    Categoria,
    InventarioStock,
    Producto,
    Proveedor,
    RolChoices,
    Sucursal,
    UsuarioPerfil,
)


class Command(BaseCommand):
    help = "Precarga sucursales, usuarios RBAC, categorías, proveedores, productos y stock inicial."

    def handle(self, *args, **options):
        central, _ = Sucursal.objects.get_or_create(
            nombre="Bodega Central Temuco",
            defaults={"direccion": "Av. Caupolicán 1450, Temuco", "es_bodega_central": True},
        )
        tienda_centro, _ = Sucursal.objects.get_or_create(
            nombre="Tienda Centro Temuco",
            defaults={"direccion": "Manuel Montt 820, Temuco", "es_bodega_central": False},
        )
        tienda_portal, _ = Sucursal.objects.get_or_create(
            nombre="Sucursal Portal Araucanía",
            defaults={"direccion": "Av. Alemania 0671, Temuco", "es_bodega_central": False},
        )

        demo_users = [
            ("admin_th", "TodoHogar#2026", "Felipe", "Rivas", "admin@todohogar.cl", RolChoices.ADMINISTRADOR, central, True),
            ("bodega_th", "Bodega#2026", "Cristóbal", "Carrasco", "bodega@todohogar.cl", RolChoices.BODEGUERO, central, False),
            ("vendedor_th", "Ventas#2026", "David", "Opazo", "ventas@todohogar.cl", RolChoices.VENDEDOR, tienda_centro, False),
            ("gerente_th", "Gerencia#2026", "Andrea", "Salazar", "gerencia@todohogar.cl", RolChoices.GERENTE, central, False),
        ]
        for uname, pwd, fname, lname, email, rol, suc, is_super in demo_users:
            user, created = User.objects.get_or_create(
                username=uname,
                defaults={
                    "first_name": fname,
                    "last_name": lname,
                    "email": email,
                    "is_staff": is_super,
                    "is_superuser": is_super,
                },
            )
            if created:
                user.set_password(pwd)
                user.save()
            UsuarioPerfil.objects.update_or_create(
                user=user,
                defaults={"rol": rol, "sucursal_asignada": suc, "activo": True},
            )

        cat_elc, _ = Categoria.objects.get_or_create(
            nombre="Electrohogar", defaults={"descripcion": "Electrodomésticos pequeños y cocina"}
        )
        cat_men, _ = Categoria.objects.get_or_create(
            nombre="Menaje y Cocina", defaults={"descripcion": "Ollas, vajilla y utensilios"}
        )
        cat_mue, _ = Categoria.objects.get_or_create(
            nombre="Muebles y Organización", defaults={"descripcion": "Mobiliario modular para el hogar"}
        )

        prov1, _ = Proveedor.objects.get_or_create(
            rut="76.543.210-3",
            defaults={
                "razon_social": "Distribuidora Sur Electro Ltda.",
                "email": "ventas@surelectro.cl",
                "telefono": "+56 45 221 4400",
            },
        )
        prov2, _ = Proveedor.objects.get_or_create(
            rut="77.890.123-4",
            defaults={
                "razon_social": "Importadora Menaje Austral SpA",
                "email": "pedidos@menajeaustral.cl",
                "telefono": "+56 45 234 8910",
            },
        )

        productos_data = [
            ("TH-ELC-101", "Hervidor Eléctrico Inox 1.7L", cat_elc, prov1, Decimal("24990.00")),
            ("TH-ELC-102", "Aspiradora Ciclónica 1800W", cat_elc, prov1, Decimal("79990.00")),
            ("TH-MEN-201", "Juego de Ollas Acero 7 Piezas", cat_men, prov2, Decimal("54990.00")),
            ("TH-MEN-202", "Vajilla Porcelana Blanca 16 Piezas", cat_men, prov2, Decimal("32990.00")),
            ("TH-MUE-301", "Estante Organizador 5 Niveles", cat_mue, prov2, Decimal("45990.00")),
            ("TH-MUE-302", "Mesa Auxiliar Madera Nórdica", cat_mue, prov2, Decimal("38990.00")),
        ]
        productos = {}
        for sku, nombre, cat, prov, precio in productos_data:
            prod, _ = Producto.objects.get_or_create(
                sku=sku,
                defaults={
                    "nombre": nombre,
                    "categoria": cat,
                    "proveedor_habitual": prov,
                    "precio_venta": precio,
                    "descripcion": f"Artículo de catálogo oficial Todo Hogar ({cat.nombre}).",
                },
            )
            productos[sku] = prod

        stock_seed = [
            (central, "TH-ELC-101", 25, 6, "BODEGA-A1"),
            (tienda_centro, "TH-ELC-101", 4, 5, "SALA-E1"),    # Stock crítico (RF05)
            (tienda_portal, "TH-ELC-101", 10, 5, "PORTAL-E1"),
            (central, "TH-ELC-102", 14, 4, "BODEGA-A2"),
            (tienda_centro, "TH-ELC-102", 2, 4, "SALA-E2"),    # Stock crítico (RF05)
            (central, "TH-MEN-201", 30, 8, "BODEGA-B1"),
            (tienda_centro, "TH-MEN-201", 9, 5, "SALA-M1"),
            (central, "TH-MEN-202", 18, 6, "BODEGA-B2"),
            (tienda_portal, "TH-MEN-202", 3, 5, "PORTAL-M2"),  # Stock crítico (RF05)
            (central, "TH-MUE-301", 12, 4, "BODEGA-C1"),
            (central, "TH-MUE-302", 15, 5, "BODEGA-C2"),
        ]
        for suc, sku, cant, minimo, ubic in stock_seed:
            InventarioStock.objects.get_or_create(
                sucursal=suc,
                producto=productos[sku],
                defaults={"stock_fisico": cant, "stock_minimo": minimo, "ubicacion_bodega": ubic},
            )

        self.stdout.write(self.style.SUCCESS("Seed Todo Hogar cargado correctamente."))