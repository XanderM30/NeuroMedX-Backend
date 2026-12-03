from uuid import UUID

from sqlalchemy import text


TIPOS_NOTIFICACION = frozenset({
    "solicitud_medico",
    "solicitud_aceptada",
    "solicitud_rechazada",
    "consentimiento_revocado",
    "mensaje_nuevo",
    "videollamada",
    "nueva_medicion",
    "alerta_salud",
    "reporte_generado",
    "resultado_ia",
    "dispositivo",
})


def exigir_transaccion(connection):

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa."
        )


def validar_uuid(valor):

    return UUID(str(valor))


def crear_notificacion(
    connection,
    usuario_id,
    tipo,
    titulo,
    mensaje,
    referencia_id=None,
):

    exigir_transaccion(connection)

    usuario_id = validar_uuid(usuario_id)

    if tipo not in TIPOS_NOTIFICACION:
        raise ValueError(
            "Tipo de notificacion no permitido."
        )

    if not isinstance(titulo, str):
        raise ValueError("Titulo no valido.")

    if not isinstance(mensaje, str):
        raise ValueError("Mensaje no valido.")

    titulo = titulo.strip()
    mensaje = mensaje.strip()

    if not 1 <= len(titulo) <= 150:
        raise ValueError("Longitud de titulo no valida.")

    if not 1 <= len(mensaje) <= 1000:
        raise ValueError("Longitud de mensaje no valida.")

    if referencia_id is not None:
        referencia_id = validar_uuid(referencia_id)

    fila = connection.execute(
        text("""
            INSERT INTO public.notificaciones (
                usuario_id,
                tipo,
                titulo,
                mensaje,
                referencia_id,
                leida,
                fecha_creacion
            )
            VALUES (
                :usuario_id,
                :tipo,
                :titulo,
                :mensaje,
                :referencia_id,
                false,
                statement_timestamp()
            )
            RETURNING
                id,
                usuario_id,
                tipo,
                titulo,
                mensaje,
                referencia_id,
                leida,
                fecha_creacion
        """),
        {
            "usuario_id": usuario_id,
            "tipo": tipo,
            "titulo": titulo,
            "mensaje": mensaje,
            "referencia_id": referencia_id,
        },
    ).mappings().one()

    connection.execute(
        text("""
            SELECT pg_notify(
                'neuromedx_notificaciones_fcm',
                :notificacion_id
            )
        """),
        {
            "notificacion_id": str(fila["id"]),
        },
    )

    return dict(fila)


def consultar_notificaciones(
    connection,
    usuario_id,
    pagina=1,
    por_pagina=20,
    solo_no_leidas=False,
):

    exigir_transaccion(connection)

    usuario_id = validar_uuid(usuario_id)

    if type(pagina) is not int or not 1 <= pagina <= 10000:
        raise ValueError("Pagina no valida.")

    if type(por_pagina) is not int or not 1 <= por_pagina <= 100:
        raise ValueError("Cantidad por pagina no valida.")

    if type(solo_no_leidas) is not bool:
        raise ValueError("Filtro no valido.")

    filas = connection.execute(
        text("""
            WITH propias AS (
                SELECT
                    id,
                    usuario_id,
                    tipo,
                    titulo,
                    mensaje,
                    referencia_id,
                    leida,
                    fecha_creacion

                FROM public.notificaciones

                WHERE usuario_id = :usuario_id
            ),
            filtradas AS (
                SELECT *

                FROM propias

                WHERE (
                    :solo_no_leidas = false
                    OR leida = false
                )
            ),
            conteo AS (
                SELECT COUNT(*) AS total

                FROM filtradas
            ),
            pendientes AS (
                SELECT COUNT(*) AS no_leidas

                FROM propias

                WHERE leida = false
            ),
            registros AS (
                SELECT *

                FROM filtradas

                ORDER BY fecha_creacion DESC, id DESC

                LIMIT :limite
                OFFSET :desplazamiento
            )
            SELECT
                conteo.total,
                pendientes.no_leidas,
                registros.*

            FROM conteo

            CROSS JOIN pendientes

            LEFT JOIN registros ON true

            ORDER BY
                registros.fecha_creacion DESC,
                registros.id DESC
        """),
        {
            "usuario_id": usuario_id,
            "solo_no_leidas": solo_no_leidas,
            "limite": por_pagina,
            "desplazamiento": (pagina - 1) * por_pagina,
        },
    ).mappings().all()

    total = int(filas[0]["total"])
    no_leidas = int(filas[0]["no_leidas"])

    notificaciones = []

    for fila in filas:

        if fila["id"] is None:
            continue

        registro = dict(fila)

        registro.pop("total")
        registro.pop("no_leidas")

        notificaciones.append(registro)

    return {
        "usuario_id": usuario_id,
        "notificaciones": notificaciones,
        "total": total,
        "no_leidas": no_leidas,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
        "solo_no_leidas": solo_no_leidas,
    }


def contar_no_leidas(
    connection,
    usuario_id,
):

    exigir_transaccion(connection)

    usuario_id = validar_uuid(usuario_id)

    cantidad = connection.execute(
        text("""
            SELECT COUNT(*)

            FROM public.notificaciones

            WHERE usuario_id = :usuario_id
              AND leida = false
        """),
        {"usuario_id": usuario_id},
    ).scalar_one()

    return {
        "usuario_id": usuario_id,
        "no_leidas": int(cantidad),
    }


def marcar_notificacion_leida(
    connection,
    usuario_id,
    notificacion_id,
):

    exigir_transaccion(connection)

    usuario_id = validar_uuid(usuario_id)
    notificacion_id = validar_uuid(notificacion_id)

    fila = connection.execute(
        text("""
            UPDATE public.notificaciones

            SET leida = true

            WHERE id = :notificacion_id
              AND usuario_id = :usuario_id
              AND leida = false

            RETURNING id, usuario_id, leida
        """),
        {
            "usuario_id": usuario_id,
            "notificacion_id": notificacion_id,
        },
    ).mappings().first()

    if fila is not None:
        return {
            **dict(fila),
            "actualizada": True,
        }

    existente = connection.execute(
        text("""
            SELECT id, usuario_id, leida

            FROM public.notificaciones

            WHERE id = :notificacion_id
              AND usuario_id = :usuario_id
        """),
        {
            "usuario_id": usuario_id,
            "notificacion_id": notificacion_id,
        },
    ).mappings().first()

    if existente is None:
        return None

    return {
        **dict(existente),
        "actualizada": False,
    }


def marcar_todas_leidas(
    connection,
    usuario_id,
):

    exigir_transaccion(connection)

    usuario_id = validar_uuid(usuario_id)

    resultado = connection.execute(
        text("""
            UPDATE public.notificaciones

            SET leida = true

            WHERE usuario_id = :usuario_id
              AND leida = false
        """),
        {"usuario_id": usuario_id},
    )

    return {
        "usuario_id": usuario_id,
        "actualizadas": resultado.rowcount,
    }