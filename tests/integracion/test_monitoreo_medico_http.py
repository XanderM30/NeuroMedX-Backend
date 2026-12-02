import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app

import app.auth.dependencies as modulo_auth
import app.auth.medicos as modulo_medicos
import app.routers.medicos as modulo_router
import app.seguridad.middleware as modulo_middleware
import app.seguridad.politicas as modulo_politicas

from app.seguridad.limitador import LimitadorSolicitudes

from app.database.mediciones import registrar_medicion
from app.database.dispositivos import registrar_dispositivo

from test_limpieza_clinica import crear_escenario_clinico
from test_mediciones import crear_paciente
from test_mediciones_http import MotorPruebas


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]

CABECERAS = {
    "Authorization": "Bearer token_ficticio",
}


@pytest.fixture
def entorno(conexion_postgresql_pruebas, monkeypatch):

    c = conexion_postgresql_pruebas

    escenario = crear_escenario_clinico(c)

    medico_id = escenario["medico_id"]
    paciente_id = escenario["paciente_id"]

    medico = dict(c.execute(text("""
        SELECT *
        FROM public.medicos
        WHERE id = :id
    """), {"id": medico_id}).mappings().one())

    usuario = dict(c.execute(text("""
        SELECT *
        FROM public.usuarios
        WHERE id = :id
    """), {"id": medico["usuario_id"]}).mappings().one())

    identidad = {
        "uid": usuario["firebase_uid"],
        "email": usuario["correo"],
        "email_verified": True,
    }

    def obtener_medico(usuario_id):

        fila = c.execute(text("""
            SELECT *
            FROM public.medicos
            WHERE usuario_id = :id
        """), {"id": usuario_id}).mappings().one_or_none()

        return dict(fila) if fila else None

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
        modulo_medicos,
        "obtener_medico_por_usuario_id",
        obtener_medico,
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

    dispositivo = registrar_dispositivo(
        c,
        paciente_id,
        f"NEUROMEDX-{uuid4().hex}",
        "Pulsera de prueba",
        "ESP32-C3",
    )

    with TestClient(app) as cliente:

        yield {
            "cliente": cliente,
            "conexion": c,
            "escenario": escenario,
            "medico_id": medico_id,
            "paciente_id": paciente_id,
            "usuario_id": usuario["id"],
            "dispositivo": dispositivo,
        }


def guardar(e, tipo="frecuencia_cardiaca",
            valor=75, origen="manual", minutos=1):

    return registrar_medicion(
        connection=e["conexion"],
        paciente_id=e["paciente_id"],
        tipo=tipo,
        valor=valor,
        origen=origen,
        fecha_medicion=(
            datetime.now(timezone.utc)
            - timedelta(minutes=minutos)
        ),
        dispositivo_id=(
            e["dispositivo"]["id"]
            if origen == "pulsera"
            else None
        ),
    )


def monitoreo(e, paciente_id=None, **parametros):

    paciente_id = paciente_id or e["paciente_id"]

    return e["cliente"].get(
        f"/medicos/pacientes/{paciente_id}/monitoreo",
        headers=CABECERAS,
        params=parametros,
    )


def auditorias(e):

    return e["conexion"].execute(text("""
        SELECT descripcion
        FROM public.auditoria
        WHERE usuario_id = :usuario_id
          AND accion = 'consulta_clinica'
    """), {
        "usuario_id": e["usuario_id"],
    }).scalars().all()


def test_pacientes_vinculados(entorno):

    e = entorno

    r = e["cliente"].get(
        "/medicos/pacientes",
        headers=CABECERAS,
    )

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["total"] == 1

    assert datos["pacientes"][0]["paciente_id"] == str(
        e["paciente_id"]
    )


def test_monitoreo_autorizado(entorno):

    e = entorno

    guardar(e, valor=75)
    guardar(e, tipo="spo2", valor=98)

    r = monitoreo(e)

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["paciente_id"] == str(e["paciente_id"])
    assert datos["historial"]["total"] == 2

    assert datos["ultimas_mediciones"][
        "frecuencia_cardiaca"
    ]["valor"] == 75

    assert datos["ultimas_mediciones"]["spo2"]["valor"] == 98

    assert r.headers.get("cache-control") == "no-store"


def test_estadisticas_periodo_completo(entorno):

    e = entorno

    guardar(e, valor=60, minutos=3)
    guardar(e, valor=80, minutos=2)
    guardar(e, valor=100, minutos=1)

    r = monitoreo(e, por_pagina=1)

    assert r.status_code == 200, r.text

    datos = r.json()

    assert len(datos["historial"]["mediciones"]) == 1

    resumen = datos["resumen"]["frecuencia_cardiaca"]

    assert resumen["cantidad"] == 3
    assert resumen["promedio"] == 80
    assert resumen["minimo"] == 60
    assert resumen["maximo"] == 100
    assert resumen["ultimo_valor"] == 100


def test_estadisticas_spo2(entorno):

    guardar(entorno, tipo="spo2", valor=96)
    guardar(entorno, tipo="spo2", valor=98)

    r = monitoreo(entorno)

    assert r.status_code == 200, r.text

    resumen = r.json()["resumen"]["spo2"]

    assert resumen["cantidad"] == 2
    assert resumen["promedio"] == 97
    assert resumen["minimo"] == 96
    assert resumen["maximo"] == 98


def test_filtro_tipo(entorno):

    guardar(entorno)
    guardar(entorno, tipo="spo2", valor=98)

    r = monitoreo(entorno, tipo="spo2")

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["historial"]["total"] == 1
    assert datos["resumen"]["spo2"]["cantidad"] == 1
    assert datos["resumen"]["frecuencia_cardiaca"]["cantidad"] == 0


def test_filtro_origen(entorno):

    guardar(entorno, valor=70)
    guardar(entorno, valor=80, origen="pulsera")

    r = monitoreo(entorno, origen="pulsera")

    assert r.status_code == 200, r.text

    resumen = r.json()["resumen"]["frecuencia_cardiaca"]

    assert resumen["cantidad"] == 1
    assert resumen["promedio"] == 80


def test_filtro_periodo(entorno):

    guardar(entorno, valor=60, minutos=2880)
    guardar(entorno, valor=80, minutos=1)

    r = monitoreo(entorno, dias=1)

    assert r.status_code == 200, r.text

    resumen = r.json()["resumen"]["frecuencia_cardiaca"]

    assert resumen["cantidad"] == 1
    assert resumen["promedio"] == 80


def test_dispositivos_monitoreo(entorno):

    guardar(entorno, origen="pulsera")

    r = monitoreo(entorno)

    assert r.status_code == 200, r.text

    dispositivos = r.json()["dispositivos"]

    assert len(dispositivos) == 1

    d = dispositivos[0]

    assert d["estado"] == "activo"
    assert d["ultima_conexion"] is not None
    assert "identificador" not in d


def test_monitoreo_vacio(entorno):

    r = monitoreo(entorno)

    assert r.status_code == 200, r.text

    datos = r.json()

    assert datos["historial"]["total"] == 0

    for tipo in ("frecuencia_cardiaca", "spo2"):

        resumen = datos["resumen"][tipo]

        assert resumen["cantidad"] == 0
        assert resumen["promedio"] is None
        assert resumen["minimo"] is None
        assert resumen["maximo"] is None


def test_paciente_no_vinculado(entorno):

    _, paciente_id = crear_paciente(
        entorno["conexion"]
    )

    r = monitoreo(entorno, paciente_id=paciente_id)

    assert r.status_code == 403, r.text
    assert auditorias(entorno) == []


def test_permiso_desactivado(entorno):

    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.permisos_relacion
        SET consultar_mediciones = false
        WHERE relacion_id = :id
    """), {
        "id": e["escenario"]["relacion_id"],
    })

    r = monitoreo(e)

    assert r.status_code == 403, r.text
    assert auditorias(e) == []


def test_consentimiento_revocado(entorno):

    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.consentimientos
        SET estado = 'revocado',
            fecha_revocacion = statement_timestamp()
        WHERE id = :id
    """), {
        "id": e["escenario"]["consentimiento_id"],
    })

    r = monitoreo(e)

    assert r.status_code == 403, r.text
    assert auditorias(e) == []


def test_vinculacion_revocada(entorno):

    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.relaciones_medico_paciente
        SET estado = 'revocada',
            fecha_revocacion = statement_timestamp()
        WHERE id = :id
    """), {
        "id": e["escenario"]["relacion_id"],
    })

    r = monitoreo(e)

    assert r.status_code == 403, r.text
    assert auditorias(e) == []

    listado = e["cliente"].get(
        "/medicos/pacientes",
        headers=CABECERAS,
    )

    assert listado.status_code == 200
    assert listado.json()["total"] == 0


@pytest.mark.parametrize("estado", [
    "pendiente",
    "rechazado",
])
def test_medico_no_verificado(entorno, estado):

    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.medicos
        SET estado_verificacion = CAST(:estado AS varchar)
        WHERE id = :id
    """), {
        "estado": estado,
        "id": e["medico_id"],
    })

    r = monitoreo(e)

    assert r.status_code == 403, r.text
    assert auditorias(e) == []


def test_medico_desactivado(entorno):

    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.usuarios
        SET estado = false
        WHERE id = :id
    """), {"id": e["usuario_id"]})

    r = monitoreo(e)

    assert r.status_code == 403, r.text
    assert auditorias(e) == []


def test_auditoria_acceso_clinico(entorno):

    e = entorno

    assert auditorias(e) == []

    r = monitoreo(e)

    assert r.status_code == 200, r.text

    registros = auditorias(e)

    assert len(registros) == 1

    datos = json.loads(registros[0])

    assert datos["medico_id"] == str(e["medico_id"])
    assert datos["paciente_id"] == str(e["paciente_id"])
    assert datos["permiso"] == "consultar_mediciones"

    assert datos["consentimiento_id"] == str(
        e["escenario"]["consentimiento_id"]
    )

    assert "token" not in datos
    assert "valor" not in datos
    assert "correo" not in datos


@pytest.mark.parametrize("parametros", [
    {"dias": 0},
    {"dias": 32},
    {"pagina": 0},
    {"por_pagina": 101},
    {"tipo": "temperatura"},
])
def test_parametros_invalidos(entorno, parametros):

    r = monitoreo(entorno, **parametros)

    assert r.status_code == 422, r.text
    assert auditorias(entorno) == []