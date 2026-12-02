from app.seguridad.politicas import limitar_mediciones

from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.pacientes import (
    obtener_paciente_autenticado,
)

from app.database.connection import engine

from app.database.dispositivos import (
    consultar_dispositivos_paciente,
    DispositivoNoDisponibleError,
)

from app.database.mediciones import (
    registrar_medicion,
    consultar_mediciones_paciente,
    consultar_ultimas_mediciones,
    MedicionInvalidaError,
    PacienteNoDisponibleError,
)

from app.esquemas.mediciones import (
    RegistroMedicion,
    RespuestaMedicion,
    RespuestaDispositivos,
    RespuestaHistorialMediciones,
    RespuestaUltimasMediciones,
    TipoMedicion,
    OrigenMedicion,
)


router = APIRouter(
    prefix="/pacientes",
    tags=["Pacientes"],
)


def verificar_cuenta_activa(
    connection,
    perfil: dict,
) -> UUID:

    paciente_id = UUID(
        str(perfil["paciente"]["id"])
    )

    resultado = connection.execute(
        text("""
            SELECT p.id
            FROM public.pacientes p
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE p.id = :paciente_id
              AND u.id = :usuario_id
              AND u.rol = 'paciente'
              AND u.estado IS TRUE
            FOR SHARE OF p, u
        """),
        {
            "paciente_id": paciente_id,
            "usuario_id": perfil["usuario"]["id"],
        },
    ).scalar_one_or_none()

    if resultado is None:
        raise HTTPException(
            status_code=403,
            detail="Paciente no disponible",
        )

    return paciente_id


def error_base_datos(error):

    raise HTTPException(
        status_code=503,
        detail="Servicio temporalmente no disponible",
    ) from error


@router.get("/me")
def consultar_perfil(
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    usuario = perfil["usuario"]
    paciente = perfil["paciente"]

    return {
        "usuario": {
            "id": usuario["id"],
            "nombre": usuario["nombre"],
            "apellido": usuario["apellido"],
            "correo": usuario["correo"],
            "rol": usuario["rol"],
        },
        "paciente": {
            "id": paciente["id"],
            "fecha_nacimiento":
                paciente["fecha_nacimiento"],
            "fecha_registro":
                paciente["fecha_registro"],
        },
    }


@router.get(
    "/dispositivos",
    response_model=RespuestaDispositivos,
)
def consultar_dispositivos(
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    try:

        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            dispositivos = (
                consultar_dispositivos_paciente(
                    connection,
                    paciente_id,
                )
            )

            resultado = RespuestaDispositivos(
                total=len(dispositivos),
                dispositivos=dispositivos,
            )

        return resultado

    except SQLAlchemyError as error:
        error_base_datos(error)


@router.post(
    "/mediciones",
    status_code=status.HTTP_201_CREATED,
    response_model=RespuestaMedicion,
)
def guardar_medicion(
    solicitud: RegistroMedicion,
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    limitar_mediciones(perfil["usuario"]["firebase_uid"])

    try:

        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            medicion = registrar_medicion(
                connection=connection,
                paciente_id=paciente_id,
                tipo=solicitud.tipo,
                valor=solicitud.valor,
                origen=solicitud.origen,
                fecha_medicion=solicitud.fecha_medicion,
                dispositivo_id=solicitud.dispositivo_id,
            )

            resultado = RespuestaMedicion.model_validate(
                medicion
            )

        return resultado

    except MedicionInvalidaError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except (
        PacienteNoDisponibleError,
        DispositivoNoDisponibleError,
    ) as error:

        raise HTTPException(
            status_code=403,
            detail="Paciente o dispositivo no autorizado",
        ) from error

    except SQLAlchemyError as error:
        error_base_datos(error)


@router.get(
    "/mediciones",
    response_model=RespuestaHistorialMediciones,
)
def consultar_historial(
    response: Response,

    dias: Annotated[
        int,
        Query(ge=1, le=31),
    ] = 7,

    tipo: TipoMedicion | None = None,

    origen: OrigenMedicion | None = None,

    pagina: Annotated[
        int,
        Query(ge=1, le=10000),
    ] = 1,

    por_pagina: Annotated[
        int,
        Query(ge=1, le=100),
    ] = 50,

    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    hasta = datetime.now(timezone.utc)
    desde = hasta - timedelta(days=dias)

    try:

        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            datos = consultar_mediciones_paciente(
                connection=connection,
                paciente_id=paciente_id,
                desde=desde,
                hasta=hasta,
                tipo=tipo,
                origen=origen,
                pagina=pagina,
                por_pagina=por_pagina,
            )

            resultado = (
                RespuestaHistorialMediciones.model_validate(
                    datos
                )
            )

        return resultado

    except MedicionInvalidaError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except SQLAlchemyError as error:
        error_base_datos(error)


@router.get(
    "/mediciones/ultima",
    response_model=RespuestaUltimasMediciones,
)
def consultar_mediciones_recientes(
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    response.headers["Cache-Control"] = "no-store"

    try:

        with engine.begin() as connection:

            paciente_id = verificar_cuenta_activa(
                connection,
                perfil,
            )

            datos = consultar_ultimas_mediciones(
                connection,
                paciente_id,
            )

            resultado = (
                RespuestaUltimasMediciones.model_validate(
                    datos
                )
            )

        return resultado

    except SQLAlchemyError as error:
        error_base_datos(error)