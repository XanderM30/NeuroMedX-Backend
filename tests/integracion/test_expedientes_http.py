from uuid import uuid4

import pytest
from sqlalchemy import text

import app.routers.expedientes as router

from test_mediciones_http import MotorPruebas

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
    solicitar,
    consentimiento,
)


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


@pytest.fixture
def escenario(entorno, monkeypatch):

    monkeypatch.setattr(
        router,
        "engine",
        MotorPruebas(entorno["conexion"]),
    )

    return entorno


def antecedentes():

    return {
        "tipo_sangre": "O+",
        "alergias": "Alergia ficticia",
        "enfermedades_cronicas": None,
        "antecedentes_familiares": None,
        "observaciones": "Registro de prueba",
    }


def guardar(e, datos=None):

    return e["cliente"].put(
        "/pacientes/expediente",
        headers=cabecera("paciente"),
        json=antecedentes() if datos is None else datos,
    )


def vincular(e, permitir_antecedentes=True,
             permitir_ia=False):

    relacion = solicitar(e)

    datos = consentimiento()

    datos["permisos"]["consultar_antecedentes"] = (
        permitir_antecedentes
    )

    datos["permisos"]["consultar_resultados_ia"] = (
        permitir_ia
    )

    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    return relacion


def consultar(e, recurso="expediente", paciente=None):

    paciente = paciente or e["paciente"]

    return e["cliente"].get(
        f"/medicos/pacientes/{paciente}/{recurso}",
        headers=cabecera("medico"),
    )


def test_expediente_inexistente(escenario):

    r = escenario["cliente"].get(
        "/pacientes/expediente",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text
    assert r.json()["expediente"] is None


def test_crear_expediente(escenario):

    r = guardar(escenario)

    assert r.status_code == 200, r.text

    expediente = r.json()["expediente"]

    assert expediente["tipo_sangre"] == "O+"

    assert expediente["paciente_id"] == str(
        escenario["paciente"]
    )

    assert expediente["alergias"] == "Alergia ficticia"


def test_actualizar_expediente(escenario):

    primero = guardar(escenario)

    assert primero.status_code == 200, primero.text

    datos = antecedentes()
    datos["tipo_sangre"] = "AB+"
    datos["alergias"] = None

    segundo = guardar(escenario, datos)

    assert segundo.status_code == 200, segundo.text

    original = primero.json()["expediente"]
    actualizado = segundo.json()["expediente"]

    assert original["id"] == actualizado["id"]
    assert actualizado["tipo_sangre"] == "AB+"
    assert actualizado["alergias"] is None


def test_tipo_sangre_invalido(escenario):

    datos = antecedentes()
    datos["tipo_sangre"] = "INVALIDO"

    r = guardar(escenario, datos)

    assert r.status_code == 422, r.text


def test_impedir_identidad_externa(escenario):

    datos = antecedentes()
    datos["paciente_id"] = str(uuid4())

    r = guardar(escenario, datos)

    assert r.status_code == 422, r.text


def test_campos_obligatorios(escenario):

    datos = antecedentes()
    del datos["alergias"]

    r = guardar(escenario, datos)

    assert r.status_code == 422, r.text


def test_medico_sin_vinculacion(escenario):

    assert guardar(escenario).status_code == 200

    r = consultar(escenario)

    assert r.status_code == 403, r.text


def test_medico_sin_permiso(escenario):

    vincular(
        escenario,
        permitir_antecedentes=False,
    )

    r = consultar(escenario)

    assert r.status_code == 403, r.text


def test_medico_autorizado(escenario):

    assert guardar(escenario).status_code == 200

    vincular(escenario)

    r = consultar(escenario)

    assert r.status_code == 200, r.text

    assert (
        r.json()["expediente"]["tipo_sangre"]
        == "O+"
    )

    assert "no-store" in r.headers["cache-control"]


def test_documentos_autorizados(escenario):

    vincular(escenario)

    c = escenario["conexion"]

    usuario_id = c.execute(text("""
        SELECT usuario_id
        FROM public.pacientes
        WHERE id = :id
    """), {
        "id": escenario["paciente"],
    }).scalar_one()

    c.execute(text("""
        INSERT INTO public.archivos (
            paciente_id,
            usuario_id,
            nombre_archivo,
            nombre_almacenado,
            ruta_archivo,
            tipo_archivo,
            categoria,
            estado_ocr
        )
        VALUES (
            :paciente_id,
            :usuario_id,
            'prueba.pdf',
            :almacenado,
            'ruta_interna_ficticia',
            'application/pdf',
            'documento',
            'no_aplica'
        )
    """), {
        "paciente_id": escenario["paciente"],
        "usuario_id": usuario_id,
        "almacenado": f"{uuid4().hex}.pdf",
    })

    r = consultar(escenario, "documentos")

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["total"] == 1

    documento = datos["documentos"][0]

    assert documento["nombre_archivo"] == "prueba.pdf"
    assert "ruta_archivo" not in documento
    assert "nombre_almacenado" not in documento
    assert "estado_ocr" not in documento


def test_permiso_ia_independiente(escenario):

    vincular(
        escenario,
        permitir_antecedentes=True,
        permitir_ia=False,
    )

    assert consultar(escenario).status_code == 200

    r = consultar(escenario, "resultados-ia")

    assert r.status_code == 403, r.text


def test_resultados_ia_autorizados(escenario):

    vincular(
        escenario,
        permitir_antecedentes=False,
        permitir_ia=True,
    )

    escenario["conexion"].execute(text("""
        INSERT INTO public.resultados_ia (
            paciente_id,
            tipo_modelo,
            version_modelo,
            entrada,
            resultado,
            confianza,
            estado
        )
        VALUES (
            :paciente_id,
            'BERT',
            '1.0',
            CAST(:entrada AS jsonb),
            CAST(:resultado AS jsonb),
            95.0,
            'completado'
        )
    """), {
        "paciente_id": escenario["paciente"],
        "entrada": '{"texto":"Prueba ficticia"}',
        "resultado": '{"medicamentos":["Paracetamol"]}',
    })

    r = consultar(escenario, "resultados-ia")

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1

    resultado = r.json()["resultados"][0]

    assert resultado["tipo_modelo"] == "BERT"
    assert "entrada" not in resultado

    assert consultar(escenario).status_code == 403


def test_paciente_ajeno(escenario):

    vincular(escenario)

    for recurso in (
        "expediente",
        "documentos",
        "resultados-ia",
    ):

        r = consultar(
            escenario,
            recurso,
            paciente=uuid4(),
        )

        assert r.status_code == 403, r.text


def test_revocacion_impide_consulta(escenario):

    relacion = vincular(escenario)

    assert consultar(escenario).status_code == 200

    r = escenario["cliente"].post(
        f"/pacientes/medicos/{relacion}/revocar",
        headers=cabecera("paciente"),
        json={},
    )

    assert r.status_code == 200, r.text

    assert consultar(escenario).status_code == 403


def test_sin_autenticacion(escenario):

    cliente = escenario["cliente"]
    paciente = escenario["paciente"]

    for ruta in (
        "/pacientes/expediente",
        f"/medicos/pacientes/{paciente}/expediente",
        f"/medicos/pacientes/{paciente}/documentos",
        f"/medicos/pacientes/{paciente}/resultados-ia",
    ):

        r = cliente.get(ruta)

        assert r.status_code == 401, r.text

    r = cliente.put(
        "/pacientes/expediente",
        json=antecedentes(),
    )

    assert r.status_code == 401, r.text


def test_auditoria_expediente(escenario):

    assert guardar(escenario).status_code == 200

    vincular(escenario)

    assert consultar(escenario).status_code == 200

    acciones = escenario["conexion"].execute(text("""
        SELECT accion
        FROM public.auditoria
        WHERE accion IN (
            'actualizar_expediente',
            'consulta_clinica'
        )
        AND descripcion::jsonb ->> 'paciente_id' = :id
    """), {
        "id": str(escenario["paciente"]),
    }).scalars().all()

    assert "actualizar_expediente" in acciones
    assert "consulta_clinica" in acciones