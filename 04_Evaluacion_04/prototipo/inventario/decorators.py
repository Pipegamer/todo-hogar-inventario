"""Control de acceso basado en roles RBAC (RF01 / OWASP A01 / Ley N° 21.459)."""

from functools import wraps
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from inventario.services import AuditoriaService


def obtener_rol_usuario(user) -> str:
    if not user or not user.is_authenticated:
        return ""
    if user.is_superuser:
        return "ADMINISTRADOR"
    perfil = getattr(user, "perfil", None)
    if perfil and perfil.activo:
        return perfil.rol
    return ""


def role_required(*roles_permitidos):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            rol_actual = obtener_rol_usuario(request.user)
            if rol_actual in roles_permitidos:
                return view_func(request, *args, **kwargs)

            AuditoriaService.registrar_evento_seguridad(
                tipo_evento="ACCESO_DENEGADO",
                username_intento=request.user.username,
                usuario=request.user,
                ip_origen=request.META.get("REMOTE_ADDR", ""),
                ruta=request.path,
                detalle=f"Rol '{rol_actual}' intentó acceder a recurso restringido a {roles_permitidos}",
            )
            return render(
                request,
                "errors/403.html",
                {"roles_requeridos": roles_permitidos, "rol_actual": rol_actual},
                status=403,
            )
        return _wrapped_view
    return decorator