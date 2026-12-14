# proyecto_todo_hogar_unittest
Suite de pruebas unitarias y de integración en Python (`unittest`) para el **Sistema de Gestión de Inventario - Todo Hogar** (Ingeniería de Software - INACAP Temuco).

## Estructura del Proyecto
- `app/modelos.py`: Entidades del dominio (`Producto`, `InventarioStock`, `MovimientoInventario`, `OrdenCompra`, `HistorialAuditoria`).
- `app/validaciones.py`: Reglas de validación de catálogo y movimientos (`RF02`, `RF03`).
- `app/servicios.py`: Lógica transaccional (`CU-03`, `CU-05`, `CU-07`, `CU-08`, `CU-11`).
- `tests/test_validaciones_catalogo.py`: 5 pruebas unitarias (`VAL-01` a `VAL-05`).
- `tests/test_operaciones_inventario.py`: 5 pruebas unitarias/integración (`INV-01` a `INV-05`).

## Ejecución de Pruebas
```bash
python -m unittest discover -v
```
O por archivo individual:
```bash
python -m unittest tests/test_validaciones_catalogo.py -v
python -m unittest tests/test_operaciones_inventario.py -v
```
