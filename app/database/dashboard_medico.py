from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


def consultar_dashboard_medico(
    connection: Connection,
    medico_id: UUID,
    usuario_id: UUID,
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    parametros = {
        "medico_id": medico_id,
        "usuario_id": usuario_id,
    }

    datos = connection.execute(
        text("""
            WITH medico_autorizado AS (
                SELECT m.id
                FROM public.medicos m
                JOIN public.usuarios u
                    ON u.id = m.usuario_id
                WHERE m.id = :medico_id
                  AND u.id = :usuario_id
                  AND u.rol = 'medico'
                  AND u.estado IS TRUE
                  AND m.estado_verificacion = 'verificado'
            ),
            relaciones AS (
                SELECT
                    r.id,
                    r.paciente_id,
                    r.estado,
                    r.fecha_respuesta,
                    r.fecha_revocacion
                FROM public.relaciones_medico_paciente r
                JOIN medico_autorizado m
                    ON m.id = r.medico_id
                JOIN public.pacientes p
                    ON p.id = r.paciente_id
                JOIN public.usuarios u
                    ON u.id = p.usuario_id
                WHERE u.rol = 'paciente'
                  AND u.estado IS TRUE
            ),
            activos AS (
                SELECT id, paciente_id
                FROM relaciones
                WHERE estado = 'activa'
                  AND fecha_respuesta IS NOT NULL
                  AND fecha_respuesta <= statement_timestamp()
                  AND fecha_revocacion IS NULL
            ),
            autorizados AS (
                SELECT DISTINCT a.paciente_id

                FROM activos a

                JOIN public.permisos_relacion pr
                    ON pr.relacion_id = a.id

                JOIN LATERAL (
                    SELECT
                        c.id,
                        c.estado,
                        c.permisos,
                        c.fecha_aceptacion,
                        c.fecha_revocacion
                    FROM public.consentimientos c
                    WHERE c.relacion_id = a.id
                      AND c.paciente_id = a.paciente_id
                    ORDER BY
                        c.fecha_aceptacion DESC,
                        c.id DESC
                    LIMIT 1
                ) c ON true

                WHERE pr.consultar_mediciones IS TRUE
                  AND c.estado = 'aceptado'
                  AND c.fecha_revocacion IS NULL
                  AND c.fecha_aceptacion
                      <= statement_timestamp()

                  AND jsonb_typeof(c.permisos) = 'object'

                  AND (
                      c.permisos -> 'consultar_mediciones'
                  ) = 'true'::jsonb

                  AND NOT EXISTS (
                      SELECT 1
                      FROM public.consentimientos otro
                      WHERE otro.relacion_id = a.id
                        AND otro.paciente_id = a.paciente_id
                        AND otro.fecha_aceptacion =
                            c.fecha_aceptacion
                        AND otro.id <> c.id
                  )
            ),
            dispositivos AS (
                SELECT COUNT(*) AS cantidad
                FROM public.dispositivos d
                JOIN autorizados a
                    ON a.paciente_id = d.paciente_id
                WHERE d.estado = 'activo'
            ),
            calendario AS (
                SELECT generate_series(
                    (
                        statement_timestamp()
                        AT TIME ZONE 'America/Mexico_City'
                    )::date - 6,
                    (
                        statement_timestamp()
                        AT TIME ZONE 'America/Mexico_City'
                    )::date,
                    interval '1 day'
                )::date AS fecha
            ),
            mediciones AS (
                SELECT
                    (
                        m.fecha_medicion
                        AT TIME ZONE 'America/Mexico_City'
                    )::date AS fecha,
                    m.tipo_medicion
                FROM public.mediciones m
                JOIN autorizados a
                    ON a.paciente_id = m.paciente_id
                WHERE m.tipo_medicion IN (
                    'frecuencia_cardiaca',
                    'spo2'
                )
                  AND m.fecha_medicion >= (
                      (
                          statement_timestamp()
                          AT TIME ZONE 'America/Mexico_City'
                      )::date - 6
                  )::timestamp
                      AT TIME ZONE 'America/Mexico_City'

                  AND m.fecha_medicion
                      <= statement_timestamp()
            ),
            actividad AS (
                SELECT
                    c.fecha,
                    COUNT(m.tipo_medicion) FILTER (
                        WHERE m.tipo_medicion =
                            'frecuencia_cardiaca'
                    ) AS frecuencia_cardiaca,
                    COUNT(m.tipo_medicion) FILTER (
                        WHERE m.tipo_medicion = 'spo2'
                    ) AS spo2,
                    COUNT(m.tipo_medicion) AS total
                FROM calendario c
                LEFT JOIN mediciones m
                    ON m.fecha = c.fecha
                GROUP BY c.fecha
            )
            SELECT
                (SELECT COUNT(*) FROM activos)
                    AS pacientes_vinculados,

                (
                    SELECT COUNT(*)
                    FROM relaciones
                    WHERE estado = 'pendiente'
                ) AS solicitudes_pendientes,

                (SELECT COUNT(*) FROM autorizados)
                    AS pacientes_con_monitoreo,

                (SELECT cantidad FROM dispositivos)
                    AS dispositivos_activos,

                (
                    SELECT COUNT(*)
                    FROM mediciones
                ) AS mediciones_ultimos_7_dias,

                (
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'fecha', fecha,
                            'frecuencia_cardiaca',
                                frecuencia_cardiaca,
                            'spo2', spo2,
                            'total', total
                        )
                        ORDER BY fecha
                    )
                    FROM actividad
                ) AS actividad_mediciones
        """),
        parametros,
    ).mappings().one()

    return {
        "pacientes_vinculados": int(
            datos["pacientes_vinculados"]
        ),
        "solicitudes_pendientes": int(
            datos["solicitudes_pendientes"]
        ),
        "pacientes_con_monitoreo": int(
            datos["pacientes_con_monitoreo"]
        ),
        "dispositivos_activos": int(
            datos["dispositivos_activos"]
        ),
        "mediciones_ultimos_7_dias": int(
            datos["mediciones_ultimos_7_dias"]
        ),
        "actividad_mediciones": (
            datos["actividad_mediciones"] or []
        ),
    }