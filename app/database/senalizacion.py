import json

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from pydantic import TypeAdapter

from app.esquemas.senalizacion import SenalWebRTC

from app.database.videollamadas import (
    exigir_transaccion,
    ConflictoVideollamadaError,
)


VALIDADOR = TypeAdapter(SenalWebRTC)

MAXIMO_SENALES = 500

MAXIMO_CURSOR = 9223372036854775807


def verificar_llamada_activa(
    c: Connection,
    autorizacion: dict,
    videollamada_id: UUID,
) -> dict | None:

    exigir_transaccion(c)

    registro = c.execute(
        text("""
            SELECT
                id,
                relacion_id,
                iniciada_por,
                estado,
                fecha_aceptacion,

                (
                    fecha_aceptacion + interval '60 minutes'
                        <= statement_timestamp()
                ) AS sesion_expirada

            FROM public.videollamadas

            WHERE id = :id
              AND relacion_id = :relacion_id

            FOR UPDATE
        """),
        {
            "id": UUID(str(videollamada_id)),
            "relacion_id": autorizacion["relacion_id"],
        },
    ).mappings().one_or_none()

    if registro is None:
        return None

    if (
        registro["estado"] != "en_curso"
        or registro["sesion_expirada"] is not False
    ):

        raise ConflictoVideollamadaError(
            "La videollamada no se encuentra activa"
        )

    return dict(registro)


def guardar_senal(
    c: Connection,
    autorizacion: dict,
    videollamada_id: UUID,
    senal: dict,
) -> dict | None:

    exigir_transaccion(c)

    validada = VALIDADOR.validate_python(senal)

    llamada = verificar_llamada_activa(
        c,
        autorizacion,
        videollamada_id,
    )

    if llamada is None:
        return None

    tipo = validada.tipo

    es_iniciador = (
        llamada["iniciada_por"]
        == autorizacion["usuario_id"]
    )

    if (
        tipo == "oferta"
        and not es_iniciador
    ):
        raise ConflictoVideollamadaError(
            "Solo el iniciador puede enviar la oferta"
        )

    if (
        tipo == "respuesta"
        and es_iniciador
    ):
        raise ConflictoVideollamadaError(
            "Solo el destinatario puede responder"
        )

    contenido = json.dumps(
        validada.contenido.model_dump(),
        ensure_ascii=False,
        separators=(",", ":"),
    )

    if len(contenido.encode("utf-8")) > 64000:
        raise ValueError(
            "La senal supera el tamano permitido"
        )

    parametros = {
        "videollamada_id": llamada["id"],
        "remitente_id": autorizacion["usuario_id"],
        "tipo": tipo,
        "contenido": contenido,
    }

    estadisticas = c.execute(
        text("""
            SELECT

                COUNT(*) AS total,

                COUNT(*) FILTER (
                    WHERE tipo = 'oferta'
                ) AS ofertas,

                COUNT(*) FILTER (
                    WHERE tipo = 'respuesta'
                ) AS respuestas,

                COUNT(*) FILTER (
                    WHERE tipo = 'oferta'
                      AND fecha_expiracion >
                          statement_timestamp()
                ) AS ofertas_vigentes

            FROM public.senales_videollamada

            WHERE videollamada_id = :videollamada_id
        """),
        parametros,
    ).mappings().one()

    if estadisticas["total"] >= MAXIMO_SENALES:

        raise ConflictoVideollamadaError(
            "Limite de senales alcanzado"
        )

    if (
        tipo == "oferta"
        and estadisticas["ofertas"] > 0
    ):
        raise ConflictoVideollamadaError(
            "La oferta ya fue registrada"
        )

    if tipo == "respuesta":

        if (
            estadisticas["ofertas_vigentes"] != 1
            or estadisticas["respuestas"] > 0
        ):
            raise ConflictoVideollamadaError(
                "No es posible registrar la respuesta"
            )

    registro = c.execute(
        text("""
            INSERT INTO public.senales_videollamada (
                videollamada_id,
                remitente_id,
                tipo,
                contenido
            )

            VALUES (
                :videollamada_id,
                :remitente_id,
                :tipo,
                CAST(:contenido AS jsonb)
            )

            RETURNING
                id,
                videollamada_id,
                remitente_id,
                tipo,
                fecha_creacion,
                fecha_expiracion
        """),
        parametros,
    ).mappings().one()

    return dict(registro)


def consultar_senales(
    c: Connection,
    autorizacion: dict,
    videollamada_id: UUID,
    despues_de: int = 0,
    limite: int = 50,
) -> dict | None:

    exigir_transaccion(c)

    if (
        type(despues_de) is not int
        or not 0 <= despues_de <= MAXIMO_CURSOR
        or type(limite) is not int
        or not 1 <= limite <= 100
    ):
        raise ValueError(
            "Cursor de senalizacion no valido"
        )

    llamada = verificar_llamada_activa(
        c,
        autorizacion,
        videollamada_id,
    )

    if llamada is None:
        return None

    registros = c.execute(
        text("""
            SELECT
                id,
                videollamada_id,
                remitente_id,
                tipo,
                contenido,
                fecha_creacion,
                fecha_expiracion

            FROM public.senales_videollamada

            WHERE videollamada_id = :videollamada_id

              AND remitente_id = :destinatario_id

              AND id > :despues_de

              AND fecha_expiracion >
                  statement_timestamp()

            ORDER BY id ASC

            LIMIT :limite
        """),
        {
            "videollamada_id": llamada["id"],
            "destinatario_id": autorizacion[
                "destinatario_id"
            ],
            "despues_de": despues_de,
            "limite": limite + 1,
        },
    ).mappings().all()

    hay_mas = len(registros) > limite

    senales = [
        dict(registro)
        for registro in registros[:limite]
    ]

    cursor = (
        senales[-1]["id"]
        if senales
        else despues_de
    )

    return {
        "videollamada_id": llamada["id"],
        "usuario_id": autorizacion["usuario_id"],
        "senales": senales,
        "cursor": cursor,
        "hay_mas": hay_mas,
    }