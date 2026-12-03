from uuid import UUID

from app.seguridad.criptografia_fcm import (
    cifrar_token_fcm,
    calcular_huella_token_fcm,
)

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.esquemas.instalaciones_fcm import (
    RegistroInstalacionFcm,
    RenovacionInstalacionFcm,
    DesvinculacionInstalacionFcm,
    RespuestaInstalacionFcm,
)


class InstalacionFcmNoDisponibleError(Exception):
    pass


class ConflictoInstalacionFcmError(Exception):
    pass


class UsuarioFcmNoDisponibleError(Exception):
    pass


CAMPOS_RESPUESTA = """
    instalacion_id,
    usuario_id,
    version_vinculacion,
    plataforma,
    estado,
    (
        estado = 'activa'
        AND fecha_expiracion > statement_timestamp()
    ) AS vigente,
    version_consentimiento,
    fecha_consentimiento,
    fecha_registro,
    fecha_actualizacion,
    fecha_expiracion,
    fecha_revocacion
"""


def exigir_transaccion(connection: Connection):

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa."
        )


def verificar_usuario_fcm(
    connection: Connection,
    usuario_id: UUID,
):

    exigir_transaccion(connection)

    usuario = connection.execute(
        text("""
            SELECT u.id
            FROM public.usuarios u
            JOIN public.pacientes p
                ON p.usuario_id = u.id
            WHERE u.id = :usuario_id
              AND u.estado IS TRUE
              AND u.rol = 'paciente'
            FOR SHARE OF u, p
        """),
        {"usuario_id": usuario_id},
    ).scalar_one_or_none()

    if usuario is None:
        raise UsuarioFcmNoDisponibleError(
            "Usuario no disponible."
        )


def consultar_instalacion_fcm(
    connection: Connection,
    usuario_id: UUID,
    instalacion_id: UUID,
) -> RespuestaInstalacionFcm:

    verificar_usuario_fcm(connection, usuario_id)

    fila = connection.execute(
        text(f"""
            SELECT {CAMPOS_RESPUESTA}
            FROM public.instalaciones_fcm
            WHERE instalacion_id = :instalacion_id
              AND usuario_id = :usuario_id
        """),
        {
            "instalacion_id": instalacion_id,
            "usuario_id": usuario_id,
        },
    ).mappings().one_or_none()

    if fila is None:
        raise InstalacionFcmNoDisponibleError(
            "Instalacion no disponible."
        )

    return RespuestaInstalacionFcm(**dict(fila))


def registrar_instalacion_fcm(
    connection: Connection,
    usuario_id: UUID,
    solicitud: RegistroInstalacionFcm,
) -> RespuestaInstalacionFcm:

    verificar_usuario_fcm(connection, usuario_id)

    parametros = {
        "instalacion_id": solicitud.instalacion_id,
        "usuario_id": usuario_id,
        "token_cifrado": cifrar_token_fcm(
            solicitud.token_fcm.get_secret_value()
        ),
        "token_hmac": calcular_huella_token_fcm(
            solicitud.token_fcm.get_secret_value()
        ),
        "plataforma": solicitud.plataforma,
        "version_consentimiento":
            solicitud.version_consentimiento,
    }

    try:

        with connection.begin_nested():

            fila = connection.execute(
                text(f"""
                    INSERT INTO public.instalaciones_fcm (
                        instalacion_id,
                        usuario_id,
                        token_cifrado,
                        token_hmac,
                        plataforma,
                        estado,
                        version_consentimiento,
                        fecha_consentimiento,
                        fecha_registro,
                        fecha_actualizacion,
                        fecha_expiracion
                    )
                    VALUES (
                        :instalacion_id,
                        :usuario_id,
                        :token_cifrado,
                        :token_hmac,
                        :plataforma,
                        'activa',
                        :version_consentimiento,
                        statement_timestamp(),
                        statement_timestamp(),
                        statement_timestamp(),
                        statement_timestamp()
                            + INTERVAL '30 days'
                    )
                    ON CONFLICT (instalacion_id)
                    DO NOTHING
                    RETURNING {CAMPOS_RESPUESTA}
                """),
                parametros,
            ).mappings().one_or_none()

    except IntegrityError:
        raise ConflictoInstalacionFcmError(
            "No fue posible registrar la instalacion."
        ) from None

    if fila is not None:
        return RespuestaInstalacionFcm(**dict(fila))

    # Una repeticion identica de registro no crea
    # una vinculacion adicional ni cambia su version.

    existente = connection.execute(
        text(f"""
            SELECT {CAMPOS_RESPUESTA}
            FROM public.instalaciones_fcm
            WHERE instalacion_id = :instalacion_id
              AND usuario_id = :usuario_id
              AND token_hmac = :token_hmac
              AND plataforma = :plataforma
              AND version_consentimiento =
                  :version_consentimiento
              AND estado = 'activa'
              AND fecha_expiracion > statement_timestamp()
            FOR UPDATE
        """),
        parametros,
    ).mappings().one_or_none()

    if existente is None:
        raise ConflictoInstalacionFcmError(
            "No fue posible registrar la instalacion."
        )

    return RespuestaInstalacionFcm(**dict(existente))


def renovar_instalacion_fcm(
    connection: Connection,
    usuario_id: UUID,
    solicitud: RenovacionInstalacionFcm,
) -> RespuestaInstalacionFcm:

    verificar_usuario_fcm(connection, usuario_id)

    parametros = {
        "instalacion_id": solicitud.instalacion_id,
        "usuario_id": usuario_id,
        "version_vinculacion":
            solicitud.version_vinculacion,
        "token_cifrado": cifrar_token_fcm(
            solicitud.token_fcm.get_secret_value()
        ),
        "token_hmac": calcular_huella_token_fcm(
            solicitud.token_fcm.get_secret_value()
        ),
    }

    try:

        with connection.begin_nested():

            fila = connection.execute(
                text(f"""
                    UPDATE public.instalaciones_fcm

                    SET token_cifrado = :token_cifrado,
                        token_hmac = :token_hmac,

                        fecha_actualizacion =
                            statement_timestamp(),

                        fecha_expiracion =
                            statement_timestamp()
                            + INTERVAL '30 days',

                        version_vinculacion =
                            gen_random_uuid()

                    WHERE instalacion_id = :instalacion_id
                      AND usuario_id = :usuario_id
                      AND version_vinculacion =
                          :version_vinculacion
                      AND estado = 'activa'
                      AND fecha_expiracion >
                          statement_timestamp()

                    RETURNING {CAMPOS_RESPUESTA}
                """),
                parametros,
            ).mappings().one_or_none()

    except IntegrityError:
        raise ConflictoInstalacionFcmError(
            "No fue posible renovar la instalacion."
        ) from None

    if fila is None:
        raise ConflictoInstalacionFcmError(
            "Vinculacion no disponible o desactualizada."
        )

    return RespuestaInstalacionFcm(**dict(fila))


def desvincular_instalacion_fcm(
    connection: Connection,
    usuario_id: UUID,
    solicitud: DesvinculacionInstalacionFcm,
) -> RespuestaInstalacionFcm:

    verificar_usuario_fcm(connection, usuario_id)

    parametros = {
        "instalacion_id": solicitud.instalacion_id,
        "usuario_id": usuario_id,
        "version_vinculacion":
            solicitud.version_vinculacion,
    }

    fila = connection.execute(
        text(f"""
            UPDATE public.instalaciones_fcm

            SET estado = 'revocada',

                token_cifrado = NULL,
                token_hmac = NULL,

                fecha_revocacion =
                    statement_timestamp(),

                fecha_actualizacion =
                    statement_timestamp()

            WHERE instalacion_id = :instalacion_id
              AND usuario_id = :usuario_id
              AND version_vinculacion =
                  :version_vinculacion
              AND estado = 'activa'

            RETURNING {CAMPOS_RESPUESTA}
        """),
        parametros,
    ).mappings().one_or_none()

    if fila is not None:
        return RespuestaInstalacionFcm(**dict(fila))

    # Permitir repetir una revocacion ya confirmada
    # sin modificar nuevamente el registro.

    existente = connection.execute(
        text(f"""
            SELECT {CAMPOS_RESPUESTA}
            FROM public.instalaciones_fcm
            WHERE instalacion_id = :instalacion_id
              AND usuario_id = :usuario_id
              AND version_vinculacion =
                  :version_vinculacion
              AND estado = 'revocada'
        """),
        parametros,
    ).mappings().one_or_none()

    if existente is None:
        raise ConflictoInstalacionFcmError(
            "Vinculacion no disponible o desactualizada."
        )

    return RespuestaInstalacionFcm(**dict(existente))
