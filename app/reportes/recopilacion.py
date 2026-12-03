import json

from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.auth.clinica import (
    autorizar_acceso_clinico,
)

from app.database.auditoria import (
    registrar_acceso_clinico,
)

from app.database.expedientes import (
    consultar_expediente,
)

from app.database.mediciones import (
    consultar_resumen_mediciones,
)

from app.routers.medicos import (
    verificar_medico_activo,
)


PERMISOS_SECCIONES = {
    "antecedentes": "consultar_antecedentes",
    "mediciones": "consultar_mediciones",
    "resultados_ia": "consultar_resultados_ia",
}


def formatear_fecha(valor: datetime) -> str:

    return valor.astimezone(
        ZoneInfo("America/Mexico_City")
    ).strftime("%d/%m/%Y %H:%M")


def recopilar_datos_reporte(
    connection: Connection,
    perfil_medico: dict,
    paciente_id: UUID,
    folio: UUID,
    dias: int,
    secciones: list[str],
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    if type(dias) is not int or not 1 <= dias <= 31:
        raise ValueError("Periodo no valido")

    if (
        not secciones
        or len(secciones) != len(set(secciones))
        or not set(secciones).issubset(
            PERMISOS_SECCIONES
        )
    ):
        raise ValueError("Secciones no validas")

    autorizaciones = [
        autorizar_acceso_clinico(
            connection,
            perfil_medico,
            paciente_id,
            "consultar_reportes",
        )
    ]

    for seccion in secciones:

        autorizaciones.append(
            autorizar_acceso_clinico(
                connection,
                perfil_medico,
                paciente_id,
                PERMISOS_SECCIONES[seccion],
            )
        )

    medico_id, usuario_id = verificar_medico_activo(
        connection,
        perfil_medico,
    )

    paciente = connection.execute(text("""
        SELECT
            p.id,
            u.nombre,
            u.apellido
        FROM public.pacientes p
        JOIN public.usuarios u
            ON u.id = p.usuario_id
        WHERE p.id = :paciente_id
          AND u.estado IS TRUE
          AND u.rol = 'paciente'
        FOR SHARE OF p, u
    """), {
        "paciente_id": paciente_id,
    }).mappings().one_or_none()

    if paciente is None:
        raise HTTPException(
            status_code=403,
            detail="Paciente no autorizado",
        )

    medico = connection.execute(text("""
        SELECT
            u.nombre,
            u.apellido,
            m.especialidad
        FROM public.medicos m
        JOIN public.usuarios u
            ON u.id = m.usuario_id
        WHERE m.id = :medico_id
          AND u.id = :usuario_id
          AND u.estado IS TRUE
          AND u.rol = 'medico'
          AND m.estado_verificacion = 'verificado'
    """), {
        "medico_id": medico_id,
        "usuario_id": usuario_id,
    }).mappings().one_or_none()

    if medico is None:
        raise HTTPException(
            status_code=403,
            detail="Medico no autorizado",
        )

    hasta = datetime.now(timezone.utc)
    desde = hasta - timedelta(days=dias)

    datos = {
        "folio": str(folio),
        "paciente": (
            f"{paciente['nombre']} "
            f"{paciente['apellido']}"
        ),
        "medico": (
            f"{medico['nombre']} "
            f"{medico['apellido']}"
        ),
        "especialidad": medico["especialidad"],
        "fecha": formatear_fecha(hasta),
        "desde": formatear_fecha(desde),
        "hasta": formatear_fecha(hasta),
        "periodo_desde": desde,
        "periodo_hasta": hasta,
    }

    if "antecedentes" in secciones:

        datos["antecedentes"] = consultar_expediente(
            connection,
            paciente_id,
        )

    if "mediciones" in secciones:

        datos["mediciones"] = (
            consultar_resumen_mediciones(
                connection=connection,
                paciente_id=paciente_id,
                desde=desde,
                hasta=hasta,
            )
        )

    if "resultados_ia" in secciones:

        filas = connection.execute(text("""
            SELECT
                id,
                tipo_modelo,
                version_modelo,
                resultado,
                fecha_ejecucion
            FROM public.resultados_ia
            WHERE paciente_id = :paciente_id
              AND estado = 'completado'
              AND tipo_modelo <> 'OCR'
              AND fecha_ejecucion >= :desde
              AND fecha_ejecucion <= :hasta
            ORDER BY fecha_ejecucion DESC, id DESC
            LIMIT 101
        """), {
            "paciente_id": paciente_id,
            "desde": desde,
            "hasta": hasta,
        }).mappings().all()

        if len(filas) > 100:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Demasiados resultados de IA. "
                    "Selecciona un periodo menor."
                ),
            )

        resultados = []

        for fila in filas:

            descripcion = json.dumps(
                fila["resultado"],
                ensure_ascii=False,
                default=str,
            )

            if len(descripcion) > 10000:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Un resultado supera el limite "
                        "admitido para reportes."
                    ),
                )

            resultados.append({
                "descripcion": descripcion,
                "modelo": (
                    f"{fila['tipo_modelo']} "
                    f"{fila['version_modelo']}"
                ),
                "fecha": formatear_fecha(
                    fila["fecha_ejecucion"]
                ),
            })

        datos["resultados_ia"] = resultados

    for autorizacion in autorizaciones:

        registrar_acceso_clinico(
            connection,
            autorizacion,
        )

    return datos