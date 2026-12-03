from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.engine import Connection

from app.auth.comunicacion import (
    autorizar_comunicacion,
)


def denegar_mensajeria():
    raise HTTPException(
        status_code=403,
        detail="No existe autorizacion para esta conversacion",
    )


def autorizar_conversacion(
    connection: Connection,
    perfil: dict,
    relacion_id: UUID,
) -> dict:

    try:
        return autorizar_comunicacion(
            connection,
            perfil,
            relacion_id,
            "comunicacion_mensajes",
        )

    except HTTPException as error:

        if error.status_code == 403:
            denegar_mensajeria()

        raise
