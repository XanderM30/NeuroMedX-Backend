from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from fastapi.encoders import jsonable_encoder

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.medicos import obtener_medico_verificado
from app.auth.pacientes import obtener_paciente_autenticado
from app.routers.pacientes import verificar_cuenta_activa
from app.database.reportes import (
    consultar_reportes_propios,
    recuperar_pdf_propio,
)
from app.database.notificaciones import crear_notificacion
from app.auth.clinica import autorizar_acceso_clinico

from app.database.connection import engine
from app.database.auditoria import registrar_acceso_clinico

from app.database.reportes import (
    guardar_reporte,
    consultar_reportes,
    consultar_metadatos_reporte,
    recuperar_pdf,
    ReporteInvalidoError,
    IntegridadReporteError,
)

from app.esquemas.reportes import GenerarReporte

from app.reportes.generador import generar_reporte_clinico

from app.reportes.recopilacion import (
    recopilar_datos_reporte,
    PERMISOS_SECCIONES,
)

from app.routers.medicos import verificar_medico_activo

from app.notificaciones.eventos import notificar_evento


router = APIRouter(
    prefix="/medicos/pacientes",
    tags=["Reportes clinicos"],
)


def proteger_respuesta(response: Response):

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    response.headers["Pragma"] = "no-cache"

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )


def autorizar_reportes(
    connection,
    perfil,
    paciente_id,
):

    autorizacion = autorizar_acceso_clinico(
        connection,
        perfil,
        paciente_id,
        "consultar_reportes",
    )

    verificar_medico_activo(
        connection,
        perfil,
    )

    paciente = connection.execute(text("""
        SELECT p.id
        FROM public.pacientes p
        JOIN public.usuarios u
            ON u.id = p.usuario_id
        WHERE p.id = :paciente_id
          AND u.estado IS TRUE
          AND u.rol = 'paciente'
        FOR SHARE OF p, u
    """), {
        "paciente_id": paciente_id,
    }).scalar_one_or_none()

    if paciente is None:
        raise HTTPException(
            status_code=403,
            detail="Paciente no autorizado",
        )

    return autorizacion


def obtener_secciones_permitidas(
    connection,
    perfil,
    paciente_id,
):

    permitidas = []
    autorizaciones = {}

    for seccion, permiso in PERMISOS_SECCIONES.items():

        try:

            autorizacion = autorizar_acceso_clinico(
                connection,
                perfil,
                paciente_id,
                permiso,
            )

        except HTTPException as error:

            if error.status_code != 403:
                raise

            continue

        permitidas.append(seccion)

        autorizaciones[seccion] = autorizacion

    return permitidas, autorizaciones


@router.post(
    "/{paciente_id}/reportes",
    status_code=201,
)
def generar_reporte(
    paciente_id: UUID,
    solicitud: GenerarReporte,
    response: Response,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    proteger_respuesta(response)

    reporte_id = uuid4()

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_reportes(
                connection,
                perfil,
                paciente_id,
            )

            datos = recopilar_datos_reporte(
                connection=connection,
                perfil_medico=perfil,
                paciente_id=paciente_id,
                folio=reporte_id,
                dias=solicitud.dias,
                secciones=solicitud.secciones,
            )

            pdf = generar_reporte_clinico(datos)

            reporte = guardar_reporte(
                connection=connection,
                reporte_id=reporte_id,
                paciente_id=paciente_id,
                medico_id=autorizacion["medico_id"],
                pdf=pdf,
                secciones=solicitud.secciones,
                desde=datos["periodo_desde"],
                hasta=datos["periodo_hasta"],
            )

            notificar_evento(
                connection,
                autorizacion["usuario_id"],
                "reporte_generado",
                reporte_id,
            )

            paciente_usuario_id = connection.execute(text("""
                SELECT usuario_id
                FROM public.pacientes
                WHERE id = :paciente_id
            """), {
                "paciente_id": paciente_id,
            }).scalar_one()

            crear_notificacion(
                connection=connection,
                usuario_id=paciente_usuario_id,
                tipo="reporte_generado",
                titulo="Nuevo reporte disponible",
                mensaje=(
                    "Tu medico ha generado un reporte clinico. "
                    "Consulta tu historial de reportes."
                ),
                referencia_id=reporte_id,
            )

            resultado = jsonable_encoder(reporte)

    except ReporteInvalidoError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible guardar el reporte",
        ) from error

    return resultado


@router.get("/{paciente_id}/reportes")
def listar_reportes(
    paciente_id: UUID,
    response: Response,
    pagina: int = Query(
        default=1,
        ge=1,
        le=10000,
    ),
    por_pagina: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    proteger_respuesta(response)

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_reportes(
                connection,
                perfil,
                paciente_id,
            )

            permitidas, _ = (
                obtener_secciones_permitidas(
                    connection,
                    perfil,
                    paciente_id,
                )
            )

            datos = consultar_reportes(
                connection=connection,
                paciente_id=paciente_id,
                medico_id=autorizacion["medico_id"],
                secciones_permitidas=permitidas,
                pagina=pagina,
                por_pagina=por_pagina,
            )

            registrar_acceso_clinico(
                connection,
                autorizacion,
            )

            resultado = jsonable_encoder(datos)

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible consultar los reportes",
        ) from error

    return resultado


@router.get(
    "/{paciente_id}/reportes/{reporte_id}/descargar",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/pdf": {}
            },
            "description": "Reporte clinico PDF",
        }
    },
)
def descargar_reporte(
    paciente_id: UUID,
    reporte_id: UUID,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    try:

        with engine.begin() as connection:

            autorizacion = autorizar_reportes(
                connection,
                perfil,
                paciente_id,
            )

            permitidas, autorizaciones = (
                obtener_secciones_permitidas(
                    connection,
                    perfil,
                    paciente_id,
                )
            )

            metadatos = consultar_metadatos_reporte(
                connection=connection,
                reporte_id=reporte_id,
                paciente_id=paciente_id,
                medico_id=autorizacion["medico_id"],
            )

            if (
                metadatos is None
                or not set(
                    metadatos["secciones"]
                ).issubset(permitidas)
            ):
                raise HTTPException(
                    status_code=404,
                    detail="Reporte no disponible",
                )

            reporte = recuperar_pdf(
                connection=connection,
                reporte_id=reporte_id,
                paciente_id=paciente_id,
                medico_id=autorizacion["medico_id"],
                secciones_permitidas=permitidas,
            )

            if reporte is None:
                raise HTTPException(
                    status_code=404,
                    detail="Reporte no disponible",
                )

            registrar_acceso_clinico(
                connection,
                autorizacion,
            )

            for seccion in metadatos["secciones"]:

                registrar_acceso_clinico(
                    connection,
                    autorizaciones[seccion],
                )

            respuesta = Response(
                content=reporte["contenido_pdf"],
                media_type="application/pdf",
                headers={
                    "Content-Disposition": (
                        'attachment; filename="'
                        + reporte["nombre_archivo"]
                        + '"'
                    ),
                },
            )

            proteger_respuesta(respuesta)

    except IntegridadReporteError as error:

        raise HTTPException(
            status_code=503,
            detail="Reporte temporalmente no disponible",
        ) from error

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible recuperar el reporte",
        ) from error

    return respuesta


from app.database.auditoria import registrar_acceso_reporte_propio


router_pacientes = APIRouter(
    prefix="/pacientes/reportes",
    tags=["Reportes del paciente"],
)


@router_pacientes.get("")
def listar_reportes_propios(
    response: Response,
    pagina: int = Query(default=1, ge=1, le=10000),
    por_pagina: int = Query(default=20, ge=1, le=100),
    perfil: dict = Depends(obtener_paciente_autenticado),
):

    proteger_respuesta(response)

    try:
        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            datos = consultar_reportes_propios(
                connection=connection,
                paciente_id=paciente_id,
                pagina=pagina,
                por_pagina=por_pagina,
            )

            resultado = jsonable_encoder(datos)

            registrar_acceso_reporte_propio(
                connection=connection,
                usuario_id=UUID(str(perfil["usuario"]["id"])),
                paciente_id=paciente_id,
            )

    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="No fue posible consultar los reportes",
        ) from error

    return resultado


@router_pacientes.get(
    "/{reporte_id}/descargar",
    response_class=Response,
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "Reporte clinico propio",
        },
    },
)
def descargar_reporte_propio(
    reporte_id: UUID,
    perfil: dict = Depends(obtener_paciente_autenticado),
):

    try:
        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            reporte = recuperar_pdf_propio(
                connection=connection,
                reporte_id=reporte_id,
                paciente_id=paciente_id,
            )

            if reporte is None:
                raise HTTPException(
                    status_code=404,
                    detail="Reporte no disponible",
                )

            registrar_acceso_reporte_propio(
                connection=connection,
                usuario_id=UUID(str(perfil["usuario"]["id"])),
                paciente_id=paciente_id,
                reporte_id=reporte_id,
            )

            respuesta = Response(
                content=reporte["contenido_pdf"],
                media_type="application/pdf",
                headers={
                    "Content-Disposition": (
                        'attachment; filename="'
                        + reporte["nombre_archivo"]
                        + '"'
                    ),
                    "Content-Security-Policy":
                        "default-src 'none'; sandbox",
                },
            )

            proteger_respuesta(respuesta)

    except IntegridadReporteError as error:
        raise HTTPException(
            status_code=503,
            detail="Reporte temporalmente no disponible",
        ) from error

    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="No fue posible recuperar el reporte",
        ) from error

    return respuesta
