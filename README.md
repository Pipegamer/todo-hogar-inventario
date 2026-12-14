# Todo Hogar — Sistema de Gestión de Inventario Multicanal

Repositorio oficial del **Sistema de Gestión de Inventario Multicanal para Todo Hogar** (Temuco, Región de La Araucanía, Chile), desarrollado en el marco de la asignatura de Ingeniería de Software (INACAP Temuco). La solución centraliza el control de stock multisucursal, las operaciones de bodega, compras, ventas presenciales y reservas web con retiro en tienda, incorporando controles de seguridad alineados a **OWASP Top 10** y la **Ley N° 21.459** sobre delitos informáticos.

> **Nota de continuidad académica:** La Evaluación 1 correspondió a una prueba teórica sin archivos entregables, por lo que este repositorio consolida las entregas **02** (diseño e informe de ingeniería de software), **03** (suite de pruebas unitarias y de integración `unittest` sobre la capa de dominio) y **04** (prototipo web funcional en Django, documentación de arquitectura y evidencias de ejecución).

---

## Estructura del Repositorio

```text
todo-hogar-inventario/
├── .gitignore
├── README.md
├── 02_Evaluacion_02/
│   └── Informe de ingeniería de software.docx    # Especificación, análisis y diseño (Eva 2)
├── 03_Evaluacion_03/
│   └── proyecto_todo_hogar_unittest/             # Dominio desacoplado y suite unittest (Eva 3)
│       ├── README.md
│       ├── app/                                  # Modelos, validaciones, excepciones y servicios
│       └── tests/                                # 10 pruebas unitarias e integración (VAL-01..05, INV-01..05)
└── 04_Evaluacion_04/
    ├── arquitectura/                             # Documento de Arquitectura y diagramas (C4 / Component / Deployment)
    ├── evidencias/                               # Capturas de pantalla y/o video del prototipo funcionando
    └── prototipo/                                # Aplicación web Django completa (Todo Hogar)
        ├── .env.example                          # Plantilla de variables de entorno
        ├── manage.py
        ├── requirements.txt
        ├── todohogar_project/                    # Configuración Django, middleware CSP y enrutamiento raíz
        └── inventario/                           # App principal: modelos, vistas, formularios, migraciones, static y tests
```

---

## Stack Tecnológico del Prototipo (`04_Evaluacion_04/prototipo/`)

- **Lenguaje y Framework:** Python 3 + Django `6.1.4`
- **Base de Datos:** SQLite (desarrollo y prototipo local, con transacciones ACID)
- **Archivos Estáticos:** WhiteNoise `6.12.0`
- **Configuración por Entorno:** `python-decouple` `3.8` (`.env` basado en `.env.example`)
- **Frontend:** HTML5, CSS3 y JavaScript 100% local **sin dependencias de CDN**, compatible con política **CSP estricta** (sin `unsafe-inline`)
- **Testing:** `unittest` / Django Test Runner (24 pruebas automatizadas en el prototipo y 10 pruebas de dominio en Evaluación 3)

---

## Módulos Implementados

### 1. Portada Pública y Retiro en Tienda
- **Vitrina pública (`/`):** catálogo de productos Todo Hogar con filtros avanzados por búsqueda, categoría, disponibilidad y rango de precio.
- **Reserva para retiro en tienda (`/reservar/<id>/`):** generación de reserva web con descuento/control de stock y emisión de folio único.
- **Seguimiento de retiro en 3 etapas (`/seguimiento/`):** consulta pública del estado del pedido validada estrictamente con **Folio + Correo electrónico** del cliente.

### 2. Intranet Operativa RBAC (`/intranet/`)
- **Dashboard gerencial y operativo:** indicadores de inventario, stock crítico y gráficos interactivos locales.
- **Catálogo de productos:** administración de artículos con generación automática de **SKU**.
- **Maestros:** gestión de Categorías, Proveedores (con validación de **RUT chileno Módulo 11**) y Sucursales.
- **Stock multisucursal en vivo:** consulta y monitoreo de existencias físicas, ubicaciones y alertas de stock mínimo por sucursal.
- **Entradas de inventario:** recepción de mercadería con trazabilidad por documento y usuario.
- **Ajustes y Mermas:** regularización justificada de inventario con registro de motivo y control de permisos.
- **Ventas y gestión de retiros web:** registro de salidas presenciales y atención/entrega de reservas realizadas desde la vitrina pública.
- **Traspasos en tránsito:** despacho y recepción controlada de stock entre Bodega Central y sucursales.
- **Órdenes de Compra:** sugerencia automática basada en stock crítico y ciclo de estados completo (**Borrador → Emitida → Recibida / Cancelada**).
- **Comprobantes imprimibles:** documentos operativos listos para impresión y respaldo.
- **Auditoría inmutable y bandeja de alertas:** visualización de trazabilidad de operaciones y notificaciones de stock crítico.
- **Reportes analíticos:** exportación a **CSV (UTF-8 con BOM)** compatible con Excel y **vista imprimible/PDF**.
- **Gestión de Usuarios RBAC:** administración de cuentas, roles y sucursales asignadas.
- **Recuperación y Cambio de Contraseña (CU-02):** flujo seguro de cambio y restablecimiento de credenciales.

### 3. Endpoints Multicanal (API)
- **`/api/stock/`:** consulta estructurada de disponibilidad de stock por sucursal/producto.
- **`/api/orders/reserve/`:** integración para reserva de stock desde canales digitales con control transaccional.

---

## Medidas de Seguridad (OWASP Top 10 y Ley N° 21.459)

| Categoría OWASP / Normativa | Controles implementados en el prototipo |
| :--- | :--- |
| **A01 — Broken Access Control** | Control de acceso basado en roles (**RBAC**: Administrador, Bodeguero, Vendedor, Gerente), aislamiento operativo de Bodega Central y protección **anti-IDOR** en consultas y acciones por sucursal/usuario. |
| **A03 — Injection** | Consultas parametrizadas mediante **Django ORM**, validación estricta de formularios, verificación de **RUT chileno (Módulo 11)** y formato de **SKU**. |
| **A04 — Insecure Design** | Operaciones críticas de inventario ejecutadas en **transacciones ACID** (`transaction.atomic` + bloqueo pesimista `select_for_update`) contra condiciones de carrera y **rate-limiting** en endpoints sensibles. |
| **A05 — Security Misconfiguration** | Política **CSP estricta** sin `unsafe-inline` ni recursos externos, cabeceras `X-Frame-Options: DENY` y `X-Content-Type-Options: nosniff`, secretos desacoplados en `.env` y páginas personalizadas de error **403 / 404 / 500**. |
| **A07 — Identification & Authentication Failures** | Bloqueo temporal de cuenta tras **5 intentos fallidos** de inicio de sesión y validación robusta de contraseñas mediante `validate_password` de Django. |
| **A09 — Security Logging & Monitoring Failures / Ley N° 21.459** | Bitácoras inmutables de operaciones de negocio (`HistorialAuditoria`) y de eventos de seguridad (`EventoSeguridad`) para trazabilidad, detección de accesos indebidos y evidencia forense. |

---

## Guía de Instalación y Ejecución (Windows PowerShell)

### Prototipo Web Django (`04_Evaluacion_04/prototipo/`)

Desde la raíz del repositorio (`todo-hogar-inventario`), ejecuta los siguientes comandos en Windows PowerShell:

```powershell
# 1. Ingresar al directorio del prototipo
cd 04_Evaluacion_04\prototipo

# 2. Crear entorno virtual
python -m venv .venv

# 3. Activar entorno virtual
.\.venv\Scripts\Activate.ps1

# 4. Instalar dependencias
pip install -r requirements.txt

# 5. Crear archivo de variables de entorno a partir de la plantilla
Copy-Item .env.example .env

# 6. Aplicar migraciones de base de datos
python manage.py migrate

# 7. Cargar datos iniciales (sucursales, usuarios RBAC, catálogo y stock)
python manage.py seed_todohogar

# 8. Recolectar archivos estáticos para WhiteNoise
python manage.py collectstatic --noinput

# 9. Ejecutar la suite de pruebas automatizadas del prototipo (24 pruebas)
python manage.py test -v 2

# 10. Iniciar el servidor local de desarrollo
python manage.py runserver
```

Una vez iniciado el servidor:
- **Vitrina pública:** `http://127.0.0.1:8000/`
- **Seguimiento de retiro:** `http://127.0.0.1:8000/seguimiento/`
- **Intranet RBAC:** `http://127.0.0.1:8000/intranet/`

---

### Ejecución de Pruebas de la Evaluación 3 (`03_Evaluacion_03/`)

Para ejecutar la suite `unittest` de validaciones y operaciones de inventario correspondiente a la Evaluación 3:

```powershell
cd 03_Evaluacion_03\proyecto_todo_hogar_unittest
python -m unittest discover -v
```

También se pueden ejecutar por archivo individual:

```powershell
python -m unittest tests/test_validaciones_catalogo.py -v
python -m unittest tests/test_operaciones_inventario.py -v
```

---

## Credenciales de Demostración (`seed_todohogar`)

Tras ejecutar `python manage.py seed_todohogar`, quedan habilitados los 4 usuarios de demostración con sus respectivos roles RBAC y sucursales asignadas:

| Rol | Usuario | Contraseña | Nombre | Correo | Sucursal asignada |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Administrador** (Superusuario) | `admin_th` | `TodoHogar#2026` | Felipe Rivas | `admin@todohogar.cl` | Bodega Central Temuco |
| **Bodeguero** | `bodega_th` | `Bodega#2026` | Cristóbal Carrasco | `bodega@todohogar.cl` | Bodega Central Temuco |
| **Vendedor** | `vendedor_th` | `Ventas#2026` | David Opazo | `ventas@todohogar.cl` | Tienda Centro Temuco |
| **Gerente** | `gerente_th` | `Gerencia#2026` | Andrea Salazar | `gerencia@todohogar.cl` | Bodega Central Temuco |
