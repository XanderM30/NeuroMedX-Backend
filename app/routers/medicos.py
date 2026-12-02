from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.medicos import obtener_medico_verificado

from app.auth.clinica import autorizar_acceso_clinico

from app.database.connection import engine

from app.database.pacientes_medico import (
    consultar_pacientes_vinculados,
)

from app.database.mediciones import (
    consultar_mediciones_paciente,
    consultar_ultimas_mediciones,
    consultar_resumen_mediciones,
)

from app.database.dispositivos import (
    consultar_dispositivos_paciente,
)

from app.database.auditoria import (
    registrar_acceso_clinico,
)

from app.esquemas.mediciones import (
    RespuestaHistorialMediciones,
    RespuestaUltimasMediciones,
    TipoMedicion,
    OrigenMedicion,
)


router = APIRouter(
    prefix="/medicos",
    tags=["Medicos"],
)


def verificar_medico_activo(connection, perfil):

    usuario_id = UUID(str(perfil["usuario"]["id"]))
    medico_id = UUID(str(perfil["medico"]["id"]))

    resultado = connection.execute(
        text("""
            SELECT m.id
            FROM public.medicos m
            JOIN public.usuarios u
                ON u.id = m.usuario_id
            WHERE m.id = :medico_id
              AND u.id = :usuario_id
              AND u.rol = 'medico'
              AND u.estado IS TRUE
              AND m.estado_verificacion = 'verificado'
            FOR SHARE OF m, u
        """),
        {
            "medico_id": medico_id,
            "usuario_id": usuario_id,
        },
    ).scalar_one_or_none()

    if resultado is None:
        raise HTTPException(
            status_code=403,
            detail="Medico no autorizado",
        )

    return medico_id, usuario_id


@router.get("/pacientes")
def listar_pacientes(
    response: Response,

    pagina: Annotated[
        int, Query(ge=1, le=10000)
    ] = 1,

    por_pagina: Annotated[
        int, Query(ge=1, le=100)
    ] = 50,

    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    try:

        with engine.begin() as connection:

            medico_id, usuario_id = (
                verificar_medico_activo(
                    connection,
                    perfil,
                )
            )

            resultado = consultar_pacientes_vinculados(
                connection=connection,
                medico_id=medico_id,
                usuario_id=usuario_id,
                pagina=pagina,
                por_pagina=por_pagina,
            )

        return resultado

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error


@router.get("/pacientes/{paciente_id}/monitoreo")
def consultar_monitoreo(
    paciente_id: UUID,

    response: Response,

    dias: Annotated[
        int, Query(ge=1, le=31)
    ] = 7,

    tipo: TipoMedicion | None = None,

    origen: OrigenMedicion | None = None,

    pagina: Annotated[
        int, Query(ge=1, le=10000)
    ] = 1,

    por_pagina: Annotated[
        int, Query(ge=1, le=100)
    ] = 50,

    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    hasta = datetime.now(timezone.utc)
    desde = hasta - timedelta(days=dias)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_acceso_clinico(
                connection=connection,
                perfil_medico=perfil,
                paciente_id=paciente_id,
                permiso="consultar_mediciones",
            )

            verificar_medico_activo(
                connection,
                perfil,
            )

            paciente_activo = connection.execute(
                text("""
                    SELECT p.id
                    FROM public.pacientes p
                    JOIN public.usuarios u
                        ON u.id = p.usuario_id
                    WHERE p.id = :paciente_id
                      AND u.estado IS TRUE
                      AND u.rol = 'paciente'
                    FOR SHARE OF p, u
                """),
                {"paciente_id": paciente_id},
            ).scalar_one_or_none()

            if paciente_activo is None:
                raise HTTPException(
                    status_code=403,
                    detail="Paciente no autorizado",
                )

            historial = consultar_mediciones_paciente(
                connection=connection,
                paciente_id=paciente_id,
                desde=desde,
                hasta=hasta,
                tipo=tipo,
                origen=origen,
                pagina=pagina,
                por_pagina=por_pagina,
            )

            ultimas = consultar_ultimas_mediciones(
                connection,
                paciente_id,
            )

            resumen = consultar_resumen_mediciones(
                connection=connection,
                paciente_id=paciente_id,
                desde=desde,
                hasta=hasta,
                tipo=tipo,
                origen=origen,
            )

            dispositivos = consultar_dispositivos_paciente(
                connection,
                paciente_id,
            )

            dispositivos_monitoreo = [
                {
                    "id": dispositivo["id"],
                    "nombre": dispositivo["nombre"],
                    "modelo": dispositivo["modelo"],
                    "estado": dispositivo["estado"],
                    "ultima_conexion":
                        dispositivo["ultima_conexion"],
                }
                for dispositivo in dispositivos
            ]

            resultado = {
                "paciente_id": paciente_id,
                "resumen": resumen,
                "dispositivos": dispositivos_monitoreo,
                "fecha_actualizacion": datetime.now(timezone.utc),
                "periodo": {
                    "desde": desde,
                    "hasta": hasta,
                    "dias": dias,
                },
                "historial": (
                    RespuestaHistorialMediciones
                    .model_validate(historial)
                ),
                "ultimas_mediciones": (
                    RespuestaUltimasMediciones
                    .model_validate(ultimas)
                ),
            }

            registrar_acceso_clinico(
                connection,
                autorizacion,
            )

        return resultado

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error


@router.get("/pacientes/{paciente_id}")
def consultar_perfil_paciente(
    paciente_id: UUID,
    response: Response,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    from app.database.pacientes_medico import (
        consultar_perfil_paciente_vinculado,
    )

    from app.database.bloqueos_clinicos import (
        bloquear_acceso_clinico,
    )

    from app.database.relaciones import (
        obtener_vinculacion_activa,
    )

    from app.database.consentimientos import (
        PERMISOS_CLINICOS,
        obtener_consentimiento_vigente,
        consentimiento_autoriza,
    )

    response.headers["Cache-Control"] = "no-store"

    medico_id = UUID(str(perfil["medico"]["id"]))

    try:

        with engine.begin() as connection:

            bloquear_acceso_clinico(
                connection,
                medico_id,
                paciente_id,
            )

            medico_id, usuario_id = verificar_medico_activo(
                connection,
                perfil,
            )

            paciente = consultar_perfil_paciente_vinculado(
                connection=connection,
                medico_id=medico_id,
                usuario_id=usuario_id,
                paciente_id=paciente_id,
            )

            if paciente is None:
                raise HTTPException(
                    status_code=403,
                    detail="Paciente no autorizado",
                )

            vinculacion = obtener_vinculacion_activa(
                connection,
                medico_id,
                paciente_id,
            )

            if vinculacion is None:
                raise HTTPException(
                    status_code=403,
                    detail="Paciente no autorizado",
                )

            consentimiento = obtener_consentimiento_vigente(
                connection,
                vinculacion["relacion_id"],
                paciente_id,
            )

            permisos = {
                permiso: (
                    vinculacion.get(permiso) is True
                    and consentimiento_autoriza(
                        consentimiento,
                        permiso,
                    )
                )
                for permiso in sorted(PERMISOS_CLINICOS)
            }

            resultado = {
                "paciente": paciente,
                "permisos": permisos,
                "consentimiento_vigente": (
                    consentimiento is not None
                ),
                "fecha_actualizacion": (
                    datetime.now(timezone.utc)
                ),
            }

        return resultado

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error


@router.get("/dashboard")
def consultar_dashboard(
    response: Response,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    from app.database.dashboard_medico import (
        consultar_dashboard_medico,
    )

    response.headers["Cache-Control"] = "no-store"

    try:

        with engine.begin() as connection:

            medico_id, usuario_id = verificar_medico_activo(
                connection,
                perfil,
            )

            estadisticas = consultar_dashboard_medico(
                connection=connection,
                medico_id=medico_id,
                usuario_id=usuario_id,
            )

            resultado = {
                "medico_id": medico_id,
                "estadisticas": {
                    "pacientes_vinculados":
                        estadisticas["pacientes_vinculados"],
                    "solicitudes_pendientes":
                        estadisticas["solicitudes_pendientes"],
                    "pacientes_con_monitoreo":
                        estadisticas["pacientes_con_monitoreo"],
                    "dispositivos_activos":
                        estadisticas["dispositivos_activos"],
                    "mediciones_ultimos_7_dias":
                        estadisticas["mediciones_ultimos_7_dias"],
                },
                "actividad_mediciones":
                    estadisticas["actividad_mediciones"],
                "zona_horaria": "America/Mexico_City",
                "fecha_actualizacion":
                    datetime.now(timezone.utc),
            }

        return resultado

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error
