import os
import time

from uuid import uuid4

import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.database.bloqueos_clinicos import (
    bloquear_acceso_clinico,
)


pytestmark = pytest.mark.skipif(
    os.getenv("NEUROMEDX_PRUEBAS_POSTGRESQL") != "1",
    reason="Pruebas PostgreSQL no habilitadas",
)


@pytest.fixture
def motor_pruebas():

    motor = create_engine(
        URL.create(
            drivername="postgresql+psycopg",
            username="neuromedx_test",
            password=os.environ[
                "NEUROMEDX_TEST_DB_PASSWORD"
            ],
            host="127.0.0.1",
            port=5432,
            database="neuromedx_connect_test",
        ),
        poolclass=NullPool,
        isolation_level="READ COMMITTED",
        connect_args={"connect_timeout": 5},
    )

    try:
        with motor.connect() as conexion:

            identidad = conexion.execute(
                text("""
                    SELECT
                        current_database(),
                        current_user,
                        inet_server_port()
                """)
            ).one()

            assert identidad[0] == (
                "neuromedx_connect_test"
            )

            assert identidad[1] == "neuromedx_test"
            assert identidad[2] == 5432

        yield motor

    finally:
        motor.dispose()


def intentar_bloqueo(
    conexion,
    medico_id,
    paciente_id,
):

    clave = (
        f"neuromedx:clinica:v1:"
        f"{medico_id}:{paciente_id}"
    )

    return conexion.execute(
        text("""
            SELECT pg_try_advisory_xact_lock(
                hashtextextended(
                    CAST(:clave AS text),
                    0
                )
            )
        """),
        {"clave": clave},
    ).scalar_one()


def test_adquisicion_inicial(motor_pruebas):

    medico = uuid4()
    paciente = uuid4()

    with motor_pruebas.begin() as conexion:

        bloquear_acceso_clinico(
            conexion,
            medico,
            paciente,
        )

        assert conexion.in_transaction()


def test_misma_pareja_bloqueada(motor_pruebas):

    medico = uuid4()
    paciente = uuid4()

    with motor_pruebas.begin() as primera:
        with motor_pruebas.begin() as segunda:

            pid1 = primera.execute(
                text("SELECT pg_backend_pid()")
            ).scalar_one()

            pid2 = segunda.execute(
                text("SELECT pg_backend_pid()")
            ).scalar_one()

            assert pid1 != pid2

            bloquear_acceso_clinico(
                primera,
                medico,
                paciente,
            )

            assert intentar_bloqueo(
                segunda,
                medico,
                paciente,
            ) is False


@pytest.mark.parametrize(
    "cambiar",
    ["medico", "paciente", "ambos"],
)
def test_parejas_independientes(
    motor_pruebas,
    cambiar,
):

    medico = uuid4()
    paciente = uuid4()

    otro_medico = (
        uuid4()
        if cambiar in ("medico", "ambos")
        else medico
    )

    otro_paciente = (
        uuid4()
        if cambiar in ("paciente", "ambos")
        else paciente
    )

    with motor_pruebas.begin() as primera:
        with motor_pruebas.begin() as segunda:

            bloquear_acceso_clinico(
                primera,
                medico,
                paciente,
            )

            assert intentar_bloqueo(
                segunda,
                otro_medico,
                otro_paciente,
            ) is True


@pytest.mark.parametrize(
    "finalizacion",
    ["commit", "rollback"],
)
def test_liberacion_transaccional(
    motor_pruebas,
    finalizacion,
):

    medico = uuid4()
    paciente = uuid4()

    with motor_pruebas.connect() as primera:
        with motor_pruebas.begin() as segunda:

            transaccion = primera.begin()

            bloquear_acceso_clinico(
                primera,
                medico,
                paciente,
            )

            assert intentar_bloqueo(
                segunda,
                medico,
                paciente,
            ) is False

            if finalizacion == "commit":
                transaccion.commit()
            else:
                transaccion.rollback()

            assert intentar_bloqueo(
                segunda,
                medico,
                paciente,
            ) is True


def test_bloqueo_reentrante(motor_pruebas):

    medico = uuid4()
    paciente = uuid4()

    with motor_pruebas.begin() as conexion:

        bloquear_acceso_clinico(
            conexion,
            medico,
            paciente,
        )

        bloquear_acceso_clinico(
            conexion,
            medico,
            paciente,
        )


def test_tiempo_maximo_espera(motor_pruebas):

    medico = uuid4()
    paciente = uuid4()

    with motor_pruebas.begin() as primera:
        with motor_pruebas.connect() as segunda:

            transaccion = segunda.begin()

            try:
                bloquear_acceso_clinico(
                    primera,
                    medico,
                    paciente,
                )

                inicio = time.monotonic()

                with pytest.raises(DBAPIError) as error:

                    bloquear_acceso_clinico(
                        segunda,
                        medico,
                        paciente,
                    )

                duracion = time.monotonic() - inicio

                assert error.value.orig.sqlstate == "55P03"

                assert duracion >= 2.5
                assert duracion < 10

            finally:
                transaccion.rollback()


def test_transaccion_obligatoria(motor_pruebas):

    with motor_pruebas.connect() as conexion:

        assert not conexion.in_transaction()

        with pytest.raises(
            RuntimeError,
            match="transaccion activa",
        ):

            bloquear_acceso_clinico(
                conexion,
                uuid4(),
                uuid4(),
            )


def test_aislamiento_incorrecto(motor_pruebas):

    with motor_pruebas.connect() as conexion:

        conexion = conexion.execution_options(
            isolation_level="REPEATABLE READ"
        )

        with conexion.begin():

            with pytest.raises(
                RuntimeError,
                match="READ COMMITTED",
            ):

                bloquear_acceso_clinico(
                    conexion,
                    uuid4(),
                    uuid4(),
                )


def test_timeout_no_persistente(motor_pruebas):

    with motor_pruebas.connect() as conexion:

        with conexion.begin():

            anterior = conexion.execute(
                text("SHOW lock_timeout")
            ).scalar_one()

            bloquear_acceso_clinico(
                conexion,
                uuid4(),
                uuid4(),
            )

            actual = conexion.execute(
                text("SHOW lock_timeout")
            ).scalar_one()

            assert actual == "3s"

        with conexion.begin():

            posterior = conexion.execute(
                text("SHOW lock_timeout")
            ).scalar_one()

            assert posterior == anterior