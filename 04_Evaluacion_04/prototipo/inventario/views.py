"""Vistas consolidadas de Todo Hogar (Portada Pública, Reserva Web, Intranet RBAC, Auditoría, Reportes y API)."""

from collections import defaultdict
import csv
from datetime import datetime, timedelta
from decimal import Decimal
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventario.decorators import obtener_rol_usuario, role_required
from inventario.forms import (
    AjusteMermaForm,
    CategoriaForm,
    ConfigStockForm,
    CrearUsuarioRBACForm,
    EditarUsuarioRBACForm,
    EntradaMercaderiaForm,
    LoginForm,
    OrdenCompraManualForm,
    ProductoForm,
    ProveedorForm,
    ReservaPublicaForm,
    SeguimientoReservaForm,
    SucursalForm,
    TraspasoForm,
    VentaForm,
)
from inventario.models import (
    Categoria,
    DetalleMovimiento,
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
    AuditoriaService,
    BranchTransferService,
    ErrorDominioTodoHogar,
    OrdenCompraInvalidaError,
    PurchaseService,
    StockEngine,
    StockInsuficienteError,
    TraspasoInvalidoError,
)

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300
MAX_PUBLIC_RESERVES = 5
RESERVE_WINDOW_SECONDS = 600
MAX_TRACKING_ATTEMPTS = 15
TRACKING_WINDOW_SECONDS = 300


def _ctx_base(request, active_menu: str, page_title: str) -> dict:
    return {
        "active_menu": active_menu,
        "page_title": page_title,
        "rol_usuario": obtener_rol_usuario(request.user),
    }


def _sucursal_inicial_usuario(user):
    perfil = getattr(user, "perfil", None)
    if perfil and perfil.sucursal_asignada and perfil.sucursal_asignada.activa:
        return perfil.sucursal_asignada
    return Sucursal.objects.filter(activa=True).first()


def _parse_precio_clp(raw: str):
    if not raw:
        return None
    limpio = raw.strip().replace(".", "").replace("$", "").replace(",", "")
    if not limpio.isdigit():
        return None
    return Decimal(limpio)


def _obtener_usuario_canal_web() -> User:
    """Cuenta de servicio inactiva sin contraseña para registrar ventas del canal público."""
    user, created = User.objects.get_or_create(
        username="canal_web",
        defaults={
            "first_name": "Canal",
            "last_name": "Web Público",
            "email": "web@todohogar.cl",
            "is_active": False,
        },
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


# ==============================================================================
# PORTADA PÚBLICA Y RESERVA PARA RETIRO EN TIENDA (OWASP A01 / A04 / RF04)
# ==============================================================================
def home_view(request):
    """Sitio público comercial con filtros avanzados en vitrina sin fuga de datos internos."""
    q = request.GET.get("q", "").strip()
    cat_sel = request.GET.get("cat", "").strip()
    suc_sel = request.GET.get("sucursal", "").strip()
    disp_sel = request.GET.get("disp", "").strip()
    precio_min_raw = request.GET.get("precio_min", "").strip()
    precio_max_raw = request.GET.get("precio_max", "").strip()
    orden_sel = request.GET.get("orden", "relevancia").strip()

    precio_min = _parse_precio_clp(precio_min_raw)
    precio_max = _parse_precio_clp(precio_max_raw)

    categorias = list(Categoria.objects.filter(activa=True))
    tiendas_publicas = list(Sucursal.objects.filter(activa=True, es_bodega_central=False))
    tiendas_publicas_ids = {s.id for s in tiendas_publicas}

    suc_filtro_id = (
        int(suc_sel) if (suc_sel.isdigit() and int(suc_sel) in tiendas_publicas_ids) else None
    )
    suc_sel_segura = str(suc_filtro_id) if suc_filtro_id else ""

    prod_activos_all = list(Producto.objects.filter(activo=True).select_related("categoria"))
    conteo_cat = defaultdict(int)
    for prod in prod_activos_all:
        conteo_cat[prod.categoria_id] += 1
    categorias_cards = [
        {"categoria": cat, "total_productos": conteo_cat[cat.id]}
        for cat in categorias
    ]

    productos_qs = Producto.objects.filter(activo=True).select_related("categoria")
    if cat_sel.isdigit():
        productos_qs = productos_qs.filter(categoria_id=int(cat_sel))
    if q:
        productos_qs = productos_qs.filter(
            Q(nombre__icontains=q)
            | Q(descripcion__icontains=q)
            | Q(categoria__nombre__icontains=q)
            | Q(sku__icontains=q)
        )
    if precio_min is not None:
        productos_qs = productos_qs.filter(precio_venta__gte=precio_min)
    if precio_max is not None:
        productos_qs = productos_qs.filter(precio_venta__lte=precio_max)

    stock_tiendas = InventarioStock.objects.filter(
        sucursal__activa=True, sucursal__es_bodega_central=False, producto__activo=True
    ).select_related("sucursal")
    if suc_filtro_id:
        stock_tiendas = stock_tiendas.filter(sucursal_id=suc_filtro_id)

    totales_por_prod = defaultdict(int)
    sucursales_por_prod = defaultdict(list)
    for inv in stock_tiendas:
        if inv.stock_fisico > 0:
            totales_por_prod[inv.producto_id] += inv.stock_fisico
            sucursales_por_prod[inv.producto_id].append(inv.sucursal.nombre)

    vitrina = []
    for prod in productos_qs:
        total_retail = totales_por_prod[prod.id]
        if suc_filtro_id and total_retail <= 0:
            continue

        if total_retail > 5:
            estado_cod, estado_txt = "DISPONIBLE", "Disponible en tienda"
        elif total_retail > 0:
            estado_cod, estado_txt = "ULTIMAS", "Últimas unidades"
        else:
            estado_cod, estado_txt = "CONSULTAR", "Consultar en sucursal"

        if disp_sel == "CON_STOCK" and estado_cod == "CONSULTAR":
            continue
        if disp_sel == "DISPONIBLE" and estado_cod != "DISPONIBLE":
            continue
        if disp_sel == "ULTIMAS" and estado_cod != "ULTIMAS":
            continue

        vitrina.append(
            {
                "producto": prod,
                "estado_cod": estado_cod,
                "estado_txt": estado_txt,
                "tiendas_disponibles": sucursales_por_prod[prod.id],
            }
        )

    prioridad_disp = {"DISPONIBLE": 0, "ULTIMAS": 1, "CONSULTAR": 2}
    if orden_sel == "precio_asc":
        vitrina.sort(key=lambda e: (e["producto"].precio_venta, e["producto"].nombre.lower()))
    elif orden_sel == "precio_desc":
        vitrina.sort(key=lambda e: (-e["producto"].precio_venta, e["producto"].nombre.lower()))
    elif orden_sel == "nombre":
        vitrina.sort(key=lambda e: e["producto"].nombre.lower())
    elif orden_sel == "disponibilidad":
        vitrina.sort(key=lambda e: (prioridad_disp[e["estado_cod"]], e["producto"].nombre.lower()))

    hay_filtros = any(
        [
            q,
            cat_sel,
            suc_sel_segura,
            disp_sel,
            precio_min_raw,
            precio_max_raw,
            orden_sel not in ("", "relevancia"),
        ]
    )

    return render(
        request,
        "inventario/home.html",
        {
            "categorias_cards": categorias_cards,
            "vitrina": vitrina,
            "total_filtrados": len(vitrina),
            "tiendas_publicas": tiendas_publicas,
            "total_productos_catalogo": len(prod_activos_all),
            "q": q,
            "cat_sel": cat_sel,
            "suc_sel": suc_sel_segura,
            "disp_sel": disp_sel,
            "precio_min": precio_min_raw,
            "precio_max": precio_max_raw,
            "orden_sel": orden_sel,
            "hay_filtros": hay_filtros,
        },
    )


def reserva_publica_view(request, pk):
    producto = get_object_or_404(
        Producto.objects.select_related("categoria"), pk=pk, activo=True
    )
    tiendas_con_stock = list(
        Sucursal.objects.filter(
            activa=True,
            es_bodega_central=False,
            inventarios__producto=producto,
            inventarios__stock_fisico__gt=0,
        ).distinct()
    )

    form = ReservaPublicaForm(request.POST or None, producto=producto)

    if request.method == "POST" and form.is_valid():
        ip = request.META.get("REMOTE_ADDR", "127.0.0.1")
        rate_key = f"pub_reserve:{ip}"
        conteo = cache.get(rate_key, 0)

        if conteo >= MAX_PUBLIC_RESERVES:
            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="RESERVA_WEB_BLOQUEADA",
                username_intento=form.cleaned_data["email_cliente"],
                ip_origen=ip,
                ruta=request.path,
                detalle="Límite de reservas públicas por IP superado (OWASP A04).",
            )
            messages.error(
                request,
                "Has realizado demasiadas reservas en poco tiempo. Intenta nuevamente en unos minutos.",
            )
        else:
            sucursal = form.cleaned_data["sucursal"]
            cantidad = form.cleaned_data["cantidad"]
            nombre_cli = form.cleaned_data["nombre_cliente"].strip()
            email_cli = form.cleaned_data["email_cliente"].strip()
            fono_cli = form.cleaned_data["telefono_cliente"].strip()

            usuario_registro = _obtener_usuario_canal_web()
            obs = f"Retiro web — Cliente: {nombre_cli} ({email_cli})"
            if fono_cli:
                obs += f" · Tel: {fono_cli}"

            try:
                mov, _ = StockEngine.registrar_venta(
                    usuario=usuario_registro,
                    sucursal=sucursal,
                    producto=producto,
                    cantidad=cantidad,
                    documento_referencia="WEB-RETIRO",
                    observacion=obs[:255],
                )
                cache.set(rate_key, conteo + 1, RESERVE_WINDOW_SECONDS)

                fecha_limite = mov.fecha + timedelta(hours=48)
                reserva_obj = ReservaRetiro.objects.create(
                    movimiento=mov,
                    nombre_cliente=nombre_cli,
                    email_cliente=email_cli.lower(),
                    telefono_cliente=fono_cli,
                    estado_retiro=EstadoRetiroChoices.CONFIRMADA,
                    fecha_limite_retiro=fecha_limite,
                )

                total_reserva = producto.precio_venta * Decimal(cantidad)
                total_fmt = "$" + f"{int(round(total_reserva)):,}".replace(",", ".")
                send_mail(
                    subject=f"Todo Hogar · Comprobante de Reserva {mov.documento_referencia}",
                    message=(
                        f"Hola {nombre_cli},\n\n"
                        f"Tu reserva para retiro en tienda quedó confirmada:\n"
                        f"- Folio: {mov.documento_referencia}\n"
                        f"- Producto: {producto.nombre} ({producto.sku})\n"
                        f"- Cantidad: {cantidad}\n"
                        f"- Total a pagar en tienda: {total_fmt}\n"
                        f"- Sucursal de retiro: {sucursal.nombre} ({sucursal.direccion})\n\n"
                        f"Presenta este folio en mesón para retirar tu compra."
                    ),
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "notificaciones@todohogar.cl"),
                    recipient_list=[email_cli],
                    fail_silently=True,
                )

                request.session["ultima_reserva_publica"] = {
                    "folio": mov.documento_referencia,
                    "folio_corto": reserva_obj.folio_corto,
                    "fecha_limite": timezone.localtime(fecha_limite).strftime("%d/%m/%Y %H:%M"),
                    "fecha": timezone.localtime(mov.fecha).strftime("%d/%m/%Y %H:%M"),
                    "sku": producto.sku,
                    "producto": producto.nombre,
                    "categoria": producto.categoria.nombre,
                    "cantidad": cantidad,
                    "precio_unitario": str(producto.precio_venta),
                    "total": str(total_reserva),
                    "sucursal": sucursal.nombre,
                    "direccion": sucursal.direccion,
                    "cliente": nombre_cli,
                    "email": email_cli,
                    "telefono": fono_cli,
                }
                return redirect("reserva_confirmada")
            except StockInsuficienteError:
                messages.error(
                    request,
                    "La sucursal seleccionada no cuenta con stock suficiente para esa cantidad. "
                    "Prueba con menos unidades o elige otra tienda.",
                )
            except ErrorDominioTodoHogar as exc:
                messages.error(request, str(exc))

    return render(
        request,
        "inventario/reserva_publica.html",
        {
            "producto": producto,
            "tiendas_con_stock": tiendas_con_stock,
            "form": form,
        },
    )


def reserva_confirmada_view(request):
    reserva = request.session.get("ultima_reserva_publica")
    if not reserva:
        return redirect("home")
    return render(request, "inventario/reserva_confirmada.html", {"reserva": reserva})


# ==============================================================================
# AUTENTICACIÓN Y DASHBOARD INTRANET
# ==============================================================================
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"].strip()
        password = form.cleaned_data["password"]
        ip = request.META.get("REMOTE_ADDR", "127.0.0.1")
        cache_key = f"login_fail:{username.lower()}:{ip}"
        intentos = cache.get(cache_key, 0)

        if intentos >= MAX_LOGIN_ATTEMPTS:
            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="LOGIN_BLOQUEADO",
                username_intento=username,
                ip_origen=ip,
                ruta=request.path,
                detalle="Bloqueo temporal tras 5 intentos fallidos.",
            )
            messages.error(request, "Demasiados intentos fallidos. Intenta nuevamente en 5 minutos.")
        else:
            user = authenticate(request, username=username, password=password)
            if user is not None and user.is_active:
                perfil = getattr(user, "perfil", None)
                if not user.is_superuser and (perfil is None or not perfil.activo):
                    messages.error(request, "Tu cuenta se encuentra deshabilitada.")
                else:
                    cache.delete(cache_key)
                    login(request, user)
                    AuditoriaService.registrar_evento_seguridad(
                        tipo_evento="LOGIN_OK",
                        username_intento=username,
                        usuario=user,
                        ip_origen=ip,
                        ruta=request.path,
                        detalle="Inicio de sesión exitoso.",
                    )
                    return redirect("dashboard")
            else:
                intentos += 1
                cache.set(cache_key, intentos, LOCKOUT_SECONDS)
                AuditoriaService.registrar_evento_seguridad(
                    tipo_evento="LOGIN_FALLIDO",
                    username_intento=username,
                    ip_origen=ip,
                    ruta=request.path,
                    detalle=f"Credenciales inválidas (intento {intentos}/{MAX_LOGIN_ATTEMPTS}).",
                )
                messages.error(request, "Usuario o contraseña incorrectos.")

    return render(request, "inventario/login.html", {"form": form})


@require_POST
@login_required
def logout_view(request):
    logout(request)
    messages.info(request, "Has cerrado sesión correctamente.")
    return redirect("login")


@login_required
def dashboard_view(request):
    ctx = _ctx_base(request, "dashboard", "Resumen Operativo")
    inventarios = list(
        InventarioStock.objects.filter(producto__activo=True, sucursal__activa=True)
        .select_related("sucursal", "producto", "producto__categoria")
    )
    alertas_criticas = [inv for inv in inventarios if inv.es_critico]
    total_unidades = sum(inv.stock_fisico for inv in inventarios)
    valorizacion_total = sum((inv.valorizacion for inv in inventarios), Decimal("0.00"))

    suc_stock = defaultdict(int)
    suc_min = defaultdict(int)
    for inv in inventarios:
        suc_stock[inv.sucursal.nombre] += inv.stock_fisico
        suc_min[inv.sucursal.nombre] += inv.stock_minimo
    chart_sucursales = [
        {"nombre": s.nombre, "stock": suc_stock[s.nombre], "minimo": suc_min[s.nombre]}
        for s in Sucursal.objects.filter(activa=True)
    ]

    cat_valor = defaultdict(float)
    for inv in inventarios:
        cat_valor[inv.producto.categoria.nombre] += float(inv.valorizacion)
    chart_categorias = [
        {"nombre": nombre, "valor": round(valor, 2)}
        for nombre, valor in sorted(cat_valor.items(), key=lambda x: x[1], reverse=True)
    ]

    riesgos = []
    for inv in inventarios:
        base = max(inv.stock_minimo, 1)
        pct = round((inv.stock_fisico / base) * 100)
        suc_corta = inv.sucursal.nombre.split()[0]
        riesgos.append(
            {
                "etiqueta": f"{inv.producto.sku} · {suc_corta}",
                "stock": inv.stock_fisico,
                "minimo": inv.stock_minimo,
                "cobertura_pct": pct,
            }
        )
    chart_riesgo = sorted(riesgos, key=lambda x: x["cobertura_pct"])[:6]

    ctx.update(
        {
            "total_productos": Producto.objects.filter(activo=True).count(),
            "total_sucursales": Sucursal.objects.filter(activa=True).count(),
            "total_unidades": total_unidades,
            "valorizacion_total": valorizacion_total,
            "alertas_criticas": alertas_criticas,
            "traspasos_transito": MovimientoInventario.objects.filter(
                tipo_movimiento=TipoMovimientoChoices.TRASPASO,
                estado=EstadoMovimientoChoices.EN_TRANSITO,
            ).count(),
            "ordenes_borrador": OrdenCompra.objects.filter(estado=EstadoOCChoices.BORRADOR).count(),
            "notificaciones_pendientes": NotificacionStock.objects.filter(leida=False).count(),
            "ultimos_movimientos": MovimientoInventario.objects.select_related(
                "usuario", "sucursal_origen", "sucursal_destino"
            ).prefetch_related("detalles__producto")[:6],
            "chart_sucursales": chart_sucursales,
            "chart_categorias": chart_categorias,
            "chart_riesgo": chart_riesgo,
        }
    )
    return render(request, "inventario/dashboard.html", ctx)


# ==============================================================================
# CATÁLOGO Y MAESTROS (Lectura Catálogo: Todos | Escritura y Maestros: Admin)
# ==============================================================================
@login_required
def catalogo_list_view(request):
    ctx = _ctx_base(request, "catalogo", "Catálogo de Productos")
    q = request.GET.get("q", "").strip()
    cat_sel = request.GET.get("categoria", "").strip()
    prov_sel = request.GET.get("proveedor", "").strip()
    estado_sel = request.GET.get("estado", "").strip()
    orden_sel = request.GET.get("orden", "sku").strip()

    productos = Producto.objects.select_related("categoria", "proveedor_habitual")
    if q:
        productos = productos.filter(
            Q(sku__icontains=q)
            | Q(nombre__icontains=q)
            | Q(descripcion__icontains=q)
            | Q(categoria__nombre__icontains=q)
        )
    if cat_sel.isdigit():
        productos = productos.filter(categoria_id=int(cat_sel))
    if prov_sel.isdigit():
        productos = productos.filter(proveedor_habitual_id=int(prov_sel))
    if estado_sel == "activos":
        productos = productos.filter(activo=True)
    elif estado_sel == "inactivos":
        productos = productos.filter(activo=False)

    orden_map = {
        "sku": "sku",
        "nombre": "nombre",
        "precio_asc": "precio_venta",
        "precio_desc": "-precio_venta",
    }
    productos = productos.order_by(orden_map.get(orden_sel, "sku"))
    productos_list = list(productos)

    ctx.update(
        {
            "productos": productos_list,
            "total_resultados": len(productos_list),
            "categorias": Categoria.objects.filter(activa=True),
            "proveedores": Proveedor.objects.filter(activo=True),
            "q": q,
            "cat_sel": cat_sel,
            "prov_sel": prov_sel,
            "estado_sel": estado_sel,
            "orden_sel": orden_sel if orden_sel in orden_map else "sku",
        }
    )
    return render(request, "inventario/catalogo_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def producto_create_view(request):
    ctx = _ctx_base(request, "catalogo", "Nuevo Producto")
    form = ProductoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        prod = form.save()
        if form.cleaned_data.get("inicializar_en_sucursales"):
            minimo = form.cleaned_data.get("stock_minimo_inicial")
            minimo = 5 if minimo is None else minimo
            for suc in Sucursal.objects.filter(activa=True):
                InventarioStock.objects.get_or_create(
                    sucursal=suc,
                    producto=prod,
                    defaults={"stock_fisico": 0, "stock_minimo": minimo, "ubicacion_bodega": "POR-ASIGNAR"},
                )
        messages.success(request, f"Producto creado con código {prod.sku}.")
        return redirect("catalogo_list")
    ctx.update({"form": form, "modo": "Nuevo Producto"})
    return render(request, "inventario/producto_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def producto_edit_view(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    ctx = _ctx_base(request, "catalogo", f"Editar {producto.sku}")
    form = ProductoForm(request.POST or None, instance=producto)
    if request.method == "POST" and form.is_valid():
        prod = form.save()
        messages.success(request, f"Producto {prod.sku} actualizado correctamente.")
        return redirect("catalogo_list")
    ctx.update({"form": form, "modo": f"Editar {producto.sku}"})
    return render(request, "inventario/producto_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def categorias_list_view(request):
    ctx = _ctx_base(request, "maestros", "Categorías de Productos")
    form = CategoriaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        messages.success(request, f"Categoría '{cat.nombre}' registrada correctamente.")
        return redirect("categorias_list")
    ctx.update({"categorias": Categoria.objects.all(), "form": form, "subtab": "categorias"})
    return render(request, "inventario/categorias_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def categoria_edit_view(request, pk):
    cat = get_object_or_404(Categoria, pk=pk)
    ctx = _ctx_base(request, "maestros", f"Editar Categoría: {cat.nombre}")
    form = CategoriaForm(request.POST or None, instance=cat)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoría actualizada correctamente.")
        return redirect("categorias_list")
    ctx.update({"form": form, "titulo": f"Editar Categoría: {cat.nombre}", "volver_url": "categorias_list"})
    return render(request, "inventario/maestro_edit_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def proveedores_list_view(request):
    ctx = _ctx_base(request, "maestros", "Proveedores")
    form = ProveedorForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        prov = form.save()
        messages.success(request, f"Proveedor '{prov.razon_social}' ({prov.rut}) registrado.")
        return redirect("proveedores_list")
    ctx.update({"proveedores": Proveedor.objects.all(), "form": form, "subtab": "proveedores"})
    return render(request, "inventario/proveedores_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def proveedor_edit_view(request, pk):
    prov = get_object_or_404(Proveedor, pk=pk)
    ctx = _ctx_base(request, "maestros", f"Editar Proveedor: {prov.razon_social}")
    form = ProveedorForm(request.POST or None, instance=prov)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Proveedor actualizado correctamente.")
        return redirect("proveedores_list")
    ctx.update({"form": form, "titulo": f"Editar Proveedor: {prov.razon_social}", "volver_url": "proveedores_list"})
    return render(request, "inventario/maestro_edit_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def sucursales_list_view(request):
    ctx = _ctx_base(request, "maestros", "Sucursales y Bodegas")
    form = SucursalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        suc = form.save()
        messages.success(request, f"Sucursal '{suc.nombre}' creada correctamente.")
        return redirect("sucursales_list")
    ctx.update({"sucursales": Sucursal.objects.all(), "form": form, "subtab": "sucursales"})
    return render(request, "inventario/sucursales_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def sucursal_edit_view(request, pk):
    suc = get_object_or_404(Sucursal, pk=pk)
    ctx = _ctx_base(request, "maestros", f"Editar Sucursal: {suc.nombre}")
    form = SucursalForm(request.POST or None, instance=suc)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Sucursal actualizada correctamente.")
        return redirect("sucursales_list")
    ctx.update({"form": form, "titulo": f"Editar Sucursal: {suc.nombre}", "volver_url": "sucursales_list"})
    return render(request, "inventario/maestro_edit_form.html", ctx)


# ==============================================================================
# STOCK MULTISUCURSAL, CONFIGURACIÓN Y API MULTICANAL (RF04 / CU-06)
# ==============================================================================
@login_required
def stock_list_view(request):
    ctx = _ctx_base(request, "stock", "Stock por Sucursal")
    sucursal_id = request.GET.get("sucursal", "").strip()
    cat_sel = request.GET.get("categoria", "").strip()
    q = request.GET.get("q", "").strip()
    solo_criticos = request.GET.get("criticos") == "1"
    orden_sel = request.GET.get("orden", "default").strip()

    inventarios = InventarioStock.objects.filter(
        producto__activo=True, sucursal__activa=True
    ).select_related("sucursal", "producto", "producto__categoria")

    if sucursal_id.isdigit():
        inventarios = inventarios.filter(sucursal_id=int(sucursal_id))
    if cat_sel.isdigit():
        inventarios = inventarios.filter(producto__categoria_id=int(cat_sel))
    if q:
        inventarios = inventarios.filter(
            Q(producto__sku__icontains=q)
            | Q(producto__nombre__icontains=q)
            | Q(ubicacion_bodega__icontains=q)
        )
    if solo_criticos:
        inventarios = inventarios.filter(stock_fisico__lte=F("stock_minimo"))

    orden_map = {
        "default": ("sucursal__nombre", "producto__sku"),
        "stock_asc": ("stock_fisico", "producto__sku"),
        "stock_desc": ("-stock_fisico", "producto__sku"),
        "sku": ("producto__sku", "sucursal__nombre"),
    }
    inventarios = inventarios.order_by(*orden_map.get(orden_sel, orden_map["default"]))
    inventarios_list = list(inventarios)

    ctx.update(
        {
            "inventarios": inventarios_list,
            "total_resultados": len(inventarios_list),
            "sucursales": Sucursal.objects.filter(activa=True),
            "categorias": Categoria.objects.filter(activa=True),
            "sucursal_sel": sucursal_id,
            "cat_sel": cat_sel,
            "q": q,
            "solo_criticos": solo_criticos,
            "orden_sel": orden_sel if orden_sel in orden_map else "default",
        }
    )
    return render(request, "inventario/stock_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO)
def stock_config_view(request, pk):
    inv = get_object_or_404(InventarioStock.objects.select_related("sucursal", "producto"), pk=pk)
    ctx = _ctx_base(request, "stock", f"Configurar {inv.producto.sku}")
    form = ConfigStockForm(request.POST or None, instance=inv)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            f"Parámetros actualizados para {inv.producto.sku} en {inv.sucursal.nombre}.",
        )
        return redirect("stock_list")
    ctx.update({"form": form, "inv": inv})
    return render(request, "inventario/stock_config_form.html", ctx)


@login_required
def api_stock_json_view(request):
    """Consulta de stock en tiempo real para e-Commerce y formularios en vivo (RF04)."""
    sku = request.GET.get("sku", "").strip().upper()
    sucursal_id = request.GET.get("sucursal_id", "").strip()
    producto_id = request.GET.get("producto_id", "").strip()

    qs = InventarioStock.objects.filter(
        producto__activo=True, sucursal__activa=True
    ).select_related("sucursal", "producto")
    if sku:
        qs = qs.filter(producto__sku=sku)
    if sucursal_id.isdigit():
        qs = qs.filter(sucursal_id=int(sucursal_id))
    if producto_id.isdigit():
        qs = qs.filter(producto_id=int(producto_id))

    data = [
        {
            "sku": inv.producto.sku,
            "producto_id": inv.producto_id,
            "producto": inv.producto.nombre,
            "sucursal_id": inv.sucursal_id,
            "sucursal": inv.sucursal.nombre,
            "stock_fisico": inv.stock_fisico,
            "stock_minimo": inv.stock_minimo,
            "ubicacion": inv.ubicacion_bodega,
            "critico": inv.es_critico,
            "precio_venta": str(inv.producto.precio_venta),
        }
        for inv in qs
    ]
    return JsonResponse({"sistema": "Todo Hogar", "total_registros": len(data), "inventario": data})


@require_POST
@role_required(RolChoices.ADMINISTRADOR, RolChoices.VENDEDOR)
def api_reserve_order_view(request):
    """Secuencia 2 (RF04): Reserva atómica multicanal — retorna 200 OK o 409 Conflict."""
    try:
        payload = (
            json.loads(request.body.decode("utf-8"))
            if request.content_type == "application/json"
            else request.POST
        )
        sku = str(payload.get("sku", "")).strip().upper()
        sucursal_id = int(payload.get("sucursal_id", 0))
        cantidad = int(payload.get("cantidad", 0))
        referencia = str(payload.get("referencia", "ECOM-API")).strip()
    except (ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse(
            {"error": "Parámetros JSON inválidos (requiere sku, sucursal_id y cantidad)."},
            status=400,
        )

    producto = Producto.objects.filter(sku=sku, activo=True).first()
    sucursal = Sucursal.objects.filter(id=sucursal_id, activa=True).first()
    if not producto or not sucursal:
        return JsonResponse({"error": "Producto o sucursal no encontrados."}, status=404)

    try:
        mov, oc = StockEngine.registrar_venta(
            usuario=request.user,
            sucursal=sucursal,
            producto=producto,
            cantidad=cantidad,
            documento_referencia=referencia,
            observacion="Reserva vía API multicanal",
        )
        inv = InventarioStock.objects.get(sucursal=sucursal, producto=producto)
        return JsonResponse(
            {
                "estado": "RESERVA_CONFIRMADA",
                "movimiento_id": mov.id,
                "documento": mov.documento_referencia,
                "sku": producto.sku,
                "sucursal": sucursal.nombre,
                "stock_restante": inv.stock_fisico,
                "oc_sugerida": oc.codigo_oc if oc else None,
            },
            status=200,
        )
    except StockInsuficienteError as exc:
        return JsonResponse({"estado": "CONFLICTO_STOCK", "error": str(exc)}, status=409)
    except ErrorDominioTodoHogar as exc:
        return JsonResponse({"error": str(exc)}, status=400)


# ==============================================================================
# BODEGA, VENTAS, TRASPASOS Y ÓRDENES DE COMPRA
# ==============================================================================
@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO)
def entrada_mercaderia_view(request):
    ctx = _ctx_base(request, "entrada", "Entrada de Mercadería")
    initial = {"sucursal": _sucursal_inicial_usuario(request.user)}
    form = EntradaMercaderiaForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            mov = StockEngine.registrar_entrada(
                usuario=request.user,
                sucursal=form.cleaned_data["sucursal"],
                producto=form.cleaned_data["producto"],
                cantidad=form.cleaned_data["cantidad"],
                costo_unitario=form.cleaned_data["costo_unitario"],
                documento_referencia=form.cleaned_data["factura_proveedor"],
                observacion=form.cleaned_data["observacion"],
            )
            messages.success(
                request,
                f"Recepción {mov.documento_referencia} registrada. Stock actualizado y auditado.",
            )
            return redirect("comprobante_movimiento", pk=mov.pk)
        except ErrorDominioTodoHogar as exc:
            messages.error(request, str(exc))
    ctx["form"] = form
    return render(request, "inventario/entrada_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO)
def ajuste_merma_view(request):
    ctx = _ctx_base(request, "ajuste", "Ajustes y Mermas")
    initial = {"sucursal": _sucursal_inicial_usuario(request.user)}
    form = AjusteMermaForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            mov, oc = StockEngine.registrar_ajuste_merma(
                usuario=request.user,
                sucursal=form.cleaned_data["sucursal"],
                producto=form.cleaned_data["producto"],
                cantidad=form.cleaned_data["cantidad"],
                observacion=form.cleaned_data["observacion"],
            )
            msg = f"Acta {mov.documento_referencia} registrada y auditada."
            if oc:
                msg += f" Alerta enviada por correo y borrador {oc.codigo_oc} creado."
            messages.warning(request, msg)
            return redirect("comprobante_movimiento", pk=mov.pk)
        except ErrorDominioTodoHogar as exc:
            messages.error(request, str(exc))
    ctx["form"] = form
    return render(request, "inventario/ajuste_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.VENDEDOR)
def venta_despacho_view(request):
    ctx = _ctx_base(request, "ventas", "Registrar Venta")
    initial = {"sucursal": _sucursal_inicial_usuario(request.user)}
    form = VentaForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            mov, oc = StockEngine.registrar_venta(
                usuario=request.user,
                sucursal=form.cleaned_data["sucursal"],
                producto=form.cleaned_data["producto"],
                cantidad=form.cleaned_data["cantidad"],
                documento_referencia=form.cleaned_data["referencia_externa"],
                observacion=form.cleaned_data["observacion"],
            )
            msg = f"Venta {mov.documento_referencia} confirmada y stock descontado."
            if oc:
                msg += f" Stock crítico notificado: se generó orden {oc.codigo_oc}."
            messages.success(request, msg)
            return redirect("comprobante_movimiento", pk=mov.pk)
        except StockInsuficienteError as exc:
            messages.error(request, f"Operación rechazada: {exc}")
        except ErrorDominioTodoHogar as exc:
            messages.error(request, str(exc))

    ventas_qs = (
        MovimientoInventario.objects.filter(tipo_movimiento=TipoMovimientoChoices.SALIDA_VENTA)
        .select_related("sucursal_origen", "usuario", "reserva_retiro")
        .prefetch_related("detalles__producto")
    )
    if obtener_rol_usuario(request.user) == RolChoices.VENDEDOR:
        perfil = getattr(request.user, "perfil", None)
        if perfil and perfil.sucursal_asignada_id:
            ventas_qs = ventas_qs.filter(
                Q(usuario=request.user)
                | Q(usuario__username="canal_web", sucursal_origen_id=perfil.sucursal_asignada_id)
            )
        else:
            ventas_qs = ventas_qs.filter(
                Q(usuario=request.user) | Q(usuario__username="canal_web")
            )

    ctx.update({"form": form, "ventas_recientes": ventas_qs[:10]})
    return render(request, "inventario/venta_form.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO, RolChoices.GERENTE)
def traspasos_list_view(request):
    ctx = _ctx_base(request, "traspasos", "Traspasos entre Sucursales")
    estado = request.GET.get("estado", "").strip()
    traspasos = (
        MovimientoInventario.objects.filter(tipo_movimiento=TipoMovimientoChoices.TRASPASO)
        .select_related("sucursal_origen", "sucursal_destino", "usuario")
        .prefetch_related("detalles__producto")
    )
    if estado in (EstadoMovimientoChoices.EN_TRANSITO, EstadoMovimientoChoices.RECIBIDO):
        traspasos = traspasos.filter(estado=estado)
    ctx.update({"traspasos": traspasos, "estado_sel": estado})
    return render(request, "inventario/traspasos_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO)
def traspaso_create_view(request):
    ctx = _ctx_base(request, "traspasos", "Despachar Traspaso")
    initial = {"sucursal_origen": _sucursal_inicial_usuario(request.user)}
    form = TraspasoForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            mov = BranchTransferService.despachar_traspaso(
                usuario=request.user,
                sucursal_origen=form.cleaned_data["sucursal_origen"],
                sucursal_destino=form.cleaned_data["sucursal_destino"],
                producto=form.cleaned_data["producto"],
                cantidad=form.cleaned_data["cantidad"],
                observacion=form.cleaned_data["observacion"],
            )
            msg = f"Guía {mov.documento_referencia} despachada en estado EN TRÁNSITO."
            oc = getattr(mov, "oc_sugerida", None)
            if oc:
                msg += f" Stock crítico en origen: se generó orden borrador {oc.codigo_oc}."
            messages.success(request, msg)
            return redirect("comprobante_movimiento", pk=mov.pk)
        except (StockInsuficienteError, TraspasoInvalidoError) as exc:
            messages.error(request, str(exc))
    ctx["form"] = form
    return render(request, "inventario/traspaso_form.html", ctx)


@require_POST
@role_required(RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO)
def traspaso_confirmar_view(request, pk):
    try:
        mov = BranchTransferService.confirmar_recepcion(request.user, pk)
        messages.success(
            request, f"Recepción física de {mov.documento_referencia} confirmada correctamente."
        )
    except TraspasoInvalidoError as exc:
        messages.error(request, str(exc))
    return redirect("traspasos_list")


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE, RolChoices.BODEGUERO)
def ordenes_list_view(request):
    ctx = _ctx_base(request, "ordenes", "Órdenes de Compra")
    ordenes = OrdenCompra.objects.select_related(
        "proveedor", "sucursal_destino", "creado_por"
    ).prefetch_related("detalles__producto")
    ctx["ordenes"] = ordenes
    return render(request, "inventario/ordenes_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE, RolChoices.BODEGUERO)
def orden_create_view(request):
    ctx = _ctx_base(request, "ordenes", "Nueva Orden de Compra")
    initial = {"sucursal_destino": _sucursal_inicial_usuario(request.user)}
    form = OrdenCompraManualForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            oc = PurchaseService.crear_orden_manual(
                usuario=request.user,
                proveedor=form.cleaned_data["proveedor"],
                sucursal_destino=form.cleaned_data["sucursal_destino"],
                producto=form.cleaned_data["producto"],
                cantidad=form.cleaned_data["cantidad"],
                costo_unitario=form.cleaned_data["costo_unitario"],
            )
            messages.success(request, f"Orden de compra {oc.codigo_oc} creada en estado BORRADOR.")
            return redirect("ordenes_list")
        except OrdenCompraInvalidaError as exc:
            messages.error(request, str(exc))
    ctx["form"] = form
    return render(request, "inventario/orden_form.html", ctx)


@require_POST
@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE, RolChoices.BODEGUERO)
def orden_accion_view(request, pk, accion):
    orden = get_object_or_404(OrdenCompra, pk=pk)
    rol = obtener_rol_usuario(request.user)
    try:
        if accion == "emitir":
            if rol not in (RolChoices.ADMINISTRADOR, RolChoices.GERENTE):
                AuditoriaService.registrar_evento_seguridad(
                    tipo_evento="ACCESO_DENEGADO",
                    username_intento=request.user.username,
                    usuario=request.user,
                    ip_origen=request.META.get("REMOTE_ADDR", ""),
                    ruta=request.path,
                    detalle=f"Rol '{rol}' intentó emitir la orden {orden.codigo_oc}",
                )
                return render(request, "errors/403.html", {"rol_actual": rol}, status=403)
            PurchaseService.emitir_orden(orden)
            messages.success(request, f"Orden {orden.codigo_oc} emitida al proveedor.")
        elif accion == "recibir":
            if rol not in (RolChoices.ADMINISTRADOR, RolChoices.BODEGUERO):
                AuditoriaService.registrar_evento_seguridad(
                    tipo_evento="ACCESO_DENEGADO",
                    username_intento=request.user.username,
                    usuario=request.user,
                    ip_origen=request.META.get("REMOTE_ADDR", ""),
                    ruta=request.path,
                    detalle=f"Rol '{rol}' intentó recibir la orden {orden.codigo_oc}",
                )
                return render(request, "errors/403.html", {"rol_actual": rol}, status=403)
            PurchaseService.recibir_orden(orden, request.user)
            messages.success(request, f"Orden {orden.codigo_oc} recibida e ingresada a inventario.")
        elif accion == "cancelar":
            if rol not in (RolChoices.ADMINISTRADOR, RolChoices.GERENTE):
                AuditoriaService.registrar_evento_seguridad(
                    tipo_evento="ACCESO_DENEGADO",
                    username_intento=request.user.username,
                    usuario=request.user,
                    ip_origen=request.META.get("REMOTE_ADDR", ""),
                    ruta=request.path,
                    detalle=f"Rol '{rol}' intentó cancelar la orden {orden.codigo_oc}",
                )
                return render(request, "errors/403.html", {"rol_actual": rol}, status=403)
            PurchaseService.cancelar_orden(orden)
            messages.warning(request, f"Orden {orden.codigo_oc} cancelada.")
        else:
            messages.error(request, "Acción no válida sobre la orden de compra.")
    except (OrdenCompraInvalidaError, ErrorDominioTodoHogar) as exc:
        messages.error(request, str(exc))
    return redirect("ordenes_list")


# ==============================================================================
# COMPROBANTES DIGITALES IMPRIMIBLES (CU-03, CU-05, CU-07, CU-11)
# ==============================================================================
@login_required
def comprobante_movimiento_view(request, pk):
    mov = get_object_or_404(
        MovimientoInventario.objects.select_related(
            "usuario", "sucursal_origen", "sucursal_destino"
        ).prefetch_related("detalles__producto"),
        pk=pk,
    )
    rol = obtener_rol_usuario(request.user)
    permitido = (
        rol in (RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
        or (rol == RolChoices.BODEGUERO and mov.tipo_movimiento != TipoMovimientoChoices.SALIDA_VENTA)
        or (rol == RolChoices.VENDEDOR and mov.tipo_movimiento == TipoMovimientoChoices.SALIDA_VENTA)
    )
    if not permitido:
        AuditoriaService.registrar_evento_seguridad(
            tipo_evento="ACCESO_DENEGADO",
            username_intento=request.user.username,
            usuario=request.user,
            ip_origen=request.META.get("REMOTE_ADDR", ""),
            ruta=request.path,
            detalle=f"Rol '{rol}' intentó abrir comprobante #{mov.id} ({mov.tipo_movimiento})",
        )
        return render(request, "errors/403.html", {"rol_actual": rol}, status=403)

    ctx = _ctx_base(request, "stock", f"Comprobante {mov.documento_referencia}")
    ctx["mov"] = mov
    return render(request, "inventario/comprobante_movimiento.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE, RolChoices.BODEGUERO)
def comprobante_oc_view(request, pk):
    orden = get_object_or_404(
        OrdenCompra.objects.select_related(
            "proveedor", "sucursal_destino", "creado_por"
        ).prefetch_related("detalles__producto"),
        pk=pk,
    )
    ctx = _ctx_base(request, "ordenes", f"Orden {orden.codigo_oc}")
    ctx["orden"] = orden
    return render(request, "inventario/comprobante_oc.html", ctx)


# ==============================================================================
# AUDITORÍA INMUTABLE, REPORTES ANALÍTICOS (CSV/PDF), USUARIOS RBAC Y CU-02
# ==============================================================================
@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
def auditoria_list_view(request):
    """RF08 / CU-09 / RF05: Bitácoras inmutables paginadas y bandeja de notificaciones."""
    ctx = _ctx_base(request, "auditoria", "Auditoría y Alertas")
    accion = request.GET.get("accion", "").strip()
    usuario_q = request.GET.get("usuario", "").strip()

    aud_qs = HistorialAuditoria.objects.select_related("usuario", "movimiento")
    if accion:
        aud_qs = aud_qs.filter(accion=accion)
    if usuario_q:
        aud_qs = aud_qs.filter(usuario__username__icontains=usuario_q)

    aud_page = Paginator(aud_qs, 15).get_page(request.GET.get("page_aud"))
    sec_page = Paginator(
        EventoSeguridad.objects.select_related("usuario"), 12
    ).get_page(request.GET.get("page_sec"))
    notificaciones = NotificacionStock.objects.select_related(
        "sucursal", "producto", "orden_compra"
    )[:25]

    acciones_disponibles = (
        HistorialAuditoria.objects.values_list("accion", flat=True).distinct().order_by("accion")
    )

    ctx.update(
        {
            "aud_page": aud_page,
            "sec_page": sec_page,
            "notificaciones": notificaciones,
            "acciones_disponibles": acciones_disponibles,
            "accion_sel": accion,
            "usuario_q": usuario_q,
        }
    )
    return render(request, "inventario/auditoria_list.html", ctx)


@require_POST
@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
def notificacion_leer_view(request, pk):
    notif = get_object_or_404(NotificacionStock, pk=pk)
    notif.leida = True
    notif.save(update_fields=["leida"])
    messages.info(request, "Notificación marcada como revisada.")
    return redirect("auditoria_list")


def _parse_fecha(valor: str):
    if not valor:
        return None
    try:
        return datetime.strptime(valor.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _construir_datos_reporte(request):
    sucursal_id = request.GET.get("sucursal", "").strip()
    desde_str = request.GET.get("desde", "").strip()
    hasta_str = request.GET.get("hasta", "").strip()
    desde = _parse_fecha(desde_str)
    hasta = _parse_fecha(hasta_str)

    sucursales_qs = Sucursal.objects.filter(activa=True)
    sucursal_obj = None
    if sucursal_id.isdigit():
        sucursal_obj = sucursales_qs.filter(id=int(sucursal_id)).first()

    sucursales_filtradas = [sucursal_obj] if sucursal_obj else list(sucursales_qs)

    resumen_sucursales = []
    total_unidades = 0
    total_valorizacion = Decimal("0.00")
    total_criticos = 0
    for suc in sucursales_filtradas:
        invs = list(suc.inventarios.filter(producto__activo=True).select_related("producto"))
        unidades = sum(i.stock_fisico for i in invs)
        valor = sum((i.valorizacion for i in invs), Decimal("0.00"))
        criticos = sum(1 for i in invs if i.es_critico)
        total_unidades += unidades
        total_valorizacion += valor
        total_criticos += criticos
        resumen_sucursales.append(
            {
                "sucursal": suc,
                "skus": len(invs),
                "unidades": unidades,
                "valorizacion": valor,
                "criticos": criticos,
            }
        )

    ventas_det = DetalleMovimiento.objects.filter(
        movimiento__tipo_movimiento=TipoMovimientoChoices.SALIDA_VENTA
    )
    mermas_det = DetalleMovimiento.objects.filter(
        movimiento__tipo_movimiento=TipoMovimientoChoices.AJUSTE_MERMA
    ).select_related("movimiento", "movimiento__sucursal_origen", "movimiento__usuario", "producto")

    if sucursal_obj:
        ventas_det = ventas_det.filter(movimiento__sucursal_origen=sucursal_obj)
        mermas_det = mermas_det.filter(movimiento__sucursal_origen=sucursal_obj)
    if desde:
        ventas_det = ventas_det.filter(movimiento__fecha__date__gte=desde)
        mermas_det = mermas_det.filter(movimiento__fecha__date__gte=desde)
    if hasta:
        ventas_det = ventas_det.filter(movimiento__fecha__date__lte=hasta)
        mermas_det = mermas_det.filter(movimiento__fecha__date__lte=hasta)

    rotacion = list(
        ventas_det.values("producto__sku", "producto__nombre", "producto__categoria__nombre")
        .annotate(
            unidades_vendidas=Sum("cantidad"),
            monto_total=Sum(
                ExpressionWrapper(
                    F("cantidad") * F("costo_unitario"),
                    output_field=DecimalField(max_digits=14, decimal_places=2),
                )
            ),
        )
        .order_by("-unidades_vendidas")[:15]
    )

    total_unidades_merma = mermas_det.aggregate(total=Sum("cantidad"))["total"] or 0
    mermas_list = list(mermas_det.order_by("-movimiento__fecha")[:30])

    return {
        "sucursales": sucursales_qs,
        "sucursal_sel": sucursal_id,
        "sucursal_obj": sucursal_obj,
        "desde": desde_str,
        "hasta": hasta_str,
        "resumen_sucursales": resumen_sucursales,
        "total_unidades": total_unidades,
        "total_valorizacion": total_valorizacion,
        "total_criticos": total_criticos,
        "rotacion": rotacion,
        "mermas": mermas_list,
        "total_unidades_merma": total_unidades_merma,
        "generado_en": timezone.now(),
    }


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
def reportes_view(request):
    """RF09 / CU-12: Reportes analíticos de valorización, rotación y mermas."""
    ctx = _ctx_base(request, "reportes", "Reportes Analíticos")
    ctx.update(_construir_datos_reporte(request))
    return render(request, "inventario/reportes.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
def reportes_pdf_view(request):
    """RF09 / CU-12: Vista formal de reporte lista para exportar/imprimir como PDF."""
    ctx = _ctx_base(request, "reportes", "Reporte Ejecutivo PDF")
    ctx.update(_construir_datos_reporte(request))
    return render(request, "inventario/reportes_pdf.html", ctx)


@role_required(RolChoices.ADMINISTRADOR, RolChoices.GERENTE)
def exportar_reporte_csv_view(request):
    """RF09 / CU-12: Descarga CSV (UTF-8 con BOM, compatible con Excel)."""
    sucursal_id = request.GET.get("sucursal", "").strip()
    qs = InventarioStock.objects.filter(
        producto__activo=True, sucursal__activa=True
    ).select_related("sucursal", "producto", "producto__categoria")
    if sucursal_id.isdigit():
        qs = qs.filter(sucursal_id=int(sucursal_id))

    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = 'attachment; filename="reporte_inventario_todohogar.csv"'
    writer = csv.writer(response, delimiter=";")
    writer.writerow(
        [
            "Sucursal",
            "SKU",
            "Producto",
            "Categoría",
            "Ubicación",
            "Stock Físico",
            "Stock Mínimo",
            "Estado",
            "Precio Venta",
            "Valorización",
        ]
    )
    for inv in qs:
        writer.writerow(
            [
                inv.sucursal.nombre,
                inv.producto.sku,
                inv.producto.nombre,
                inv.producto.categoria.nombre,
                inv.ubicacion_bodega,
                inv.stock_fisico,
                inv.stock_minimo,
                "CRITICO" if inv.es_critico else "OK",
                f"{inv.producto.precio_venta:.2f}",
                f"{inv.valorizacion:.2f}",
            ]
        )
    return response


@role_required(RolChoices.ADMINISTRADOR)
def usuarios_list_view(request):
    """RF01: Gestión completa de cuentas y roles RBAC."""
    ctx = _ctx_base(request, "usuarios", "Usuarios y Permisos")
    form = CrearUsuarioRBACForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.create_user(
            username=form.cleaned_data["username"],
            first_name=form.cleaned_data["first_name"].strip(),
            last_name=form.cleaned_data["last_name"].strip(),
            email=form.cleaned_data["email"].strip(),
            password=form.cleaned_data["password"],
        )
        UsuarioPerfil.objects.create(
            user=user,
            rol=form.cleaned_data["rol"],
            sucursal_asignada=form.cleaned_data["sucursal_asignada"],
            activo=True,
        )
        AuditoriaService.registrar_evento_seguridad(
            tipo_evento="USUARIO_CREADO",
            username_intento=user.username,
            usuario=request.user,
            ip_origen=request.META.get("REMOTE_ADDR", ""),
            ruta=request.path,
            detalle=f"Admin '{request.user.username}' creó cuenta '{user.username}' con rol {form.cleaned_data['rol']}.",
        )
        messages.success(request, f"Usuario '{user.username}' creado correctamente.")
        return redirect("usuarios_list")

    ctx.update(
        {
            "perfiles": UsuarioPerfil.objects.select_related("user", "sucursal_asignada").order_by(
                "rol", "user__username"
            ),
            "form": form,
        }
    )
    return render(request, "inventario/usuarios_list.html", ctx)


@role_required(RolChoices.ADMINISTRADOR)
def usuario_edit_view(request, pk):
    perfil = get_object_or_404(UsuarioPerfil.objects.select_related("user"), pk=pk)
    ctx = _ctx_base(request, "usuarios", f"Editar Usuario: {perfil.user.username}")
    form = EditarUsuarioRBACForm(request.POST or None, instance=perfil)
    if request.method == "POST" and form.is_valid():
        if perfil.user_id == request.user.id and not form.cleaned_data["activo"]:
            messages.error(request, "No puedes desactivar tu propia cuenta de administrador.")
        elif perfil.user_id == request.user.id and form.cleaned_data["rol"] != RolChoices.ADMINISTRADOR:
            messages.error(request, "No puedes quitar el rol Administrador a tu propia cuenta.")
        else:
            perfil = form.save()
            perfil.user.first_name = form.cleaned_data["first_name"].strip()
            perfil.user.last_name = form.cleaned_data["last_name"].strip()
            perfil.user.email = form.cleaned_data["email"].strip()
            perfil.user.is_active = perfil.activo
            perfil.user.save(update_fields=["first_name", "last_name", "email", "is_active"])
            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="USUARIO_MODIFICADO",
                username_intento=perfil.user.username,
                usuario=request.user,
                ip_origen=request.META.get("REMOTE_ADDR", ""),
                ruta=request.path,
                detalle=f"Perfil actualizado: rol={perfil.rol}, activo={perfil.activo}.",
            )
            messages.success(request, f"Usuario '{perfil.user.username}' actualizado.")
            return redirect("usuarios_list")
    ctx.update({"form": form, "perfil_obj": perfil})
    return render(request, "inventario/usuario_edit_form.html", ctx)


@require_POST
@role_required(RolChoices.ADMINISTRADOR)
def usuario_toggle_view(request, pk):
    perfil = get_object_or_404(UsuarioPerfil.objects.select_related("user"), pk=pk)
    if perfil.user_id == request.user.id:
        messages.error(request, "No puedes desactivar tu propia cuenta activa.")
        return redirect("usuarios_list")

    perfil.activo = not perfil.activo
    perfil.save(update_fields=["activo"])
    perfil.user.is_active = perfil.activo
    perfil.user.save(update_fields=["is_active"])
    estado_txt = "activada" if perfil.activo else "desactivada"
    AuditoriaService.registrar_evento_seguridad(
        tipo_evento="USUARIO_ESTADO",
        username_intento=perfil.user.username,
        usuario=request.user,
        ip_origen=request.META.get("REMOTE_ADDR", ""),
        ruta=request.path,
        detalle=f"Cuenta '{perfil.user.username}' {estado_txt} por '{request.user.username}'.",
    )
    messages.info(request, f"Cuenta '{perfil.user.username}' {estado_txt}.")
    return redirect("usuarios_list")


@login_required
def cambiar_clave_view(request):
    """CU-02 / RF01: Cambio seguro de contraseña manteniendo la sesión."""
    ctx = _ctx_base(request, "cuenta", "Cambiar Contraseña")
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        AuditoriaService.registrar_evento_seguridad(
            tipo_evento="CLAVE_CAMBIADA",
            username_intento=user.username,
            usuario=user,
            ip_origen=request.META.get("REMOTE_ADDR", ""),
            ruta=request.path,
            detalle="Usuario actualizó su contraseña desde el portal.",
        )
        messages.success(request, "Tu contraseña se actualizó correctamente.")
        return redirect("dashboard")
    ctx["form"] = form
    return render(request, "inventario/cambiar_clave.html", ctx)


def error_403_view(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404_view(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500_view(request):
    return render(request, "errors/500.html", status=500)


# ==============================================================================
# SEGUIMIENTO DE RETIRO EN TIENDA (Público anti-IDOR + Gestión Vendedor)
# ==============================================================================
def seguimiento_publico_view(request):
    """Consulta segura de estado de retiro exigiendo Folio + Correo y rate-limit (OWASP A01/A04)."""
    initial_folio = request.GET.get("folio", "").strip()
    form = SeguimientoReservaForm(
        request.POST or None,
        initial={"folio": initial_folio} if initial_folio and request.method == "GET" else None,
    )
    reserva = None
    detalles = []
    buscado = False

    if request.method == "POST" and form.is_valid():
        buscado = True
        ip = request.META.get("REMOTE_ADDR", "127.0.0.1")
        rate_key = f"track_req:{ip}"
        intentos = cache.get(rate_key, 0)

        if intentos >= MAX_TRACKING_ATTEMPTS:
            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="SEGUIMIENTO_BLOQUEADO",
                username_intento=form.cleaned_data["email"],
                ip_origen=ip,
                ruta=request.path,
                detalle="Límite de consultas de seguimiento por IP superado (OWASP A04).",
            )
            messages.error(
                request,
                "Demasiadas consultas en poco tiempo. Intenta nuevamente en unos minutos.",
            )
        else:
            cache.set(rate_key, intentos + 1, TRACKING_WINDOW_SECONDS)
            folio_in = form.cleaned_data["folio"].strip().upper()
            email_in = form.cleaned_data["email"].strip().lower()

            reserva = (
                ReservaRetiro.objects.select_related(
                    "movimiento", "movimiento__sucursal_origen"
                )
                .prefetch_related("movimiento__detalles__producto")
                .filter(email_cliente__iexact=email_in)
                .filter(
                    Q(movimiento__documento_referencia__iexact=folio_in)
                    | Q(movimiento__documento_referencia__istartswith=f"{folio_in} | ")
                )
                .first()
            )
            if reserva:
                detalles = list(reserva.movimiento.detalles.all())
            else:
                messages.error(
                    request,
                    "No encontramos una reserva con ese folio y correo. Verifica ambos datos.",
                )

    return render(
        request,
        "inventario/seguimiento_publico.html",
        {
            "form": form,
            "reserva": reserva,
            "detalles": detalles,
            "buscado": buscado,
        },
    )


@require_POST
@role_required(RolChoices.ADMINISTRADOR, RolChoices.VENDEDOR)
def reserva_avanzar_estado_view(request, pk):
    """Permite a Vendedor/Admin avanzar el estado de retiro: Confirmada -> Lista -> Retirada."""
    reserva = get_object_or_404(
        ReservaRetiro.objects.select_related("movimiento", "movimiento__sucursal_origen"),
        pk=pk,
    )
    rol = obtener_rol_usuario(request.user)
    if rol == RolChoices.VENDEDOR:
        perfil = getattr(request.user, "perfil", None)
        if (
            perfil
            and perfil.sucursal_asignada_id
            and reserva.movimiento.sucursal_origen_id != perfil.sucursal_asignada_id
        ):
            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="ACCESO_DENEGADO",
                username_intento=request.user.username,
                usuario=request.user,
                ip_origen=request.META.get("REMOTE_ADDR", ""),
                ruta=request.path,
                detalle=f"Vendedor intentó gestionar reserva {reserva.folio_corto} de otra sucursal.",
            )
            return render(request, "errors/403.html", {"rol_actual": rol}, status=403)

    if reserva.estado_retiro == EstadoRetiroChoices.CONFIRMADA:
        reserva.estado_retiro = EstadoRetiroChoices.LISTA_RETIRO
        reserva.save(update_fields=["estado_retiro", "actualizado_en"])
        suc = reserva.movimiento.sucursal_origen
        send_mail(
            subject=f"Todo Hogar · Tu reserva {reserva.folio_corto} está lista para retirar",
            message=(
                f"Hola {reserva.nombre_cliente},\n\n"
                f"Tu reserva {reserva.folio_corto} ya fue preparada y está lista en mesón.\n"
                f"- Sucursal: {suc.nombre} ({suc.direccion})\n"
                f"- Disponible hasta: {timezone.localtime(reserva.fecha_limite_retiro).strftime('%d/%m/%Y %H:%M')}\n"
            ),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "notificaciones@todohogar.cl"),
            recipient_list=[reserva.email_cliente],
            fail_silently=True,
        )
        AuditoriaService.registrar_evento_seguridad(
            tipo_evento="RESERVA_LISTA",
            username_intento=request.user.username,
            usuario=request.user,
            ip_origen=request.META.get("REMOTE_ADDR", ""),
            ruta=request.path,
            detalle=f"Reserva {reserva.folio_corto} marcada como LISTA PARA RETIRO.",
        )
        messages.success(
            request,
            f"Reserva {reserva.folio_corto} marcada como LISTA PARA RETIRO y cliente notificado.",
        )
    elif reserva.estado_retiro == EstadoRetiroChoices.LISTA_RETIRO:
        reserva.estado_retiro = EstadoRetiroChoices.RETIRADA
        reserva.save(update_fields=["estado_retiro", "actualizado_en"])
        AuditoriaService.registrar_evento_seguridad(
            tipo_evento="RESERVA_ENTREGADA",
            username_intento=request.user.username,
            usuario=request.user,
            ip_origen=request.META.get("REMOTE_ADDR", ""),
            ruta=request.path,
            detalle=f"Reserva {reserva.folio_corto} entregada al cliente.",
        )
        messages.success(request, f"Entrega de reserva {reserva.folio_corto} confirmada.")
    else:
        messages.info(request, f"La reserva {reserva.folio_corto} ya fue marcada como retirada.")

    return redirect("venta_despacho")
