from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


PERMISOS_CLINICOS = frozenset({
    "consultar_mediciones",
    "consultar_antecedentes",
    "consultar_reportes",
    "consultar_resultados_ia",
})


def obtener_consentimiento_vigente(
    connection: Connection,
    relacion_id: UUID,
    paciente_id: UUID,
) -> dict | None:
    """
    Recupera el consentimiento mas reciente.

    Si el ultimo consentimiento fue revocado,
    reemplazado, tiene una fecha futura o resulta
    ambiguo, se deniega el acceso.
    """

    resultados = connection.execute(
        text("""
            SELECT
                id,
                relacion_id,
                paciente_id,
                version,
                permisos,
                estado,
                fecha_aceptacion,
                fecha_revocacion,
                fecha_aceptacion <= statement_timestamp()
                    AS fecha_valida

            FROM public.consentimientos

            WHERE relacion_id = :relacion_id
              AND paciente_id = :paciente_id

            ORDER BY
                fecha_aceptacion DESC,
                id DESC

            LIMIT 2
        """),
        {
            "relacion_id": relacion_id,
            "paciente_id": paciente_id,
        },
    ).mappings().all()

    if not resultados:
        return None

    consentimiento = dict(resultados[0])

    if (
        len(resultados) > 1
        and resultados[0]["fecha_aceptacion"]
        == resultados[1]["fecha_aceptacion"]
    ):
        return None

    if consentimiento["estado"] != "aceptado":
        return None

    if consentimiento["fecha_revocacion"] is not None:
        return None

    if consentimiento["fecha_valida"] is not True:
        return None

    if not isinstance(consentimiento["permisos"], dict):
        return None

    return consentimiento


def consentimiento_autoriza(
    consentimiento: dict | None,
    permiso: str,
) -> bool:
    """
    Comprueba que el consentimiento incluya
    explicitamente el permiso solicitado.

    No se aceptan valores equivalentes como
    numeros o cadenas de texto.
    """

    if permiso not in PERMISOS_CLINICOS:
        return False

    if consentimiento is None:
        return False

    permisos = consentimiento.get("permisos")

    if not isinstance(permisos, dict):
        return False

    return permisos.get(permiso) is True