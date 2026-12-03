from contextlib import nullcontext
from uuid import UUID, uuid4

import pytest

from sqlalchemy import text

import app.database.resultados_ia as persistencia

import app.ia.iamedicamentos.endpoints as beto

import app.ia.iasintomas.endpoints as mlp

import app.database.mantenimiento_videollamadas as mantenimiento

from test_mediciones_http import MotorPruebas

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
)

from test_expedientes_http import (
    escenario,
    vincular,
    consultar,
)


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


TEXTO_PRIVADO = "Texto privado ficticio de prueba"


@pytest.fixture(autouse=True)
def aislar_mantenimiento(monkeypatch):

    async def mantenimiento_pruebas():
        import asyncio
        await asyncio.Event().wait()

    monkeypatch.setattr(
        mantenimiento,
        "ciclo_mantenimiento",
        mantenimiento_pruebas,
    )


@pytest.fixture
def entorno_ia(escenario, monkeypatch):

    e = escenario

    c = e["conexion"]

    identidad = c.execute(text("""
        SELECT u.id, u.firebase_uid
        FROM public.usuarios u
        JOIN public.pacientes p
            ON p.usuario_id = u.id
        WHERE p.id = :id
    """), {
        "id": e["paciente"],
    }).mappings().one()

    monkeypatch.setattr(
        persistencia,
        "engine",
        MotorPruebas(c),
    )

    monkeypatch.setattr(
        beto,
        "controlar_beto",
        lambda: nullcontext(),
    )

    monkeypatch.setattr(
        mlp,
        "controlar_tensorflow",
        lambda: nullcontext(),
    )

    monkeypatch.setenv(
        "IA_SINTOMAS_HABILITADA",
        "true",
    )

    monkeypatch.setenv(
        "IA_SINTOMAS_USUARIOS_AUTORIZADOS",
        identidad["firebase_uid"],
    )

    def resultado_beto(texto, umbral_confianza):

        return {
            "texto": texto,
            "menciones": [
                {
                    "texto": "Paracetamol",
                    "inicio": 0,
                    "fin": 11,
                    "confianza": 0.98,
                    "coincide_catalogo": True,
                    "medicamento_id": "MED_001",
                    "medicamento": "Paracetamol",
                }
            ],
            "total_menciones": 1,
            "umbral_confianza": umbral_confianza,
            "dispositivo": "cpu",
        }

    def resultado_mlp(texto):

        return {
            "estado": "correcto",
            "reconocimiento": {
                "texto": texto,
            },
            "alarmas": {},
            "resultados": [
                {
                    "enfermedad": "Influenza",
                    "puntuacion_modelo": 0.80,
                }
            ],
            "umbral": 0.50,
            "validacion_clinica": False,
            "advertencia": "Resultado experimental",
            "aclaracion": None,
        }

    monkeypatch.setattr(
        beto,
        "detectar_medicamentos",
        resultado_beto,
    )

    monkeypatch.setattr(
        mlp,
        "analizar_sintomas",
        resultado_mlp,
    )

    monkeypatch.setattr(
        mlp,
        "cargar_recursos",
        lambda: {
            "configuracion": {
                "catalogo_congelado": {
                    "version": "catalogo-pruebas",
                }
            }
        },
    )

    return e


def ejecutar(e, modelo, guardar=True, rol="paciente"):

    ruta = (
        "/ia/medicamentos/detectar"
        if modelo == "BERT"
        else "/ia/sintomas/analizar"
    )

    datos = {
        "texto": TEXTO_PRIVADO,
    }

    if guardar is not None:
        datos["guardar_resultado"] = guardar

    return e["cliente"].post(
        ruta,
        headers=cabecera(rol),
        json=datos,
    )


def registros(e):

    filas = e["conexion"].execute(text("""
        SELECT
            id,
            paciente_id,
            tipo_modelo,
            version_modelo,
            entrada,
            resultado,
            confianza,
            estado
        FROM public.resultados_ia
        WHERE paciente_id = :paciente
        ORDER BY fecha_ejecucion, id
    """), {
        "paciente": e["paciente"],
    }).mappings().all()

    return [dict(fila) for fila in filas]


@pytest.mark.parametrize("modelo", ["BERT", "MLP"])
def test_persistencia_real(entorno_ia, modelo):

    e = entorno_ia

    respuesta = ejecutar(e, modelo)

    assert respuesta.status_code == 200, respuesta.text

    datos = respuesta.json()

    assert datos["resultado_id"]

    filas = registros(e)

    assert len(filas) == 1

    fila = filas[0]

    assert fila["id"] == UUID(datos["resultado_id"])

    assert fila["paciente_id"] == e["paciente"]

    assert fila["tipo_modelo"] == modelo

    assert fila["estado"] == "completado"

    assert fila["confianza"] is None

    assert fila["version_modelo"] == (
        beto.VERSION_BETO
        if modelo == "BERT"
        else mlp.VERSION_MLP
    )

    assert TEXTO_PRIVADO not in str(fila["entrada"])

    assert TEXTO_PRIVADO not in str(fila["resultado"])

    assert "texto" not in fila["entrada"]

    assert "texto" not in fila["resultado"]


@pytest.mark.parametrize("modelo", ["BERT", "MLP"])
@pytest.mark.parametrize("guardar", [False, None])
def test_consulta_sin_guardado(
    entorno_ia, modelo, guardar
):

    e = entorno_ia

    respuesta = ejecutar(e, modelo, guardar)

    assert respuesta.status_code == 200, respuesta.text

    assert respuesta.json()["resultado_id"] is None

    assert registros(e) == []


def test_medico_no_puede_guardar(entorno_ia):

    e = entorno_ia

    respuesta = ejecutar(
        e,
        "BERT",
        guardar=True,
        rol="medico",
    )

    assert respuesta.status_code == 403

    assert registros(e) == []


def test_sintomas_acceso_experimental(entorno_ia, monkeypatch):

    e = entorno_ia

    monkeypatch.setenv(
        "IA_SINTOMAS_USUARIOS_AUTORIZADOS",
        "",
    )

    respuesta = ejecutar(e, "MLP")

    assert respuesta.status_code == 403

    assert registros(e) == []


def test_sintomas_servicio_deshabilitado(
    entorno_ia, monkeypatch
):

    e = entorno_ia

    monkeypatch.setenv(
        "IA_SINTOMAS_HABILITADA",
        "false",
    )

    respuesta = ejecutar(e, "MLP")

    assert respuesta.status_code == 503

    assert registros(e) == []


@pytest.mark.parametrize("modelo", ["BERT", "MLP"])
def test_guardado_estricto(entorno_ia, modelo):

    e = entorno_ia

    respuesta = ejecutar(
        e,
        modelo,
        guardar="true",
    )

    assert respuesta.status_code == 422

    assert registros(e) == []


def test_consulta_medica_autorizada(entorno_ia):

    e = entorno_ia

    for modelo in ("BERT", "MLP"):

        respuesta = ejecutar(e, modelo)

        assert respuesta.status_code == 200, respuesta.text

    vincular(
        e,
        permitir_antecedentes=False,
        permitir_ia=True,
    )

    respuesta = consultar(e, "resultados-ia")

    assert respuesta.status_code == 200, respuesta.text

    datos = respuesta.json()

    assert datos["total"] == 2

    assert {
        fila["tipo_modelo"]
        for fila in datos["resultados"]
    } == {"BERT", "MLP"}

    for fila in datos["resultados"]:

        assert fila["paciente_id"] == str(e["paciente"])

        assert "entrada" not in fila

        assert "archivo_id" not in fila

        assert TEXTO_PRIVADO not in str(fila)

    assert "no-store" in respuesta.headers["cache-control"]


def test_consulta_medica_sin_permiso(entorno_ia):

    e = entorno_ia

    assert ejecutar(e, "BERT").status_code == 200

    vincular(
        e,
        permitir_antecedentes=True,
        permitir_ia=False,
    )

    respuesta = consultar(e, "resultados-ia")

    assert respuesta.status_code == 403


def test_consulta_sin_vinculacion(entorno_ia):

    e = entorno_ia

    assert ejecutar(e, "BERT").status_code == 200

    respuesta = consultar(e, "resultados-ia")

    assert respuesta.status_code == 403


def test_revocacion_resultados_ia(entorno_ia):

    e = entorno_ia

    assert ejecutar(e, "BERT").status_code == 200

    relacion = vincular(
        e,
        permitir_ia=True,
    )

    assert consultar(
        e, "resultados-ia"
    ).status_code == 200

    respuesta = e["cliente"].post(
        f"/pacientes/medicos/{relacion}/revocar",
        headers=cabecera("paciente"),
        json={},
    )

    assert respuesta.status_code == 200, respuesta.text

    assert consultar(
        e, "resultados-ia"
    ).status_code == 403

    assert len(registros(e)) == 1


def test_impedir_consulta_paciente_ajeno(entorno_ia):

    e = entorno_ia

    assert ejecutar(e, "BERT").status_code == 200

    vincular(
        e,
        permitir_ia=True,
    )

    respuesta = consultar(
        e,
        "resultados-ia",
        paciente=uuid4(),
    )

    assert respuesta.status_code == 403


@pytest.mark.parametrize("ruta", [
    "/ia/medicamentos/detectar",
    "/ia/sintomas/analizar",
])
def test_guardado_sin_autenticacion(entorno_ia, ruta):

    e = entorno_ia

    respuesta = e["cliente"].post(
        ruta,
        json={
            "texto": TEXTO_PRIVADO,
            "guardar_resultado": True,
        },
    )

    assert respuesta.status_code == 401

    assert registros(e) == []