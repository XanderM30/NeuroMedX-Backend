from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.database import vinculaciones as db

import app.auth.dependencies as auth
import app.auth.medicos as auth_medicos
import app.auth.pacientes as auth_pacientes
import app.routers.vinculaciones as router
import app.seguridad.middleware as middleware
import app.seguridad.politicas as politicas

from app.seguridad.limitador import LimitadorSolicitudes

from test_mediciones_http import MotorPruebas
from test_vinculaciones import conexion, participantes


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


@pytest.fixture
def entorno(conexion, participantes, monkeypatch):
    c = conexion
    medico, paciente, correo = participantes

    identidades = {}

    for rol, identificador in (
        ("medico", medico),
        ("paciente", paciente),
    ):
        tabla = "medicos" if rol == "medico" else "pacientes"

        usuario = c.execute(text(f"""
            SELECT u.*
            FROM public.usuarios u
            JOIN public.{tabla} p
                ON p.usuario_id = u.id
            WHERE p.id = :id
        """), {
            "id": identificador,
        }).mappings().one()

        identidades[rol] = {
            "uid": usuario["firebase_uid"],
            "email": usuario["correo"],
            "email_verified": True,
        }

    def obtener_perfil(tabla, usuario_id):
        fila = c.execute(text(f"""
            SELECT *
            FROM public.{tabla}
            WHERE usuario_id = :id
        """), {
            "id": usuario_id,
        }).mappings().one_or_none()

        return dict(fila) if fila else None

    motor = MotorPruebas(c)

    monkeypatch.setattr(
        auth, "engine", motor
    )

    monkeypatch.setattr(
        router, "engine", motor
    )

    monkeypatch.setattr(
        auth,
        "verificar_token_firebase",
        lambda token: identidades[token],
    )

    monkeypatch.setattr(
        auth_medicos,
        "obtener_medico_por_usuario_id",
        lambda uid: obtener_perfil("medicos", uid),
    )

    monkeypatch.setattr(
        auth_pacientes,
        "obtener_paciente_por_usuario_id",
        lambda uid: obtener_perfil("pacientes", uid),
    )

    limitador = LimitadorSolicitudes()

    for modulo in (middleware, politicas, router):
        monkeypatch.setattr(
            modulo, "limitador", limitador
        )

    with TestClient(app) as cliente:
        yield {
            "cliente": cliente,
            "conexion": c,
            "medico": medico,
            "paciente": paciente,
            "correo": correo,
        }


def cabecera(rol):
    return {
        "Authorization": f"Bearer {rol}",
    }


def consentimiento(mediciones=True):
    return {
        "consentimiento_aceptado": True,
        "version_consentimiento": "1.0",
        "permisos": {
            "consultar_mediciones": mediciones,
            "consultar_antecedentes": False,
            "consultar_reportes": False,
            "consultar_resultados_ia": False,
        },
    }


def solicitar(e):
    r = e["cliente"].post(
        "/medicos/solicitudes",
        headers=cabecera("medico"),
        json={"correo_paciente": e["correo"]},
    )

    assert r.status_code == 201, r.text

    return r.json()["id"]


def aceptar(e, relacion):
    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=consentimiento(),
    )

    assert r.status_code == 200, r.text

    return r.json()


def test_flujo_http_completo(entorno):
    e = entorno
    cliente = e["cliente"]

    relacion = solicitar(e)

    for rol in ("medico", "paciente"):
        prefijo = (
            "medicos" if rol == "medico"
            else "pacientes"
        )

        r = cliente.get(
            f"/{prefijo}/solicitudes",
            headers=cabecera(rol),
        )

        assert r.status_code == 200, r.text
        assert r.json()["total"] == 1
        assert r.json()["relaciones"][0]["id"] == relacion

    assert aceptar(e, relacion)["estado"] == "activa"

    r = cliente.get(
        "/pacientes/medicos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    fila = r.json()["relaciones"][0]

    assert fila["id"] == relacion
    assert fila["consentimiento_vigente"] is True
    assert fila["permisos"]["consultar_mediciones"] is True

    r = cliente.patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=consentimiento(False),
    )

    assert r.status_code == 200, r.text

    r = cliente.get(
        "/pacientes/medicos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    assert (
        r.json()["relaciones"][0]["permisos"]
        ["consultar_mediciones"] is False
    )

    r = cliente.post(
        f"/pacientes/medicos/{relacion}/revocar",
        headers=cabecera("paciente"),
        json={"motivo": "Prueba automatizada"},
    )

    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "revocada"

    r = cliente.get(
        "/pacientes/medicos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_rechazar_http(entorno):
    relacion = solicitar(entorno)

    r = entorno["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/rechazar",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "rechazada"


def test_cancelar_http(entorno):
    relacion = solicitar(entorno)

    r = entorno["cliente"].post(
        f"/medicos/solicitudes/{relacion}/cancelar",
        headers=cabecera("medico"),
    )

    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "expirada"


def test_revocar_medico_http(entorno):
    relacion = solicitar(entorno)

    aceptar(entorno, relacion)

    paciente = entorno["paciente"]

    r = entorno["cliente"].post(
        f"/medicos/pacientes/{paciente}/revocar",
        headers=cabecera("medico"),
        json={},
    )

    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "revocada"


def test_solicitud_duplicada(entorno):
    solicitar(entorno)

    r = entorno["cliente"].post(
        "/medicos/solicitudes",
        headers=cabecera("medico"),
        json={"correo_paciente": entorno["correo"]},
    )

    assert r.status_code == 409, r.text


def test_rol_incorrecto(entorno):
    r = entorno["cliente"].post(
        "/medicos/solicitudes",
        headers=cabecera("paciente"),
        json={"correo_paciente": entorno["correo"]},
    )

    assert r.status_code == 403, r.text


def test_relacion_inexistente(entorno):
    r = entorno["cliente"].post(
        f"/pacientes/solicitudes/{uuid4()}/aceptar",
        headers=cabecera("paciente"),
        json=consentimiento(),
    )

    assert r.status_code == 404, r.text


def test_consentimiento_obligatorio(entorno):
    relacion = solicitar(entorno)

    datos = consentimiento()
    datos["consentimiento_aceptado"] = False

    r = entorno["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 422, r.text


def test_sin_autenticacion(entorno):
    cliente = entorno["cliente"]

    for ruta in (
        "/medicos/solicitudes",
        "/pacientes/solicitudes",
        "/pacientes/medicos",
    ):
        r = cliente.get(ruta)

        assert r.status_code == 401, r.text


def test_auditoria(entorno):
    relacion = solicitar(entorno)

    aceptar(entorno, relacion)

    total = entorno["conexion"].execute(text("""
        SELECT count(*)
        FROM public.auditoria
        WHERE accion IN (
            'solicitud_vinculacion',
            'aceptar_vinculacion'
        )
        AND descripcion::jsonb ->> 'relacion_id' = :id
    """), {
        "id": relacion,
    }).scalar_one()

    assert total == 2


@pytest.mark.parametrize(
    "version,mensajes,video",
    [
        ("1.0", False, False),
        ("1.1", True, False),
        ("1.2", True, True),
        ("1.2", False, False),
    ],
)
def test_permisos_comunicacion_listado(
    entorno, version, mensajes, video
):
    e = entorno
    relacion = solicitar(e)

    datos = consentimiento()
    datos["version_consentimiento"] = version
    datos["permisos"]["comunicacion_mensajes"] = mensajes
    datos["permisos"]["comunicacion_videollamadas"] = video

    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    r = e["cliente"].get(
        "/pacientes/medicos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    fila = r.json()["relaciones"][0]

    assert fila["id"] == relacion
    assert fila["consentimiento_vigente"] is True
    assert fila["version_consentimiento"] == version
    assert fila["permisos"] == datos["permisos"]


def test_actualizar_permisos_comunicacion(entorno):
    e = entorno
    relacion = solicitar(e)

    datos = consentimiento()
    datos["version_consentimiento"] = "1.2"
    datos["permisos"]["comunicacion_mensajes"] = True
    datos["permisos"]["comunicacion_videollamadas"] = True

    r = e["cliente"].post(
        f"/pacientes/solicitudes/{relacion}/aceptar",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    datos["permisos"]["comunicacion_videollamadas"] = False

    r = e["cliente"].patch(
        f"/pacientes/medicos/{relacion}/permisos",
        headers=cabecera("paciente"),
        json=datos,
    )

    assert r.status_code == 200, r.text

    r = e["cliente"].get(
        "/pacientes/medicos",
        headers=cabecera("paciente"),
    )

    assert r.status_code == 200, r.text

    fila = r.json()["relaciones"][0]

    assert fila["version_consentimiento"] == "1.2"
    assert fila["consentimiento_vigente"] is True
    assert fila["permisos"] == datos["permisos"]
