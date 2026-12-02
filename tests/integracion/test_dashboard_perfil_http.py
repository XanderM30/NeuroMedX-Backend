from uuid import uuid4

import pytest
from sqlalchemy import text

from test_monitoreo_medico_http import (
    entorno, guardar, CABECERAS,
)

from test_mediciones import crear_paciente


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


def perfil(e, paciente_id=None):
    paciente_id = paciente_id or e["paciente_id"]

    return e["cliente"].get(
        f"/medicos/pacientes/{paciente_id}",
        headers=CABECERAS,
    )


def dashboard(e):
    return e["cliente"].get(
        "/medicos/dashboard",
        headers=CABECERAS,
    )


def revocar_consentimiento(e):
    e["conexion"].execute(text("""
        UPDATE public.consentimientos
        SET estado = 'revocado',
            fecha_revocacion = statement_timestamp()
        WHERE id = :id
    """), {
        "id": e["escenario"]["consentimiento_id"],
    })


def desactivar_permiso(e):
    e["conexion"].execute(text("""
        UPDATE public.permisos_relacion
        SET consultar_mediciones = false
        WHERE relacion_id = :id
    """), {
        "id": e["escenario"]["relacion_id"],
    })


def test_perfil_vinculado(entorno):
    r = perfil(entorno)
    assert r.status_code == 200, r.text

    d = r.json()

    assert d["paciente"]["paciente_id"] == str(
        entorno["paciente_id"]
    )

    assert d["paciente"]["estado_relacion"] == "activa"
    assert d["consentimiento_vigente"] is True
    assert r.headers.get("cache-control") == "no-store"


def test_permisos_efectivos(entorno):
    r = perfil(entorno)
    assert r.status_code == 200, r.text

    assert r.json()["permisos"] == {
        "consultar_mediciones": True,
        "consultar_antecedentes": False,
        "consultar_reportes": False,
        "consultar_resultados_ia": False,
    }


def test_perfil_no_vinculado(entorno):
    _, paciente = crear_paciente(entorno["conexion"])

    assert perfil(
        entorno, paciente
    ).status_code == 403


def test_perfil_inexistente(entorno):
    assert perfil(
        entorno, uuid4()
    ).status_code == 403


def test_perfil_consentimiento_revocado(entorno):
    revocar_consentimiento(entorno)

    r = perfil(entorno)
    assert r.status_code == 200, r.text

    d = r.json()

    assert d["consentimiento_vigente"] is False
    assert all(v is False for v in d["permisos"].values())


def test_perfil_permiso_desactivado(entorno):
    desactivar_permiso(entorno)

    r = perfil(entorno)
    assert r.status_code == 200, r.text

    assert r.json()["permisos"][
        "consultar_mediciones"
    ] is False


def test_perfil_vinculacion_revocada(entorno):
    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.relaciones_medico_paciente
        SET estado = 'revocada',
            fecha_revocacion = statement_timestamp()
        WHERE id = :id
    """), {
        "id": e["escenario"]["relacion_id"],
    })

    assert perfil(e).status_code == 403


def test_dashboard_basico(entorno):
    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    d = r.json()

    assert d["medico_id"] == str(entorno["medico_id"])

    assert d["estadisticas"] == {
        "pacientes_vinculados": 1,
        "solicitudes_pendientes": 0,
        "pacientes_con_monitoreo": 1,
        "dispositivos_activos": 1,
        "mediciones_ultimos_7_dias": 0,
    }

    assert r.headers.get("cache-control") == "no-store"


def test_dashboard_mediciones(entorno):
    guardar(entorno, valor=75)
    guardar(entorno, tipo="spo2", valor=98)

    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    assert r.json()["estadisticas"][
        "mediciones_ultimos_7_dias"
    ] == 2


def test_dashboard_actividad_diaria(entorno):
    guardar(entorno, valor=75)
    guardar(entorno, tipo="spo2", valor=98)

    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    d = r.json()
    actividad = d["actividad_mediciones"]

    assert len(actividad) == 7
    assert sum(x["total"] for x in actividad) == 2
    assert sum(x["frecuencia_cardiaca"] for x in actividad) == 1
    assert sum(x["spo2"] for x in actividad) == 1

    fechas = [x["fecha"] for x in actividad]

    assert fechas == sorted(fechas)
    assert len(set(fechas)) == 7
    assert d["zona_horaria"] == "America/Mexico_City"


def test_dashboard_mediciones_antiguas(entorno):
    guardar(entorno, minutos=1)
    guardar(entorno, minutos=8 * 1440)

    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    assert r.json()["estadisticas"][
        "mediciones_ultimos_7_dias"
    ] == 1


def test_dashboard_consentimiento_revocado(entorno):
    guardar(entorno)
    revocar_consentimiento(entorno)

    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    d = r.json()["estadisticas"]

    assert d["pacientes_vinculados"] == 1
    assert d["pacientes_con_monitoreo"] == 0
    assert d["dispositivos_activos"] == 0
    assert d["mediciones_ultimos_7_dias"] == 0


def test_dashboard_permiso_desactivado(entorno):
    guardar(entorno)
    desactivar_permiso(entorno)

    r = dashboard(entorno)
    assert r.status_code == 200, r.text

    d = r.json()["estadisticas"]

    assert d["pacientes_con_monitoreo"] == 0
    assert d["mediciones_ultimos_7_dias"] == 0


def test_dashboard_solicitudes_pendientes(entorno):
    e = entorno

    _, paciente = crear_paciente(e["conexion"])

    e["conexion"].execute(text("""
        INSERT INTO public.relaciones_medico_paciente (
            medico_id, paciente_id, estado
        )
        VALUES (
            :medico, :paciente, 'pendiente'
        )
    """), {
        "medico": e["medico_id"],
        "paciente": paciente,
    })

    r = dashboard(e)
    assert r.status_code == 200, r.text

    d = r.json()["estadisticas"]

    assert d["solicitudes_pendientes"] == 1
    assert d["pacientes_vinculados"] == 1


def test_dashboard_dispositivo_inactivo(entorno):
    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.dispositivos
        SET estado = 'inactivo'
        WHERE id = :id
    """), {"id": e["dispositivo"]["id"]})

    r = dashboard(e)
    assert r.status_code == 200, r.text

    assert r.json()["estadisticas"][
        "dispositivos_activos"
    ] == 0


@pytest.mark.parametrize("estado", [
    "pendiente", "rechazado",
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

    assert perfil(e).status_code == 403
    assert dashboard(e).status_code == 403


def test_medico_desactivado(entorno):
    e = entorno

    e["conexion"].execute(text("""
        UPDATE public.usuarios
        SET estado = false
        WHERE id = :id
    """), {"id": e["usuario_id"]})

    assert perfil(e).status_code == 403
    assert dashboard(e).status_code == 403