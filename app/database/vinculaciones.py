import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database.bloqueos_clinicos import bloquear_acceso_clinico
from app.database.consentimientos import PERMISOS_CLINICOS

from app.notificaciones.eventos import notificar_evento


class VinculacionNoDisponible(Exception):
    pass


class EstadoVinculacionInvalido(Exception):
    pass




def notificar_participante(
    c,
    relacion,
    rol_destinatario,
    evento,
):

    if rol_destinatario == "medico":

        consulta = """
            SELECT usuario_id
            FROM public.medicos
            WHERE id = :id
        """

        identificador = relacion["medico_id"]

    elif rol_destinatario == "paciente":

        consulta = """
            SELECT usuario_id
            FROM public.pacientes
            WHERE id = :id
        """

        identificador = relacion["paciente_id"]

    else:

        raise ValueError("Destinatario no valido")

    usuario_id = c.execute(
        text(consulta),
        {"id": identificador},
    ).scalar_one()

    return notificar_evento(
        c,
        usuario_id,
        evento,
        relacion["id"],
    )


def validar_participantes(c, medico_id, paciente_id):
    fila = c.execute(text("""
        SELECT m.id
        FROM public.medicos m
        JOIN public.usuarios um ON um.id = m.usuario_id
        JOIN public.pacientes p ON p.id = :paciente_id
        JOIN public.usuarios up ON up.id = p.usuario_id
        WHERE m.id = :medico_id
          AND m.estado_verificacion = 'verificado'
          AND um.rol = 'medico'
          AND um.estado IS TRUE
          AND up.rol = 'paciente'
          AND up.estado IS TRUE
        FOR SHARE OF m, um, p, up
    """), {
        "medico_id": medico_id,
        "paciente_id": paciente_id,
    }).first()

    if fila is None:
        raise VinculacionNoDisponible()


def crear_solicitud(
    c: Connection,
    medico_id: UUID,
    correo_paciente: str,
) -> dict:
    pacientes = c.execute(text("""
        SELECT p.id
        FROM public.pacientes p
        JOIN public.usuarios u ON u.id = p.usuario_id
        WHERE lower(u.correo) = :correo
          AND u.rol = 'paciente'
          AND u.estado IS TRUE
        LIMIT 2
    """), {
        "correo": correo_paciente.strip().lower(),
    }).scalars().all()

    if len(pacientes) != 1:
        raise VinculacionNoDisponible()

    paciente_id = pacientes[0]

    bloquear_acceso_clinico(c, medico_id, paciente_id)
    validar_participantes(c, medico_id, paciente_id)

    existente = c.execute(text("""
        SELECT id, estado
        FROM public.relaciones_medico_paciente
        WHERE medico_id = :medico_id
          AND paciente_id = :paciente_id
          AND estado IN ('pendiente', 'activa')
    """), {
        "medico_id": medico_id,
        "paciente_id": paciente_id,
    }).mappings().one_or_none()

    if existente:
        raise EstadoVinculacionInvalido()

    fila = c.execute(text("""
        INSERT INTO public.relaciones_medico_paciente (
            medico_id, paciente_id, estado
        )
        VALUES (
            :medico_id, :paciente_id, 'pendiente'
        )
        RETURNING id, medico_id, paciente_id,
                  estado, fecha_solicitud
    """), {
        "medico_id": medico_id,
        "paciente_id": paciente_id,
    }).mappings().one()

    notificar_participante(
        c,
        dict(fila),
        "paciente",
        "solicitud_medico",
    )

    return dict(fila)


def obtener_relacion_propia(
    c: Connection,
    relacion_id: UUID,
    actor_id: UUID,
    rol: str,
) -> dict:
    if rol not in ("medico", "paciente"):
        raise VinculacionNoDisponible()

    parametros = {
        "relacion_id": relacion_id,
        "actor_id": actor_id,
        "rol": rol,
    }

    consulta = """
        SELECT id, medico_id, paciente_id, estado,
               fecha_solicitud, fecha_respuesta,
               fecha_revocacion
        FROM public.relaciones_medico_paciente
        WHERE id = :relacion_id
          AND (
              (:rol = 'medico' AND medico_id = :actor_id)
              OR
              (:rol = 'paciente' AND paciente_id = :actor_id)
          )
    """

    fila = c.execute(
        text(consulta), parametros
    ).mappings().one_or_none()

    if fila is None:
        raise VinculacionNoDisponible()

    bloquear_acceso_clinico(
        c, fila["medico_id"], fila["paciente_id"]
    )

    fila = c.execute(
        text(consulta + " FOR UPDATE"),
        parametros,
    ).mappings().one_or_none()

    if fila is None:
        raise VinculacionNoDisponible()

    return dict(fila)


def guardar_permisos(
    c: Connection,
    relacion: dict,
    permisos: dict,
    version: str,
) -> None:
    if not c.in_transaction():
        raise RuntimeError("Se requiere una transaccion activa")

    permisos_admitidos = PERMISOS_CLINICOS | {
        "comunicacion_mensajes",
        "comunicacion_videollamadas",
    }

    claves = set(permisos)

    if (
        not PERMISOS_CLINICOS.issubset(claves)
        or not claves.issubset(permisos_admitidos)
    ):
        raise ValueError("Permisos incompletos o desconocidos")

    if any(type(v) is not bool for v in permisos.values()):
        raise ValueError("Permisos invalidos")

    if version not in ("1.0", "1.1", "1.2"):
        raise ValueError("Version de consentimiento invalida")

    permisos = dict(permisos)

    comunicacion = permisos.get(
        "comunicacion_mensajes",
        False,
    )

    if version == "1.0":

        if comunicacion:
            raise ValueError(
                "La mensajeria requiere consentimiento 1.1"
            )

        permisos.pop("comunicacion_mensajes", None)

    else:

        permisos["comunicacion_mensajes"] = comunicacion

    videollamadas = permisos.get(
        "comunicacion_videollamadas",
        False,
    )

    if version != "1.2":

        if videollamadas:
            raise ValueError(
                "Las videollamadas requieren consentimiento 1.2"
            )

        permisos.pop(
            "comunicacion_videollamadas",
            None,
        )

    else:

        permisos["comunicacion_videollamadas"] = videollamadas

    parametros = {
        "relacion_id": relacion["id"],
        "paciente_id": relacion["paciente_id"],
        "version": version,
        "permisos_json": json.dumps(permisos),
        **permisos,
    }

    c.execute(text("""
        INSERT INTO public.permisos_relacion (
            relacion_id,
            consultar_mediciones,
            consultar_antecedentes,
            consultar_reportes,
            consultar_resultados_ia
        )
        VALUES (
            :relacion_id,
            :consultar_mediciones,
            :consultar_antecedentes,
            :consultar_reportes,
            :consultar_resultados_ia
        )
        ON CONFLICT (relacion_id) DO UPDATE SET
            consultar_mediciones = EXCLUDED.consultar_mediciones,
            consultar_antecedentes = EXCLUDED.consultar_antecedentes,
            consultar_reportes = EXCLUDED.consultar_reportes,
            consultar_resultados_ia = EXCLUDED.consultar_resultados_ia,
            fecha_actualizacion = statement_timestamp()
    """), parametros)

    c.execute(text("""
        UPDATE public.consentimientos
        SET estado = 'reemplazado'
        WHERE relacion_id = :relacion_id
          AND paciente_id = :paciente_id
          AND estado = 'aceptado'
    """), parametros)

    c.execute(text("""
        INSERT INTO public.consentimientos (
            relacion_id,
            paciente_id,
            version,
            permisos,
            estado,
            fecha_aceptacion
        )
        VALUES (
            :relacion_id,
            :paciente_id,
            :version,
            CAST(:permisos_json AS jsonb),
            'aceptado',
            statement_timestamp()
        )
    """), parametros)


def aceptar_solicitud(
    c: Connection,
    relacion_id: UUID,
    paciente_id: UUID,
    permisos: dict,
    version: str,
) -> dict:
    relacion = obtener_relacion_propia(
        c, relacion_id, paciente_id, "paciente"
    )

    if relacion["estado"] != "pendiente":
        raise EstadoVinculacionInvalido()

    validar_participantes(
        c, relacion["medico_id"], paciente_id
    )

    guardar_permisos(c, relacion, permisos, version)

    fila = c.execute(text("""
        UPDATE public.relaciones_medico_paciente
        SET estado = 'activa',
            fecha_respuesta = statement_timestamp()
        WHERE id = :id
        RETURNING id, medico_id, paciente_id,
                  estado, fecha_respuesta
    """), {"id": relacion_id}).mappings().one()

    notificar_participante(
        c,
        relacion,
        "medico",
        "solicitud_aceptada",
    )

    return dict(fila)


def actualizar_permisos(
    c: Connection,
    relacion_id: UUID,
    paciente_id: UUID,
    permisos: dict,
    version: str,
) -> dict:
    relacion = obtener_relacion_propia(
        c, relacion_id, paciente_id, "paciente"
    )

    if relacion["estado"] != "activa":
        raise EstadoVinculacionInvalido()

    validar_participantes(
        c, relacion["medico_id"], paciente_id
    )

    guardar_permisos(c, relacion, permisos, version)

    if (
        version != "1.2"
        or permisos.get("comunicacion_videollamadas") is not True
    ):

        from app.database.videollamadas import (
            cerrar_llamadas_relacion,
        )

        cerrar_llamadas_relacion(
            c,
            relacion_id,
        )

    return {
        "id": relacion_id,
        "estado": "activa",
        "permisos": permisos,
        "version_consentimiento": version,
    }


def cerrar_solicitud(
    c: Connection,
    relacion_id: UUID,
    actor_id: UUID,
    rol: str,
) -> dict:
    relacion = obtener_relacion_propia(
        c, relacion_id, actor_id, rol
    )

    if relacion["estado"] != "pendiente":
        raise EstadoVinculacionInvalido()

    estado = "rechazada" if rol == "paciente" else "expirada"

    fila = c.execute(text("""
        UPDATE public.relaciones_medico_paciente
        SET estado = :estado,
            fecha_respuesta = statement_timestamp()
        WHERE id = :id
        RETURNING id, estado, fecha_respuesta
    """), {
        "id": relacion_id,
        "estado": estado,
    }).mappings().one()

    if estado == "rechazada":

        notificar_participante(
            c,
            relacion,
            "medico",
            "solicitud_rechazada",
        )

    return dict(fila)


def revocar_vinculacion(
    c: Connection,
    relacion_id: UUID,
    actor_id: UUID,
    rol: str,
    motivo: str | None = None,
) -> dict:
    relacion = obtener_relacion_propia(
        c, relacion_id, actor_id, rol
    )

    if relacion["estado"] != "activa":
        raise EstadoVinculacionInvalido()

    c.execute(text("""
        UPDATE public.permisos_relacion
        SET consultar_mediciones = false,
            consultar_antecedentes = false,
            consultar_reportes = false,
            consultar_resultados_ia = false,
            fecha_actualizacion = statement_timestamp()
        WHERE relacion_id = :id
    """), {"id": relacion_id})

    c.execute(text("""
        UPDATE public.consentimientos
        SET estado = 'revocado',
            fecha_revocacion = statement_timestamp(),
            motivo_revocacion = :motivo
        WHERE relacion_id = :id
          AND estado = 'aceptado'
    """), {
        "id": relacion_id,
        "motivo": motivo,
    })

    fila = c.execute(text("""
        UPDATE public.relaciones_medico_paciente
        SET estado = 'revocada',
            fecha_revocacion = statement_timestamp()
        WHERE id = :id
        RETURNING id, estado, fecha_revocacion
    """), {"id": relacion_id}).mappings().one()

    from app.database.videollamadas import (
        cerrar_llamadas_relacion,
    )

    cerrar_llamadas_relacion(
        c,
        relacion_id,
    )

    destinatario = (
        "paciente" if rol == "medico"
        else "medico"
    )

    notificar_participante(
        c,
        relacion,
        destinatario,
        "consentimiento_revocado",
    )

    return dict(fila)