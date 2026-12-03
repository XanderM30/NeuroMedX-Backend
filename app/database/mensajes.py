from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


class ConflictoMensajeError(ValueError):
    pass


def exigir_transaccion(connection: Connection):

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )


def guardar_mensaje(
    connection: Connection,
    autorizacion: dict,
    mensaje_id: UUID,
    contenido: str,
) -> dict:

    exigir_transaccion(connection)

    if (
        not isinstance(contenido, str)
        or not contenido.strip()
        or len(contenido) > 4000
    ):
        raise ValueError("Contenido no valido")

    parametros = {
        "id": mensaje_id,
        "relacion_id": autorizacion["relacion_id"],
        "remitente_id": autorizacion["usuario_id"],
        "contenido": contenido,
    }

    resultado = connection.execute(
        text("""
            INSERT INTO public.mensajes (
                id,
                relacion_id,
                remitente_id,
                contenido,
                fecha_envio,
                estado
            )
            VALUES (
                :id,
                :relacion_id,
                :remitente_id,
                :contenido,
                statement_timestamp(),
                'enviado'
            )

            ON CONFLICT (id) DO NOTHING

            RETURNING
                id,
                relacion_id,
                remitente_id,
                contenido,
                fecha_envio,
                fecha_lectura,
                estado
        """),
        parametros,
    ).mappings().one_or_none()

    if resultado is not None:

        return {
            "mensaje": dict(resultado),
            "creado": True,
        }

    existente = connection.execute(
        text("""
            SELECT
                id,
                relacion_id,
                remitente_id,
                contenido,
                fecha_envio,
                fecha_lectura,
                estado

            FROM public.mensajes

            WHERE id = :id
              AND relacion_id = :relacion_id
              AND remitente_id = :remitente_id
              AND contenido = :contenido
        """),
        parametros,
    ).mappings().one_or_none()

    if existente is None:
        raise ConflictoMensajeError(
            "No fue posible registrar el mensaje"
        )

    return {
        "mensaje": dict(existente),
        "creado": False,
    }


def consultar_mensajes(
    connection: Connection,
    autorizacion: dict,
    pagina: int = 1,
    por_pagina: int = 50,
) -> dict:

    exigir_transaccion(connection)

    if (
        type(pagina) is not int
        or type(por_pagina) is not int
        or not 1 <= pagina <= 10000
        or not 1 <= por_pagina <= 100
    ):
        raise ValueError("Paginacion no valida")

    parametros = {
        "relacion_id": autorizacion["relacion_id"],
        "usuario_id": autorizacion["usuario_id"],
        "destinatario_id": autorizacion["destinatario_id"],
        "limite": por_pagina,
        "offset": (pagina - 1) * por_pagina,
    }

    resumen = connection.execute(
        text("""
            SELECT
                count(*) AS total,

                count(*) FILTER (
                    WHERE remitente_id = :destinatario_id
                      AND fecha_lectura IS NULL
                ) AS no_leidos

            FROM public.mensajes

            WHERE relacion_id = :relacion_id

              AND remitente_id IN (
                  :usuario_id,
                  :destinatario_id
              )
        """),
        parametros,
    ).mappings().one()

    resultados = connection.execute(
        text("""
            SELECT
                id,
                relacion_id,
                remitente_id,
                contenido,
                fecha_envio,
                fecha_lectura,
                estado

            FROM public.mensajes

            WHERE relacion_id = :relacion_id

              AND remitente_id IN (
                  :usuario_id,
                  :destinatario_id
              )

            ORDER BY
                fecha_envio DESC,
                id DESC

            LIMIT :limite
            OFFSET :offset
        """),
        parametros,
    ).mappings().all()

    total = resumen["total"]

    return {
        "relacion_id": autorizacion["relacion_id"],
        "usuario_id": autorizacion["usuario_id"],
        "mensajes": [
            dict(fila)
            for fila in resultados
        ],
        "no_leidos": resumen["no_leidos"],
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def confirmar_lectura(
    connection: Connection,
    autorizacion: dict,
    mensajes: list[UUID],
) -> dict:

    exigir_transaccion(connection)

    if (
        not 1 <= len(mensajes) <= 100
        or len(set(mensajes)) != len(mensajes)
    ):
        raise ValueError(
            "Identificadores no validos"
        )

    resultados = connection.execute(
        text("""
            UPDATE public.mensajes

            SET
                estado = 'leido',
                fecha_lectura = GREATEST(
                    statement_timestamp(),
                    fecha_envio
                )

            WHERE relacion_id = :relacion_id

              AND remitente_id = :destinatario_id

              AND fecha_lectura IS NULL

              AND id = ANY(
                  CAST(:mensajes AS uuid[])
              )

            RETURNING
                id,
                fecha_lectura,
                estado
        """),
        {
            "relacion_id": autorizacion["relacion_id"],
            "destinatario_id": autorizacion["destinatario_id"],
            "mensajes": [
                str(mensaje)
                for mensaje in mensajes
            ],
        },
    ).mappings().all()

    return {
        "relacion_id": autorizacion["relacion_id"],
        "actualizados": len(resultados),
        "mensajes": [
            dict(fila)
            for fila in resultados
        ],
    }