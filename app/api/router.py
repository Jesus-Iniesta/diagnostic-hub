from fastapi import APIRouter

from app.api.v1 import (
    alumnos,
    alumnos_admin,
    auth,
    carga_periodo,
    configuracion,
    cuestionario_diagnostico,
    dashboard,
    datos_sistema,
    diagnostico,
    health,
    ingenierias,
    liga_examen_diagnostico,
    profesor_grupos,
    registro_alumno,
    reportes,
    upload_alumnos,
    users,
    webassign,
)

api_router = APIRouter()
api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(
    dashboard.router, prefix="/dashboard", tags=["dashboard"]
)
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(alumnos.router, prefix="/alumnos", tags=["alumnos"])
api_router.include_router(
    registro_alumno.router, prefix="/alumnos", tags=["alumnos"]
)
api_router.include_router(
    ingenierias.router, prefix="/ingenierias", tags=["ingenierias"]
)
api_router.include_router(
    configuracion.router, prefix="/configuracion", tags=["configuracion"]
)
api_router.include_router(
    upload_alumnos.router, prefix="/alumnos", tags=["alumnos"]
)
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(
    liga_examen_diagnostico.router,
    prefix="/ligas-examenes",
    tags=["ligas-examenes"],
)
api_router.include_router(
    diagnostico.router,
    prefix="/diagnostico",
    tags=["diagnostico"],
)
api_router.include_router(
    webassign.router,
    prefix="/webassign",
    tags=["webassign"],
)
api_router.include_router(
    cuestionario_diagnostico.router,
    prefix="/cuestionario-diagnostico",
    tags=["cuestionario-diagnostico"],
)
api_router.include_router(
    reportes.router,
    prefix="/reportes",
    tags=["reportes"],
)
api_router.include_router(
    carga_periodo.router,
    prefix="/carga-periodo",
    tags=["carga-periodo"],
)
api_router.include_router(
    alumnos_admin.router,
    prefix="/admin/alumnos",
    tags=["admin-alumnos"],
)
api_router.include_router(
    datos_sistema.router,
    prefix="/admin/datos",
    tags=["admin-datos"],
)
api_router.include_router(
    profesor_grupos.router,
    tags=["profesor-grupos"],
)