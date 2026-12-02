import os
from uuid import uuid4

import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from app.database.relaciones import (
    obtener_vinculacion_activa,
)


pytestmark = pytest.mark.skipif(
    os.getenv("NEUROMEDX_PRUEBAS_POSTGRESQL") != "1",
    reason="Pruebas PostgreSQL no habilitadas",
)


@pytest.fixture
def entorno_relacion():

    password = os.environ["NEUROMEDX_TEST_DB_PASSWORD"]

    motor = create_engine(
        URL.create(
            drivername="postgresql+psycopg",
            username="neuromedx_test",
            password=password,
            host="127.0.0.1",
            port=5432,
            database="neuromedx_connect_test",
        ),
        poolclass=NullPool,
    )

    try:
        with motor.connect() as conexion:

            transaccion = conexion.begin()

            try:
                identidad = conexion.execute(
                    text("""
                        SELECT
                            current_database(),
                            current_user,
                            inet_server_port()
                    """)
                ).one()

                assert identidad[0] == "neuromedx_connect_test"
                assert identidad[1] == "neuromedx_test"
                assert identidad[2] == 5432

                def crear_usuario(rol):

                    identificador = uuid4().hex

                    return conexion.execute(
                        text("""
                            INSERT INTO public.usuarios (
                                firebase_uid,
                                correo,
                                nombre,
                                apellido,
                                rol,
                                estado
                            )
                            VALUES (
                                :uid,
                                :correo,
                                'Usuario',
                                'Prueba',
                                :rol,
                                true
                            )
                            RETURNING id
                        """),
                        {
                            "uid": identificador,
                            "correo": (
                                identificador + "@example.invalid"
                            ),
                            "rol": rol,
                        },
                    ).scalar_one()

                medico_usuario = crear_usuario("medico")
                paciente_usuario = crear_usuario("paciente")

                def crear_medico(usuario_id):

                    cedula = str(uuid4().int)[:28]

                    return conexion.execute(
                        text("""
                            INSERT INTO public.medicos (
                                usuario_id,
                                cedula_profesional,
                                especialidad,
                                institucion_formacion,
                                estado_verificacion
                            )
                            VALUES (
                                :usuario,
                                :cedula,
                                'Medicina general',
                                'Institucion ficticia',
                                'verificado'
                            )
                            RETURNING id
                        """),
                        {
                            "usuario": usuario_id,
                            "cedula": cedula,
                        },
                    ).scalar_one()

                medico_id = crear_medico(medico_usuario)

                otro_medico_id = crear_medico(
                    crear_usuario("medico")
                )

                paciente_id = conexion.execute(
                    text("""
                        INSERT INTO public.pacientes (
                            usuario_id
                        )
                        VALUES (:usuario)
                        RETURNING id
                    """),
                    {"usuario": paciente_usuario},
                ).scalar_one()

                relacion_id = conexion.execute(
                    text("""
                        INSERT INTO public.relaciones_medico_paciente (
                            medico_id,
                            paciente_id,
                            estado,
                            fecha_solicitud,
                            fecha_respuesta
                        )
                        VALUES (
                            :medico,
                            :paciente,
                            'activa',
                            now(),
                            now()
                        )
                        RETURNING id
                    """),
                    {
                        "medico": medico_id,
                        "paciente": paciente_id,
                    },
                ).scalar_one()

                yield {
                    "conexion": conexion,
                    "medico_id": medico_id,
                    "otro_medico_id": otro_medico_id,
                    "paciente_id": paciente_id,
                    "medico_usuario": medico_usuario,
                    "paciente_usuario": paciente_usuario,
                    "relacion_id": relacion_id,
                }

            finally:
                if transaccion.is_active:
                    transaccion.rollback()

    finally:
        motor.dispose()


def consultar(entorno):

    return obtener_vinculacion_activa(
        entorno["conexion"],
        entorno["medico_id"],
        entorno["paciente_id"],
    )


def test_vinculacion_activa(entorno_relacion):

    resultado = consultar(entorno_relacion)

    assert resultado is not None
    assert resultado["estado"] == "activa"
    assert resultado["relacion_id"] == (
        entorno_relacion["relacion_id"]
    )


@pytest.mark.parametrize(
    "estado",
    [
        "pendiente",
        "rechazada",
        "revocada",
        "expirada",
    ],
)
def test_vinculacion_no_activa(
    entorno_relacion,
    estado,
):

    entorno_relacion["conexion"].execute(
        text("""
            UPDATE public.relaciones_medico_paciente
            SET
                estado = CAST(:estado AS varchar),
                fecha_respuesta = CASE
                    WHEN CAST(:estado AS varchar) = 'pendiente'
                    THEN NULL
                    ELSE now()
                END,
                fecha_revocacion = CASE
                    WHEN CAST(:estado AS varchar) = 'revocada'
                    THEN now()
                    ELSE NULL
                END
            WHERE id = :id
        """),
        {
            "estado": estado,
            "id": entorno_relacion["relacion_id"],
        },
    )

    assert consultar(entorno_relacion) is None


@pytest.mark.parametrize(
    "estado",
    ["pendiente", "rechazado"],
)
def test_medico_no_verificado(
    entorno_relacion,
    estado,
):

    entorno_relacion["conexion"].execute(
        text("""
            UPDATE public.medicos
            SET estado_verificacion = :estado
            WHERE id = :id
        """),
        {
            "estado": estado,
            "id": entorno_relacion["medico_id"],
        },
    )

    assert consultar(entorno_relacion) is None


@pytest.mark.parametrize(
    "cuenta",
    ["medico_usuario", "paciente_usuario"],
)
def test_cuenta_desactivada(
    entorno_relacion,
    cuenta,
):

    entorno_relacion["conexion"].execute(
        text("""
            UPDATE public.usuarios
            SET estado = false
            WHERE id = :id
        """),
        {"id": entorno_relacion[cuenta]},
    )

    assert consultar(entorno_relacion) is None


def test_paciente_inexistente(entorno_relacion):

    resultado = obtener_vinculacion_activa(
        entorno_relacion["conexion"],
        entorno_relacion["medico_id"],
        uuid4(),
    )

    assert resultado is None


def test_medico_diferente(entorno_relacion):

    resultado = obtener_vinculacion_activa(
        entorno_relacion["conexion"],
        entorno_relacion["otro_medico_id"],
        entorno_relacion["paciente_id"],
    )

    assert resultado is None


def test_permisos_inexistentes(entorno_relacion):

    resultado = consultar(entorno_relacion)

    assert resultado is not None
    assert resultado["consultar_mediciones"] is False
    assert resultado["consultar_antecedentes"] is False
    assert resultado["consultar_reportes"] is False
    assert resultado["consultar_resultados_ia"] is False


def test_permisos_concedidos(entorno_relacion):

    entorno_relacion["conexion"].execute(
        text("""
            INSERT INTO public.permisos_relacion (
                relacion_id,
                consultar_mediciones,
                consultar_antecedentes,
                consultar_reportes,
                consultar_resultados_ia
            )
            VALUES (
                :relacion,
                true,
                false,
                true,
                false
            )
        """),
        {"relacion": entorno_relacion["relacion_id"]},
    )

    resultado = consultar(entorno_relacion)

    assert resultado is not None
    assert resultado["consultar_mediciones"] is True
    assert resultado["consultar_antecedentes"] is False
    assert resultado["consultar_reportes"] is True
    assert resultado["consultar_resultados_ia"] is False


def test_vinculacion_futura(entorno_relacion):

    entorno_relacion["conexion"].execute(
        text("""
            UPDATE public.relaciones_medico_paciente
            SET fecha_respuesta = now() + interval '1 day'
            WHERE id = :id
        """),
        {"id": entorno_relacion["relacion_id"]},
    )

    assert consultar(entorno_relacion) is None