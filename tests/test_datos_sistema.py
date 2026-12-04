"""Descarga de datos del sistema y vaciado de un semestre."""

import io

import openpyxl
import pytest

from app.services.exportar_datos_service import _nombre_seguro, crear_libro
from app.services.vaciar_semestre_service import VaciarSemestreError, validar_periodo


@pytest.mark.parametrize("escrito", ["2026B", "2026b", " 2026 b "])
def test_periodo_se_normaliza(escrito):
    assert validar_periodo(escrito) == "2026B"


@pytest.mark.parametrize("malo", [None, "", "  ", "%", "2026", "2026C", "2025-1", "2026B2024B"])
def test_sin_un_semestre_valido_no_se_borra(malo):
    with pytest.raises(VaciarSemestreError):
        validar_periodo(malo)


def test_los_textos_no_se_vuelven_formulas_en_excel():
    contenido = crear_libro([("Hoja", ["Nombre", "Activo"], [["=1+1", True], ["a\x00b", False]])])
    ws = openpyxl.load_workbook(io.BytesIO(contenido)).active
    assert ws["A2"].data_type == "s" and ws["A2"].value == "=1+1"
    assert ws["A3"].value == "ab"
    assert [ws["B2"].value, ws["B3"].value] == ["Sí", "No"]


def test_hoja_sin_filas_conserva_encabezados():
    ws = openpyxl.load_workbook(io.BytesIO(crear_libro([("Vacía", ["A", "B"], [])]))).active
    assert [c.value for c in ws[1]] == ["A", "B"] and ws.max_row == 1


def test_nombres_dentro_del_zip_no_salen_de_su_carpeta():
    assert "/" not in _nombre_seguro("../../etc/passwd") and not _nombre_seguro("../x").startswith(".")
    assert _nombre_seguro("...") == "archivo"
    assert _nombre_seguro("Examen final Álgebra.xlsx") == "Examen final Álgebra.xlsx"
