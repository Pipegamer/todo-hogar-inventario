"""Formularios con validación estricta, SKU automático, RUT Módulo 11 y filtros de maestros activos (OWASP A03)."""

from decimal import Decimal

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.db.models import Q

from inventario.models import (
    Categoria,
    InventarioStock,
    Producto,
    Proveedor,
    RolChoices,
    Sucursal,
    UsuarioPerfil,
)
from inventario.validators import generar_siguiente_sku, validar_y_formatear_rut


class LoginForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        label="Usuario",
        widget=forms.TextInput(
            attrs={"placeholder": "Ingresa tu usuario", "autocomplete": "username"}
        ),
    )
    password = forms.CharField(
        label="Contraseña",
        widget=forms.PasswordInput(
            attrs={"placeholder": "Ingresa tu contraseña", "autocomplete": "current-password"}
        ),
    )


class ProductoForm(forms.ModelForm):
    sku = forms.CharField(
        max_length=50,
        required=False,
        label="Código SKU (opcional — se genera automático)",
        widget=forms.TextInput(attrs={"placeholder": "Dejar vacío para generar SKU automático"}),
    )
    inicializar_en_sucursales = forms.BooleanField(
        required=False,
        initial=True,
        label="Habilitar registro de stock inicial (0 uds) en sucursales activas",
    )
    stock_minimo_inicial = forms.IntegerField(
        required=False,
        min_value=0,
        initial=5,
        label="Stock mínimo por defecto",
    )

    class Meta:
        model = Producto
        fields = [
            "sku",
            "nombre",
            "categoria",
            "proveedor_habitual",
            "precio_venta",
            "descripcion",
            "activo",
        ]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej: Licuadora Vidrio 1.5L"}),
            "precio_venta": forms.NumberInput(attrs={"step": "1", "min": "1"}),
            "descripcion": forms.Textarea(attrs={"rows": 3, "placeholder": "Descripción breve del artículo"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        cat_qs = Categoria.objects.filter(activa=True)
        prov_qs = Proveedor.objects.filter(activo=True)
        if self.instance and self.instance.pk:
            self.fields.pop("inicializar_en_sucursales", None)
            self.fields.pop("stock_minimo_inicial", None)
            if self.instance.categoria_id:
                cat_qs = Categoria.objects.filter(Q(activa=True) | Q(pk=self.instance.categoria_id))
            if self.instance.proveedor_habitual_id:
                prov_qs = Proveedor.objects.filter(
                    Q(activo=True) | Q(pk=self.instance.proveedor_habitual_id)
                )
        self.fields["categoria"].queryset = cat_qs
        self.fields["proveedor_habitual"].queryset = prov_qs

    def clean(self):
        cleaned = super().clean()
        sku = (cleaned.get("sku") or "").strip().upper()
        categoria = cleaned.get("categoria")

        if not sku:
            if categoria:
                sku = generar_siguiente_sku(categoria)
                cleaned["sku"] = sku
            else:
                self.add_error("categoria", "Selecciona una categoría para generar el SKU.")
                return cleaned
        else:
            qs = Producto.objects.filter(sku__iexact=sku)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("sku", f"El código SKU '{sku}' ya existe en el catálogo.")
            cleaned["sku"] = sku
        return cleaned

    def clean_precio_venta(self):
        precio = self.cleaned_data["precio_venta"]
        if precio is None or precio <= Decimal("0.00"):
            raise forms.ValidationError("El precio de venta debe ser mayor a $0.")
        return precio


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ["nombre", "descripcion", "activa"]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej: Iluminación y Decoración"}),
            "descripcion": forms.Textarea(attrs={"rows": 2, "placeholder": "Descripción de la categoría"}),
        }


class ProveedorForm(forms.ModelForm):
    class Meta:
        model = Proveedor
        fields = ["rut", "razon_social", "email", "telefono", "activo"]
        widgets = {
            "rut": forms.TextInput(attrs={"placeholder": "Ej: 76.543.210-3"}),
            "razon_social": forms.TextInput(attrs={"placeholder": "Ej: Comercializadora Austral SpA"}),
            "email": forms.EmailInput(attrs={"placeholder": "contacto@proveedor.cl"}),
            "telefono": forms.TextInput(attrs={"placeholder": "+56 45 200 0000"}),
        }

    def clean_rut(self):
        rut_formateado = validar_y_formatear_rut(self.cleaned_data["rut"])
        qs = Proveedor.objects.filter(rut__iexact=rut_formateado)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Ya existe un proveedor registrado con este RUT.")
        return rut_formateado


class SucursalForm(forms.ModelForm):
    class Meta:
        model = Sucursal
        fields = ["nombre", "direccion", "es_bodega_central", "activa"]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej: Sucursal Padre Las Casas"}),
            "direccion": forms.TextInput(attrs={"placeholder": "Av. Guido Beck de Ramberga 450"}),
        }


class ConfigStockForm(forms.ModelForm):
    class Meta:
        model = InventarioStock
        fields = ["stock_minimo", "ubicacion_bodega"]
        labels = {
            "stock_minimo": "Stock mínimo de alerta",
            "ubicacion_bodega": "Ubicación física en bodega / sala",
        }
        widgets = {
            "stock_minimo": forms.NumberInput(attrs={"min": "0"}),
            "ubicacion_bodega": forms.TextInput(attrs={"placeholder": "Ej: PASILLO-B2 / ESTANTE-4"}),
        }


class EntradaMercaderiaForm(forms.Form):
    sucursal = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal / Bodega de destino",
    )
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True),
        label="Producto (SKU)",
    )
    cantidad = forms.IntegerField(min_value=1, label="Cantidad recibida")
    costo_unitario = forms.DecimalField(
        min_value=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
        label="Costo unitario ($ CLP)",
    )
    factura_proveedor = forms.CharField(
        max_length=40,
        required=False,
        label="N° Factura / Guía del proveedor (opcional)",
        widget=forms.TextInput(attrs={"placeholder": "Ej: FAC-9045 (el folio REC se genera automático)"}),
    )
    observacion = forms.CharField(
        max_length=255,
        required=False,
        label="Observación",
        widget=forms.TextInput(attrs={"placeholder": "Opcional"}),
    )


class AjusteMermaForm(forms.Form):
    sucursal = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal",
    )
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True),
        label="Producto (SKU)",
    )
    cantidad = forms.IntegerField(min_value=1, label="Cantidad a descontar")
    observacion = forms.CharField(
        max_length=255,
        required=True,
        label="Motivo del ajuste o merma",
        widget=forms.TextInput(attrs={"placeholder": "Ej: Producto dañado en recepción (folio AJ automático)"}),
    )


class VentaForm(forms.Form):
    sucursal = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal de venta",
    )
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True),
        label="Producto (SKU)",
    )
    cantidad = forms.IntegerField(min_value=1, label="Cantidad vendida")
    referencia_externa = forms.CharField(
        max_length=40,
        required=False,
        label="Referencia externa / Pedido web (opcional)",
        widget=forms.TextInput(attrs={"placeholder": "Ej: WEB-889 (la boleta BOL se genera automática)"}),
    )
    observacion = forms.CharField(
        max_length=255,
        required=False,
        label="Canal o nota",
        widget=forms.TextInput(attrs={"placeholder": "Ej: Venta en sala / Retiro en tienda"}),
    )


class TraspasoForm(forms.Form):
    sucursal_origen = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal de origen",
    )
    sucursal_destino = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal de destino",
    )
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True),
        label="Producto (SKU)",
    )
    cantidad = forms.IntegerField(min_value=1, label="Cantidad a despachar")
    observacion = forms.CharField(
        max_length=255,
        required=False,
        label="Observación (la Guía de Despacho GD se genera automática)",
        widget=forms.TextInput(attrs={"placeholder": "Opcional"}),
    )

    def clean(self):
        cleaned = super().clean()
        origen = cleaned.get("sucursal_origen")
        destino = cleaned.get("sucursal_destino")
        if origen and destino and origen == destino:
            raise forms.ValidationError(
                "La sucursal de origen y la de destino no pueden ser iguales."
            )
        return cleaned


class OrdenCompraManualForm(forms.Form):
    proveedor = forms.ModelChoiceField(
        queryset=Proveedor.objects.filter(activo=True),
        label="Proveedor",
    )
    sucursal_destino = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        label="Sucursal de recepción",
    )
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True),
        label="Producto (SKU)",
    )
    cantidad = forms.IntegerField(min_value=1, label="Cantidad a solicitar")
    costo_unitario = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        label="Costo unitario ($ CLP)",
    )


class CrearUsuarioRBACForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        label="Nombre de usuario",
        widget=forms.TextInput(attrs={"placeholder": "Ej: juan_bodega"}),
    )
    first_name = forms.CharField(max_length=150, label="Nombre")
    last_name = forms.CharField(max_length=150, label="Apellido")
    email = forms.EmailField(
        label="Correo corporativo",
        widget=forms.EmailInput(attrs={"placeholder": "usuario@todohogar.cl"}),
    )
    password = forms.CharField(
        min_length=8,
        widget=forms.PasswordInput(attrs={"placeholder": "Mínimo 8 caracteres seguros"}),
        label="Contraseña inicial",
    )
    rol = forms.ChoiceField(choices=RolChoices.choices, label="Perfil RBAC")
    sucursal_asignada = forms.ModelChoiceField(
        queryset=Sucursal.objects.filter(activa=True),
        required=False,
        label="Sucursal asignada",
    )

    def clean_username(self):
        uname = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=uname).exists():
            raise forms.ValidationError("Ya existe una cuenta registrada con ese nombre de usuario.")
        return uname

    def clean_password(self):
        pwd = self.cleaned_data["password"]
        validate_password(pwd)
        return pwd


class EditarUsuarioRBACForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, label="Nombre")
    last_name = forms.CharField(max_length=150, label="Apellido")
    email = forms.EmailField(label="Correo corporativo")

    class Meta:
        model = UsuarioPerfil
        fields = ["rol", "sucursal_asignada", "activo"]
        labels = {
            "rol": "Perfil RBAC",
            "sucursal_asignada": "Sucursal asignada",
            "activo": "Cuenta activa",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        suc_qs = Sucursal.objects.filter(activa=True)
        if self.instance and self.instance.pk:
            self.fields["first_name"].initial = self.instance.user.first_name
            self.fields["last_name"].initial = self.instance.user.last_name
            self.fields["email"].initial = self.instance.user.email
            if self.instance.sucursal_asignada_id:
                suc_qs = Sucursal.objects.filter(
                    Q(activa=True) | Q(pk=self.instance.sucursal_asignada_id)
                )
        self.fields["sucursal_asignada"].queryset = suc_qs


class ReservaPublicaForm(forms.Form):
    sucursal = forms.ModelChoiceField(
        queryset=Sucursal.objects.none(),
        label="Sucursal de retiro",
        empty_label="Selecciona una tienda",
    )
    cantidad = forms.IntegerField(
        min_value=1,
        max_value=5,
        initial=1,
        label="Cantidad (máximo 5 unidades por reserva)",
    )
    nombre_cliente = forms.CharField(
        min_length=3,
        max_length=100,
        label="Nombre completo",
        widget=forms.TextInput(attrs={"placeholder": "Ej: Camila González"}),
    )
    email_cliente = forms.EmailField(
        max_length=120,
        label="Correo electrónico para el comprobante",
        widget=forms.EmailInput(attrs={"placeholder": "correo@ejemplo.cl"}),
    )
    telefono_cliente = forms.CharField(
        max_length=25,
        required=False,
        label="Teléfono de contacto (opcional)",
        widget=forms.TextInput(attrs={"placeholder": "+56 9 1234 5678"}),
    )

    def __init__(self, *args, producto=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Sucursal.objects.filter(activa=True, es_bodega_central=False)
        if producto is not None:
            qs = qs.filter(
                inventarios__producto=producto,
                inventarios__stock_fisico__gt=0,
            ).distinct()
        self.fields["sucursal"].queryset = qs


class SeguimientoReservaForm(forms.Form):
    folio = forms.CharField(
        max_length=80,
        label="Código de folio",
        widget=forms.TextInput(attrs={"placeholder": "Ej: BOL-2026-0001"}),
    )
    email = forms.EmailField(
        max_length=120,
        label="Correo electrónico de la reserva",
        widget=forms.EmailInput(attrs={"placeholder": "correo@ejemplo.cl"}),
    )
