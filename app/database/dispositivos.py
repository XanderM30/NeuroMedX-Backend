from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


class DispositivoNoDisponibleError(Exception):
    pass


def registrar_dispositivo(
    connection: Connection,
    paciente_id: UUID,
    identificador: str,
    nombre: str,
    modelo: str | None = None,
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    resultado = connection.execute(
        text("""
            INSERT INTO public.dispositivos (
                paciente_id,
                identificador,
                nombre,
                modelo,
                estado
            )
            SELECT
                p.id,
                :identificador,
                :nombre,
                :modelo,
                'activo'
            FROM public.pacientes p
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE p.id = :paciente_id
              AND u.estado IS TRUE
              AND u.rol = 'paciente'

            ON CONFLICT (identificador)
            DO NOTHING

            RETURNING
                id,
                paciente_id,
                identificador,
                nombre,
                modelo,
                estado,
                fecha_registro,
                ultima_conexion
        """),
        {
            "paciente_id": paciente_id,
            "identificador": identificador,
            "nombre": nombre,
            "modelo": modelo,
        },
    ).mappings().one_or_none()

    if resultado is not None:
        return {
            **dict(resultado),
            "existente": False,
        }

    existente = connection.execute(
        text("""
            SELECT
                d.id,
                d.paciente_id,
                d.identificador,
                d.nombre,
                d.modelo,
                d.estado,
                d.fecha_registro,
                d.ultima_conexion
            FROM public.dispositivos d
            JOIN public.pacientes p
                ON p.id = d.paciente_id
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE d.identificador = :identificador
              AND d.paciente_id = :paciente_id
              AND d.estado = 'activo'
              AND u.estado IS TRUE
              AND u.rol = 'paciente'
        """),
        {
            "identificador": identificador,
            "paciente_id": paciente_id,
        },
    ).mappings().one_or_none()

    if existente is None:
        raise DispositivoNoDisponibleError(
            "El dispositivo no esta disponible"
        )

    return {
        **dict(existente),
        "existente": True,
    }


def consultar_dispositivos_paciente(
    connection: Connection,
    paciente_id: UUID,
) -> list[dict]:

    resultados = connection.execute(
        text("""
            SELECT
                d.id,
                d.identificador,
                d.nombre,
                d.modelo,
                d.estado,
                d.fecha_registro,
                d.ultima_conexion
            FROM public.dispositivos d
            JOIN public.pacientes p
                ON p.id = d.paciente_id
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE d.paciente_id = :paciente_id
              AND u.estado IS TRUE
              AND u.rol = 'paciente'
            ORDER BY d.fecha_registro DESC, d.id
        """),
        {"paciente_id": paciente_id},
    ).mappings().all()

    return [dict(fila) for fila in resultados]


def obtener_dispositivo_activo(
    connection: Connection,
    paciente_id: UUID,
    dispositivo_id: UUID,
) -> dict | None:

    resultado = connection.execute(
        text("""
            SELECT
                d.id,
                d.paciente_id,
                d.identificador,
                d.estado
            FROM public.dispositivos d
            JOIN public.pacientes p
                ON p.id = d.paciente_id
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE d.id = :dispositivo_id
              AND d.paciente_id = :paciente_id
              AND d.estado = 'activo'
              AND u.estado IS TRUE
              AND u.rol = 'paciente'
            FOR NO KEY UPDATE OF d FOR SHARE OF u
        """),
        {
            "paciente_id": paciente_id,
            "dispositivo_id": dispositivo_id,
        },
    ).mappings().one_or_none()

    return dict(resultado) if resultado else None