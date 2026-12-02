from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


def consultar_pacientes_vinculados(
    connection: Connection,
    medico_id: UUID,
    usuario_id: UUID,
    pagina: int = 1,
    por_pagina: int = 50,
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    if not 1 <= pagina <= 10000:
        raise ValueError("Pagina invalida")

    if not 1 <= por_pagina <= 100:
        raise ValueError("Cantidad invalida")

    resultados = connection.execute(
        text("""
            WITH vinculados AS MATERIALIZED (
                SELECT
                    p.id AS paciente_id,
                    up.nombre,
                    up.apellido,
                    r.id AS relacion_id,
                    r.estado AS estado_relacion,
                    r.fecha_respuesta AS fecha_vinculacion

                FROM public.relaciones_medico_paciente r

                JOIN public.medicos m
                    ON m.id = r.medico_id

                JOIN public.usuarios um
                    ON um.id = m.usuario_id

                JOIN public.pacientes p
                    ON p.id = r.paciente_id

                JOIN public.usuarios up
                    ON up.id = p.usuario_id

                WHERE r.medico_id = :medico_id
                  AND um.id = :usuario_id
                  AND um.rol = 'medico'
                  AND um.estado IS TRUE
                  AND m.estado_verificacion = 'verificado'

                  AND up.rol = 'paciente'
                  AND up.estado IS TRUE

                  AND r.estado = 'activa'
                  AND r.fecha_respuesta IS NOT NULL
                  AND r.fecha_respuesta <= statement_timestamp()
                  AND r.fecha_revocacion IS NULL
            ),
            total AS (
                SELECT COUNT(*) AS cantidad
                FROM vinculados
            ),
            registros AS (
                SELECT *
                FROM vinculados
                ORDER BY apellido, nombre, paciente_id
                LIMIT :limite
                OFFSET :desplazamiento
            )
            SELECT
                total.cantidad,
                registros.*
            FROM total
            LEFT JOIN registros ON true
            ORDER BY
                registros.apellido,
                registros.nombre,
                registros.paciente_id
        """),
        {
            "medico_id": medico_id,
            "usuario_id": usuario_id,
            "limite": por_pagina,
            "desplazamiento": (
                (pagina - 1) * por_pagina
            ),
        },
    ).mappings().all()

    total = int(resultados[0]["cantidad"])

    pacientes = [
        {
            clave: valor
            for clave, valor in fila.items()
            if clave != "cantidad"
        }
        for fila in resultados
        if fila["paciente_id"] is not None
    ]

    return {
        "pacientes": pacientes,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            (total + por_pagina - 1) // por_pagina
        ),
    }


def consultar_perfil_paciente_vinculado(
    connection: Connection,
    medico_id: UUID,
    usuario_id: UUID,
    paciente_id: UUID,
) -> dict | None:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    resultado = connection.execute(
        text("""
            SELECT
                p.id AS paciente_id,
                up.nombre,
                up.apellido,
                r.id AS relacion_id,
                r.estado AS estado_relacion,
                r.fecha_solicitud,
                r.fecha_respuesta AS fecha_vinculacion

            FROM public.relaciones_medico_paciente r

            JOIN public.medicos m
                ON m.id = r.medico_id

            JOIN public.usuarios um
                ON um.id = m.usuario_id

            JOIN public.pacientes p
                ON p.id = r.paciente_id

            JOIN public.usuarios up
                ON up.id = p.usuario_id

            WHERE r.medico_id = :medico_id
              AND r.paciente_id = :paciente_id

              AND um.id = :usuario_id
              AND um.rol = 'medico'
              AND um.estado IS TRUE
              AND m.estado_verificacion = 'verificado'

              AND up.rol = 'paciente'
              AND up.estado IS TRUE

              AND r.estado = 'activa'
              AND r.fecha_respuesta IS NOT NULL
              AND r.fecha_respuesta <= statement_timestamp()
              AND r.fecha_revocacion IS NULL

            FOR SHARE OF r, p, up, m, um
        """),
        {
            "medico_id": medico_id,
            "usuario_id": usuario_id,
            "paciente_id": paciente_id,
        },
    ).mappings().one_or_none()

    return dict(resultado) if resultado else None
