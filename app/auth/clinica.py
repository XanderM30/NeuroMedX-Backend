from uuid import UUID

from fastapi import HTTPException, status

from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.database.bloqueos_clinicos import (
    bloquear_acceso_clinico,
)

from app.database.relaciones import (
    obtener_vinculacion_activa,
)

from app.database.consentimientos import (
    PERMISOS_CLINICOS,
    obtener_consentimiento_vigente,
    consentimiento_autoriza,
)


def denegar_acceso_clinico() -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No existe autorizacion para consultar esta informacion clinica",
    )


def autorizar_acceso_clinico(
    connection: Connection,
    perfil_medico: dict,
    paciente_id: UUID,
    permiso: str,
) -> dict:
    """
    Centraliza la autorizacion de operaciones clinicas.

    Exige una cuenta medica activa y verificada,
    una vinculacion activa, el permiso especifico
    y un consentimiento vigente del paciente.

    El perfil medico debe proceder de la dependencia
    de autenticacion del backend, nunca del cliente.

    No confirma ni revierte la transaccion recibida.
    """

    if permiso not in PERMISOS_CLINICOS:
        denegar_acceso_clinico()

    usuario = perfil_medico.get("usuario")
    medico = perfil_medico.get("medico")

    if not isinstance(usuario, dict):
        denegar_acceso_clinico()

    if not isinstance(medico, dict):
        denegar_acceso_clinico()

    if usuario.get("rol") != "medico":
        denegar_acceso_clinico()

    if usuario.get("estado") is not True:
        denegar_acceso_clinico()

    if medico.get("estado_verificacion") != "verificado":
        denegar_acceso_clinico()

    try:
        medico_id = UUID(str(medico["id"]))
        usuario_id = UUID(str(usuario["id"]))
        medico_usuario_id = UUID(str(medico["usuario_id"]))
        paciente_id = UUID(str(paciente_id))

    except (KeyError, ValueError, TypeError):
        denegar_acceso_clinico()

    if usuario_id != medico_usuario_id:
        denegar_acceso_clinico()

    try:
        bloquear_acceso_clinico(
            connection,
            medico_id,
            paciente_id,
        )

        vinculacion = obtener_vinculacion_activa(
            connection,
            medico_id,
            paciente_id,
        )

        if vinculacion is None:
            denegar_acceso_clinico()

        if vinculacion.get(permiso) is not True:
            denegar_acceso_clinico()

        consentimiento = obtener_consentimiento_vigente(
            connection,
            vinculacion["relacion_id"],
            paciente_id,
        )

        if not consentimiento_autoriza(
            consentimiento,
            permiso,
        ):
            denegar_acceso_clinico()

    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible verificar la autorizacion clinica",
        ) from error

    return {
        "usuario_id": usuario_id,
        "medico_id": medico_id,
        "paciente_id": paciente_id,
        "relacion_id": vinculacion["relacion_id"],
        "consentimiento_id": consentimiento["id"],
        "version_consentimiento": consentimiento["version"],
        "permiso": permiso,
    }