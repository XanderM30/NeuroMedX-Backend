from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import pytest

from fastapi import HTTPException
from sqlalchemy import text

from app.auth.clinica import autorizar_acceso_clinico

from app.database.bloqueos_clinicos import (
    bloquear_acceso_clinico,
)

from test_limpieza_clinica import (
    crear_escenario_clinico,
    limpiar_escenario,
    comprobar_registros,
)


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


PERMISO = "consultar_mediciones"


@pytest.fixture
def escenarios_clinicos(engine_postgresql_pruebas):

    motor = engine_postgresql_pruebas
    escenarios = []

    def crear():

        with motor.begin() as conexion:

            escenario = crear_escenario_clinico(
                conexion
            )

        escenarios.append(escenario)

        return escenario

    try:

        yield motor, crear

    finally:

        for escenario in escenarios:

            with motor.begin() as conexion:

                assert limpiar_escenario(
                    conexion,
                    escenario["token"],
                ) is True

                comprobar_registros(
                    conexion,
                    escenario,
                    0,
                )


def bloquear(conexion, escenario):

    bloquear_acceso_clinico(
        conexion,
        escenario["medico_id"],
        escenario["paciente_id"],
    )


def autorizar(conexion, escenario):

    return autorizar_acceso_clinico(
        conexion,
        escenario["perfil"],
        escenario["paciente_id"],
        PERMISO,
    )


def modificar_autorizacion(
    conexion,
    escenario,
    operacion,
):

    bloquear(conexion, escenario)

    if operacion == "consentimiento":

        conexion.execute(
            text("""
                UPDATE public.consentimientos
                SET
                    estado = 'revocado',
                    fecha_revocacion = statement_timestamp()
                WHERE id = :id
            """),
            {"id": escenario["consentimiento_id"]},
        )

    elif operacion == "permiso":

        conexion.execute(
            text("""
                UPDATE public.permisos_relacion
                SET
                    consultar_mediciones = false,
                    fecha_actualizacion =
                        statement_timestamp()
                WHERE relacion_id = :id
            """),
            {"id": escenario["relacion_id"]},
        )

    elif operacion == "vinculacion":

        conexion.execute(
            text("""
                UPDATE public.relaciones_medico_paciente
                SET
                    estado = 'revocada',
                    fecha_revocacion =
                        statement_timestamp()
                WHERE id = :id
            """),
            {"id": escenario["relacion_id"]},
        )

    elif operacion == "reemplazo":

        conexion.execute(
            text("""
                UPDATE public.consentimientos
                SET estado = 'reemplazado'
                WHERE id = :id
            """),
            {"id": escenario["consentimiento_id"]},
        )

        conexion.execute(
            text("""
                INSERT INTO public.consentimientos (
                    relacion_id,
                    paciente_id,
                    version,
                    permisos,
                    estado,
                    fecha_aceptacion
                )
                VALUES (
                    :relacion,
                    :paciente,
                    '2.0',
                    CAST(:permisos AS jsonb),
                    'aceptado',
                    statement_timestamp()
                )
            """),
            {
                "relacion": escenario["relacion_id"],
                "paciente": escenario["paciente_id"],
                "permisos": (
                    '{"consultar_mediciones": false}'
                ),
            },
        )

    else:

        raise ValueError("Operacion desconocida")


def consultar_desde_otra_conexion(
    motor,
    escenario,
    iniciada,
    identidad,
):

    try:

        with motor.begin() as conexion:

            identidad["pid"] = conexion.execute(
                text("SELECT pg_backend_pid()")
            ).scalar_one()

            iniciada.set()

            resultado = autorizar(
                conexion,
                escenario,
            )

            return {
                "codigo": 200,
                "resultado": resultado,
            }

    except HTTPException as error:

        return {
            "codigo": error.status_code,
            "detalle": error.detail,
        }


def esperar_bloqueo(conexion, pid_bloqueado):

    limite = monotonic() + 2

    while monotonic() < limite:

        bloqueadores = conexion.execute(
            text("""
                SELECT pg_blocking_pids(:pid)
            """),
            {"pid": pid_bloqueado},
        ).scalar_one()

        propio = conexion.execute(
            text("SELECT pg_backend_pid()")
        ).scalar_one()

        if propio in bloqueadores:
            return

        sleep(0.02)

    pytest.fail(
        "No se observo el bloqueo concurrente esperado"
    )


@pytest.mark.parametrize(
    "operacion",
    [
        "consentimiento",
        "permiso",
        "vinculacion",
        "reemplazo",
    ],
)
def test_revocacion_confirmada(
    escenarios_clinicos,
    operacion,
):

    motor, crear = escenarios_clinicos
    escenario = crear()

    iniciada = Event()
    identidad = {}

    with ThreadPoolExecutor(max_workers=1) as executor:

        with motor.begin() as revocacion:

            modificar_autorizacion(
                revocacion,
                escenario,
                operacion,
            )

            futuro = executor.submit(
                consultar_desde_otra_conexion,
                motor,
                escenario,
                iniciada,
                identidad,
            )

            assert iniciada.wait(timeout=5)

            esperar_bloqueo(
                revocacion,
                identidad["pid"],
            )

            assert not futuro.done()

        resultado = futuro.result(timeout=10)

    assert resultado["codigo"] == 403


def test_consulta_previa_a_revocacion(
    escenarios_clinicos,
):

    motor, crear = escenarios_clinicos
    escenario = crear()

    iniciada = Event()
    identidad = {}

    def revocar():

        with motor.begin() as conexion:

            identidad["pid"] = conexion.execute(
                text("SELECT pg_backend_pid()")
            ).scalar_one()

            iniciada.set()

            modificar_autorizacion(
                conexion,
                escenario,
                "consentimiento",
            )

        return True

    with ThreadPoolExecutor(max_workers=1) as executor:

        with motor.begin() as consulta:

            resultado = autorizar(
                consulta,
                escenario,
            )

            assert resultado["permiso"] == PERMISO

            futuro = executor.submit(revocar)

            assert iniciada.wait(timeout=5)

            esperar_bloqueo(
                consulta,
                identidad["pid"],
            )

            assert not futuro.done()

        assert futuro.result(timeout=10) is True

    with pytest.raises(HTTPException) as error:

        with motor.begin() as conexion:

            autorizar(conexion, escenario)

    assert error.value.status_code == 403


def test_revocacion_revertida(
    escenarios_clinicos,
):

    motor, crear = escenarios_clinicos
    escenario = crear()

    iniciada = Event()
    identidad = {}

    with ThreadPoolExecutor(max_workers=1) as executor:

        with motor.connect() as revocacion:

            transaccion = revocacion.begin()

            try:

                modificar_autorizacion(
                    revocacion,
                    escenario,
                    "consentimiento",
                )

                futuro = executor.submit(
                    consultar_desde_otra_conexion,
                    motor,
                    escenario,
                    iniciada,
                    identidad,
                )

                assert iniciada.wait(timeout=5)

                esperar_bloqueo(
                    revocacion,
                    identidad["pid"],
                )

            finally:

                if transaccion.is_active:
                    transaccion.rollback()

        resultado = futuro.result(timeout=10)

    assert resultado["codigo"] == 200

    assert resultado["resultado"]["consentimiento_id"] == (
        escenario["consentimiento_id"]
    )


def test_timeout_autorizacion_clinica(
    escenarios_clinicos,
):

    motor, crear = escenarios_clinicos
    escenario = crear()

    iniciada = Event()
    identidad = {}

    with motor.begin() as primera:

        bloquear(primera, escenario)

        with ThreadPoolExecutor(max_workers=1) as executor:

            futuro = executor.submit(
                consultar_desde_otra_conexion,
                motor,
                escenario,
                iniciada,
                identidad,
            )

            assert iniciada.wait(timeout=5)

            resultado = futuro.result(timeout=10)

            assert resultado["codigo"] == 503


def test_independencia_entre_pacientes(
    escenarios_clinicos,
):

    motor, crear = escenarios_clinicos

    primero = crear()
    segundo = crear()

    iniciada = Event()
    identidad = {}

    with motor.begin() as revocacion:

        modificar_autorizacion(
            revocacion,
            primero,
            "consentimiento",
        )

        with ThreadPoolExecutor(max_workers=1) as executor:

            futuro = executor.submit(
                consultar_desde_otra_conexion,
                motor,
                segundo,
                iniciada,
                identidad,
            )

            assert iniciada.wait(timeout=5)

            resultado = futuro.result(timeout=10)

            assert resultado["codigo"] == 200

            assert resultado["resultado"]["paciente_id"] == (
                segundo["paciente_id"]
            )