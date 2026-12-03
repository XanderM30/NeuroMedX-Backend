from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
)

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from pydantic import UUID4
from sqlalchemy.exc import SQLAlchemyError

from app.auth.pacientes import obtener_paciente_autenticado
from app.database.connection import engine

from app.database.instalaciones_fcm import (
    registrar_instalacion_fcm,
    renovar_instalacion_fcm,
    desvincular_instalacion_fcm,
    consultar_instalacion_fcm,
    InstalacionFcmNoDisponibleError,
    ConflictoInstalacionFcmError,
    UsuarioFcmNoDisponibleError,
)

from app.esquemas.instalaciones_fcm import (
    RegistroInstalacionFcm,
    RenovacionInstalacionFcm,
    DesvinculacionInstalacionFcm,
    RespuestaInstalacionFcm,
)

from app.seguridad.criptografia_fcm import (
    CriptografiaFcmError,
)


CABECERAS = {
    "Cache-Control": "no-store, private",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
}


class RutaSeguraFcm(APIRoute):

    def get_route_handler(self):

        original = super().get_route_handler()

        async def manejar(request: Request):

            try:

                respuesta = await original(request)

            except RequestValidationError:

                return JSONResponse(
                    status_code=422,
                    content={
                        "detail": "Solicitud FCM no valida."
                    },
                    headers=CABECERAS,
                )

            except HTTPException as error:

                return JSONResponse(
                    status_code=error.status_code,
                    content={"detail": error.detail},
                    headers={
                        **(error.headers or {}),
                        **CABECERAS,
                    },
                )

            respuesta.headers.update(CABECERAS)

            return respuesta

        return manejar


router = APIRouter(
    prefix="/fcm",
    tags=["Notificaciones FCM"],
    route_class=RutaSeguraFcm,
)


def ejecutar_operacion(perfil, operacion, argumento):

    usuario_id = UUID(
        str(perfil["usuario"]["id"])
    )

    try:

        with engine.begin() as connection:

            return operacion(
                connection,
                usuario_id,
                argumento,
            )

    except InstalacionFcmNoDisponibleError:

        raise HTTPException(
            status_code=404,
            detail="Instalacion no disponible.",
        ) from None

    except ConflictoInstalacionFcmError:

        raise HTTPException(
            status_code=409,
            detail="Vinculacion no disponible o desactualizada.",
        ) from None

    except UsuarioFcmNoDisponibleError:

        raise HTTPException(
            status_code=403,
            detail="Acceso no autorizado.",
        ) from None

    except (SQLAlchemyError, CriptografiaFcmError):

        raise HTTPException(
            status_code=503,
            detail="Servicio FCM temporalmente no disponible.",
        ) from None


@router.post(
    "/registrar",
    response_model=RespuestaInstalacionFcm,
)
def registrar(
    solicitud: RegistroInstalacionFcm,
    perfil=Depends(obtener_paciente_autenticado),
):

    return ejecutar_operacion(
        perfil,
        registrar_instalacion_fcm,
        solicitud,
    )


@router.put(
    "/renovar",
    response_model=RespuestaInstalacionFcm,
)
def renovar(
    solicitud: RenovacionInstalacionFcm,
    perfil=Depends(obtener_paciente_autenticado),
):

    return ejecutar_operacion(
        perfil,
        renovar_instalacion_fcm,
        solicitud,
    )


@router.post(
    "/desvincular",
    response_model=RespuestaInstalacionFcm,
)
def desvincular(
    solicitud: DesvinculacionInstalacionFcm,
    perfil=Depends(obtener_paciente_autenticado),
):

    return ejecutar_operacion(
        perfil,
        desvincular_instalacion_fcm,
        solicitud,
    )


@router.get(
    "/estado",
    response_model=RespuestaInstalacionFcm,
)
def consultar_estado(
    instalacion_id: UUID4,
    perfil=Depends(obtener_paciente_autenticado),
):

    return ejecutar_operacion(
        perfil,
        consultar_instalacion_fcm,
        instalacion_id,
    )
