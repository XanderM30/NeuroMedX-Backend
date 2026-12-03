from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from fastapi.encoders import jsonable_encoder

from sqlalchemy.exc import SQLAlchemyError

from app.database.connection import engine

from app.routers.mensajes import obtener_participante

from app.routers.medicos import verificar_medico_activo

from app.routers.pacientes import verificar_cuenta_activa

from app.database.notificaciones import (
    consultar_notificaciones,
    contar_no_leidas,
    marcar_notificacion_leida,
    marcar_todas_leidas,
)


router = APIRouter(
    prefix="/notificaciones",
    tags=["Notificaciones"],
)


def proteger_respuesta(response):

    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"


def ejecutar_operacion(
    response,
    perfil,
    operacion,
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            rol = perfil["usuario"]["rol"]

            if rol == "medico":

                _, usuario_id = verificar_medico_activo(
                    connection,
                    perfil,
                )

            elif rol == "paciente":

                verificar_cuenta_activa(
                    connection,
                    perfil,
                )

                usuario_id = UUID(
                    str(perfil["usuario"]["id"])
                )

            else:

                raise HTTPException(
                    status_code=403,
                    detail="Acceso no autorizado.",
                )

            resultado = operacion(
                connection,
                usuario_id,
            )

            if resultado is None:

                raise HTTPException(
                    status_code=404,
                    detail="Notificacion no encontrada.",
                )

            return jsonable_encoder(resultado)

    except SQLAlchemyError:

        raise HTTPException(
            status_code=503,
            detail="Servicio de notificaciones no disponible.",
        )


@router.get("")
def listar_notificaciones(
    response: Response,
    pagina: int = Query(1, ge=1, le=10000),
    por_pagina: int = Query(20, ge=1, le=100),
    solo_no_leidas: bool = Query(False),
    perfil=Depends(obtener_participante),
):

    return ejecutar_operacion(
        response,
        perfil,
        lambda connection, usuario_id:
            consultar_notificaciones(
                connection,
                usuario_id,
                pagina=pagina,
                por_pagina=por_pagina,
                solo_no_leidas=solo_no_leidas,
            ),
    )


@router.get("/no-leidas")
def obtener_contador(
    response: Response,
    perfil=Depends(obtener_participante),
):

    return ejecutar_operacion(
        response,
        perfil,
        contar_no_leidas,
    )


@router.post("/leer-todas")
def leer_todas(
    response: Response,
    perfil=Depends(obtener_participante),
):

    return ejecutar_operacion(
        response,
        perfil,
        marcar_todas_leidas,
    )


@router.post("/{notificacion_id}/leer")
def leer_notificacion(
    notificacion_id: UUID,
    response: Response,
    perfil=Depends(obtener_participante),
):

    return ejecutar_operacion(
        response,
        perfil,
        lambda connection, usuario_id:
            marcar_notificacion_leida(
                connection,
                usuario_id,
                notificacion_id,
            ),
    )

# Endpoints de instalaciones Firebase Cloud Messaging.
from app.routers.instalaciones_fcm import router as router_fcm

router.include_router(router_fcm)
