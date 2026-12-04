import asyncio
import io

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.alumno import Alumno
from app.models.ingenieria import Ingenieria
from app.models.resultado_asistencia import ResultadoAsistencia
from app.models.resultado_cuestionario_diagnostico import (
    ResultadoCuestionarioDiagnostico,
)
from app.models.resultado_diagnostico import ResultadoDiagnostico
from app.models.resultado_webassign import ResultadoWebAssign
from app.models.user import User
from app.services.indice_fi_service import (
    calcular_indice,
    explicacion_indice,
    formula_categoria,
    formula_indice,
    maximo_indice,
    obtener_config,
)

HEADER_FILL = PatternFill(start_color="1C1954", end_color="1C1954", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
SUBHEADER_FILL = PatternFill(start_color="E8EAF6", end_color="E8EAF6", fill_type="solid")
SUBHEADER_FONT = Font(bold=True, size=10)
DATA_FONT = Font(size=10)
THIN_BORDER = Border(
    left=Side(style="thin", color="D0D0D0"),
    right=Side(style="thin", color="D0D0D0"),
    top=Side(style="thin", color="D0D0D0"),
    bottom=Side(style="thin", color="D0D0D0"),
)


def _fmt_score(value: float | None) -> float:
    return value if value is not None else 0.0


def _diag_materia(c1: int | None, c2: int | None) -> float:
    """Calificación de diagnóstico (0-10) = (aciertos_c1 + aciertos_c2) * 0.5."""
    aciertos = (c1 if c1 is not None else 0) + (c2 if c2 is not None else 0)
    return aciertos * 0.5


def _fmt_wa(value: float | None, tiene_wa: bool) -> float | str:
    if not tiene_wa:
        return 0
    if value is None or value == 0:
        return "No trabajó"
    return value


def _style_header(ws, row, max_col):
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER


def _style_data(ws, row, max_col):
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row, column=col)
        cell.font = DATA_FONT
        cell.border = THIN_BORDER
        if col > 1:
            cell.alignment = Alignment(horizontal="center")


CREANI_FILL_AZUL = PatternFill(start_color="A6CAEC", end_color="A6CAEC", fill_type="solid")
CREANI_FILL_NARANJA = PatternFill(start_color="F6C6AD", end_color="F6C6AD", fill_type="solid")
CREANI_FILL_VERDE = PatternFill(start_color="84E291", end_color="84E291", fill_type="solid")
CREANI_FILL_VERDE_CLARO = PatternFill(start_color="D9F2D0", end_color="D9F2D0", fill_type="solid")
CREANI_FONT = Font(name="Aptos Narrow", size=11)
CREANI_FONT_BOLD = Font(name="Aptos Narrow", size=11, bold=True)
CREANI_THIN = Side(style="thin")
CREANI_MEDIUM = Side(style="medium")

CREANI_COL_FILL = {
    1: None, 2: None, 3: None, 4: None,
    5: CREANI_FILL_AZUL, 6: CREANI_FILL_NARANJA, 7: CREANI_FILL_VERDE,
    8: CREANI_FILL_VERDE_CLARO, 9: None,
    10: CREANI_FILL_AZUL, 11: CREANI_FILL_AZUL,
    12: CREANI_FILL_NARANJA, 13: CREANI_FILL_NARANJA,
    14: CREANI_FILL_VERDE, 15: CREANI_FILL_VERDE,
    16: CREANI_FILL_AZUL, 17: CREANI_FILL_NARANJA, 18: CREANI_FILL_VERDE,
    19: CREANI_FILL_VERDE_CLARO, 20: None,
}

CREANI_HEADERS = [
    "Nombre", "No. de cuenta", "Grupo", "Licenciatura",
    "Álgebra", "Trig.", "G. Analítica", "Cálc. Dif", "Promedio",
    "Trabajo", "Examen", "Trabajo", "Examen", "Trabajo", "Examen",
    "Álgebra", "Trig.", "G. Analítica", "Cálc. Dif", "Promedio",
]


def _construir_filas_creani(data: list[dict], config_indice: dict | None = None) -> list[dict]:
    """Único lugar donde se decide de dónde sale cada columna del reporte CREANI."""
    filas = []
    for d in data:
        numero_cuenta: int | str = ""
        if d["numero_cuenta"]:
            try:
                numero_cuenta = int(d["numero_cuenta"])
            except (TypeError, ValueError):
                numero_cuenta = ""
        filas.append({
            "nombre": d["nombre"].upper(),
            "numero_cuenta": numero_cuenta,
            "grupo": 0,  # TEMPORAL: pendiente confirmar con la Coordinación de dónde sale
            "licenciatura": d["ingenieria"] or "",
            "diag_algebra": _diag_materia(d["aciertos_c1_algebra"], d["aciertos_c2_algebra"]),
            "diag_trig": _diag_materia(d["aciertos_c1_trigonometria"], d["aciertos_c2_trigonometria"]),
            "diag_geometria": _diag_materia(d["aciertos_c1_geometria"], d["aciertos_c2_geometria"]),
            "diag_calculo": _diag_materia(d["aciertos_c1_calculo"], d["aciertos_c2_calculo"]),
            "wa_alg_trabajo": d["algebra_trabajo"] or 0,
            "wa_alg_examen": d["algebra_examen"] or 0,
            "wa_trig_trabajo": d["trigonometria_trabajo"] or 0,
            "wa_trig_examen": d["trigonometria_examen"] or 0,
            "wa_ga_trabajo": d["geometria_trabajo"] or 0,
            "wa_ga_examen": d["geometria_examen"] or 0,
            "final_algebra": d["puntaje_algebra"] or 0,
            "final_trig": d["puntaje_trigonometria"] or 0,
            "final_geometria": d["puntaje_geometria"] or 0,
            "final_calculo": d["puntaje_calculo"] or 0,
            "alumno_id": d["alumno_id"],
            "tiene_cuestionario": d["tiene_cuestionario"],
            "tiene_wa": d["tiene_wa"],
            "tiene_final": d["tiene_final"],
            "indice": calcular_indice(d, config_indice) if config_indice else None,
        })
    filas.sort(key=lambda f: f["nombre"])
    return filas


def _estilo_bloque(ws, rng: str, valor: str, fill=None):
    ws.merge_cells(rng)
    bloque = ws[rng]
    primera = bloque[0][0]
    primera.value = valor
    for fila in bloque:
        for celda in fila:
            celda.font = CREANI_FONT
            celda.alignment = Alignment(horizontal="center", vertical="center")
            if fill is not None:
                celda.fill = fill
    return primera


def _contorno(ws, r1: int, c1: int, r2: int, c2: int):
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            celda = ws.cell(r, c)
            b = celda.border
            celda.border = Border(
                left=CREANI_MEDIUM if c == c1 else b.left,
                right=CREANI_MEDIUM if c == c2 else b.right,
                top=CREANI_MEDIUM if r == r1 else b.top,
                bottom=CREANI_MEDIUM if r == r2 else b.bottom,
            )


# Bloque "ÍNDICES FI UAEMEX", a la derecha de las columnas de calificaciones.
INDICE_COL_INICIO = 21  # U
INDICE_HEADERS = [
    "Asistencia",
    "Diag. C1", "Diag. C2", "Diag. total",
    "Tareas WA Álgebra", "Tareas WA Trigonometría", "Tareas WA Geometría", "Tareas WA total",
    "Examen WA Álgebra", "Examen WA Trigonometría", "Examen WA Geometría", "Examen WA total",
    "Final Álgebra", "Final Trigonometría", "Final Geometría", "Final Cálculo",
    "Final total",
    "Índice FI UAEMex", "Categoría",
]
INDICE_RESULTADO = ("Índice FI UAEMex", "Categoría")
INDICE_NEGRITAS = {"Diag. total", "Tareas WA total", "Examen WA total", "Final total", *INDICE_RESULTADO}
INDICE_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
INDICE_FILL_RESULTADO = PatternFill(start_color="FFE699", end_color="FFE699", fill_type="solid")
# Indicador de la columna de asistencia: verde si cuenta para el índice, rojo si está apagada.
ASISTENCIA_FILL_ENCENDIDA = PatternFill(start_color="D9F2D0", end_color="D9F2D0", fill_type="solid")
ASISTENCIA_FILL_APAGADA = PatternFill(start_color="F4CCCC", end_color="F4CCCC", fill_type="solid")
ASISTENCIA_FONT_APAGADA = Font(name="Aptos Narrow", size=11, bold=True, color="C00000")


def _write_indice_ws(ws, filas: list[dict], config: dict):
    c0 = INDICE_COL_INICIO
    col = {nombre: c0 + i for i, nombre in enumerate(INDICE_HEADERS)}
    letra = {nombre: get_column_letter(c) for nombre, c in col.items()}
    ultima_col = c0 + len(INDICE_HEADERS) - 1
    v = config["valores"]
    usar_asistencia = config["usar_asistencia"]
    maximo = maximo_indice(v, usar_asistencia)

    def pct(valor: float) -> str:
        """Peso guardado en escala 0-10 -> porcentaje para el encabezado: 1.5 -> '15%'."""
        return f"{round(valor * 10, 2):g}%"

    def grupo(desde: str, hasta: str, texto: str, fill) -> None:
        if desde == hasta:
            celda = ws[f"{letra[desde]}2"]
            celda.value = texto
            celda.font = CREANI_FONT
            celda.fill = fill
            celda.alignment = Alignment(horizontal="center", vertical="center")
            return
        _estilo_bloque(ws, f"{letra[desde]}2:{letra[hasta]}2", texto, fill)

    _estilo_bloque(
        ws,
        f"{get_column_letter(c0)}1:{get_column_letter(ultima_col)}1",
        "ÍNDICES FI UAEMEX",
        INDICE_FILL_RESULTADO,
    ).font = CREANI_FONT_BOLD
    # La columna sale siempre en el mismo lugar (para no mover las demás). Si
    # está apagada va en ceros y en rojo, y no suma al índice; encendida, en verde.
    fill_asistencia = ASISTENCIA_FILL_ENCENDIDA if usar_asistencia else ASISTENCIA_FILL_APAGADA
    grupo(
        "Asistencia",
        "Asistencia",
        f"Sobre {pct(v['asistencia'])}" if usar_asistencia else "Apagada en Configuración",
        fill_asistencia,
    )
    if not usar_asistencia:
        ws[f"{letra['Asistencia']}2"].font = ASISTENCIA_FONT_APAGADA
    grupo("Diag. C1", "Diag. total", f"Diagnóstico (sobre {pct(v['diagnostico'])})", INDICE_FILL)
    grupo(
        "Tareas WA Álgebra",
        "Tareas WA total",
        f"Tareas WebAssign (sobre {pct(v['webassign_tareas'])})",
        INDICE_FILL,
    )
    grupo(
        "Examen WA Álgebra",
        "Examen WA total",
        f"Exámenes WebAssign (sobre {pct(v['webassign_examen'])})",
        INDICE_FILL,
    )
    grupo("Final Álgebra", "Final total", f"Final (sobre {pct(v['final'])})", INDICE_FILL)
    grupo("Índice FI UAEMex", "Categoría", f"Índice sobre {pct(maximo)}", INDICE_FILL_RESULTADO)

    borde = Border(left=CREANI_THIN, right=CREANI_THIN, top=CREANI_THIN, bottom=CREANI_THIN)

    def estilo(celda, nombre: str) -> None:
        celda.font = CREANI_FONT_BOLD if nombre in INDICE_NEGRITAS else CREANI_FONT
        if nombre == "Asistencia":
            celda.fill = fill_asistencia
        else:
            celda.fill = INDICE_FILL_RESULTADO if nombre in INDICE_RESULTADO else INDICE_FILL
        celda.border = borde

    for nombre, c in col.items():
        celda = ws.cell(3, c)
        celda.value = nombre
        estilo(celda, nombre)
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for r, f in enumerate(filas, 4):
        diag = f["indice"]["diagnostico"]
        tareas = f["indice"]["webassign_tareas"]["materias"]
        examenes = f["indice"]["webassign_examen"]["materias"]
        final = f["indice"]["final"]["materias"]

        def ref(nombre: str) -> str:
            return f"{letra[nombre]}{r}"

        # Los subtotales van con todos sus decimales (se muestran con 2); los
        # totales, el índice y la categoría son fórmulas para que se recalculen
        # si el coordinador cambia la asistencia.
        asistencia = f["indice"]["asistencia"]
        valores = {
            "Asistencia": asistencia["total"] if asistencia["usar"] else 0,
            "Diag. C1": diag["c1"]["total"],
            "Diag. C2": diag["c2"]["total"],
            "Diag. total": f"={ref('Diag. C1')}+{ref('Diag. C2')}",
            "Tareas WA Álgebra": tareas["algebra"],
            "Tareas WA Trigonometría": tareas["trigonometria"],
            "Tareas WA Geometría": tareas["geometria"],
            "Tareas WA total": (
                f"={ref('Tareas WA Álgebra')}+{ref('Tareas WA Trigonometría')}"
                f"+{ref('Tareas WA Geometría')}"
            ),
            "Examen WA Álgebra": examenes["algebra"],
            "Examen WA Trigonometría": examenes["trigonometria"],
            "Examen WA Geometría": examenes["geometria"],
            "Examen WA total": (
                f"={ref('Examen WA Álgebra')}+{ref('Examen WA Trigonometría')}"
                f"+{ref('Examen WA Geometría')}"
            ),
            "Final Álgebra": final["algebra"],
            "Final Trigonometría": final["trigonometria"],
            "Final Geometría": final["geometria"],
            "Final Cálculo": final["calculo"],
            "Final total": (
                f"={ref('Final Álgebra')}+{ref('Final Trigonometría')}"
                f"+{ref('Final Geometría')}+{ref('Final Cálculo')}"
            ),
            "Índice FI UAEMex": formula_indice(
                ([ref("Asistencia")] if usar_asistencia else [])
                + [ref("Diag. total"), ref("Tareas WA total"), ref("Examen WA total"), ref("Final total")]
            ),
            "Categoría": formula_categoria(ref("Índice FI UAEMex"), config["categorias"]),
        }
        for nombre, valor in valores.items():
            celda = ws.cell(r, col[nombre])
            celda.value = valor
            estilo(celda, nombre)
            celda.alignment = Alignment(horizontal="center")
            if nombre == "Índice FI UAEMex":
                celda.number_format = "0.0"
            elif nombre != "Categoría":
                celda.number_format = "0.00"

    ultima = 3 + len(filas)
    _contorno(ws, 1, c0, 1, ultima_col)
    for desde, hasta in (
        ("Asistencia", "Asistencia"),
        ("Diag. C1", "Diag. total"),
        ("Tareas WA Álgebra", "Tareas WA total"),
        ("Examen WA Álgebra", "Examen WA total"),
        ("Final Álgebra", "Final total"),
        ("Índice FI UAEMex", "Categoría"),
    ):
        _contorno(ws, 2, col[desde], ultima, col[hasta])

    for c in col.values():
        ws.column_dimensions[get_column_letter(c)].width = 13.5
    ws.column_dimensions[letra["Categoría"]].width = 16


def _write_resumen_ws(ws, filas: list[dict], config_indice: dict | None = None):
    _estilo_bloque(ws, "J1:O1", "WebAssign")
    _estilo_bloque(ws, "E2:I2", "Diagnóstico")
    _estilo_bloque(ws, "J2:K2", "Algebra", CREANI_FILL_AZUL)
    _estilo_bloque(ws, "L2:M2", "Trigonometría", CREANI_FILL_NARANJA)
    _estilo_bloque(ws, "N2:O2", "Geometría Analítica", CREANI_FILL_VERDE)
    _estilo_bloque(ws, "P2:T2", "Final")

    for col, encabezado in enumerate(CREANI_HEADERS, 1):
        celda = ws.cell(3, col)
        celda.value = encabezado
        celda.font = CREANI_FONT_BOLD if col in (9, 20) else CREANI_FONT
        fill = CREANI_COL_FILL[col]
        if fill is not None:
            celda.fill = fill
        celda.border = Border(
            left=CREANI_THIN, right=CREANI_THIN, top=CREANI_THIN, bottom=CREANI_THIN
        )
        if 5 <= col <= 15:
            celda.number_format = "0.0"

    for fila_idx, f in enumerate(filas, 4):
        valores = {
            1: f["nombre"],
            2: f["numero_cuenta"],
            3: f["grupo"],
            4: f["licenciatura"],
            5: f["diag_algebra"],
            6: f["diag_trig"],
            7: f["diag_geometria"],
            8: f["diag_calculo"],
            10: f["wa_alg_trabajo"],
            11: f["wa_alg_examen"],
            12: f["wa_trig_trabajo"],
            13: f["wa_trig_examen"],
            14: f["wa_ga_trabajo"],
            15: f["wa_ga_examen"],
            16: f["final_algebra"],
            17: f["final_trig"],
            18: f["final_geometria"],
            19: f["final_calculo"],
        }
        for col in range(1, 21):
            celda = ws.cell(fila_idx, col)
            if col == 9:
                celda.value = f"=(E{fila_idx}+F{fila_idx}+G{fila_idx}+H{fila_idx})/4"
            elif col == 20:
                celda.value = f"=(P{fila_idx}+Q{fila_idx}+R{fila_idx}+S{fila_idx})/4"
            else:
                celda.value = valores[col]
            celda.font = CREANI_FONT_BOLD if col in (9, 20) else CREANI_FONT
            fill = CREANI_COL_FILL[col]
            if fill is not None:
                celda.fill = fill
            celda.border = Border(
                left=CREANI_THIN, right=CREANI_THIN, top=CREANI_THIN, bottom=CREANI_THIN
            )
            if 5 <= col <= 15:
                celda.number_format = "0.0"
            elif col >= 16:
                celda.number_format = "General"

    ultima = 3 + len(filas)
    _contorno(ws, 3, 1, ultima, 20)
    for col_div in (4, 9, 15):
        for r in range(3, ultima + 1):
            celda = ws.cell(r, col_div)
            celda.border = Border(
                left=celda.border.left,
                right=CREANI_MEDIUM,
                top=celda.border.top,
                bottom=celda.border.bottom,
            )
    _contorno(ws, 1, 10, 1, 15)
    _contorno(ws, 2, 5, 2, 9)
    _contorno(ws, 2, 10, 2, 11)
    _contorno(ws, 2, 12, 2, 13)
    _contorno(ws, 2, 14, 2, 15)
    _contorno(ws, 2, 16, 2, 20)

    ws.sheet_format.defaultColWidth = 11.43
    ws.column_dimensions["A"].width = 38.43
    for col in range(2, 21):
        ws.column_dimensions[get_column_letter(col)].width = 11.43

    ultima_col = "T"
    if config_indice is not None:
        _write_indice_ws(ws, filas, config_indice)
        ultima_col = get_column_letter(INDICE_COL_INICIO + len(INDICE_HEADERS) - 1)
    ws.auto_filter.ref = f"A3:{ultima_col}{ultima}"


async def _load_data(
    db: AsyncSession, periodo: str, licenciatura: str | None = None
) -> list[dict]:
    periodo_norm = periodo.strip().upper()

    stmt = (
        select(
            Alumno,
            User,
            Ingenieria,
            ResultadoDiagnostico,
            ResultadoWebAssign,
            ResultadoCuestionarioDiagnostico,
            ResultadoAsistencia,
        )
        .join(User, Alumno.usuario_id == User.id)
        .outerjoin(Ingenieria, Alumno.ingenieria_id == Ingenieria.id)
        .outerjoin(
            ResultadoDiagnostico,
            (ResultadoDiagnostico.alumno_id == Alumno.id)
            & (ResultadoDiagnostico.periodo == periodo),
        )
        .outerjoin(
            ResultadoWebAssign,
            (ResultadoWebAssign.alumno_id == Alumno.id)
            & (ResultadoWebAssign.periodo == periodo),
        )
        .outerjoin(
            ResultadoCuestionarioDiagnostico,
            (ResultadoCuestionarioDiagnostico.alumno_id == Alumno.id)
            & (ResultadoCuestionarioDiagnostico.periodo == periodo),
        )
        .outerjoin(
            ResultadoAsistencia,
            (ResultadoAsistencia.alumno_id == Alumno.id)
            & (ResultadoAsistencia.periodo == periodo),
        )
        .options(selectinload(Alumno.ingenieria))
    )

    es_generacion = func.upper(func.trim(Alumno.periodo_ingreso)) == periodo_norm
    tiene_diag = ResultadoDiagnostico.id.isnot(None)
    tiene_wa = ResultadoWebAssign.id.isnot(None)
    tiene_diag_c = ResultadoCuestionarioDiagnostico.id.isnot(None)
    stmt = stmt.where(or_(es_generacion, tiene_diag, tiene_wa, tiene_diag_c))

    if licenciatura:
        stmt = stmt.where(Ingenieria.clave == licenciatura)
    result = await db.execute(stmt)
    rows = result.all()

    data = []
    seen = set()
    for alumno, user, ingenieria, diag, wa, cdiag, asis in rows:
        if alumno.id in seen:
            continue
        seen.add(alumno.id)
        data.append({
            "alumno_id": alumno.id,
            # Un alumno provisional puede no tener nombre todavía: se muestra su correo.
            "nombre": " ".join(
                p for p in (user.apellido_paterno, user.apellido_materno, user.nombre) if p
            ) or f"SIN NOMBRE ({user.correo_personal})",
            "numero_cuenta": alumno.numero_cuenta or "",
            "ingenieria": ingenieria.clave if ingenieria else "",
            "puntaje_algebra": diag.puntaje_algebra if diag else None,
            "puntaje_trigonometria": diag.puntaje_trigonometria if diag else None,
            "puntaje_geometria": diag.puntaje_geometria if diag else None,
            "puntaje_calculo": diag.puntaje_calculo if diag else None,
            "promedio_diagnostico": diag.promedio_diagnostico if diag else None,
            "aciertos_c1_algebra": cdiag.aciertos_c1_algebra if cdiag else None,
            "aciertos_c1_trigonometria": cdiag.aciertos_c1_trigonometria if cdiag else None,
            "aciertos_c1_geometria": cdiag.aciertos_c1_geometria if cdiag else None,
            "aciertos_c1_calculo": cdiag.aciertos_c1_calculo if cdiag else None,
            "aciertos_c2_algebra": cdiag.aciertos_c2_algebra if cdiag else None,
            "aciertos_c2_trigonometria": cdiag.aciertos_c2_trigonometria if cdiag else None,
            "aciertos_c2_geometria": cdiag.aciertos_c2_geometria if cdiag else None,
            "aciertos_c2_calculo": cdiag.aciertos_c2_calculo if cdiag else None,
            "algebra_trabajo": wa.algebra_trabajo if wa else None,
            "algebra_examen": wa.algebra_examen if wa else None,
            "trigonometria_trabajo": wa.trigonometria_trabajo if wa else None,
            "trigonometria_examen": wa.trigonometria_examen if wa else None,
            "geometria_trabajo": wa.geometria_trabajo if wa else None,
            "geometria_examen": wa.geometria_examen if wa else None,
            "asistencia": asis.porcentaje if asis else None,
            "carrera_wa": wa.carrera if wa else "",
            "tiene_wa": wa is not None,
            "tiene_cuestionario": cdiag is not None,
            "tiene_final": diag is not None,
        })

    data.sort(key=lambda r: (r["ingenieria"], r["nombre"]))
    return data


def _write_resumen_final(wb: openpyxl.Workbook, data: list[dict], config_indice: dict):
    ws = wb.create_sheet("Resumen final")
    _write_resumen_ws(ws, _construir_filas_creani(data, config_indice), config_indice)


def _write_resumen_por_licenciatura(
    wb: openpyxl.Workbook,
    data: list[dict],
    licenciaturas: list[tuple[str, str]],
    config_indice: dict,
):
    # Los alumnos sin ingeniería van en su propia hoja, después de las carreras.
    claves = [clave for clave, _ in licenciaturas if clave]
    if any(not clave for clave, _ in licenciaturas):
        claves.append("")
    for clave in claves:
        rows = [d for d in data if d["ingenieria"] == clave]
        if not rows:
            continue
        ws = wb.create_sheet(f"Resumen {clave}" if clave else "Sin ingeniería")
        _write_resumen_ws(ws, _construir_filas_creani(rows, config_indice), config_indice)


def _write_diagnostico(wb: openpyxl.Workbook, data: list[dict]):
    ws = wb.create_sheet("Diagnóstico")
    headers = [
        "Nombre", "No. de cuenta", "Licenciatura",
        "Álgebra", "Trigonometría", "Geometría Analítica",
        "Cálculo Diferencial", "Promedio",
    ]
    ws.append(headers)
    _style_header(ws, 1, len(headers))

    for d in data:
        ws.append([
            d["nombre"],
            d["numero_cuenta"],
            d["ingenieria"],
            _fmt_score(d["puntaje_algebra"]),
            _fmt_score(d["puntaje_trigonometria"]),
            _fmt_score(d["puntaje_geometria"]),
            _fmt_score(d["puntaje_calculo"]),
            _fmt_score(d["promedio_diagnostico"]),
        ])
        _style_data(ws, ws.max_row, len(headers))

    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 10
    for col in range(4, 9):
        ws.column_dimensions[get_column_letter(col)].width = 16


def _write_webassign(wb: openpyxl.Workbook, data: list[dict]):
    ws = wb.create_sheet("WebAssign")
    headers = [
        "Nombre", "No. de cuenta", "Licenciatura", "Carrera",
        "Ál. Trabajo", "Ál. Examen",
        "Tr. Trabajo", "Tr. Examen",
        "G.A. Trabajo", "G.A. Examen",
    ]
    ws.append(headers)
    _style_header(ws, 1, len(headers))

    wa_data = [d for d in data if d["algebra_trabajo"] is not None or d["trigonometria_trabajo"] is not None]

    for d in wa_data:
        ws.append([
            d["nombre"],
            d["numero_cuenta"],
            d["ingenieria"],
            d["carrera_wa"],
            _fmt_wa(d["algebra_trabajo"], d["tiene_wa"]),
            _fmt_wa(d["algebra_examen"], d["tiene_wa"]),
            _fmt_wa(d["trigonometria_trabajo"], d["tiene_wa"]),
            _fmt_wa(d["trigonometria_examen"], d["tiene_wa"]),
            _fmt_wa(d["geometria_trabajo"], d["tiene_wa"]),
            _fmt_wa(d["geometria_examen"], d["tiene_wa"]),
        ])
        _style_data(ws, ws.max_row, len(headers))

    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 10
    for col in range(5, 11):
        ws.column_dimensions[get_column_letter(col)].width = 14


def _construir_excel(data: list[dict], config_indice: dict) -> bytes:
    licenciaturas = sorted({(d["ingenieria"], d["ingenieria"]) for d in data})

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    _write_resumen_final(wb, data, config_indice)
    _write_resumen_por_licenciatura(wb, data, licenciaturas, config_indice)
    _write_diagnostico(wb, data)
    _write_webassign(wb, data)

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


async def generar_excel_reporte(
    db: AsyncSession, periodo: str, licenciatura: str | None = None
) -> bytes:
    data = await _load_data(db, periodo, licenciatura)
    config_indice = await obtener_config(db, periodo.strip().upper())
    # En otro hilo: con muchos alumnos tarda varios segundos y no debe detener
    # a los demás usuarios.
    return await asyncio.to_thread(_construir_excel, data, config_indice)


async def get_periodos_disponibles(db: AsyncSession) -> list[str]:
    stmt_d = select(ResultadoDiagnostico.periodo).distinct()
    stmt_w = select(ResultadoWebAssign.periodo).distinct()
    stmt_c = select(ResultadoCuestionarioDiagnostico.periodo).distinct()
    periods_d = (await db.execute(stmt_d)).scalars().all()
    periods_w = (await db.execute(stmt_w)).scalars().all()
    periods_c = (await db.execute(stmt_c)).scalars().all()
    return sorted(set(periods_d + periods_w + periods_c), reverse=True)


async def get_stats_reporte(db: AsyncSession, periodo: str) -> dict:
    from sqlalchemy import func

    diag_count = (await db.execute(
        select(func.count()).select_from(ResultadoDiagnostico).where(
            ResultadoDiagnostico.periodo == periodo
        )
    )).scalar_one()

    wa_count = (await db.execute(
        select(func.count()).select_from(ResultadoWebAssign).where(
            ResultadoWebAssign.periodo == periodo
        )
    )).scalar_one()

    wa_by_carrera = (await db.execute(
        select(ResultadoWebAssign.carrera, func.count())
        .where(ResultadoWebAssign.periodo == periodo)
        .group_by(ResultadoWebAssign.carrera)
    )).all()

    diag_by_ing = (await db.execute(
        select(
            Alumno.ingenieria_id,
            func.count(func.distinct(ResultadoDiagnostico.alumno_id)),
        )
        .join(ResultadoDiagnostico, ResultadoDiagnostico.alumno_id == Alumno.id)
        .where(ResultadoDiagnostico.periodo == periodo)
        .group_by(Alumno.ingenieria_id)
    )).all()

    wa_by_ing = (await db.execute(
        select(
            Alumno.ingenieria_id,
            func.count(func.distinct(ResultadoWebAssign.alumno_id)),
        )
        .join(ResultadoWebAssign, ResultadoWebAssign.alumno_id == Alumno.id)
        .where(ResultadoWebAssign.periodo == periodo)
        .group_by(Alumno.ingenieria_id)
    )).all()

    diag_map = dict(diag_by_ing)
    wa_map = dict(wa_by_ing)

    ingenierias = (await db.execute(
        select(Ingenieria).order_by(Ingenieria.nombre)
    )).scalars().all()

    por_licenciatura = [
        {
            "clave": ing.clave,
            "nombre": ing.nombre,
            "diagnosticos": diag_map.get(ing.id, 0),
            "webassign": wa_map.get(ing.id, 0),
        }
        for ing in ingenierias
    ]

    return {
        "periodo": periodo,
        "diagnosticos": diag_count,
        "webassign": wa_count,
        "webassign_por_carrera": {c: n for c, n in wa_by_carrera},
        "por_licenciatura": por_licenciatura,
    }


def _resumen_grupo(datos: list[dict], config: dict) -> dict:
    """Conteos de un conjunto de filas del CREANI (todas o las de una carrera)."""
    con_examen = [d for d in datos if d["tiene_cuestionario"] or d["tiene_final"] or d["tiene_wa"]]
    indices = [calcular_indice(d, config) for d in con_examen]
    categorias = {c["nombre"]: 0 for c in sorted(config["categorias"], key=lambda c: c["minimo"], reverse=True)}
    for ind in indices:
        if ind["categoria"]:
            nombre = ind["categoria"]["nombre"]
            categorias[nombre] = categorias.get(nombre, 0) + 1
    completos = sum(
        1 for d in datos if d["tiene_cuestionario"] and d["tiene_final"] and d["tiene_wa"]
    )
    return {
        "alumnos": len(datos),
        "completos": completos,
        "pendientes": len(datos) - completos,
        "diagnostico": sum(1 for d in datos if d["tiene_cuestionario"]),
        "final": sum(1 for d in datos if d["tiene_final"]),
        "webassign": sum(1 for d in datos if d["tiene_wa"]),
        # Solo de los alumnos con algún examen; el resto no tiene índice que promediar.
        "indice_promedio": _promedio([ind["indice"] for ind in indices]),
        "categorias": [{"categoria": k, "cantidad": v} for k, v in categorias.items()],
    }


async def resumen_creani(db: AsyncSession, periodo: str) -> dict:
    """Lo que trae el CREANI del periodo, en total y por carrera (mismas filas
    que generar_excel_reporte)."""
    from app.services.alumnos_admin_service import contar_por_revisar

    periodo = periodo.strip().upper()
    data = await _load_data(db, periodo)
    config = await obtener_config(db, periodo)
    nombres = dict(
        (await db.execute(select(Ingenieria.clave, Ingenieria.nombre))).all()
    )

    por_carrera: dict[str, list[dict]] = {}
    for d in data:
        por_carrera.setdefault(d["ingenieria"], []).append(d)

    carreras = [
        {
            "clave": clave,
            "nombre": nombres.get(clave, "Sin ingeniería") if clave else "Sin ingeniería",
            **_resumen_grupo(filas, config),
        }
        # Las que no tienen ingeniería van al final y no se pueden descargar aparte.
        for clave, filas in sorted(por_carrera.items(), key=lambda kv: (not kv[0], kv[0]))
    ]
    return {
        "periodo": periodo,
        "maximo": maximo_indice(config["valores"], config["usar_asistencia"]),
        "indice": explicacion_indice(config),
        "posibles_duplicados": (await contar_por_revisar(db, periodo))["posibles_duplicados"],
        "total": _resumen_grupo(data, config),
        "carreras": carreras,
    }


def _promedio(valores: list[float]) -> float | None:
    return round(sum(valores) / len(valores), 2) if valores else None


def _resumen_seccion(filas: list[dict], llaves: dict[str, str]) -> dict:
    """Promedia cada columna CREANI entre las filas dadas; n = len(filas)."""
    seccion: dict = {"n": len(filas)}
    for nombre, llave in llaves.items():
        seccion[nombre] = _promedio([f[llave] for f in filas])
    return seccion


async def _periodos_con_resultados(db: AsyncSession, alumno_ids: list[int]) -> list[str]:
    """Periodos en los que alguno de los alumnos tiene resultados, del más antiguo al más reciente.

    Se ordena como cadena, igual que get_periodos_disponibles (formato AAAAX).
    """
    if not alumno_ids:
        return []
    periodos: set[str] = set()
    for modelo in (
        ResultadoCuestionarioDiagnostico,
        ResultadoWebAssign,
        ResultadoDiagnostico,
    ):
        rows = await db.execute(
            select(modelo.periodo).where(modelo.alumno_id.in_(alumno_ids)).distinct()
        )
        periodos.update(rows.scalars().all())
    return sorted(periodos)


async def resumen_creani_alumnos(
    db: AsyncSession, alumno_ids: list[int], periodo: str | None = None
) -> dict:
    """Promedios de las columnas del reporte CREANI para un subconjunto de alumnos.

    Sin periodo, para cada alumno y cada sección (diagnóstico, WebAssign, final)
    se usa la fila del periodo más reciente en que tiene datos de esa sección. No
    se usa Alumno.periodo_ingreso, que no es confiable para alumnos dados de alta
    desde la lista del profesor.
    """
    ids = set(alumno_ids)
    periodos = [periodo] if periodo else await _periodos_con_resultados(db, alumno_ids)

    # Recorre los periodos del más antiguo al más reciente: la última fila gana.
    por_seccion: dict[str, dict[int, dict]] = {
        "tiene_cuestionario": {},
        "tiene_wa": {},
        "tiene_final": {},
    }
    for p in periodos:
        for f in _construir_filas_creani(await _load_data(db, p)):
            if f["alumno_id"] not in ids:
                continue
            for bandera, filas in por_seccion.items():
                if f[bandera]:
                    filas[f["alumno_id"]] = f

    con_diag = list(por_seccion["tiene_cuestionario"].values())
    con_wa = list(por_seccion["tiene_wa"].values())
    con_final = list(por_seccion["tiene_final"].values())

    return {
        "secciones": {
            "diagnostico": _resumen_seccion(con_diag, {
                "algebra": "diag_algebra",
                "trigonometria": "diag_trig",
                "geometria": "diag_geometria",
                "calculo": "diag_calculo",
            }),
            "webassign": _resumen_seccion(con_wa, {
                "alg_trabajo": "wa_alg_trabajo",
                "alg_examen": "wa_alg_examen",
                "trig_trabajo": "wa_trig_trabajo",
                "trig_examen": "wa_trig_examen",
                "ga_trabajo": "wa_ga_trabajo",
                "ga_examen": "wa_ga_examen",
            }),
            "final": _resumen_seccion(con_final, {
                "algebra": "final_algebra",
                "trigonometria": "final_trig",
                "geometria": "final_geometria",
                "calculo": "final_calculo",
            }),
        },
        # Equivalen a las columnas "Promedio" (I y T) del CREANI.
        "totales": {
            "diagnostico": _promedio([
                (f["diag_algebra"] + f["diag_trig"] + f["diag_geometria"] + f["diag_calculo"]) / 4
                for f in con_diag
            ]),
            "final": _promedio([
                (f["final_algebra"] + f["final_trig"] + f["final_geometria"] + f["final_calculo"]) / 4
                for f in con_final
            ]),
        },
    }
