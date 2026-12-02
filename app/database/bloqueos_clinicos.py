from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


def bloquear_acceso_clinico(
    connection: Connection,
    medico_id: UUID,
    paciente_id: UUID,
) -> None:
    """
    Adquiere un bloqueo consultivo transaccional
    para una pareja medico-paciente.

    Todas las operaciones que consulten o modifiquen
    la autorizacion de esta pareja deben utilizar
    el mismo mecanismo.

    El bloqueo se libera automaticamente al confirmar
    o revertir la transaccion.
    """

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    if connection.get_isolation_level() != "READ COMMITTED":
        raise RuntimeError(
            "Se requiere aislamiento READ COMMITTED"
        )

    medico_id = UUID(str(medico_id))
    paciente_id = UUID(str(paciente_id))

    clave = (
        f"neuromedx:clinica:v1:"
        f"{medico_id}:{paciente_id}"
    )

    connection.execute(
        text("""
            SELECT set_config(
                'lock_timeout',
                '3000ms',
                true
            )
        """)
    )

    connection.execute(
        text("""
            SELECT pg_advisory_xact_lock(
                hashtextextended(
                    CAST(:clave AS text),
                    0
                )
            )
        """),
        {"clave": clave},
    )