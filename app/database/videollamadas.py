from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection


class ConflictoVideollamadaError(ValueError):
    pass


CAMPOS = """
    id,
    relacion_id,
    iniciada_por,
    sala_id,
    fecha_inicio,
    fecha_aceptacion,
    fecha_expiracion,
    fecha_fin,
    estado
"""


def exigir_transaccion(c: Connection):
    if not c.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )


def expirar_videollamadas(
    c: Connection,
    autorizacion: dict,
) -> int:

    exigir_transaccion(c)

    resultado = c.execute(
        text("""
            UPDATE public.videollamadas

            SET estado = CASE

                    WHEN estado = 'pendiente'
                        THEN 'sin_respuesta'

                    ELSE 'finalizada'

                END,

                fecha_fin = statement_timestamp()

            WHERE relacion_id = :relacion_id

              AND (
                  (
                      estado = 'pendiente'
                      AND fecha_expiracion <= statement_timestamp()
                  )
                  OR
                  (
                      estado = 'en_curso'
                      AND fecha_aceptacion + interval '60 minutes'
                          <= statement_timestamp()
                  )
              )
        """),
        {
            "relacion_id": autorizacion["relacion_id"],
        },
    )

    return resultado.rowcount


def crear_videollamada(
    c: Connection,
    autorizacion: dict,
) -> dict:

    exigir_transaccion(c)

    expirar_videollamadas(
        c,
        autorizacion,
    )

    existente = c.execute(
        text("""
            SELECT id

            FROM public.videollamadas

            WHERE relacion_id = :relacion_id
              AND estado IN (
                  'pendiente',
                  'en_curso'
              )

            FOR UPDATE
        """),
        {
            "relacion_id": autorizacion["relacion_id"],
        },
    ).scalar_one_or_none()

    if existente is not None:
        raise ConflictoVideollamadaError(
            "Ya existe una videollamada activa"
        )

    registro = c.execute(
        text(f"""
            INSERT INTO public.videollamadas (
                id,
                relacion_id,
                iniciada_por,
                sala_id,
                fecha_inicio,
                fecha_expiracion,
                estado
            )

            VALUES (
                :id,
                :relacion_id,
                :usuario_id,
                :sala_id,
                statement_timestamp(),
                statement_timestamp()
                    + interval '2 minutes',
                'pendiente'
            )

            RETURNING {CAMPOS}
        """),
        {
            "id": uuid4(),
            "relacion_id": autorizacion["relacion_id"],
            "usuario_id": autorizacion["usuario_id"],
            "sala_id": uuid4().hex + uuid4().hex,
        },
    ).mappings().one()

    return dict(registro)


def consultar_videollamada(
    c: Connection,
    autorizacion: dict,
    videollamada_id: UUID,
) -> dict | None:

    exigir_transaccion(c)

    expirar_videollamadas(
        c,
        autorizacion,
    )

    registro = c.execute(
        text(f"""
            SELECT {CAMPOS}

            FROM public.videollamadas

            WHERE id = :id
              AND relacion_id = :relacion_id
        """),
        {
            "id": UUID(str(videollamada_id)),
            "relacion_id": autorizacion["relacion_id"],
        },
    ).mappings().one_or_none()

    return dict(registro) if registro else None


def consultar_videollamadas(
    c: Connection,
    autorizacion: dict,
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:

    exigir_transaccion(c)

    if (
        type(pagina) is not int
        or not 1 <= pagina <= 10000
        or type(por_pagina) is not int
        or not 1 <= por_pagina <= 100
    ):
        raise ValueError(
            "Paginacion no valida"
        )

    expirar_videollamadas(
        c,
        autorizacion,
    )

    parametros = {
        "relacion_id": autorizacion["relacion_id"],
        "limite": por_pagina,
        "desplazamiento": (pagina - 1) * por_pagina,
    }

    total = c.execute(
        text("""
            SELECT COUNT(*)

            FROM public.videollamadas

            WHERE relacion_id = :relacion_id
        """),
        parametros,
    ).scalar_one()

    registros = c.execute(
        text(f"""
            SELECT {CAMPOS}

            FROM public.videollamadas

            WHERE relacion_id = :relacion_id

            ORDER BY fecha_inicio DESC, id DESC

            LIMIT :limite
            OFFSET :desplazamiento
        """),
        parametros,
    ).mappings().all()

    return {
        "relacion_id": autorizacion["relacion_id"],
        "usuario_id": autorizacion["usuario_id"],
        "videollamadas": [
            dict(registro)
            for registro in registros
        ],
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def cambiar_estado_videollamada(
    c: Connection,
    autorizacion: dict,
    videollamada_id: UUID,
    accion: str,
) -> dict | None:

    exigir_transaccion(c)

    acciones = {
        "aceptar",
        "rechazar",
        "cancelar",
        "finalizar",
    }

    if accion not in acciones:
        raise ValueError(
            "Accion de videollamada desconocida"
        )

    expirar_videollamadas(
        c,
        autorizacion,
    )

    parametros = {
        "id": UUID(str(videollamada_id)),
        "relacion_id": autorizacion["relacion_id"],
        "usuario_id": autorizacion["usuario_id"],
    }

    registro = c.execute(
        text(f"""
            SELECT {CAMPOS}

            FROM public.videollamadas

            WHERE id = :id
              AND relacion_id = :relacion_id

            FOR UPDATE
        """),
        parametros,
    ).mappings().one_or_none()

    if registro is None:
        return None

    es_iniciador = (
        registro["iniciada_por"]
        == autorizacion["usuario_id"]
    )

    estado = registro["estado"]

    if accion == "aceptar":

        if es_iniciador or estado != "pendiente":
            raise ConflictoVideollamadaError(
                "No es posible aceptar esta llamada"
            )

        asignacion = """
            estado = 'en_curso',
            fecha_aceptacion = statement_timestamp()
        """

        condicion = """
            AND estado = 'pendiente'
            AND fecha_expiracion > statement_timestamp()
        """

    elif accion == "rechazar":

        if es_iniciador or estado != "pendiente":
            raise ConflictoVideollamadaError(
                "No es posible rechazar esta llamada"
            )

        asignacion = """
            estado = 'cancelada',
            fecha_fin = statement_timestamp()
        """

        condicion = """
            AND estado = 'pendiente'
            AND fecha_expiracion > statement_timestamp()
        """

    elif accion == "cancelar":

        if not es_iniciador or estado != "pendiente":
            raise ConflictoVideollamadaError(
                "No es posible cancelar esta llamada"
            )

        asignacion = """
            estado = 'cancelada',
            fecha_fin = statement_timestamp()
        """

        condicion = """
            AND estado = 'pendiente'
            AND fecha_expiracion > statement_timestamp()
        """

    else:

        if estado != "en_curso":
            raise ConflictoVideollamadaError(
                "La llamada no se encuentra en curso"
            )

        asignacion = """
            estado = 'finalizada',
            fecha_fin = statement_timestamp()
        """

        condicion = """
            AND estado = 'en_curso'
        """

    actualizado = c.execute(
        text(f"""
            UPDATE public.videollamadas

            SET {asignacion}

            WHERE id = :id
              AND relacion_id = :relacion_id

              {condicion}

            RETURNING {CAMPOS}
        """),
        parametros,
    ).mappings().one_or_none()

    if actualizado is None:
        raise ConflictoVideollamadaError(
            "El estado de la llamada ha cambiado"
        )

    return dict(actualizado)

def cerrar_llamadas_relacion(
    c: Connection,
    relacion_id: UUID,
) -> int:

    exigir_transaccion(c)

    resultado = c.execute(
        text("""
            UPDATE public.videollamadas

            SET estado = CASE

                WHEN estado = 'en_curso'
                    THEN 'finalizada'

                WHEN fecha_expiracion <= statement_timestamp()
                    THEN 'sin_respuesta'

                ELSE 'cancelada'

            END,

            fecha_fin = GREATEST(
                statement_timestamp(),
                fecha_inicio,
                COALESCE(fecha_aceptacion, fecha_inicio)
            )

            WHERE relacion_id = :relacion_id

              AND estado IN (
                  'pendiente',
                  'en_curso'
              )
        """),
        {
            "relacion_id": UUID(str(relacion_id)),
        },
    )

    return resultado.rowcount
