from uuid import uuid4

import pytest

from sqlalchemy import text

import app.routers.mensajes as router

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

BASE = "/mensajes/conversaciones"


@pytest.fixture
def escenario(entorno, monkeypatch):

    monkeypatch.setattr(
        router,
        "engine",
        MotorPruebas(entorno["conexion"]),
    )

    return entorno


def vincular(e, version="1.1", permiso=True):

    relacion = solicitar(e)

    datos = consentimiento(False)

    datos["version_consentimiento"] = version

    if version == "1.1":
        datos["permisos"]["comunicacion_mensajes"] = permiso

    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    return relacion


def enviar(
    e,
    relacion,
    rol="medico",
    contenido="Mensaje de prueba",
    identificador=None,
):

    return e["cliente"].post(
        f"{BASE}/{relacion}",
        headers=cabecera(rol),
        json={
            "id": str(identificador or uuid4()),
            "contenido": contenido,
        },
    )


def historial(
    e,
    relacion,
    rol="medico",
    **parametros,
):

    return e["cliente"].get(
        f"{BASE}/{relacion}",
        headers=cabecera(rol),
        params=parametros,
    )


def lectura(e, relacion, rol, mensajes):

    return e["cliente"].post(
        f"{BASE}/{relacion}/lectura",
        headers=cabecera(rol),
        json={"mensajes": mensajes},
    )


def test_01_sin_autenticacion(escenario):

    r = escenario["cliente"].get(BASE)

    assert r.status_code == 401, r.text


def test_02_sin_vinculacion(escenario):

    relacion = str(uuid4())

    r = historial(escenario, relacion)

    assert r.status_code == 403, r.text

    r = enviar(escenario, relacion)

    assert r.status_code == 403, r.text


def test_03_consentimiento_anterior(escenario):

    relacion = vincular(
        escenario,
        version="1.0",
    )

    r = enviar(escenario, relacion)

    assert r.status_code == 403, r.text


def test_04_sin_permiso(escenario):

    relacion = vincular(
        escenario,
        permiso=False,
    )

    r = enviar(escenario, relacion)

    assert r.status_code == 403, r.text


def test_05_listar_conversaciones(escenario):

    relacion = vincular(escenario)

    for rol in ("medico", "paciente"):

        r = escenario["cliente"].get(
            BASE,
            headers=cabecera(rol),
        )

        assert r.status_code == 200, r.text

        datos = r.json()

        assert datos["total"] == 1

        fila = datos["conversaciones"][0]

        assert fila["relacion_id"] == relacion
        assert fila["no_leidos"] == 0
        assert fila["ultima_actividad"] is None

        assert "no-store" in r.headers["Cache-Control"]


def test_06_envio_medico(escenario):

    relacion = vincular(escenario)

    r = enviar(
        escenario,
        relacion,
        contenido="Hola, paciente.",
    )

    assert r.status_code == 201, r.text

    datos = r.json()

    assert datos["creado"] is True
    assert datos["mensaje"]["contenido"] == "Hola, paciente."
    assert datos["mensaje"]["estado"] == "enviado"
    assert datos["mensaje"]["fecha_lectura"] is None

    usuario_id = escenario["conexion"].execute(
        text("""
            SELECT usuario_id
            FROM public.medicos
            WHERE id = :id
        """),
        {"id": escenario["medico"]},
    ).scalar_one()

    assert datos["mensaje"]["remitente_id"] == str(usuario_id)


def test_07_respuesta_paciente(escenario):

    relacion = vincular(escenario)

    r = enviar(
        escenario,
        relacion,
        rol="paciente",
        contenido="Hola, doctor.",
    )

    assert r.status_code == 201, r.text

    mensaje = r.json()["mensaje"]

    assert mensaje["contenido"] == "Hola, doctor."

    usuario_id = escenario["conexion"].execute(
        text("""
            SELECT usuario_id
            FROM public.pacientes
            WHERE id = :id
        """),
        {"id": escenario["paciente"]},
    ).scalar_one()

    assert mensaje["remitente_id"] == str(usuario_id)


def test_08_idempotencia(escenario):

    relacion = vincular(escenario)

    identificador = uuid4()

    primero = enviar(
        escenario,
        relacion,
        identificador=identificador,
    )

    segundo = enviar(
        escenario,
        relacion,
        identificador=identificador,
    )

    assert primero.status_code == 201, primero.text
    assert segundo.status_code == 200, segundo.text

    assert segundo.json()["creado"] is False

    assert (
        primero.json()["mensaje"]
        == segundo.json()["mensaje"]
    )

    r = historial(escenario, relacion)

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1


def test_09_conflicto_uuid(escenario):

    relacion = vincular(escenario)

    identificador = uuid4()

    r = enviar(
        escenario,
        relacion,
        contenido="Original",
        identificador=identificador,
    )

    assert r.status_code == 201, r.text

    r = enviar(
        escenario,
        relacion,
        contenido="Diferente",
        identificador=identificador,
    )

    assert r.status_code == 409, r.text

    r = historial(escenario, relacion)

    assert r.status_code == 200, r.text
    assert r.json()["mensajes"][0]["contenido"] == "Original"


def test_10_historial_bidireccional(escenario):

    relacion = vincular(escenario)

    for rol in ("medico", "paciente"):

        r = enviar(
            escenario,
            relacion,
            rol=rol,
            contenido=rol,
        )

        assert r.status_code == 201, r.text

    for rol in ("medico", "paciente"):

        r = historial(
            escenario,
            relacion,
            rol=rol,
        )

        assert r.status_code == 200, r.text

        datos = r.json()

        assert datos["total"] == 2

        assert {
            m["contenido"]
            for m in datos["mensajes"]
        } == {"medico", "paciente"}

        assert "no-store" in r.headers["Cache-Control"]


def test_11_paginacion(escenario):

    relacion = vincular(escenario)

    for numero in range(3):

        r = enviar(
            escenario,
            relacion,
            contenido=f"Mensaje {numero}",
        )

        assert r.status_code == 201, r.text

    primero = historial(
        escenario,
        relacion,
        pagina=1,
        por_pagina=2,
    )

    segundo = historial(
        escenario,
        relacion,
        pagina=2,
        por_pagina=2,
    )

    assert primero.status_code == 200, primero.text
    assert segundo.status_code == 200, segundo.text

    a = primero.json()
    b = segundo.json()

    assert a["total"] == b["total"] == 3
    assert a["total_paginas"] == 2

    assert len(a["mensajes"]) == 2
    assert len(b["mensajes"]) == 1

    assert not (
        {m["id"] for m in a["mensajes"]}
        & {m["id"] for m in b["mensajes"]}
    )


def test_12_no_leidos(escenario):

    relacion = vincular(escenario)

    for _ in range(2):

        r = enviar(
            escenario,
            relacion,
            rol="medico",
        )

        assert r.status_code == 201, r.text

    medico = historial(
        escenario,
        relacion,
        rol="medico",
    )

    paciente = historial(
        escenario,
        relacion,
        rol="paciente",
    )

    assert medico.status_code == 200, medico.text
    assert paciente.status_code == 200, paciente.text

    assert medico.json()["no_leidos"] == 0
    assert paciente.json()["no_leidos"] == 2


def test_13_confirmar_lectura(escenario):

    relacion = vincular(escenario)

    r = enviar(escenario, relacion)

    assert r.status_code == 201, r.text

    mensaje = r.json()["mensaje"]["id"]

    r = lectura(
        escenario,
        relacion,
        "paciente",
        [mensaje],
    )

    assert r.status_code == 200, r.text
    assert r.json()["actualizados"] == 1

    r = historial(
        escenario,
        relacion,
        rol="paciente",
    )

    assert r.status_code == 200, r.text
    assert r.json()["no_leidos"] == 0

    fila = r.json()["mensajes"][0]

    assert fila["estado"] == "leido"
    assert fila["fecha_lectura"] is not None

    r = lectura(
        escenario,
        relacion,
        "paciente",
        [mensaje],
    )

    assert r.status_code == 200, r.text
    assert r.json()["actualizados"] == 0


def test_14_lectura_mensaje_propio(escenario):

    relacion = vincular(escenario)

    r = enviar(escenario, relacion)

    assert r.status_code == 201, r.text

    mensaje = r.json()["mensaje"]["id"]

    r = lectura(
        escenario,
        relacion,
        "medico",
        [mensaje, str(uuid4())],
    )

    assert r.status_code == 200, r.text
    assert r.json()["actualizados"] == 0

    r = historial(escenario, relacion)

    assert r.status_code == 200, r.text
    assert r.json()["mensajes"][0]["estado"] == "enviado"


def test_15_mensaje_vacio(escenario):

    relacion = vincular(escenario)

    r = enviar(
        escenario,
        relacion,
        contenido="   ",
    )

    assert r.status_code == 422, r.text


def test_16_mensaje_excesivo(escenario):

    relacion = vincular(escenario)

    r = enviar(
        escenario,
        relacion,
        contenido="a" * 4001,
    )

    assert r.status_code == 422, r.text


def test_17_retirar_permiso(escenario):

    relacion = vincular(escenario)

    r = enviar(escenario, relacion)

    assert r.status_code == 201, r.text

    datos = consentimiento(False)

    datos["version_consentimiento"] = "1.1"
    datos["permisos"]["comunicacion_mensajes"] = False

    r = escenario["cliente"].patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    for rol in ("medico", "paciente"):

        r = historial(
            escenario,
            relacion,
            rol=rol,
        )

        assert r.status_code == 403, r.text

        r = enviar(
            escenario,
            relacion,
            rol=rol,
        )

        assert r.status_code == 403, r.text


def test_18_revocar_vinculacion(escenario):

    relacion = vincular(escenario)

    r = enviar(escenario, relacion)

    assert r.status_code == 201, r.text

    mensaje = r.json()["mensaje"]["id"]

    r = escenario["cliente"].post(
        f"/pacientes/medicos/{relacion}/revocar",
        headers=cabecera("paciente"),
        json={"motivo": "Prueba de mensajeria"},
    )

    assert r.status_code == 200, r.text

    for rol in ("medico", "paciente"):

        r = historial(
            escenario,
            relacion,
            rol=rol,
        )

        assert r.status_code == 403, r.text

        r = enviar(
            escenario,
            relacion,
            rol=rol,
        )

        assert r.status_code == 403, r.text

        r = lectura(
            escenario,
            relacion,
            rol,
            [mensaje],
        )

        assert r.status_code == 403, r.text


def test_19_auditoria(escenario):

    relacion = vincular(escenario)

    contenido = "Contenido privado de prueba"

    r = enviar(
        escenario,
        relacion,
        contenido=contenido,
    )

    assert r.status_code == 201, r.text

    mensaje = r.json()["mensaje"]["id"]

    r = lectura(
        escenario,
        relacion,
        "paciente",
        [mensaje],
    )

    assert r.status_code == 200, r.text

    filas = escenario["conexion"].execute(
        text("""
            SELECT accion, descripcion

            FROM public.auditoria

            WHERE accion IN (
                'enviar_mensaje',
                'leer_mensajes'
            )

            AND descripcion::jsonb
                ->> 'relacion_id' = :id
        """),
        {"id": relacion},
    ).mappings().all()

    assert len(filas) == 2

    assert {
        fila["accion"]
        for fila in filas
    } == {"enviar_mensaje", "leer_mensajes"}

    for fila in filas:

        assert contenido not in str(
            fila["descripcion"]
        )