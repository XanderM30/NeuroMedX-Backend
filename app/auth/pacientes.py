from app.seguridad.politicas import limitar_pacientes

from fastapi import Depends, HTTPException, status

from app.auth.dependencies import (
    obtener_usuario_autenticado,
)

from app.database.pacientes import (
    obtener_paciente_por_usuario_id,
)


def obtener_paciente_autenticado(
    usuario: dict = Depends(obtener_usuario_autenticado),
) -> dict:
    """
    Identifica al paciente mediante su identidad
    autenticada y su perfil en PostgreSQL.
    """

    limitar_pacientes(usuario["firebase_uid"])

    if usuario.get("rol") != "paciente":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere una cuenta de paciente",
        )

    if usuario.get("estado") is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta se encuentra desactivada",
        )

    try:
        paciente = obtener_paciente_por_usuario_id(
            usuario["id"]
        )

    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible consultar el perfil del paciente",
        ) from error

    if paciente is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No existe un perfil de paciente asociado",
        )

    return {
        "usuario": usuario,
        "paciente": paciente,
    }