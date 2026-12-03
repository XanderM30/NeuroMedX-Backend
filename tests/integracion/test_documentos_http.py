import hashlib

from io import BytesIO
from uuid import uuid4

import pytest

from reportlab.pdfgen import canvas
from sqlalchemy import text

import app.database.documentos as db

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
    consentimiento,
)

from test_expedientes_http import (
    escenario,
    vincular,
    consultar,
)

from test_resultados_ia_http import (
    aislar_mantenimiento,
)


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


@pytest.fixture
def pdf():

    buffer = BytesIO()

    documento = canvas.Canvas(buffer)

    documento.drawString(
        50,
        750,
        "NeuroMedX Connect - Documento ficticio",
    )

    documento.save()

    return buffer.getvalue()


def subir(
    e,
    pdf,
    nombre="Resultados.pdf",
    categoria="estudio_clinico",
    rol="paciente",
    tipo="application/pdf",
):

    headers = cabecera(rol)

    headers["Content-Type"] = tipo

    return e["cliente"].post(
        "/pacientes/documentos",
        params={
            "nombre": nombre,
            "categoria": categoria,
        },
        headers=headers,
        content=pdf,
    )


def guardar(e, pdf):

    r = subir(e, pdf)

    assert r.status_code == 201, r.text

    return r.json()["documento"]


def descargar_propio(e, documento_id):

    return e["cliente"].get(
        f"/pacientes/documentos/{documento_id}/descargar",
        headers=cabecera("paciente"),
    )


def descargar_medico(
    e,
    documento_id,
    paciente_id=None,
):

    paciente_id = (
        paciente_id or e["paciente"]
    )

    return e["cliente"].get(
        f"/medicos/pacientes/{paciente_id}/"
        f"documentos/{documento_id}/descargar",
        headers=cabecera("medico"),
    )


def contar(e):

    return e["conexion"].execute(text("""
        SELECT count(*)
        FROM public.archivos
        WHERE paciente_id = :paciente_id
    """), {
        "paciente_id": e["paciente"],
    }).scalar_one()


def test_almacenamiento_real(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    assert documento["paciente_id"] == str(
        e["paciente"]
    )

    assert documento["tamano_bytes"] == len(pdf)

    fila = e["conexion"].execute(text("""
        SELECT
            contenido_pdf,
            tamano_bytes,
            sha256,
            estado_ocr,
            tipo_archivo
        FROM public.archivos
        WHERE id = :id
    """), {
        "id": documento["id"],
    }).mappings().one()

    assert bytes(fila["contenido_pdf"]) == pdf

    assert fila["sha256"] == (
        hashlib.sha256(pdf).hexdigest()
    )

    assert fila["tamano_bytes"] == len(pdf)

    assert fila["estado_ocr"] == "no_aplica"

    assert fila["tipo_archivo"] == "application/pdf"

    assert contar(e) == 1


def test_consulta_documentos_propios(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    r = e["cliente"].get(
        "/pacientes/documentos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["total"] == 1

    fila = datos["documentos"][0]

    assert fila["id"] == documento["id"]

    for campo in (
        "contenido_pdf",
        "ruta_archivo",
        "nombre_almacenado",
        "sha256",
    ):

        assert campo not in fila


def test_descarga_propia(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    r = descargar_propio(
        e,
        documento["id"],
    )

    assert r.status_code == 200

    assert r.content == pdf

    assert r.headers["content-type"] == (
        "application/pdf"
    )

    assert "attachment" in (
        r.headers["content-disposition"]
    )

    assert "no-store" in (
        r.headers["cache-control"]
    )

    assert r.headers[
        "x-content-type-options"
    ] == "nosniff"


def test_descarga_medica_autorizada(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    vincular(
        e,
        permitir_antecedentes=True,
    )

    listado = consultar(e, "documentos")

    assert listado.status_code == 200

    assert listado.json()["total"] == 1

    r = descargar_medico(
        e,
        documento["id"],
    )

    assert r.status_code == 200, r.text

    assert r.content == pdf


def test_medico_sin_vinculacion(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    r = descargar_medico(
        e,
        documento["id"],
    )

    assert r.status_code == 403


def test_medico_sin_permiso(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    vincular(
        e,
        permitir_antecedentes=False,
    )

    r = descargar_medico(
        e,
        documento["id"],
    )

    assert r.status_code == 403


def test_revocacion_permiso(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    relacion = vincular(
        e,
        permitir_antecedentes=True,
    )

    assert descargar_medico(
        e,
        documento["id"],
    ).status_code == 200

    datos = consentimiento()

    datos["permisos"][
        "consultar_antecedentes"
    ] = False

    r = e["cliente"].patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    assert descargar_medico(
        e,
        documento["id"],
    ).status_code == 403

    assert descargar_propio(
        e,
        documento["id"],
    ).status_code == 200


def test_paciente_ajeno(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    vincular(e)

    r = descargar_medico(
        e,
        documento["id"],
        paciente_id=uuid4(),
    )

    assert r.status_code == 403


def test_documento_inexistente(escenario):

    e = escenario

    assert descargar_propio(
        e,
        uuid4(),
    ).status_code == 404

    vincular(e)

    assert descargar_medico(
        e,
        uuid4(),
    ).status_code == 404


def test_medico_no_puede_subir(escenario, pdf):

    e = escenario

    r = subir(
        e,
        pdf,
        rol="medico",
    )

    assert r.status_code == 403

    assert contar(e) == 0


def test_mime_incorrecto(escenario, pdf):

    e = escenario

    r = subir(
        e,
        pdf,
        tipo="text/plain",
    )

    assert r.status_code == 415

    assert contar(e) == 0


@pytest.mark.parametrize("contenido", [
    b"",
    b"Esto no es un PDF",
    b"%PDF-1.4\nincompleto",
])
def test_pdf_invalido(escenario, contenido):

    e = escenario

    r = subir(e, contenido)

    assert r.status_code == 422

    assert contar(e) == 0


def test_tamano_excedido(escenario):

    e = escenario

    contenido = b"a" * (
        db.MAXIMO_DOCUMENTO + 1
    )

    r = subir(e, contenido)

    assert r.status_code == 413

    assert contar(e) == 0


@pytest.mark.parametrize("nombre", [
    "../archivo.pdf",
    "archivo.exe",
    "archivo\n.pdf",
])
def test_nombre_invalido(
    escenario,
    pdf,
    nombre,
):

    e = escenario

    r = subir(
        e,
        pdf,
        nombre=nombre,
    )

    assert r.status_code == 422

    assert contar(e) == 0


def test_categoria_invalida(escenario, pdf):

    e = escenario

    r = subir(
        e,
        pdf,
        categoria="desconocida",
    )

    assert r.status_code == 422

    assert contar(e) == 0


def test_cuota_cantidad(
    escenario,
    pdf,
    monkeypatch,
):

    e = escenario

    monkeypatch.setattr(
        db,
        "MAXIMO_DOCUMENTOS",
        1,
    )

    guardar(e, pdf)

    r = subir(e, pdf)

    assert r.status_code == 409

    assert contar(e) == 1


def test_cuota_bytes(
    escenario,
    pdf,
    monkeypatch,
):

    e = escenario

    monkeypatch.setattr(
        db,
        "CUOTA_PACIENTE",
        len(pdf) * 2 - 1,
    )

    guardar(e, pdf)

    r = subir(e, pdf)

    assert r.status_code == 409

    assert contar(e) == 1


def test_auditoria_documentos(escenario, pdf):

    e = escenario

    documento = guardar(e, pdf)

    assert descargar_propio(
        e,
        documento["id"],
    ).status_code == 200

    vincular(e)

    assert descargar_medico(
        e,
        documento["id"],
    ).status_code == 200

    acciones = e["conexion"].execute(text("""
        SELECT accion
        FROM public.auditoria
        WHERE descripcion::jsonb
            ->> 'documento_id' = :id
    """), {
        "id": documento["id"],
    }).scalars().all()

    assert "subir_documento" in acciones

    assert "descargar_documento" in acciones

    assert "descargar_documento_medico" in acciones


def test_autenticacion_obligatoria(escenario, pdf):

    e = escenario

    cliente = e["cliente"]

    identificador = uuid4()

    rutas = [
        "/pacientes/documentos",
        f"/pacientes/documentos/{identificador}/descargar",
        (
            f"/medicos/pacientes/{e['paciente']}/"
            f"documentos/{identificador}/descargar"
        ),
    ]

    for ruta in rutas:

        r = cliente.get(ruta)

        assert r.status_code == 401

    r = cliente.post(
        "/pacientes/documentos",
        params={
            "nombre": "Prueba.pdf",
        },
        headers={
            "Content-Type": "application/pdf",
        },
        content=pdf,
    )

    assert r.status_code == 401

    assert contar(e) == 0