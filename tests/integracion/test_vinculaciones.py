from uuid import uuid4

import pytest
from sqlalchemy import text

from app.database import vinculaciones as db
from app.database.relaciones import obtener_vinculacion_activa
from app.database.consentimientos import (
    obtener_consentimiento_vigente,
    consentimiento_autoriza,
)



@pytest.fixture
def conexion(conexion_postgresql_pruebas):
    return conexion_postgresql_pruebas

@pytest.fixture
def participantes(conexion):
    token = uuid4().hex
    correo = f"paciente_{token}@example.invalid"

    def usuario(rol, correo):
        return conexion.execute(text("""
            INSERT INTO public.usuarios (
                firebase_uid, correo, nombre,
                apellido, rol, estado
            )
            VALUES (
                :uid, :correo, 'Prueba',
                'Vinculacion', :rol, true
            )
            RETURNING id
        """), {
            "uid": f"prueba_{rol}_{token}",
            "correo": correo,
            "rol": rol,
        }).scalar_one()

    um = usuario(
        "medico",
        f"medico_{token}@example.invalid",
    )

    up = usuario("paciente", correo)

    medico = conexion.execute(text("""
        INSERT INTO public.medicos (
            usuario_id,
            cedula_profesional,
            especialidad,
            institucion_formacion,
            estado_verificacion
        )
        VALUES (
            :usuario, :cedula,
            'Medicina general',
            'NeuroMedX Pruebas',
            'verificado'
        )
        RETURNING id
    """), {
        "usuario": um,
        "cedula": str(uuid4().int)[:30],
    }).scalar_one()

    paciente = conexion.execute(text("""
        INSERT INTO public.pacientes (usuario_id)
        VALUES (:usuario)
        RETURNING id
    """), {
        "usuario": up,
    }).scalar_one()

    return medico, paciente, correo


def permisos(mediciones=False):
    return {
        "consultar_mediciones": mediciones,
        "consultar_antecedentes": False,
        "consultar_reportes": False,
        "consultar_resultados_ia": False,
    }


def test_ciclo_completo(conexion, participantes):
    medico, paciente, correo = participantes

    solicitud = db.crear_solicitud(
        conexion, medico, correo
    )

    relacion = solicitud["id"]

    assert solicitud["estado"] == "pendiente"

    assert obtener_vinculacion_activa(
        conexion, medico, paciente
    ) is None

    with pytest.raises(db.EstadoVinculacionInvalido):
        db.crear_solicitud(
            conexion, medico, correo
        )

    with pytest.raises(db.VinculacionNoDisponible):
        db.aceptar_solicitud(
            conexion, relacion, uuid4(),
            permisos(True), "1.0"
        )

    aceptada = db.aceptar_solicitud(
        conexion, relacion, paciente,
        permisos(True), "1.0"
    )

    assert aceptada["estado"] == "activa"

    vinculacion = obtener_vinculacion_activa(
        conexion, medico, paciente
    )

    assert vinculacion is not None
    assert vinculacion["consultar_mediciones"] is True

    consentimiento = obtener_consentimiento_vigente(
        conexion, relacion, paciente
    )

    assert consentimiento_autoriza(
        consentimiento, "consultar_mediciones"
    )

    db.actualizar_permisos(
        conexion, relacion, paciente,
        permisos(False), "1.0"
    )

    consentimiento = obtener_consentimiento_vigente(
        conexion, relacion, paciente
    )

    assert not consentimiento_autoriza(
        consentimiento, "consultar_mediciones"
    )

    revocada = db.revocar_vinculacion(
        conexion, relacion, paciente,
        "paciente", "Prueba automatizada"
    )

    assert revocada["estado"] == "revocada"

    assert obtener_vinculacion_activa(
        conexion, medico, paciente
    ) is None

    assert obtener_consentimiento_vigente(
        conexion, relacion, paciente
    ) is None


def test_rechazar(conexion, participantes):
    medico, paciente, correo = participantes

    solicitud = db.crear_solicitud(
        conexion, medico, correo
    )

    resultado = db.cerrar_solicitud(
        conexion, solicitud["id"],
        paciente, "paciente"
    )

    assert resultado["estado"] == "rechazada"


def test_cancelar(conexion, participantes):
    medico, paciente, correo = participantes

    solicitud = db.crear_solicitud(
        conexion, medico, correo
    )

    resultado = db.cerrar_solicitud(
        conexion, solicitud["id"],
        medico, "medico"
    )

    assert resultado["estado"] == "expirada"


def test_paciente_inexistente(conexion, participantes):
    medico, _, _ = participantes

    with pytest.raises(db.VinculacionNoDisponible):
        db.crear_solicitud(
            conexion,
            medico,
            "inexistente@example.invalid",
        )


def test_revocacion_medico(conexion, participantes):
    medico, paciente, correo = participantes

    solicitud = db.crear_solicitud(
        conexion, medico, correo
    )

    db.aceptar_solicitud(
        conexion, solicitud["id"], paciente,
        permisos(True), "1.0"
    )

    resultado = db.revocar_vinculacion(
        conexion, solicitud["id"],
        medico, "medico"
    )

    assert resultado["estado"] == "revocada"

    assert obtener_vinculacion_activa(
        conexion, medico, paciente
    ) is None