from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


def obtener_vinculacion_activa(
    connection: Connection,
    medico_id: UUID,
    paciente_id: UUID,
) -> dict | None:
    """
    Recupera una vinculacion medico-paciente activa.

    Comprueba el estado de ambas cuentas y la
    verificacion profesional del medico.

    Los permisos inexistentes se interpretan como
    denegados.
    """

    resultado = connection.execute(
        text("""
            SELECT
                r.id AS relacion_id,
                r.medico_id,
                r.paciente_id,
                r.estado,
                r.fecha_solicitud,
                r.fecha_respuesta,

                COALESCE(
                    pr.consultar_mediciones,
                    false
                ) AS consultar_mediciones,

                COALESCE(
                    pr.consultar_antecedentes,
                    false
                ) AS consultar_antecedentes,

                COALESCE(
                    pr.consultar_reportes,
                    false
                ) AS consultar_reportes,

                COALESCE(
                    pr.consultar_resultados_ia,
                    false
                ) AS consultar_resultados_ia

            FROM public.relaciones_medico_paciente r

            INNER JOIN public.medicos m
                ON m.id = r.medico_id

            INNER JOIN public.usuarios um
                ON um.id = m.usuario_id

            INNER JOIN public.pacientes p
                ON p.id = r.paciente_id

            INNER JOIN public.usuarios up
                ON up.id = p.usuario_id

            LEFT JOIN public.permisos_relacion pr
                ON pr.relacion_id = r.id

            WHERE r.medico_id = :medico_id
              AND r.paciente_id = :paciente_id
              AND r.estado = 'activa'
              AND r.fecha_respuesta IS NOT NULL
              AND r.fecha_respuesta <= statement_timestamp()
              AND r.fecha_revocacion IS NULL
              AND m.estado_verificacion = 'verificado'
              AND um.rol = 'medico'
              AND um.estado IS TRUE
              AND up.rol = 'paciente'
              AND up.estado IS TRUE
        """),
        {
            "medico_id": medico_id,
            "paciente_id": paciente_id,
        },
    ).mappings().one_or_none()

    return dict(resultado) if resultado else None