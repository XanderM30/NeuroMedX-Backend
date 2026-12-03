from uuid import UUID

from fastapi import HTTPException

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database.bloqueos_clinicos import (
    bloquear_acceso_clinico,
)

from app.database.relaciones import (
    obtener_vinculacion_activa,
)

from app.database.consentimientos import (
    obtener_consentimiento_vigente,
)


def denegar_comunicacion():

    raise HTTPException(
        status_code=403,
        detail="No existe autorizacion para esta comunicacion",
    )


def autorizar_comunicacion(
    connection: Connection,
    perfil: dict,
    relacion_id: UUID,
    permiso: str,
) -> dict:

    versiones_permitidas = {
        "comunicacion_mensajes": ("1.1", "1.2"),
        "comunicacion_videollamadas": ("1.2",),
    }

    if permiso not in versiones_permitidas:
        raise ValueError("Permiso de comunicacion desconocido")

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    usuario = perfil.get("usuario", {})
    rol = usuario.get("rol")

    if rol not in ("medico", "paciente"):
        denegar_comunicacion()

    if usuario.get("estado") is not True:
        denegar_comunicacion()

    participante = perfil.get(rol, {})

    try:

        usuario_id = UUID(str(usuario["id"]))

        participante_id = UUID(
            str(participante["id"])
        )

        participante_usuario_id = UUID(
            str(participante["usuario_id"])
        )

        relacion_id = UUID(str(relacion_id))

    except (KeyError, ValueError, TypeError):
        denegar_comunicacion()

    if usuario_id != participante_usuario_id:
        denegar_comunicacion()

    if (
        rol == "medico"
        and participante.get("estado_verificacion")
        != "verificado"
    ):
        denegar_comunicacion()

    relacion = connection.execute(
        text("""
            SELECT
                r.id,
                r.medico_id,
                r.paciente_id

            FROM public.relaciones_medico_paciente r

            JOIN public.medicos m
                ON m.id = r.medico_id

            JOIN public.pacientes p
                ON p.id = r.paciente_id

            WHERE r.id = :relacion_id

              AND (
                  (
                      :rol = 'medico'
                      AND m.id = :participante_id
                      AND m.usuario_id = :usuario_id
                  )
                  OR
                  (
                      :rol = 'paciente'
                      AND p.id = :participante_id
                      AND p.usuario_id = :usuario_id
                  )
              )
        """),
        {
            "relacion_id": relacion_id,
            "rol": rol,
            "participante_id": participante_id,
            "usuario_id": usuario_id,
        },
    ).mappings().one_or_none()

    if relacion is None:
        denegar_comunicacion()

    medico_id = relacion["medico_id"]
    paciente_id = relacion["paciente_id"]

    bloquear_acceso_clinico(
        connection,
        medico_id,
        paciente_id,
    )

    vinculacion = obtener_vinculacion_activa(
        connection,
        medico_id,
        paciente_id,
    )

    if (
        vinculacion is None
        or vinculacion["relacion_id"] != relacion_id
    ):
        denegar_comunicacion()

    cuentas = connection.execute(
        text("""
            SELECT
                m.usuario_id AS medico_usuario_id,
                p.usuario_id AS paciente_usuario_id

            FROM public.medicos m

            JOIN public.usuarios um
                ON um.id = m.usuario_id

            JOIN public.pacientes p
                ON p.id = :paciente_id

            JOIN public.usuarios up
                ON up.id = p.usuario_id

            WHERE m.id = :medico_id

              AND m.estado_verificacion = 'verificado'

              AND um.rol = 'medico'
              AND um.estado IS TRUE

              AND up.rol = 'paciente'
              AND up.estado IS TRUE

            FOR SHARE OF m, p, um, up
        """),
        {
            "medico_id": medico_id,
            "paciente_id": paciente_id,
        },
    ).mappings().one_or_none()

    if cuentas is None:
        denegar_comunicacion()

    if cuentas[f"{rol}_usuario_id"] != usuario_id:
        denegar_comunicacion()

    consentimiento = obtener_consentimiento_vigente(
        connection,
        relacion_id,
        paciente_id,
    )

    if (
        consentimiento is None
        or consentimiento.get("version")
        not in versiones_permitidas[permiso]
    ):
        denegar_comunicacion()

    if (
        consentimiento["permisos"].get(
            permiso
        ) is not True
    ):
        denegar_comunicacion()

    destinatario_id = (
        cuentas["paciente_usuario_id"]
        if rol == "medico"
        else cuentas["medico_usuario_id"]
    )

    return {
        "usuario_id": usuario_id,
        "destinatario_id": destinatario_id,
        "rol": rol,
        "relacion_id": relacion_id,
        "medico_id": medico_id,
        "paciente_id": paciente_id,
        "consentimiento_id": consentimiento["id"],
    }