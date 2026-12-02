from uuid import uuid4

import pytest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


def crear_escenario_clinico(conexion):

    token = uuid4().hex

    usuarios = {}

    for rol in ("medico", "paciente"):

        uid = f"prueba_clinica_{token}_{rol}"

        usuarios[rol] = conexion.execute(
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
                    'Prueba',
                    'Clinica',
                    :rol,
                    true
                )
                RETURNING id
            """),
            {
                "uid": uid,
                "correo": f"{uid}@example.invalid",
                "rol": rol,
            },
        ).scalar_one()

    medico = conexion.execute(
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
            "usuario": usuarios["medico"],
            "cedula": str(uuid4().int)[:28],
        },
    ).scalar_one()

    paciente = conexion.execute(
        text("""
            INSERT INTO public.pacientes (
                usuario_id
            )
            VALUES (:usuario)
            RETURNING id
        """),
        {"usuario": usuarios["paciente"]},
    ).scalar_one()

    relacion = conexion.execute(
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
            "medico": medico,
            "paciente": paciente,
        },
    ).scalar_one()

    conexion.execute(
        text("""
            INSERT INTO public.permisos_relacion (
                relacion_id,
                consultar_mediciones
            )
            VALUES (
                :relacion,
                true
            )
        """),
        {"relacion": relacion},
    )

    consentimiento = conexion.execute(
        text("""
            INSERT INTO public.consentimientos (
                relacion_id,
                paciente_id,
                version,
                permisos,
                estado
            )
            VALUES (
                :relacion,
                :paciente,
                '1.0',
                CAST(:permisos AS jsonb),
                'aceptado'
            )
            RETURNING id
        """),
        {
            "relacion": relacion,
            "paciente": paciente,
            "permisos": '{"consultar_mediciones": true}',
        },
    ).scalar_one()

    return {
        "token": token,
        "medico_id": medico,
        "paciente_id": paciente,
        "relacion_id": relacion,
        "consentimiento_id": consentimiento,
        "medico_usuario": usuarios["medico"],
        "paciente_usuario": usuarios["paciente"],
        "perfil": {
            "usuario": {
                "id": usuarios["medico"],
                "rol": "medico",
                "estado": True,
            },
            "medico": {
                "id": medico,
                "usuario_id": usuarios["medico"],
                "estado_verificacion": "verificado",
            },
        },
    }


def limpiar_escenario(conexion, token):

    return conexion.execute(
        text("""
            SELECT
                pruebas_seguridad.limpiar_escenario_clinico(
                    :token
                )
        """),
        {"token": token},
    ).scalar_one()


def comprobar_registros(conexion, escenario, esperado):

    consultas = (
        (
            "usuarios",
            escenario["medico_usuario"],
        ),
        (
            "usuarios",
            escenario["paciente_usuario"],
        ),
        (
            "medicos",
            escenario["medico_id"],
        ),
        (
            "pacientes",
            escenario["paciente_id"],
        ),
        (
            "relaciones_medico_paciente",
            escenario["relacion_id"],
        ),
        (
            "consentimientos",
            escenario["consentimiento_id"],
        ),
    )

    for tabla, identificador in consultas:

        cantidad = conexion.execute(
            text(f"""
                SELECT COUNT(*)
                FROM public.{tabla}
                WHERE id = :id
            """),
            {"id": identificador},
        ).scalar_one()

        assert cantidad == esperado, tabla

    cantidad_permisos = conexion.execute(
        text("""
            SELECT COUNT(*)
            FROM public.permisos_relacion
            WHERE relacion_id = :id
        """),
        {"id": escenario["relacion_id"]},
    ).scalar_one()

    assert cantidad_permisos == esperado


def test_limpieza_completa(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    escenario = crear_escenario_clinico(conexion)

    comprobar_registros(
        conexion,
        escenario,
        1,
    )

    assert limpiar_escenario(
        conexion,
        escenario["token"],
    ) is True

    comprobar_registros(
        conexion,
        escenario,
        0,
    )


def test_limpieza_idempotente(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    escenario = crear_escenario_clinico(conexion)

    assert limpiar_escenario(
        conexion,
        escenario["token"],
    ) is True

    assert limpiar_escenario(
        conexion,
        escenario["token"],
    ) is False


def test_token_inexistente(
    conexion_postgresql_pruebas,
):

    assert limpiar_escenario(
        conexion_postgresql_pruebas,
        uuid4().hex,
    ) is False


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "token-invalido",
        "a" * 31,
        "a" * 33,
        "A" * 32,
        "z" * 32,
    ],
)
def test_token_invalido(
    conexion_postgresql_pruebas,
    token,
):

    conexion = conexion_postgresql_pruebas

    with pytest.raises(DBAPIError) as error:

        with conexion.begin_nested():

            limpiar_escenario(
                conexion,
                token,
            )

    assert "Token de prueba invalido" in str(
        error.value.orig
    )


def test_aislamiento_entre_escenarios(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    primero = crear_escenario_clinico(conexion)
    segundo = crear_escenario_clinico(conexion)

    assert limpiar_escenario(
        conexion,
        primero["token"],
    ) is True

    comprobar_registros(conexion, primero, 0)
    comprobar_registros(conexion, segundo, 1)


def test_limpieza_reversible(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    escenario = crear_escenario_clinico(conexion)

    punto = conexion.begin_nested()

    assert limpiar_escenario(
        conexion,
        escenario["token"],
    ) is True

    comprobar_registros(conexion, escenario, 0)

    punto.rollback()

    comprobar_registros(conexion, escenario, 1)


def test_escenario_incompleto(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    token = uuid4().hex

    uid = f"prueba_clinica_{token}_medico"

    usuario = conexion.execute(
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
                'Prueba',
                'Incompleta',
                'medico',
                true
            )
            RETURNING id
        """),
        {
            "uid": uid,
            "correo": f"{uid}@example.invalid",
        },
    ).scalar_one()

    with pytest.raises(DBAPIError) as error:

        with conexion.begin_nested():

            limpiar_escenario(conexion, token)

    assert "Escenario de prueba incompleto" in str(
        error.value.orig
    )

    assert conexion.execute(
        text("""
            SELECT COUNT(*)
            FROM public.usuarios
            WHERE id = :id
        """),
        {"id": usuario},
    ).scalar_one() == 1


def test_dependencia_no_prevista(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    escenario = crear_escenario_clinico(conexion)
    externo = crear_escenario_clinico(conexion)

    conexion.execute(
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
        """),
        {
            "medico": externo["medico_id"],
            "paciente": escenario["paciente_id"],
        },
    )

    with pytest.raises(DBAPIError) as error:

        with conexion.begin_nested():

            limpiar_escenario(
                conexion,
                escenario["token"],
            )

    assert "Dependencia no prevista" in str(
        error.value.orig
    )

    comprobar_registros(conexion, escenario, 1)
    comprobar_registros(conexion, externo, 1)


def test_seguridad_funcion(
    conexion_postgresql_pruebas,
):

    conexion = conexion_postgresql_pruebas

    resultado = conexion.execute(
        text("""
            SELECT
                p.prosecdef AS security_definer,
                r.rolname AS propietario,
                r.rolcanlogin AS propietario_login,
                has_function_privilege(
                    current_user,
                    p.oid,
                    'EXECUTE'
                ) AS ejecucion_autorizada,
                EXISTS (
                    SELECT 1
                    FROM aclexplode(
                        COALESCE(
                            p.proacl,
                            acldefault('f', p.proowner)
                        )
                    ) a
                    WHERE a.grantee = 0
                      AND a.privilege_type = 'EXECUTE'
                ) AS ejecucion_publica
            FROM pg_proc p
            JOIN pg_roles r
                ON r.oid = p.proowner
            WHERE p.oid = (
                'pruebas_seguridad.limpiar_escenario_clinico(text)'
            )::regprocedure
        """)
    ).mappings().one()

    assert resultado["security_definer"] is True
    assert resultado["propietario"] == (
        "neuromedx_test_cleanup"
    )
    assert resultado["propietario_login"] is False
    assert resultado["ejecucion_autorizada"] is True
    assert resultado["ejecucion_publica"] is False