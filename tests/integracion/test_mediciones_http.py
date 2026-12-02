from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app

import app.auth.dependencies as modulo_auth
import app.auth.pacientes as modulo_pacientes
import app.routers.pacientes as modulo_router
import app.seguridad.middleware as modulo_middleware
import app.seguridad.politicas as modulo_politicas

from app.seguridad.limitador import LimitadorSolicitudes

from app.database.dispositivos import registrar_dispositivo

from test_mediciones import crear_paciente


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]

RUTA = "/pacientes/mediciones"

CABECERAS = {
    "Authorization": "Bearer token_ficticio",
}


class MotorPruebas:

    def __init__(self, conexion):
        self.conexion = conexion

    @contextmanager
    def begin(self):
        with self.conexion.begin_nested():
            yield self.conexion

    @contextmanager
    def connect(self):
        yield self.conexion


@pytest.fixture
def entorno(conexion_postgresql_pruebas, monkeypatch):

    c = conexion_postgresql_pruebas

    usuario_id, paciente_id = crear_paciente(c)
    otro_usuario_id, otro_paciente_id = crear_paciente(c)

    dispositivo = registrar_dispositivo(
        c,
        paciente_id,
        f"NEUROMEDX-{paciente_id}",
        "Pulsera de prueba",
        "ESP32-C3",
    )

    otro_dispositivo = registrar_dispositivo(
        c,
        otro_paciente_id,
        f"NEUROMEDX-{otro_paciente_id}",
        "Pulsera ajena",
        "ESP32-C3",
    )

    usuario = dict(c.execute(text("""
        SELECT * FROM public.usuarios
        WHERE id = :id
    """), {"id": usuario_id}).mappings().one())

    identidad = {
        "uid": usuario["firebase_uid"],
        "email": usuario["correo"],
        "email_verified": True,
    }

    def obtener_perfil(uid):
        resultado = c.execute(text("""
            SELECT * FROM public.pacientes
            WHERE usuario_id = :uid
        """), {"uid": uid}).mappings().one_or_none()

        return dict(resultado) if resultado else None

    motor = MotorPruebas(c)

    monkeypatch.setattr(
        modulo_auth,
        "verificar_token_firebase",
        lambda token: identidad,
    )

    monkeypatch.setattr(
        modulo_auth,
        "engine",
        motor,
    )

    monkeypatch.setattr(
        modulo_router,
        "engine",
        motor,
    )

    monkeypatch.setattr(
        modulo_pacientes,
        "obtener_paciente_por_usuario_id",
        obtener_perfil,
    )

    limitador = LimitadorSolicitudes()

    monkeypatch.setattr(
        modulo_middleware,
        "limitador",
        limitador,
    )

    monkeypatch.setattr(
        modulo_politicas,
        "limitador",
        limitador,
    )

    with TestClient(app) as cliente:
        yield {
            "cliente": cliente,
            "conexion": c,
            "usuario": usuario,
            "paciente_id": paciente_id,
            "otro_paciente_id": otro_paciente_id,
            "dispositivo": dispositivo,
            "otro_dispositivo": otro_dispositivo,
            "identidad": identidad,
        }


def guardar(e, **cambios):

    datos = {
        "tipo": "frecuencia_cardiaca",
        "valor": 75,
        "origen": "manual",
        "fecha_medicion": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    datos.update(cambios)

    return e["cliente"].post(
        RUTA,
        headers=CABECERAS,
        json=datos,
    )


def consultar(e, ruta=RUTA, **parametros):

    return e["cliente"].get(
        ruta,
        headers=CABECERAS,
        params=parametros,
    )


def test_perfil_propio(entorno):

    r = consultar(entorno, "/pacientes/me")

    assert r.status_code == 200, r.text

    assert r.json()["paciente"]["id"] == str(
        entorno["paciente_id"]
    )


def test_dispositivos_propios(entorno):

    r = consultar(entorno, "/pacientes/dispositivos")

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1

    assert r.json()["dispositivos"][0]["id"] == str(
        entorno["dispositivo"]["id"]
    )


@pytest.mark.parametrize("tipo,valor", [
    ("frecuencia_cardiaca", 75),
    ("spo2", 98),
])
@pytest.mark.parametrize("origen", ["manual", "pulsera"])
def test_guardar_medicion_http(entorno, tipo, valor, origen):

    datos = {
        "tipo": tipo,
        "valor": valor,
        "origen": origen,
    }

    if origen == "pulsera":
        datos["dispositivo_id"] = str(
            entorno["dispositivo"]["id"]
        )

    r = guardar(entorno, **datos)

    assert r.status_code == 201, r.text

    cuerpo = r.json()

    assert cuerpo["valor"] == valor
    assert cuerpo["tipo_medicion"] == tipo

    assert cuerpo["paciente_id"] == str(
        entorno["paciente_id"]
    )

    assert r.headers.get("cache-control") == "no-store"

    almacenada = entorno["conexion"].execute(text("""
        SELECT valor
        FROM public.mediciones
        WHERE id = :id
    """), {"id": cuerpo["id"]}).scalar_one()

    assert float(almacenada) == valor


def test_historial_http(entorno):

    assert guardar(entorno).status_code == 201

    assert guardar(
        entorno, tipo="spo2", valor=98
    ).status_code == 201

    r = consultar(entorno)

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 2


def test_ultimas_mediciones_http(entorno):

    assert guardar(entorno).status_code == 201

    assert guardar(
        entorno, tipo="spo2", valor=98
    ).status_code == 201

    r = consultar(entorno, RUTA + "/ultima")

    assert r.status_code == 200, r.text

    assert r.json()["frecuencia_cardiaca"]["valor"] == 75
    assert r.json()["spo2"]["valor"] == 98


def test_filtro_tipo_http(entorno):

    assert guardar(entorno).status_code == 201

    assert guardar(
        entorno, tipo="spo2", valor=98
    ).status_code == 201

    r = consultar(entorno, tipo="spo2")

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1

    assert r.json()["mediciones"][0]["tipo_medicion"] == "spo2"


def test_paginacion_http(entorno):

    for valor in range(70, 75):
        assert guardar(
            entorno, valor=valor
        ).status_code == 201

    r = consultar(
        entorno, pagina=2, por_pagina=2
    )

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 5
    assert r.json()["total_paginas"] == 3
    assert len(r.json()["mediciones"]) == 2


def test_dispositivo_ajeno_http(entorno):

    r = guardar(
        entorno,
        origen="pulsera",
        dispositivo_id=str(
            entorno["otro_dispositivo"]["id"]
        ),
    )

    assert r.status_code == 403, r.text


def test_paciente_id_manipulado(entorno):

    r = guardar(
        entorno,
        paciente_id=str(
            entorno["otro_paciente_id"]
        ),
    )

    assert r.status_code == 422, r.text


@pytest.mark.parametrize("cambios", [
    {"tipo": "spo2", "valor": 101},
    {"valor": -1},
    {"valor": True},
    {"valor": "75"},
    {"origen": "pulsera"},
    {"tipo": "temperatura"},
])
def test_datos_invalidos_http(entorno, cambios):

    r = guardar(entorno, **cambios)

    assert r.status_code == 422, r.text


def test_fecha_futura_http(entorno):

    fecha = datetime.now(timezone.utc) + timedelta(days=1)

    r = guardar(
        entorno,
        fecha_medicion=fecha.isoformat(),
    )

    assert r.status_code == 422, r.text


def test_paciente_desactivado_http(entorno):

    entorno["conexion"].execute(text("""
        UPDATE public.usuarios
        SET estado = false
        WHERE id = :id
    """), {"id": entorno["usuario"]["id"]})

    r = consultar(entorno)

    assert r.status_code == 403, r.text


def test_historial_vacio_http(entorno):

    r = consultar(entorno)

    assert r.status_code == 200, r.text
    assert r.json()["total"] == 0
    assert r.json()["mediciones"] == []


def test_ultimas_mediciones_vacias_http(entorno):

    r = consultar(entorno, RUTA + "/ultima")

    assert r.status_code == 200, r.text

    assert r.json() == {
        "frecuencia_cardiaca": None,
        "spo2": None,
    }