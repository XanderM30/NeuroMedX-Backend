from uuid import UUID

from sqlalchemy.engine import Connection

from app.auth.comunicacion import (
    autorizar_comunicacion,
)


def autorizar_videollamada(
    connection: Connection,
    perfil: dict,
    relacion_id: UUID,
) -> dict:

    return autorizar_comunicacion(
        connection,
        perfil,
        relacion_id,
        "comunicacion_videollamadas",
    )
