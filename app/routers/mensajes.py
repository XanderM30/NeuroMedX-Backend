import json

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from fastapi.encoders import jsonable_encoder

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.dependencies import (
    obtener_usuario_autenticado,
)

from app.auth.medicos import (
    obtener_medico_autenticado,
    obtener_medico_verificado,
)

from app.auth.pacientes import (
    obtener_paciente_autenticado,
)

from app.auth.mensajes import (
    autorizar_conversacion,
    denegar_mensajeria,
)

from app.database.connection import engine

from app.database.mensajes import (
    guardar_mensaje,
    consultar_mensajes,
    confirmar_lectura,
    ConflictoMensajeError,
)

from app.esquemas.mensajes import (
    EnviarMensaje,
    ConfirmarLectura,
)

from app.notificaciones.eventos import notificar_evento


router = APIRouter(
    prefix="/mensajes",
    tags=["Mensajeria"],
)


def obtener_participante(
    usuario: dict = Depends(
        obtener_usuario_autenticado
    ),
) -> dict:

    if usuario.get("estado") is not True:
        denegar_mensajeria()

    if usuario.get("rol") == "medico":

        perfil = obtener_medico_autenticado(
            usuario
        )

        return obtener_medico_verificado(
            perfil
        )

    if usuario.get("rol") == "paciente":

        return obtener_paciente_autenticado(
            usuario
        )

    denegar_mensajeria()


def proteger_respuesta(response: Response):

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    response.headers["Pragma"] = "no-cache"

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )


def registrar_evento(
    connection,
    autorizacion: dict,
    accion: str,
    datos: dict,
):

    descripcion = json.dumps(
        {
            "relacion_id": str(
                autorizacion["relacion_id"]
            ),
            "consentimiento_id": str(
                autorizacion["consentimiento_id"]
            ),
            **datos,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    connection.execute(
        text("""
            INSERT INTO public.auditoria (
                usuario_id,
                accion,
                descripcion,
                fecha_evento
            )
            VALUES (
                :usuario_id,
                :accion,
                :descripcion,
                statement_timestamp()
            )
        """),
        {
            "usuario_id": autorizacion["usuario_id"],
            "accion": accion,
            "descripcion": descripcion,
        },
    )


def error_servicio(error):

    raise HTTPException(
        status_code=503,
        detail="El servicio de mensajeria no esta disponible temporalmente",
    ) from error


@router.get("/conversaciones")
def listar_conversaciones(
    response: Response,
    perfil: dict = Depends(
        obtener_participante
    ),
):

    proteger_respuesta(response)

    usuario = perfil["usuario"]

    rol = usuario["rol"]

    usuario_id = UUID(
        str(usuario["id"])
    )

    try:

        with engine.begin() as connection:

            candidatos = connection.execute(
                text("""
                    SELECT r.id

                    FROM public.relaciones_medico_paciente r

                    JOIN public.medicos m
                        ON m.id = r.medico_id

                    JOIN public.pacientes p
                        ON p.id = r.paciente_id

                    WHERE r.estado = 'activa'

                      AND (
                          (
                              :rol = 'medico'
                              AND m.usuario_id = :usuario_id
                          )
                          OR
                          (
                              :rol = 'paciente'
                              AND p.usuario_id = :usuario_id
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
                    "usuario_id": usuario_id,
                },
            ).scalars().all()

        if len(candidatos) > 100:
            raise HTTPException(
                status_code=409,
                detail="Se supero el limite de conversaciones admitido",
            )

        conversaciones = []

        for relacion_id in candidatos:

            try:

                with engine.begin() as connection:

                    autorizacion = autorizar_conversacion(
                        connection,
                        perfil,
                        relacion_id,
                    )

                    datos = connection.execute(
                        text("""
                            SELECT
                                u.nombre,
                                u.apellido,

                                (
                                    SELECT count(*)

                                    FROM public.mensajes ms

                                    WHERE ms.relacion_id = :relacion_id

                                      AND ms.remitente_id = :destinatario_id

                                      AND ms.fecha_lectura IS NULL
                                ) AS no_leidos,

                                (
                                    SELECT max(ms.fecha_envio)

                                    FROM public.mensajes ms

                                    WHERE ms.relacion_id = :relacion_id

                                      AND ms.remitente_id IN (
                                          :usuario_id,
                                          :destinatario_id
                                      )
                                ) AS ultima_actividad

                            FROM public.usuarios u

                            WHERE u.id = :destinatario_id
                        """),
                        {
                            "relacion_id": relacion_id,
                            "usuario_id": usuario_id,
                            "destinatario_id":
                                autorizacion["destinatario_id"],
                        },
                    ).mappings().one()

                    conversaciones.append({
                        "relacion_id": relacion_id,
                        "participante_id":
                            autorizacion["destinatario_id"],
                        "nombre": datos["nombre"],
                        "apellido": datos["apellido"],
                        "no_leidos": datos["no_leidos"],
                        "ultima_actividad":
                            datos["ultima_actividad"],
                    })

            except HTTPException as error:

                if error.status_code != 403:
                    raise

        conversaciones.sort(
            key=lambda item: (
                item["ultima_actividad"] is not None,
                item["ultima_actividad"],
            ),
            reverse=True,
        )

        return jsonable_encoder({
            "usuario_id": usuario_id,
            "conversaciones": conversaciones,
            "total": len(conversaciones),
        })

    except SQLAlchemyError as error:
        error_servicio(error)


@router.get("/conversaciones/{relacion_id}")
def historial_conversacion(
    relacion_id: UUID,
    response: Response,
    pagina: int = Query(
        default=1,
        ge=1,
        le=10000,
    ),
    por_pagina: int = Query(
        default=50,
        ge=1,
        le=100,
    ),
    perfil: dict = Depends(
        obtener_participante
    ),
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_conversacion(
                connection,
                perfil,
                relacion_id,
            )

            resultado = consultar_mensajes(
                connection,
                autorizacion,
                pagina,
                por_pagina,
            )

            return jsonable_encoder(
                resultado
            )

    except SQLAlchemyError as error:
        error_servicio(error)


@router.post(
    "/conversaciones/{relacion_id}",
    status_code=201,
)
def enviar_mensaje(
    relacion_id: UUID,
    solicitud: EnviarMensaje,
    response: Response,
    perfil: dict = Depends(
        obtener_participante
    ),
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_conversacion(
                connection,
                perfil,
                relacion_id,
            )

            resultado = guardar_mensaje(
                connection,
                autorizacion,
                solicitud.id,
                solicitud.contenido,
            )

            if resultado["creado"]:

                notificar_evento(
                    connection,
                    autorizacion["destinatario_id"],
                    "mensaje_nuevo",
                    solicitud.id,
                )

                registrar_evento(
                    connection,
                    autorizacion,
                    "enviar_mensaje",
                    {
                        "mensaje_id": str(
                            solicitud.id
                        ),
                    },
                )

            else:

                response.status_code = 200

            return jsonable_encoder(
                resultado
            )

    except ConflictoMensajeError as error:

        raise HTTPException(
            status_code=409,
            detail="No fue posible registrar el mensaje",
        ) from error

    except SQLAlchemyError as error:
        error_servicio(error)


@router.post(
    "/conversaciones/{relacion_id}/lectura"
)
def registrar_lectura(
    relacion_id: UUID,
    solicitud: ConfirmarLectura,
    response: Response,
    perfil: dict = Depends(
        obtener_participante
    ),
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_conversacion(
                connection,
                perfil,
                relacion_id,
            )

            resultado = confirmar_lectura(
                connection,
                autorizacion,
                solicitud.mensajes,
            )

            if resultado["actualizados"] > 0:

                registrar_evento(
                    connection,
                    autorizacion,
                    "leer_mensajes",
                    {
                        "cantidad":
                            resultado["actualizados"],
                    },
                )

            return jsonable_encoder(
                resultado
            )

    except SQLAlchemyError as error:
        error_servicio(error)