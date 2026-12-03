from uuid import uuid4

import pytest

from app.routers import videollamadas as router_video

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
    solicitar,
    consentimiento,
    MotorPruebas,
)


@pytest.fixture
def escenario(entorno, monkeypatch):

    monkeypatch.setattr(
        router_video,
        "engine",
        MotorPruebas(entorno["conexion"]),
    )

    return entorno


def vincular(e, permiso=True, version="1.2"):

    relacion = solicitar(e)

    datos = consentimiento(False)

    datos["version_consentimiento"] = version

    if version == "1.2":

        datos["permisos"][
            "comunicacion_videollamadas"
        ] = permiso

    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        json=datos,
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    return relacion


def ruta(relacion, llamada=None):

    base = f"/videollamadas/relaciones/{relacion}"

    if llamada is not None:
        base += f"/{llamada}"

    return base


def ruta_senal(relacion, llamada):

    return f"/videollamadas/senalizacion/{relacion}/{llamada}"


def iniciar(e, relacion, rol="medico"):

    r = e["cliente"].post(
        ruta(relacion),
        headers=cabecera(rol),
    )

    assert r.status_code == 201, r.text

    return r.json()["id"]


def accion(e, relacion, llamada, nombre, rol):

    return e["cliente"].post(
        ruta(relacion, llamada) + f"/{nombre}",
        headers=cabecera(rol),
    )


def aceptar(e, relacion, llamada):

    r = accion(
        e, relacion, llamada,
        "aceptar", "paciente",
    )

    assert r.status_code == 200, r.text

    assert r.json()["estado"] == "en_curso"


def enviar(e, relacion, llamada, rol, tipo, contenido):

    return e["cliente"].post(
        ruta_senal(relacion, llamada),
        headers=cabecera(rol),
        json={
            "tipo": tipo,
            "contenido": contenido,
        },
    )


def oferta(e, relacion, llamada, rol="medico"):

    return enviar(
        e, relacion, llamada, rol,
        "oferta", {"sdp": "v=0\r\n"},
    )


def activa(e):

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    aceptar(e, relacion, llamada)

    return relacion, llamada


def test_sin_autenticacion(escenario):

    r = escenario["cliente"].get(
        "/videollamadas/activas"
    )

    assert r.status_code == 401


def test_sin_vinculacion(escenario):

    r = escenario["cliente"].post(
        ruta(uuid4()),
        headers=cabecera("medico"),
    )

    assert r.status_code == 403


@pytest.mark.parametrize(
    "permiso,version",
    [
        (False, "1.2"),
        (False, "1.0"),
    ],
)
def test_consentimiento_denegado(
    escenario, permiso, version,
):

    e = escenario

    relacion = vincular(e, permiso, version)

    r = e["cliente"].post(
        ruta(relacion),
        headers=cabecera("medico"),
    )

    assert r.status_code == 403


def test_iniciar_llamada(escenario):

    e = escenario

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    r = e["cliente"].get(
        ruta(relacion, llamada),
        headers=cabecera("medico"),
    )

    assert r.status_code == 200, r.text

    assert r.json()["estado"] == "pendiente"

    assert r.json()["id"] == llamada

    assert "sala_id" not in r.json()


def test_llamada_duplicada(escenario):

    e = escenario

    relacion = vincular(e)

    iniciar(e, relacion)

    r = e["cliente"].post(
        ruta(relacion),
        headers=cabecera("medico"),
    )

    assert r.status_code == 409


def test_aceptar_llamada(escenario):

    activa(escenario)


def test_iniciador_no_puede_aceptar(escenario):

    e = escenario

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    r = accion(
        e, relacion, llamada,
        "aceptar", "medico",
    )

    assert r.status_code == 409


@pytest.mark.parametrize(
    "nombre,rol",
    [
        ("rechazar", "paciente"),
        ("cancelar", "medico"),
    ],
)
def test_cancelacion(escenario, nombre, rol):

    e = escenario

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    r = accion(
        e, relacion, llamada, nombre, rol,
    )

    assert r.status_code == 200, r.text

    assert r.json()["estado"] == "cancelada"


def test_finalizar(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = accion(
        e, relacion, llamada,
        "finalizar", "paciente",
    )

    assert r.status_code == 200, r.text

    assert r.json()["estado"] == "finalizada"


def test_descubrir_entrante(escenario):

    e = escenario

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    r = e["cliente"].get(
        "/videollamadas/activas",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    coincidencias = [
        item
        for item in r.json()["videollamadas"]
        if item["id"] == llamada
    ]

    assert len(coincidencias) == 1

    assert coincidencias[0]["entrante"] is True


def test_senal_pendiente(escenario):

    e = escenario

    relacion = vincular(e)

    llamada = iniciar(e, relacion)

    assert oferta(
        e, relacion, llamada
    ).status_code == 409


def test_oferta_sdp(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = oferta(e, relacion, llamada)

    assert r.status_code == 201, r.text


def test_oferta_destinatario(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = oferta(
        e, relacion, llamada, "paciente"
    )

    assert r.status_code == 409


def test_respuesta_sin_oferta(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = enviar(
        e, relacion, llamada,
        "paciente", "respuesta",
        {"sdp": "v=0\r\n"},
    )

    assert r.status_code == 409


def test_intercambio_sdp(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = oferta(e, relacion, llamada)

    assert r.status_code == 201, r.text

    r = enviar(
        e, relacion, llamada,
        "paciente", "respuesta",
        {"sdp": "v=0\r\n"},
    )

    assert r.status_code == 201, r.text


def test_candidato_ice(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = enviar(
        e, relacion, llamada,
        "medico", "candidato_ice",
        {
            "candidate": "candidate:1",
            "sdpMid": "0",
            "sdpMLineIndex": 0,
        },
    )

    assert r.status_code == 201, r.text


def test_recepcion_cursor(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = oferta(e, relacion, llamada)

    assert r.status_code == 201, r.text

    url = ruta_senal(relacion, llamada)

    r = e["cliente"].get(
        url,
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    datos = r.json()

    assert len(datos["senales"]) == 1

    assert datos["senales"][0]["tipo"] == "oferta"

    r = e["cliente"].get(
        url,
        params={"despues_de": datos["cursor"]},
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    assert r.json()["senales"] == []

    r = e["cliente"].get(
        url,
        headers=cabecera("medico"),
    )

    assert r.status_code == 200, r.text

    assert r.json()["senales"] == []


def test_senal_finalizada(escenario):

    e = escenario

    relacion, llamada = activa(e)

    r = accion(
        e, relacion, llamada,
        "finalizar", "medico",
    )

    assert r.status_code == 200, r.text

    assert oferta(
        e, relacion, llamada
    ).status_code == 409


def test_retiro_permiso(escenario):

    e = escenario

    relacion, llamada = activa(e)

    datos = consentimiento(False)

    datos.pop("aceptado", None)

    datos["version_consentimiento"] = "1.2"

    datos["permisos"][
        "comunicacion_videollamadas"
    ] = False

    r = e["cliente"].patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    assert oferta(
        e, relacion, llamada
    ).status_code == 403

def test_contactos_sin_autenticacion(escenario):

    r = escenario["cliente"].get(
        "/videollamadas/contactos"
    )

    assert r.status_code == 401


def test_contactos_autorizados(escenario):

    e = escenario

    relacion = vincular(e)

    for rol in ("medico", "paciente"):

        r = e["cliente"].get(
            "/videollamadas/contactos",
            headers=cabecera(rol),
        )

        assert r.status_code == 200, r.text

        datos = r.json()

        assert datos["total"] == len(datos["contactos"])

        contactos = [
            item for item in datos["contactos"]
            if item["relacion_id"] == relacion
        ]

        assert len(contactos) == 1

        assert (
            contactos[0]["participante_id"]
            != datos["usuario_id"]
        )


@pytest.mark.parametrize(
    "permiso,version",
    [
        (False, "1.2"),
        (False, "1.0"),
    ],
)
def test_contactos_no_autorizados(
    escenario, permiso, version,
):

    e = escenario

    relacion = vincular(e, permiso, version)

    r = e["cliente"].get(
        "/videollamadas/contactos",
        headers=cabecera("medico"),
    )

    assert r.status_code == 200, r.text

    assert all(
        item["relacion_id"] != relacion
        for item in r.json()["contactos"]
    )


def test_contactos_permiso_retirado(escenario):

    e = escenario

    relacion = vincular(e)

    datos = consentimiento(False)

    datos.pop("aceptado", None)

    datos["version_consentimiento"] = "1.2"

    datos["permisos"][
        "comunicacion_videollamadas"
    ] = False

    r = e["cliente"].patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    r = e["cliente"].get(
        "/videollamadas/contactos",
        headers=cabecera("medico"),
    )

    assert r.status_code == 200, r.text

    assert all(
        item["relacion_id"] != relacion
        for item in r.json()["contactos"]
    )
