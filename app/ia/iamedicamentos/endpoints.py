from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, StrictBool

from app.database.resultados_ia import (
    registrar_resultado_ia,
)

from app.auth.dependencies import obtener_usuario_autenticado
from app.seguridad.politicas import limitar_medicamentos
from app.seguridad.concurrencia import controlar_beto
from modelos.BETO.detector_medicamentos import detectar_medicamentos


router = APIRouter(
    prefix="/ia/medicamentos",
    tags=["IA - Medicamentos"]
)


VERSION_BETO = "beto-ner-v1"


class SolicitudDeteccion(BaseModel):
    guardar_resultado: StrictBool = False
    texto: str = Field(min_length=1, max_length=10000)
    umbral_confianza: float = Field(default=0.50, ge=0.0, le=1.0)


class MencionMedicamento(BaseModel):
    texto: str
    inicio: int
    fin: int
    confianza: float
    coincide_catalogo: bool
    medicamento_id: str | None = None
    medicamento: str | None = None
    evidencia: dict[str, Any] | None = None
    tipo_coincidencia: str | None = None
    estado_catalogo: str | None = None


class ResultadoDeteccion(BaseModel):
    texto: str
    menciones: list[MencionMedicamento]
    total_menciones: int
    umbral_confianza: float
    dispositivo: str


class RespuestaDeteccion(BaseModel):
    resultado_id: str | None = None
    estado: str
    usuario_id: str
    resultado: ResultadoDeteccion


@router.post(
    "/detectar",
    response_model=RespuestaDeteccion,
    responses={
        400: {"description": "Solicitud no valida para el detector."},
        401: {"description": "Se requiere autenticacion valida."},
        403: {"description": "El usuario no tiene acceso al servicio."},
        429: {"description": "Limite de solicitudes superado."},
        503: {"description": "El servicio no esta disponible."}
    }
)
def detectar(
    solicitud: SolicitudDeteccion,
    usuario: dict = Depends(obtener_usuario_autenticado)
):
    # Limitar solicitudes por UID verificado
    limitar_medicamentos(usuario["firebase_uid"])

    if solicitud.guardar_resultado and (
        usuario.get("rol") != "paciente"
        or usuario.get("estado") is not True
    ):
        raise HTTPException(
            status_code=403,
            detail="No tienes autorizacion para guardar resultados",
        )

    # Controlar operaciones simultaneas
    with controlar_beto():

        try:
            resultado = detectar_medicamentos(
                texto=solicitud.texto,
                umbral_confianza=solicitud.umbral_confianza
            )

            validado = ResultadoDeteccion.model_validate(
                resultado
            )

            resultado_id = None

            if solicitud.guardar_resultado:

                entrada = {
                    "umbral_confianza": solicitud.umbral_confianza,
                }

                menciones = [
                    {
                        "medicamento_id": item.medicamento_id,
                        "medicamento": item.medicamento,
                        "confianza": item.confianza,
                        "coincide_catalogo": item.coincide_catalogo,
                        "tipo_coincidencia": item.tipo_coincidencia,
                        "estado_catalogo": item.estado_catalogo,
                    }
                    for item in validado.menciones
                ]

                resumen = {
                    "tipo": "reconocimiento_medicamentos",
                    "total_menciones": validado.total_menciones,
                    "menciones": menciones,
                    "umbral_confianza": validado.umbral_confianza,
                    "advertencia": (
                        "El reconocimiento de medicamentos no "
                        "constituye una prescripcion medica."
                    ),
                }

                registro = registrar_resultado_ia(
                    usuario=usuario,
                    tipo_modelo="BERT",
                    version_modelo=VERSION_BETO,
                    entrada=entrada,
                    resultado=resumen,
                )

                resultado_id = str(registro["id"])

            return {
                "estado": "correcto",
                "usuario_id": str(usuario["id"]),
                "resultado_id": resultado_id,
                "resultado": validado,
            }

        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="No tienes autorizacion para guardar resultados",
            )

        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(error)
            )

        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="El servicio de deteccion de medicamentos no esta disponible."
            )