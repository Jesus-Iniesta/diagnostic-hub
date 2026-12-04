"""Descarga de los datos del sistema en Excel, por semestre o de todos.

Cada conjunto es un libro de Excel. "todo" es un ZIP con todos los conjuntos,
el CREANI de cada semestre y los archivos de exámenes tal como se subieron.

Nunca se exportan contraseñas ni secretos de MFA: las columnas de cada hoja se
escriben una por una, no se vuelcan las tablas.
"""

from __future__ import annotations

import asyncio
import io
import re
import zipfile
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.alumno import Alumno
from app.models.archivo_periodo import ArchivoPeriodo
from app.models.configuracion import Configuracion
from app.models.grupo import Grupo
from app.models.identificador_alumno import IdentificadorAlumno
from app.models.ingenieria import Ingenieria
from app.models.liga_examen_diagnostico import LigaExamenDiagnostico
from app.models.materia import Materia
from app.models.respuesta_correcta_diagnostico import RespuestaCorrectaDiagnostico
from app.models.resultado_asistencia import ResultadoAsistencia
from app.models.resultado_cuestionario_diagnostico import (
    ResultadoCuestionarioDiagnostico,
)
from app.models.resultado_diagnostico import ResultadoDiagnostico
from app.models.resultado_webassign import ResultadoWebAssign
from app.models.role import Role
from app.models.user import User
from app.repositories.grupo_repository import nombre_por_apellidos, orden_por_apellidos
from app.services.carga_periodo_service import MATERIAS_FINAL as NOMBRES_MATERIA
from app.services.indice_fi_service import MATERIAS_WEBASSIGN
from app.services.reportes_service import generar_excel_reporte, get_periodos_disponibles

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP = "application/zip"
TODO = "todo"

MODELOS_RESULTADO = (
    ResultadoCuestionarioDiagnostico,
    ResultadoDiagnostico,
    ResultadoWebAssign,
    ResultadoAsistencia,
)

# (título, encabezados, filas)
Hoja = tuple[str, list[str], Iterable[list]]


# ── Excel ────────────────────────────────────────────────────────────


def _valor(v: object) -> object:
    if isinstance(v, bool):
        return "Sí" if v else "No"
    if isinstance(v, str):
        return ILLEGAL_CHARACTERS_RE.sub("", v)
    return v


def crear_libro(hojas: Iterable[Hoja]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for titulo, encabezados, filas in hojas:
        ws = wb.create_sheet(titulo)
        ws.append(encabezados)
        for celda in ws[1]:
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = PatternFill("solid", start_color="1C1954")
        for n, fila in enumerate(filas, start=2):
            for col, v in enumerate(fila, start=1):
                celda = ws.cell(row=n, column=col, value=_valor(v))
                # Un texto que empieza con "=" es un dato, no una fórmula.
                if celda.data_type == "f":
                    celda.data_type = "s"
        for i, encabezado in enumerate(encabezados, start=1):
            ws.column_dimensions[get_column_letter(i)].width = max(14, len(encabezado) + 4)
        ws.column_dimensions["A"].width = 38
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── Conjuntos ────────────────────────────────────────────────────────


async def _hojas_alumnos(db: AsyncSession, periodo: str | None) -> list[Hoja]:
    """Con semestre: los que ingresaron en él o tienen algún resultado en él."""
    consulta = select(Alumno).options(
        selectinload(Alumno.usuario), selectinload(Alumno.ingenieria)
    )
    if periodo:
        consulta = consulta.where(
            or_(
                func.upper(func.trim(Alumno.periodo_ingreso)) == periodo,
                *(
                    Alumno.id.in_(select(m.alumno_id).where(m.periodo == periodo))
                    for m in MODELOS_RESULTADO
                ),
            )
        )
    alumnos = sorted((await db.execute(consulta)).scalars(), key=orden_por_apellidos)

    ids = {a.id for a in alumnos}
    otros: dict[int, list[str]] = {}
    for i in (await db.execute(select(IdentificadorAlumno))).scalars():
        if i.alumno_id in ids:
            otros.setdefault(i.alumno_id, []).append(f"{i.tipo}: {i.valor}")

    return [(
        "Alumnos",
        [
            "Alumno", "Nombre(s)", "Apellido paterno", "Apellido materno", "Número de cuenta",
            "Folio", "Correo personal", "Correo institucional", "Ingeniería",
            "Periodo de ingreso", "Provisional", "Promedio de bachillerato", "Índice UAEM",
            "Lugar de admisión", "Escuela de procedencia", "Tiene internet",
            "Tiene computadora", "Es foráneo", "Convivencia", "Vulnerabilidad económica",
            "Otros datos con que aparece en los exámenes", "Fecha de registro",
        ],
        [
            [
                nombre_por_apellidos(a.usuario), a.usuario.nombre, a.usuario.apellido_paterno,
                a.usuario.apellido_materno, a.numero_cuenta, a.numero_folio,
                a.usuario.correo_personal, a.usuario.correo_institucional,
                a.ingenieria.clave if a.ingenieria else None, a.periodo_ingreso,
                a.es_provisional, a.promedio_bachillerato, a.indice_uaem, a.lugar_admision,
                a.escuela_procedencia, a.tiene_internet, a.tiene_computadora, a.es_foraneo,
                a.convivencia, a.vulnerabilidad_economica, "; ".join(otros.get(a.id, [])),
                a.created_at,
            ]
            for a in alumnos
        ],
    )]


async def _hojas_resultados(db: AsyncSession, periodo: str | None) -> list[Hoja]:
    """Una hoja por examen, con las calificaciones tal como se guardaron."""
    alumnos = {
        a.id: a
        for a in (
            await db.execute(
                select(Alumno).options(selectinload(Alumno.usuario), selectinload(Alumno.ingenieria))
            )
        ).scalars()
    }

    async def hoja(titulo: str, modelo, columnas: list[tuple[str, str]]) -> Hoja:
        consulta = select(modelo)
        if periodo:
            consulta = consulta.where(modelo.periodo == periodo)
        resultados = sorted(
            (await db.execute(consulta)).scalars(),
            key=lambda r: (r.periodo, orden_por_apellidos(alumnos[r.alumno_id])),
        )
        filas = []
        for r in resultados:
            a = alumnos[r.alumno_id]
            filas.append([
                nombre_por_apellidos(a.usuario), a.numero_cuenta, a.numero_folio,
                a.ingenieria.clave if a.ingenieria else None, r.periodo,
                *(getattr(r, campo) for _, campo in columnas),
            ])
        return (
            titulo,
            ["Alumno", "Número de cuenta", "Folio", "Ingeniería", "Semestre", *(t for t, _ in columnas)],
            filas,
        )

    return [
        await hoja("Cuestionarios", ResultadoCuestionarioDiagnostico, [
            *(
                (f"C{n} {nombre} (aciertos)", f"aciertos_c{n}_{m}")
                for n in (1, 2)
                for m, nombre in NOMBRES_MATERIA.items()
            ),
            ("Respuestas cuestionario 1", "respuestas_c1"),
            ("Respuestas cuestionario 2", "respuestas_c2"),
        ]),
        await hoja("Examen final", ResultadoDiagnostico, [
            *((nombre, f"puntaje_{m}") for m, nombre in NOMBRES_MATERIA.items()),
            ("Promedio", "promedio_diagnostico"),
            *((f"Respuestas {nombre}", f"respuestas_{m}") for m, nombre in NOMBRES_MATERIA.items()),
        ]),
        await hoja("WebAssign", ResultadoWebAssign, [
            ("Carrera en WebAssign", "carrera"),
            *(
                (f"{NOMBRES_MATERIA[m]} ({etiqueta})", f"{m}_{campo}")
                for m in MATERIAS_WEBASSIGN
                for etiqueta, campo in (("tareas", "trabajo"), ("examen", "examen"))
            ),
        ]),
        await hoja("Asistencia", ResultadoAsistencia, [("Asistencia (%)", "porcentaje")]),
    ]


async def _hojas_profesores(db: AsyncSession, periodo: str | None) -> list[Hoja]:
    """Todos los profesores; los grupos y sus alumnos, del semestre si se indica."""
    profesores = sorted(
        (
            await db.execute(select(User).join(User.role).where(Role.name == "profesor"))
        ).scalars(),
        key=nombre_por_apellidos,
    )
    consulta = select(Grupo).options(
        selectinload(Grupo.materia),
        selectinload(Grupo.profesores),
        selectinload(Grupo.alumnos).selectinload(Alumno.usuario),
        selectinload(Grupo.alumnos).selectinload(Alumno.ingenieria),
    )
    if periodo:
        consulta = consulta.where(Grupo.periodo == periodo)
    grupos = (await db.execute(consulta.order_by(Grupo.periodo.desc(), Grupo.nombre))).scalars().all()

    def materia(g: Grupo) -> str:
        return g.materia_nombre or (g.materia.nombre if g.materia else "")

    def nombres_profesores(g: Grupo) -> str:
        return ", ".join(nombre_por_apellidos(p) for p in g.profesores)

    return [
        (
            "Profesores",
            ["Profesor", "Correo personal", "Correo institucional", "RFC", "Activo", "Último acceso"],
            [
                [nombre_por_apellidos(p), p.correo_personal, p.correo_institucional, p.rfc, p.activo, p.last_login]
                for p in profesores
            ],
        ),
        (
            "Grupos",
            ["Grupo", "Materia", "Semestre", "Profesor", "Alumnos", "Activo"],
            [
                [g.nombre, materia(g), g.periodo, nombres_profesores(g), len(g.alumnos), g.activo]
                for g in grupos
            ],
        ),
        (
            "Alumnos por grupo",
            ["Alumno", "Número de cuenta", "Ingeniería", "Grupo", "Materia", "Semestre", "Profesor"],
            [
                [
                    nombre_por_apellidos(a.usuario), a.numero_cuenta,
                    a.ingenieria.clave if a.ingenieria else None,
                    g.nombre, materia(g), g.periodo, nombres_profesores(g),
                ]
                for g in grupos
                for a in sorted(g.alumnos, key=orden_por_apellidos)
            ],
        ),
    ]


async def _hojas_usuarios(db: AsyncSession, _periodo: str | None) -> list[Hoja]:
    """Cuentas que no son de alumnos (los alumnos tienen su propio archivo)."""
    usuarios = (
        await db.execute(
            select(User)
            .join(User.role)
            .where(Role.name != "alumno")
            .options(selectinload(User.role))
            .order_by(Role.name, User.apellido_paterno, User.nombre)
        )
    ).scalars()
    return [(
        "Usuarios",
        ["Usuario", "Rol", "Correo personal", "Correo institucional", "Activo", "Último acceso", "Fecha de alta"],
        [
            [
                nombre_por_apellidos(u), u.role.name, u.correo_personal, u.correo_institucional,
                u.activo, u.last_login, u.created_at,
            ]
            for u in usuarios
        ],
    )]


async def _hojas_configuracion(db: AsyncSession, periodo: str | None) -> list[Hoja]:
    async def todos(modelo, *orden):
        return (await db.execute(select(modelo).order_by(*orden))).scalars().all()

    respuestas = [
        r
        for r in await todos(
            RespuestaCorrectaDiagnostico,
            RespuestaCorrectaDiagnostico.periodo,
            RespuestaCorrectaDiagnostico.materia,
            RespuestaCorrectaDiagnostico.codigo,
        )
        if not periodo or r.periodo == periodo
    ]
    return [
        (
            "Configuración",
            ["Clave", "Valor", "Última modificación"],
            [[c.key, c.value, c.updated_at] for c in await todos(Configuracion, Configuracion.key)],
        ),
        (
            "Ingenierías",
            ["Nombre", "Clave", "Activa"],
            [[i.nombre, i.clave, i.activo] for i in await todos(Ingenieria, Ingenieria.clave)],
        ),
        (
            "Materias",
            ["Nombre", "Clave", "Activa"],
            [[m.nombre, m.clave, m.activo] for m in await todos(Materia, Materia.nombre)],
        ),
        (
            "Ligas de exámenes",
            ["Nombre", "Liga", "Descripción", "Visible"],
            [
                [liga.nombre, liga.url, liga.descripcion, liga.visible]
                for liga in await todos(LigaExamenDiagnostico, LigaExamenDiagnostico.orden)
            ],
        ),
        (
            "Respuestas correctas",
            ["Materia", "Código", "Respuesta", "Semestre"],
            [
                [NOMBRES_MATERIA.get(r.materia, r.materia), r.codigo, r.respuesta_correcta, r.periodo]
                for r in respuestas
            ],
        ),
    ]


CONJUNTOS: dict[str, Callable[[AsyncSession, str | None], Awaitable[list[Hoja]]]] = {
    "alumnos": _hojas_alumnos,
    "resultados": _hojas_resultados,
    "profesores": _hojas_profesores,
    "usuarios": _hojas_usuarios,
    "configuracion": _hojas_configuracion,
}


# ── ZIP con todo ─────────────────────────────────────────────────────


def _nombre_seguro(nombre: str) -> str:
    """Nombre de archivo sin carpetas ni caracteres no permitidos dentro del ZIP."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", nombre).strip(". ") or "archivo"


async def _libro(db: AsyncSession, conjunto: str, periodo: str | None) -> bytes:
    hojas = await CONJUNTOS[conjunto](db, periodo)
    # En otro hilo: armar el Excel tarda y no debe detener a los demás usuarios.
    return await asyncio.to_thread(crear_libro, hojas)


async def _zip_todo(db: AsyncSession, periodo: str | None) -> bytes:
    disponibles = await get_periodos_disponibles(db)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre in CONJUNTOS:
            z.writestr(f"{nombre}.xlsx", await _libro(db, nombre, periodo))
        for p in disponibles:
            if not periodo or p == periodo:
                z.writestr(f"creani/CREANI_{_nombre_seguro(p)}.xlsx", await generar_excel_reporte(db, p))

        # Uno por uno: pueden ser muchos y pesados.
        consulta = select(ArchivoPeriodo.id).order_by(ArchivoPeriodo.periodo, ArchivoPeriodo.examen)
        if periodo:
            consulta = consulta.where(ArchivoPeriodo.periodo == periodo)
        for archivo_id in (await db.execute(consulta)).scalars().all():
            archivo = await db.get(ArchivoPeriodo, archivo_id)
            z.writestr(
                f"archivos_originales/{_nombre_seguro(archivo.periodo)}/"
                f"{archivo.examen} - {_nombre_seguro(archivo.nombre_archivo)}",
                archivo.contenido,
            )
            db.expunge(archivo)
    return buf.getvalue()


async def exportar(db: AsyncSession, conjunto: str, periodo: str | None) -> tuple[bytes, str, str]:
    """(contenido, tipo, nombre de archivo). Lanza KeyError si el conjunto no existe."""
    sufijo = periodo or "todos"
    if conjunto == TODO:
        fecha = datetime.now().strftime("%Y-%m-%d")
        return await _zip_todo(db, periodo), ZIP, f"tutonet_{sufijo}_{fecha}.zip"
    return await _libro(db, conjunto, periodo), XLSX, f"{conjunto}_{sufijo}.xlsx"
