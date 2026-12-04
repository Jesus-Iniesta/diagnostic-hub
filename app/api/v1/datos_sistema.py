"""Datos del sistema (administrador): descargarlos y vaciar un semestre."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.deps import DbSession
from app.core import audit, rate_limit
from app.core.security import require_permission
from app.models.user import User
from app.services.exportar_datos_service import CONJUNTOS, TODO, exportar
from app.services.vaciar_semestre_service import (
    VaciarSemestreError,
    previsualizar,
    validar_periodo,
    vaciar_semestre,
)

router = APIRouter()


class VaciarSemestrePayload(BaseModel):
    periodo: str
    # El administrador escribe el semestre a mano; debe ser igual a `periodo`.
    confirmacion: str


def _periodo(valor: str) -> str:
    try:
        return validar_periodo(valor)
    except VaciarSemestreError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/exportar/{conjunto}", summary="Descargar datos del sistema (Excel, o ZIP con todo)")
async def get_exportar(
    conjunto: str,
    db: DbSession,
    periodo: str | None = Query(default=None, description="Sin periodo: todos los semestres"),
    _current_user: User = Depends(require_permission("administrar_sistema")),
):
    if conjunto != TODO and conjunto not in CONJUNTOS:
        raise HTTPException(status_code=404, detail=f"No existe el conjunto de datos: {conjunto}")
    contenido, tipo, nombre = await exportar(db, conjunto, _periodo(periodo) if periodo else None)
    return Response(
        content=contenido,
        media_type=tipo,
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get("/semestre", summary="Qué se borraría al vaciar el semestre")
async def get_previsualizar(
    db: DbSession,
    periodo: str = Query(...),
    _current_user: User = Depends(require_permission("administrar_sistema")),
):
    return await previsualizar(db, _periodo(periodo))


@router.post("/semestre/vaciar", summary="Borrar los alumnos y los datos de exámenes del semestre")
async def post_vaciar(
    payload: VaciarSemestrePayload,
    request: Request,
    db: DbSession,
    current_user: User = Depends(require_permission("administrar_sistema")),
):
    """No se puede deshacer."""
    periodo = _periodo(payload.periodo)
    if payload.confirmacion.strip().upper() != periodo:
        raise HTTPException(
            status_code=400, detail=f"Para confirmar escribe el semestre: {periodo}"
        )
    usuario = current_user.correo_institucional or current_user.correo_personal or str(current_user.id)
    borrado = await vaciar_semestre(db, periodo)
    audit.registrar_vaciado(periodo, borrado["alumnos"], usuario, rate_limit.ip_cliente(request))
    return borrado
