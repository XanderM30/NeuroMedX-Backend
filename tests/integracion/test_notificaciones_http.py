from uuid import uuid4

import pytest

from sqlalchemy import text

import app.routers.notificaciones as router
import app.routers.mensajes as router_mensajes

from app.database.notificaciones import crear_notificacion

from test_mediciones_http import MotorPruebas

from test_vinculaciones_http import (
    entorno,
    conexion,
    participantes,
    cabecera,
    solicitar,
)

from test_mensajes_http import vincular, enviar


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]

BASE = "/notificaciones"


@pytest.fixture
def escenario(entorno, monkeypatch):

    motor = MotorPruebas(entorno["conexion"])

    monkeypatch.setattr(router, "engine", motor)
    monkeypatch.setattr(router_mensajes, "engine", motor)

    return entorno


def usuario(e, rol):

    if rol == "medico":
        tabla = "medicos"
    elif rol == "paciente":
        tabla = "pacientes"
    else:
        raise ValueError("Rol incorrecto")

    return e["conexion"].execute(
        text(f"""
            SELECT usuario_id
            FROM public.{tabla}
            WHERE id = :id
        """),
        {"id": e[rol]},
    ).scalar_one()


def crear(e, rol="medico"):

    return crear_notificacion(
        e["conexion"],
        usuario(e, rol),
        "mensaje_nuevo",
        "Nuevo mensaje",
        "Notificacion de prueba",
        uuid4(),
    )


def listar(e, rol="medico", **parametros):

    return e["cliente"].get(
        BASE,
        headers=cabecera(rol),
        params=parametros,
    )


def contador(e, rol="medico"):

    r = e["cliente"].get(
        f"{BASE}/no-leidas",
        headers=cabecera(rol),
    )

    assert r.status_code == 200, r.text

    return r.json()["no_leidas"]


def leer(e, identificador, rol="medico"):

    return e["cliente"].post(
        f"{BASE}/{identificador}/leer",
        headers=cabecera(rol),
    )


def leer_todas(e, rol="medico"):

    return e["cliente"].post(
        f"{BASE}/leer-todas",
        headers=cabecera(rol),
    )


def buscar_evento(e, rol, tipo, referencia):

    return e["conexion"].execute(
        text("""
            SELECT *

            FROM public.notificaciones

            WHERE usuario_id = :usuario_id
              AND tipo = :tipo
              AND referencia_id = :referencia
        """),
        {
            "usuario_id": usuario(e, rol),
            "tipo": tipo,
            "referencia": referencia,
        },
    ).mappings().all()


def test_01_sin_autenticacion(escenario):

    cliente = escenario["cliente"]

    assert cliente.get(BASE).status_code == 401

    assert cliente.get(
        f"{BASE}/no-leidas"
    ).status_code == 401

    assert cliente.post(
        f"{BASE}/leer-todas"
    ).status_code == 401

    assert cliente.post(
        f"{BASE}/{uuid4()}/leer"
    ).status_code == 401


def test_02_listado_vacio(escenario):

    for rol in ("medico", "paciente"):

        r = listar(escenario, rol)

        assert r.status_code == 200, r.text

        datos = r.json()

        assert datos["usuario_id"] == str(
            usuario(escenario, rol)
        )

        assert datos["total"] == 0
        assert datos["no_leidas"] == 0
        assert datos["notificaciones"] == []
        assert datos["total_paginas"] == 0


def test_03_listado_propio(escenario):

    propia = crear(escenario, "medico")

    crear(escenario, "paciente")

    r = listar(escenario)

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["total"] == 1

    assert datos["notificaciones"][0]["id"] == str(
        propia["id"]
    )


def test_04_contador_independiente(escenario):

    crear(escenario, "medico")
    crear(escenario, "medico")
    crear(escenario, "paciente")

    assert contador(escenario, "medico") == 2
    assert contador(escenario, "paciente") == 1


def test_05_marcar_leida(escenario):

    fila = crear(escenario)

    r = leer(escenario, fila["id"])

    assert r.status_code == 200, r.text
    assert r.json()["leida"] is True
    assert r.json()["actualizada"] is True

    assert contador(escenario) == 0


def test_06_lectura_idempotente(escenario):

    fila = crear(escenario)

    primero = leer(escenario, fila["id"])
    segundo = leer(escenario, fila["id"])

    assert primero.status_code == 200, primero.text
    assert segundo.status_code == 200, segundo.text

    assert primero.json()["actualizada"] is True
    assert segundo.json()["actualizada"] is False

    assert segundo.json()["leida"] is True


def test_07_notificacion_ajena(escenario):

    fila = crear(escenario, "paciente")

    r = leer(
        escenario,
        fila["id"],
        "medico",
    )

    assert r.status_code == 404, r.text

    assert contador(escenario, "paciente") == 1


def test_08_notificacion_inexistente(escenario):

    r = leer(escenario, uuid4())

    assert r.status_code == 404, r.text


def test_09_marcar_todas_propias(escenario):

    for _ in range(3):
        crear(escenario, "medico")

    crear(escenario, "paciente")

    r = leer_todas(escenario)

    assert r.status_code == 200, r.text
    assert r.json()["actualizadas"] == 3

    assert contador(escenario, "medico") == 0
    assert contador(escenario, "paciente") == 1

    r = leer_todas(escenario)

    assert r.status_code == 200, r.text
    assert r.json()["actualizadas"] == 0


def test_10_filtrar_no_leidas(escenario):

    primera = crear(escenario)

    segunda = crear(escenario)

    r = leer(escenario, primera["id"])

    assert r.status_code == 200, r.text

    r = listar(
        escenario,
        solo_no_leidas=True,
    )

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["total"] == 1
    assert datos["no_leidas"] == 1
    assert datos["solo_no_leidas"] is True

    assert datos["notificaciones"][0]["id"] == str(
        segunda["id"]
    )


def test_11_paginacion(escenario):

    for _ in range(5):
        crear(escenario)

    identificadores = set()

    for pagina, cantidad in [(1, 2), (2, 2), (3, 1)]:

        r = listar(
            escenario,
            pagina=pagina,
            por_pagina=2,
        )

        assert r.status_code == 200, r.text

        datos = r.json()

        assert datos["total"] == 5
        assert datos["total_paginas"] == 3
        assert len(datos["notificaciones"]) == cantidad

        for fila in datos["notificaciones"]:

            assert fila["id"] not in identificadores

            identificadores.add(fila["id"])

    assert len(identificadores) == 5


def test_12_parametros_invalidos(escenario):

    for parametros in (
        {"pagina": 0},
        {"pagina": 10001},
        {"por_pagina": 0},
        {"por_pagina": 101},
        {"solo_no_leidas": "invalido"},
    ):

        r = listar(escenario, **parametros)

        assert r.status_code == 422, r.text


def test_13_privacidad_cache(escenario):

    r = listar(escenario)

    assert r.status_code == 200, r.text

    assert "no-store" in r.headers["Cache-Control"]
    assert "private" in r.headers["Cache-Control"]

    assert (
        r.headers["X-Content-Type-Options"]
        == "nosniff"
    )


def test_14_evento_solicitud(escenario):

    relacion = solicitar(escenario)

    filas = buscar_evento(
        escenario,
        "paciente",
        "solicitud_medico",
        relacion,
    )

    assert len(filas) == 1
    assert filas[0]["leida"] is False

    assert not buscar_evento(
        escenario,
        "medico",
        "solicitud_medico",
        relacion,
    )


def test_15_evento_aceptacion(escenario):

    relacion = vincular(escenario)

    filas = buscar_evento(
        escenario,
        "medico",
        "solicitud_aceptada",
        relacion,
    )

    assert len(filas) == 1

    assert not buscar_evento(
        escenario,
        "paciente",
        "solicitud_aceptada",
        relacion,
    )


def test_16_evento_rechazo(escenario):

    relacion = solicitar(escenario)

    r = escenario["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/rechazar",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    filas = buscar_evento(
        escenario,
        "medico",
        "solicitud_rechazada",
        relacion,
    )

    assert len(filas) == 1


def test_17_evento_revocacion(escenario):

    relacion = vincular(escenario)

    r = escenario["cliente"].post(
        f"/pacientes/medicos/{relacion}/revocar",
        headers=cabecera("paciente"),
        json={"motivo": "Prueba privada"},
    )

    assert r.status_code == 200, r.text

    filas = buscar_evento(
        escenario,
        "medico",
        "consentimiento_revocado",
        relacion,
    )

    assert len(filas) == 1

    assert "Prueba privada" not in filas[0]["mensaje"]


def test_18_evento_mensaje_idempotente(escenario):

    relacion = vincular(escenario)

    for emisor, receptor in (
        ("medico", "paciente"),
        ("paciente", "medico"),
    ):

        identificador = uuid4()

        contenido = "Contenido privado de prueba"

        primero = enviar(
            escenario,
            relacion,
            rol=emisor,
            contenido=contenido,
            identificador=identificador,
        )

        segundo = enviar(
            escenario,
            relacion,
            rol=emisor,
            contenido=contenido,
            identificador=identificador,
        )

        assert primero.status_code == 201, primero.text
        assert segundo.status_code == 200, segundo.text

        filas = buscar_evento(
            escenario,
            receptor,
            "mensaje_nuevo",
            identificador,
        )

        assert len(filas) == 1

        assert contenido not in filas[0]["mensaje"]

        assert not buscar_evento(
            escenario,
            emisor,
            "mensaje_nuevo",
            identificador,
        )