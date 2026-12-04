"""Vaciar un semestre: borra sus alumnos y los datos de sus exámenes.

Se borra:
- los resultados del semestre (cuestionarios, examen final, WebAssign y
  asistencia), de cualquier alumno;
- los archivos de exámenes guardados y las filas que no se pudieron registrar;
- los alumnos que ingresaron en el semestre, con su usuario. Si tienen
  resultados en un semestre anterior a su ingreso (un archivo que se subió en
  el semestre equivocado) también se borran; la vista previa dice cuántos son.

Se conserva:
- los alumnos que ingresaron en el semestre pero tienen resultados o grupo en
  uno posterior: borrarlos se llevaría datos de ese otro semestre;
- los alumnos de otro ingreso (solo pierden sus resultados de este semestre);
- profesores, grupos (quedan sin los alumnos borrados), usuarios
  administrativos, configuración, ligas y respuestas correctas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alumno import Alumno
from app.models.archivo_periodo import ArchivoPeriodo
from app.models.asignacion_examen import AsignacionExamen
from app.models.asignacion_modulo import AsignacionModulo
from app.models.configuracion import Configuracion
from app.models.feedback_resultado import FeedbackResultado
from app.models.fila_no_registrada import FilaNoRegistrada
from app.models.grupo_alumno import grupo_alumno
from app.models.identificador_alumno import IdentificadorAlumno
from app.models.intento_presentacion import IntentoPresentacion
from app.models.posible_duplicado import PosibleDuplicado
from app.models.resultado_asistencia import ResultadoAsistencia
from app.models.resultado_cuestionario_diagnostico import (
    ResultadoCuestionarioDiagnostico,
)
from app.models.resultado_diagnostico import ResultadoDiagnostico
from app.models.resultado_webassign import ResultadoWebAssign
from app.models.role import Role
from app.models.user import User
from app.services.carga_periodo_service import CLAVE_CREANI

# Resultados por semestre, con la llave con que se informan.
RESULTADOS = {
    "cuestionarios": ResultadoCuestionarioDiagnostico,
    "examen_final": ResultadoDiagnostico,
    "webassign": ResultadoWebAssign,
    "asistencia": ResultadoAsistencia,
}


class VaciarSemestreError(ValueError):
    pass


def validar_periodo(periodo: str | None) -> str:
    """'2026 b' -> '2026B'. Nunca devuelve vacío: sin semestre no se borra nada."""
    clave = "".join((periodo or "").upper().split())
    if not re.fullmatch(r"\d{4}[AB]", clave):
        raise VaciarSemestreError("Semestre no válido. Usa el formato 2026A o 2026B.")
    return clave


def _clave(columna):
    """Periodo sin espacios y en mayúsculas. Así escritos, '2026A' < '2026B' < '2027A'."""
    return func.upper(func.replace(columna, " ", ""))


def _es_del_periodo(columna, periodo: str):
    return _clave(columna) == periodo


@dataclass
class _Alcance:
    """Alumnos del semestre, separados en los que se borran y los que se conservan."""

    borrar: list[int]
    conservar: list[int]


async def _alcance(db: AsyncSession, periodo: str) -> _Alcance:
    sigue_despues = or_(
        *(
            exists().where(m.alumno_id == Alumno.id, _clave(m.periodo) > periodo)
            for m in RESULTADOS.values()
        ),
        exists().where(
            grupo_alumno.c.alumno_id == Alumno.id, _clave(grupo_alumno.c.periodo) > periodo
        ),
    )
    filas = (
        await db.execute(
            select(Alumno.id, sigue_despues).where(
                _es_del_periodo(Alumno.periodo_ingreso, periodo)
            )
        )
    ).all()
    return _Alcance(
        borrar=[i for i, sigue in filas if not sigue],
        conservar=[i for i, sigue in filas if sigue],
    )


async def _contar(db: AsyncSession, modelo, periodo: str) -> int:
    return await db.scalar(
        select(func.count()).select_from(modelo).where(_es_del_periodo(modelo.periodo, periodo))
    )


async def _resultados_anteriores(
    db: AsyncSession, periodo: str, alumno_ids: list[int]
) -> dict[str, int]:
    """Resultados de los alumnos por borrar guardados en semestres anteriores: {semestre: cuántos}."""
    total: dict[str, int] = {}
    for m in RESULTADOS.values():
        filas = await db.execute(
            select(m.periodo, func.count())
            .where(m.alumno_id.in_(alumno_ids), _clave(m.periodo) < periodo)
            .group_by(m.periodo)
        )
        for otro, n in filas:
            total[otro] = total.get(otro, 0) + n
    return dict(sorted(total.items(), reverse=True))


async def _conteos(db: AsyncSession, periodo: str, alcance: _Alcance) -> dict:
    return {
        "periodo": periodo,
        "alumnos": len(alcance.borrar),
        "alumnos_conservados": len(alcance.conservar),
        "resultados": {k: await _contar(db, m, periodo) for k, m in RESULTADOS.items()},
        "resultados_anteriores": await _resultados_anteriores(db, periodo, alcance.borrar),
        "archivos": await _contar(db, ArchivoPeriodo, periodo),
        "filas_no_registradas": await _contar(db, FilaNoRegistrada, periodo),
    }


async def previsualizar(db: AsyncSession, periodo: str) -> dict:
    """Lo que se borraría, sin borrar nada."""
    periodo = validar_periodo(periodo)
    return await _conteos(db, periodo, await _alcance(db, periodo))


async def _borrar_alumnos(db: AsyncSession, ids: list[int]) -> None:
    """Borra los alumnos, lo que depende de ellos y sus usuarios."""
    if not ids:
        return
    usuarios = list(
        (await db.execute(select(Alumno.usuario_id).where(Alumno.id.in_(ids)))).scalars()
    )

    for modelo in RESULTADOS.values():
        await db.execute(delete(modelo).where(modelo.alumno_id.in_(ids)))

    # Exámenes asignados en la plataforma: de lo más interno hacia afuera.
    asignaciones = select(AsignacionExamen.id).where(AsignacionExamen.alumno_id.in_(ids))
    intentos = select(IntentoPresentacion.id).where(
        IntentoPresentacion.asignacion_id.in_(asignaciones)
    )
    await db.execute(delete(FeedbackResultado).where(FeedbackResultado.intento_id.in_(intentos)))
    await db.execute(delete(AsignacionModulo).where(AsignacionModulo.intento_id.in_(intentos)))
    await db.execute(
        delete(IntentoPresentacion).where(IntentoPresentacion.asignacion_id.in_(asignaciones))
    )
    await db.execute(delete(AsignacionExamen).where(AsignacionExamen.alumno_id.in_(ids)))

    await db.execute(delete(grupo_alumno).where(grupo_alumno.c.alumno_id.in_(ids)))
    await db.execute(delete(IdentificadorAlumno).where(IdentificadorAlumno.alumno_id.in_(ids)))
    await db.execute(
        delete(PosibleDuplicado).where(
            or_(PosibleDuplicado.alumno_id.in_(ids), PosibleDuplicado.otro_id.in_(ids))
        )
    )
    await db.execute(delete(Alumno).where(Alumno.id.in_(ids)))
    # Solo cuentas con rol de alumno: nunca se borra a un profesor o administrador.
    await db.execute(
        delete(User).where(
            User.id.in_(usuarios),
            User.role_id.in_(select(Role.id).where(Role.name == "alumno")),
            ~exists().where(Alumno.usuario_id == User.id),
        )
    )


async def vaciar_semestre(db: AsyncSession, periodo: str) -> dict:
    """Borra los alumnos y los datos de exámenes del semestre. Todo o nada: si
    algo falla no se borra nada. Devuelve lo que se borró."""
    periodo = validar_periodo(periodo)
    alcance = await _alcance(db, periodo)
    conteos = await _conteos(db, periodo, alcance)

    for modelo in (*RESULTADOS.values(), ArchivoPeriodo, FilaNoRegistrada):
        await db.execute(delete(modelo).where(_es_del_periodo(modelo.periodo, periodo)))
    await _borrar_alumnos(db, alcance.borrar)
    # El semestre vuelve a empezar: el CREANI que se descargó ya no corresponde.
    await db.execute(delete(Configuracion).where(Configuracion.key == CLAVE_CREANI.format(periodo)))
    await db.commit()
    return conteos
