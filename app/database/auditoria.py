import json

from sqlalchemy import text
from sqlalchemy.engine import Connection


def registrar_acceso_clinico(
    connection: Connection,
    autorizacion: dict,
) -> None:
    """
    Registra una consulta clinica autorizada.

    Debe ejecutarse dentro de la misma transaccion
    que la autorizacion y la consulta de datos.
    """

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    descripcion = json.dumps(
        {
            "medico_id": str(
                autorizacion["medico_id"]
            ),
            "paciente_id": str(
                autorizacion["paciente_id"]
            ),
            "relacion_id": str(
                autorizacion["relacion_id"]
            ),
            "consentimiento_id": str(
                autorizacion["consentimiento_id"]
            ),
            "version_consentimiento":
                autorizacion["version_consentimiento"],
            "permiso": autorizacion["permiso"],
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
                'consulta_clinica',
                :descripcion,
                statement_timestamp()
            )
        """),
        {
            "usuario_id": autorizacion["usuario_id"],
            "descripcion": descripcion,
        },
    )