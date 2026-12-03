from uuid import uuid4

import pytest

from sqlalchemy import text

from app.routers import reportes

from test_mediciones_http import MotorPruebas

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
    solicitar,
    consentimiento,
)


@pytest.fixture
def escenario(entorno, monkeypatch):

    monkeypatch.setattr(
        reportes,
        "engine",
        MotorPruebas(entorno["conexion"]),
    )

    return entorno


def ruta(e):

    return (
        f"/medicos/pacientes/"
        f"{e['paciente']}/reportes"
    )


def vincular(e, permisos):

    relacion_id = solicitar(e)

    datos = consentimiento()

    datos["permisos"] = {
        "consultar_mediciones": False,
        "consultar_antecedentes": False,
        "consultar_reportes": False,
        "consultar_resultados_ia": False,
    }

    datos["permisos"].update(permisos)

    respuesta = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion_id}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert respuesta.status_code == 200, respuesta.text

    return relacion_id


def generar(e, secciones=None, dias=7):

    return e["cliente"].post(
        ruta(e),
        headers=cabecera("medico"),
        json={
            "dias": dias,
            "secciones": (
                secciones
                if secciones is not None
                else ["mediciones"]
            ),
        },
    )


def listar(e):

    return e["cliente"].get(
        ruta(e),
        headers=cabecera("medico"),
    )


def descargar(e, reporte_id):

    return e["cliente"].get(
        f"{ruta(e)}/{reporte_id}/descargar",
        headers=cabecera("medico"),
    )


def test_generacion_sin_autenticacion(escenario):

    e = escenario

    respuesta = e["cliente"].post(
        ruta(e),
        json={
            "dias": 7,
            "secciones": ["mediciones"],
        },
    )

    assert respuesta.status_code == 401


def test_generacion_sin_vinculacion(escenario):

    assert generar(escenario).status_code == 403


def test_generacion_sin_permiso_reportes(escenario):

    e = escenario

    vincular(e, {
        "consultar_mediciones": True,
    })

    assert generar(e).status_code == 403


def test_generacion_sin_permiso_seccion(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
    })

    assert generar(e).status_code == 403


def test_generacion_y_almacenamiento(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    respuesta = generar(e)

    assert respuesta.status_code == 201, respuesta.text

    datos = respuesta.json()

    assert datos["paciente_id"] == str(e["paciente"])
    assert datos["secciones"] == ["mediciones"]
    assert datos["estado"] == "disponible"
    assert datos["tamano_bytes"] > 0

    assert "contenido_pdf" not in datos
    assert "ruta_archivo" not in datos

    registro = e["conexion"].execute(text("""
        SELECT
            tamano_bytes,
            octet_length(contenido_pdf) AS longitud,
            sha256 = encode(
                sha256(contenido_pdf), 'hex'
            ) AS integridad
        FROM public.reportes
        WHERE id = :id
    """), {
        "id": datos["id"],
    }).mappings().one()

    assert registro["tamano_bytes"] == registro["longitud"]
    assert registro["integridad"] is True


def test_listado_reportes(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    creado = generar(e)

    assert creado.status_code == 201, creado.text

    respuesta = listar(e)

    assert respuesta.status_code == 200

    datos = respuesta.json()

    assert datos["total"] == 1
    assert len(datos["reportes"]) == 1

    reporte = datos["reportes"][0]

    assert reporte["id"] == creado.json()["id"]
    assert "contenido_pdf" not in reporte
    assert "ruta_archivo" not in reporte
    assert "sha256" not in reporte


def test_descarga_pdf(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    creado = generar(e)

    assert creado.status_code == 201, creado.text

    datos = creado.json()

    respuesta = descargar(e, datos["id"])

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "application/pdf"
    assert "attachment" in respuesta.headers["content-disposition"]
    assert "no-store" in respuesta.headers["cache-control"]

    assert respuesta.content.startswith(b"%PDF-")
    assert respuesta.content.rstrip().endswith(b"%%EOF")
    assert len(respuesta.content) == datos["tamano_bytes"]


def test_descarga_reporte_inexistente(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    respuesta = descargar(e, uuid4())

    assert respuesta.status_code == 404


def test_reporte_completo(escenario):

    e = escenario

    vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
        "consultar_antecedentes": True,
        "consultar_resultados_ia": True,
    })

    respuesta = generar(e, [
        "resultados_ia",
        "mediciones",
        "antecedentes",
    ])

    assert respuesta.status_code == 201, respuesta.text

    assert respuesta.json()["secciones"] == [
        "antecedentes",
        "mediciones",
        "resultados_ia",
    ]


def test_periodo_invalido(escenario):

    respuesta = generar(
        escenario,
        dias=32,
    )

    assert respuesta.status_code == 422


def test_secciones_duplicadas(escenario):

    respuesta = generar(
        escenario,
        secciones=[
            "mediciones",
            "mediciones",
        ],
    )

    assert respuesta.status_code == 422


def test_revocacion_permiso_seccion(escenario):

    e = escenario

    relacion_id = vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    creado = generar(e)

    assert creado.status_code == 201, creado.text

    reporte_id = creado.json()["id"]

    datos = consentimiento()

    datos["permisos"] = {
        "consultar_reportes": True,
        "consultar_mediciones": False,
        "consultar_antecedentes": False,
        "consultar_resultados_ia": False,
    }

    respuesta = e["cliente"].patch(
        f"/pacientes/medicos/{relacion_id}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert respuesta.status_code == 200, respuesta.text

    respuesta = listar(e)

    assert respuesta.status_code == 200
    assert respuesta.json()["total"] == 0

    assert descargar(e, reporte_id).status_code == 404


def test_revocacion_vinculacion(escenario):

    e = escenario

    relacion_id = vincular(e, {
        "consultar_reportes": True,
        "consultar_mediciones": True,
    })

    creado = generar(e)

    assert creado.status_code == 201, creado.text

    reporte_id = creado.json()["id"]

    respuesta = e["cliente"].post(
        f"/pacientes/medicos/{relacion_id}/revocar",
        headers=cabecera("paciente"),
        json={
            "motivo": "Prueba de revocacion",
        },
    )

    assert respuesta.status_code == 200, respuesta.text

    assert listar(e).status_code == 403
    assert descargar(e, reporte_id).status_code == 403
    assert generar(e).status_code == 403