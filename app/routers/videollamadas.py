from typing import Literal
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

from app.routers.mensajes import (
    obtener_participante,
    registrar_evento as registrar_auditoria,
)

from app.auth.videollamadas import (
    autorizar_videollamada,
)

from app.database.videollamadas import (
    ConflictoVideollamadaError,
    crear_videollamada,
    consultar_videollamada,
    consultar_videollamadas,
    cambiar_estado_videollamada,
)

from app.notificaciones.eventos import (
    notificar_evento,
)


router = APIRouter(
    prefix="/videollamadas",
    tags=["Videollamadas"],
)


def proteger_respuesta(response: Response):

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    response.headers["Pragma"] = "no-cache"

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )


def presentar_llamada(registro: dict) -> dict:

    resultado = dict(registro)

    # El identificador interno de sala no constituye
    # una credencial de acceso.

    resultado.pop("sala_id", None)

    return resultado


def registrar_evento(
    connection,
    autorizacion: dict,
    accion: str,
    llamada_id: UUID,
):

    registrar_auditoria(
        connection,
        autorizacion,
        accion,
        {
            "videollamada_id": str(llamada_id),
        },
    )


def ejecutar_operacion(
    response: Response,
    perfil: dict,
    relacion_id: UUID,
    operacion,
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_videollamada(
                connection,
                perfil,
                relacion_id,
            )

            resultado = operacion(
                connection,
                autorizacion,
            )

            if resultado is None:
                raise HTTPException(
                    status_code=404,
                    detail="Videollamada no disponible",
                )

            return jsonable_encoder(resultado)

    except ConflictoVideollamadaError:

        raise HTTPException(
            status_code=409,
            detail="La operacion no es compatible con el estado de la llamada",
        )

    except SQLAlchemyError:

        raise HTTPException(
            status_code=503,
            detail="Servicio de videollamadas no disponible",
        )


@router.get("/relaciones/{relacion_id}")
def listar_videollamadas(
    relacion_id: UUID,
    response: Response,
    pagina: int = Query(1, ge=1, le=10000),
    por_pagina: int = Query(20, ge=1, le=100),
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        resultado = consultar_videollamadas(
            connection,
            autorizacion,
            pagina,
            por_pagina,
        )

        resultado["videollamadas"] = [
            presentar_llamada(registro)
            for registro in resultado["videollamadas"]
        ]

        return resultado

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )


@router.post(
    "/relaciones/{relacion_id}",
    status_code=201,
)
def iniciar_videollamada(
    relacion_id: UUID,
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        llamada = crear_videollamada(
            connection,
            autorizacion,
        )

        notificar_evento(
            connection,
            autorizacion["destinatario_id"],
            "videollamada",
            llamada["id"],
        )

        registrar_evento(
            connection,
            autorizacion,
            "iniciar_videollamada",
            llamada["id"],
        )

        return presentar_llamada(llamada)

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )


@router.get(
    "/relaciones/{relacion_id}/{videollamada_id}"
)
def obtener_videollamada(
    relacion_id: UUID,
    videollamada_id: UUID,
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        llamada = consultar_videollamada(
            connection,
            autorizacion,
            videollamada_id,
        )

        if llamada is None:
            return None

        return presentar_llamada(llamada)

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )


@router.post(
    "/relaciones/{relacion_id}/{videollamada_id}/{accion}"
)
def actualizar_videollamada(
    relacion_id: UUID,
    videollamada_id: UUID,
    accion: Literal[
        "aceptar",
        "rechazar",
        "cancelar",
        "finalizar",
    ],
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        llamada = cambiar_estado_videollamada(
            connection,
            autorizacion,
            videollamada_id,
            accion,
        )

        if llamada is None:
            return None

        registrar_evento(
            connection,
            autorizacion,
            f"{accion}_videollamada",
            llamada["id"],
        )

        return presentar_llamada(llamada)

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )

# ==========================================
# SENALIZACION WEBRTC
# ==========================================

from sqlalchemy import text
from pydantic import ValidationError

from app.esquemas.senalizacion import SenalWebRTC

from app.database.senalizacion import (
    guardar_senal,
    consultar_senales,
    MAXIMO_CURSOR,
)

from app.database.videollamadas import (
    expirar_videollamadas,
)


@router.post(
    "/senalizacion/{relacion_id}/{videollamada_id}",
    status_code=201,
)
def enviar_senal(
    relacion_id: UUID,
    videollamada_id: UUID,
    senal: SenalWebRTC,
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        try:

            return guardar_senal(
                connection,
                autorizacion,
                videollamada_id,
                senal.model_dump(),
            )

        except ConflictoVideollamadaError:
            raise

        except (ValidationError, ValueError):

            raise HTTPException(
                status_code=422,
                detail="Senal WebRTC no valida",
            )

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )


@router.get(
    "/senalizacion/{relacion_id}/{videollamada_id}"
)
def recibir_senales(
    relacion_id: UUID,
    videollamada_id: UUID,
    response: Response,
    despues_de: int = Query(
        0,
        ge=0,
        le=MAXIMO_CURSOR,
    ),
    limite: int = Query(
        50,
        ge=1,
        le=100,
    ),
    perfil: dict = Depends(obtener_participante),
):

    def operacion(connection, autorizacion):

        return consultar_senales(
            connection,
            autorizacion,
            videollamada_id,
            despues_de,
            limite,
        )

    return ejecutar_operacion(
        response,
        perfil,
        relacion_id,
        operacion,
    )


# ==========================================
# DESCUBRIMIENTO DE LLAMADAS ACTIVAS
# ==========================================

@router.get("/activas")
def descubrir_videollamadas(
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    proteger_respuesta(response)

    usuario = perfil["usuario"]

    usuario_id = UUID(str(usuario["id"]))

    rol = usuario["rol"]

    if (
        rol not in ("medico", "paciente")
        or usuario.get("estado") is not True
    ):

        raise HTTPException(
            status_code=403,
            detail="Acceso no autorizado",
        )

    participante_id = UUID(
        str(perfil[rol]["id"])
    )

    try:

        with engine.begin() as connection:

            candidatos = connection.execute(
                text("""
                    SELECT
                        v.id,
                        v.relacion_id

                    FROM public.videollamadas v

                    JOIN public.relaciones_medico_paciente r
                        ON r.id = v.relacion_id

                    WHERE r.estado = 'activa'

                      AND (
                          (
                              :rol = 'medico'
                              AND r.medico_id =
                                  :participante_id
                          )
                          OR
                          (
                              :rol = 'paciente'
                              AND r.paciente_id =
                                  :participante_id
                          )
                      )

                      AND v.estado IN (
                          'pendiente',
                          'en_curso'
                      )

                    ORDER BY
                        v.fecha_inicio DESC,
                        v.id DESC

                    LIMIT 101
                """),
                {
                    "rol": rol,
                    "participante_id": participante_id,
                },
            ).mappings().all()

        if len(candidatos) > 100:

            raise HTTPException(
                status_code=409,
                detail="Demasiadas llamadas activas",
            )

        llamadas = []

        for candidato in candidatos:

            try:

                with engine.begin() as connection:

                    autorizacion = autorizar_videollamada(
                        connection,
                        perfil,
                        candidato["relacion_id"],
                    )

                    llamada = consultar_videollamada(
                        connection,
                        autorizacion,
                        candidato["id"],
                    )

                    if (
                        llamada is None
                        or llamada["estado"] not in (
                            "pendiente",
                            "en_curso",
                        )
                    ):
                        continue

                    participante = connection.execute(
                        text("""
                            SELECT
                                nombre,
                                apellido

                            FROM public.usuarios

                            WHERE id = :id
                        """),
                        {
                            "id": autorizacion[
                                "destinatario_id"
                            ],
                        },
                    ).mappings().one()

                    resultado = presentar_llamada(
                        llamada
                    )

                    resultado["entrante"] = (
                        llamada["iniciada_por"]
                        != usuario_id
                    )

                    resultado["participante"] = {
                        "id": autorizacion[
                            "destinatario_id"
                        ],
                        "nombre": participante["nombre"],
                        "apellido": participante["apellido"],
                    }

                    llamadas.append(resultado)

            except HTTPException as error:

                if error.status_code == 403:
                    continue

                raise

        return jsonable_encoder({
            "usuario_id": usuario_id,
            "videollamadas": llamadas,
            "total": len(llamadas),
        })

    except SQLAlchemyError:

        raise HTTPException(
            status_code=503,
            detail="Servicio de videollamadas no disponible",
        )


# ==========================================
# CONTACTOS AUTORIZADOS PARA VIDEOLLAMADAS
# ==========================================

@router.get("/contactos")
def listar_contactos_videollamadas(
    response: Response,
    perfil: dict = Depends(obtener_participante),
):

    proteger_respuesta(response)

    usuario = perfil["usuario"]

    usuario_id = UUID(str(usuario["id"]))

    rol = usuario["rol"]

    if (
        rol not in ("medico", "paciente")
        or usuario.get("estado") is not True
    ):
        raise HTTPException(
            status_code=403,
            detail="Acceso no autorizado",
        )

    participante_id = UUID(
        str(perfil[rol]["id"])
    )

    try:

        with engine.begin() as connection:

            candidatos = connection.execute(
                text("""
                    SELECT r.id

                    FROM public.relaciones_medico_paciente r

                    WHERE r.estado = 'activa'

                      AND (
                          (
                              :rol = 'medico'
                              AND r.medico_id = :participante_id
                          )
                          OR
                          (
                              :rol = 'paciente'
                              AND r.paciente_id = :participante_id
                          )
                      )

                    ORDER BY
                        r.medico_id,
                        r.paciente_id,
                        r.id

                    LIMIT 101
                """),
                {
                    "rol": rol,
                    "participante_id": participante_id,
                },
            ).scalars().all()

        if len(candidatos) > 100:

            raise HTTPException(
                status_code=409,
                detail="Se supero el limite de contactos",
            )

        contactos = []

        for relacion_id in candidatos:

            try:

                with engine.begin() as connection:

                    autorizacion = autorizar_videollamada(
                        connection,
                        perfil,
                        relacion_id,
                    )

                    destinatario_id = autorizacion[
                        "destinatario_id"
                    ]

                    datos = connection.execute(
                        text("""
                            SELECT nombre, apellido

                            FROM public.usuarios

                            WHERE id = :usuario_id
                        """),
                        {
                            "usuario_id": destinatario_id,
                        },
                    ).mappings().one()

                    contactos.append({
                        "relacion_id": relacion_id,
                        "participante_id": destinatario_id,
                        "nombre": datos["nombre"],
                        "apellido": datos["apellido"],
                    })

            except HTTPException as error:

                if error.status_code != 403:
                    raise

        contactos.sort(
            key=lambda item: (
                item["nombre"].casefold(),
                item["apellido"].casefold(),
                str(item["relacion_id"]),
            )
        )

        return jsonable_encoder({
            "usuario_id": usuario_id,
            "contactos": contactos,
            "total": len(contactos),
        })

    except SQLAlchemyError:

        raise HTTPException(
            status_code=503,
            detail="Contactos de videollamadas no disponibles",
        )
