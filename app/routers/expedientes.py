import json

from sqlalchemy import text

from app.esquemas.expedientes import (
    ActualizarExpediente,
)

from app.database.expedientes import (
    guardar_expediente,
)

from uuid import UUID
from typing import Callable

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import SQLAlchemyError

from app.auth.medicos import (
    obtener_medico_verificado,
)

from app.auth.pacientes import (
    obtener_paciente_autenticado,
)

from app.auth.clinica import (
    autorizar_acceso_clinico,
)

from app.database.connection import engine

from app.database.auditoria import (
    registrar_acceso_clinico,
)

from app.database.expedientes import (
    consultar_expediente,
    consultar_documentos,
    consultar_resultados_ia,
)

from app.routers.medicos import (
    verificar_medico_activo,
)

from app.routers.pacientes import (
    verificar_cuenta_activa,
)


router = APIRouter(
    tags=["Expedientes clinicos"],
)


def ejecutar_consulta_medica(
    response: Response,
    perfil: dict,
    paciente_id: UUID,
    permiso: str,
    consulta: Callable,
) -> dict:

    try:
        with engine.begin() as c:

            autorizacion = autorizar_acceso_clinico(
                c,
                perfil,
                paciente_id,
                permiso,
            )

            verificar_medico_activo(
                c,
                perfil,
            )

            paciente_activo = c.execute(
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

            datos = consulta(c)

            resultado = jsonable_encoder(datos)

            registrar_acceso_clinico(
                c,
                autorizacion,
            )

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail=(
                "No fue posible consultar "
                "la informacion clinica"
            ),
        ) from error

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    return resultado


@router.get(
    "/medicos/pacientes/{paciente_id}/expediente"
)
def expediente_medico(
    paciente_id: UUID,
    response: Response,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    return ejecutar_consulta_medica(
        response,
        perfil,
        paciente_id,
        "consultar_antecedentes",
        lambda c: {
            "paciente_id": paciente_id,
            "expediente": consultar_expediente(
                c,
                paciente_id,
            ),
        },
    )


@router.get(
    "/medicos/pacientes/{paciente_id}/documentos"
)
def documentos_medico(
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

    return ejecutar_consulta_medica(
        response,
        perfil,
        paciente_id,
        "consultar_antecedentes",
        lambda c: consultar_documentos(
            c,
            paciente_id,
            pagina,
            por_pagina,
        ),
    )


@router.get(
    "/medicos/pacientes/{paciente_id}/resultados-ia"
)
def resultados_ia_medico(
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

    return ejecutar_consulta_medica(
        response,
        perfil,
        paciente_id,
        "consultar_resultados_ia",
        lambda c: consultar_resultados_ia(
            c,
            paciente_id,
            pagina,
            por_pagina,
        ),
    )


@router.get("/pacientes/expediente")
def expediente_propio(
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    try:
        with engine.begin() as c:

            paciente_id = verificar_cuenta_activa(
                c,
                perfil,
            )

            resultado = jsonable_encoder({
                "paciente_id": paciente_id,
                "expediente": consultar_expediente(
                    c,
                    paciente_id,
                ),
            })

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail=(
                "No fue posible consultar "
                "el expediente"
            ),
        ) from error

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    return resultado


@router.put("/pacientes/expediente")
def actualizar_expediente_propio(
    datos: ActualizarExpediente,
    response: Response,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    try:
        with engine.begin() as c:

            paciente_id = verificar_cuenta_activa(
                c,
                perfil,
            )

            expediente = guardar_expediente(
                c,
                paciente_id,
                datos.model_dump(),
            )

            resultado = jsonable_encoder({
                "paciente_id": paciente_id,
                "expediente": expediente,
            })

            c.execute(text("""
                INSERT INTO public.auditoria (
                    usuario_id,
                    accion,
                    descripcion,
                    fecha_evento
                )
                VALUES (
                    :usuario_id,
                    'actualizar_expediente',
                    :descripcion,
                    statement_timestamp()
                )
            """), {
                "usuario_id": UUID(
                    str(perfil["usuario"]["id"])
                ),
                "descripcion": json.dumps({
                    "paciente_id": str(paciente_id),
                    "expediente_id": str(expediente["id"]),
                }),
            })

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail=(
                "No fue posible guardar "
                "el expediente"
            ),
        ) from error

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    return resultado


# ==========================================
# DOCUMENTOS CLINICOS PDF
# ==========================================

from urllib.parse import quote

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from app.database.documentos import (
    guardar_documento,
    recuperar_documento,
    validar_pdf,
    normalizar_nombre,
    DocumentoInvalidoError,
    CuotaDocumentosError,
    IntegridadDocumentoError,
    PacienteDocumentoError,
    MAXIMO_DOCUMENTO,
    CATEGORIAS,
)


def registrar_evento_documento(
    c,
    usuario_id,
    paciente_id,
    documento_id,
    accion,
):

    c.execute(text("""
        INSERT INTO public.auditoria (
            usuario_id,
            accion,
            descripcion,
            fecha_evento
        )

        VALUES (
            :usuario_id,
            :accion,
            :descripcion,
            statement_timestamp()
        )
    """), {
        "usuario_id": UUID(str(usuario_id)),
        "accion": accion,
        "descripcion": json.dumps({
            "paciente_id": str(paciente_id),
            "documento_id": str(documento_id),
        }),
    })


def guardar_documento_autenticado(
    perfil,
    nombre,
    categoria,
    pdf,
):

    try:

        with engine.begin() as c:

            c.execute(text(
                "SET LOCAL lock_timeout = '3000ms'"
            ))

            paciente_id = verificar_cuenta_activa(
                c,
                perfil,
            )

            usuario_id = UUID(
                str(perfil["usuario"]["id"])
            )

            documento = guardar_documento(
                c,
                paciente_id,
                usuario_id,
                nombre,
                categoria,
                pdf,
            )

            registrar_evento_documento(
                c,
                usuario_id,
                paciente_id,
                documento["id"],
                "subir_documento",
            )

            return jsonable_encoder(documento)

    except DocumentoInvalidoError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except CuotaDocumentosError as error:

        raise HTTPException(
            status_code=409,
            detail=str(error),
        ) from error

    except PacienteDocumentoError as error:

        raise HTTPException(
            status_code=403,
            detail="Paciente no autorizado",
        ) from error

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible guardar el documento",
        ) from error


@router.post(
    "/pacientes/documentos",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/pdf": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                    },
                },
            },
        },
    },
)
async def subir_documento_propio(
    request: Request,
    response: Response,
    nombre: str = Query(
        min_length=5,
        max_length=150,
    ),
    categoria: str = Query(
        default="documento",
        max_length=50,
    ),
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    tipo = (
        request.headers.get("content-type", "")
        .split(";")[0]
        .strip()
        .lower()
    )

    if tipo != "application/pdf":

        raise HTTPException(
            status_code=415,
            detail="Se requiere application/pdf",
        )

    if request.headers.get(
        "content-encoding", "identity"
    ).lower() != "identity":

        raise HTTPException(
            status_code=415,
            detail="Codificacion no admitida",
        )

    try:

        nombre = normalizar_nombre(nombre)

    except DocumentoInvalidoError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    if categoria not in CATEGORIAS:

        raise HTTPException(
            status_code=422,
            detail="Categoria no permitida",
        )

    longitud = request.headers.get(
        "content-length"
    )

    if longitud is not None:

        if (
            not longitud.isascii()
            or not longitud.isdecimal()
            or len(longitud) > 12
        ):

            raise HTTPException(
                status_code=400,
                detail="Longitud de contenido no valida",
            )

        if int(longitud) > MAXIMO_DOCUMENTO:

            raise HTTPException(
                status_code=413,
                detail="El documento supera 5 MiB",
            )

    contenido = bytearray()

    async for bloque in request.stream():

        if (
            len(contenido) + len(bloque)
            > MAXIMO_DOCUMENTO
        ):

            raise HTTPException(
                status_code=413,
                detail="El documento supera 5 MiB",
            )

        contenido.extend(bloque)

    if (
        longitud is not None
        and int(longitud) != len(contenido)
    ):

        raise HTTPException(
            status_code=400,
            detail="Longitud de contenido incorrecta",
        )

    pdf = bytes(contenido)

    del contenido

    try:

        validar_pdf(pdf)

    except DocumentoInvalidoError as error:

        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    documento = await run_in_threadpool(
        guardar_documento_autenticado,
        perfil,
        nombre,
        categoria,
        pdf,
    )

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    response.headers["X-Content-Type-Options"] = (
        "nosniff"
    )

    return {
        "estado": "correcto",
        "documento": documento,
    }


@router.get("/pacientes/documentos")
def documentos_propios(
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
        obtener_paciente_autenticado
    ),
):

    try:

        with engine.begin() as c:

            paciente_id = verificar_cuenta_activa(
                c,
                perfil,
            )

            datos = consultar_documentos(
                c,
                paciente_id,
                pagina,
                por_pagina,
            )

            resultado = jsonable_encoder(datos)

    except SQLAlchemyError as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible consultar documentos",
        ) from error

    response.headers["Cache-Control"] = (
        "no-store, private"
    )

    return resultado


def construir_descarga_documento(documento):

    if documento is None:

        raise HTTPException(
            status_code=404,
            detail="Documento no disponible",
        )

    nombre_seguro = (
        f"NeuroMedX_Documento_{documento['id']}.pdf"
    )

    nombre_original = quote(
        documento["nombre_archivo"],
        safe="",
    )

    return Response(
        content=documento["contenido_pdf"],
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'none'; sandbox"
            ),
            "Content-Disposition": (
                f'attachment; filename="{nombre_seguro}"; '
                f"filename*=UTF-8''{nombre_original}"
            ),
        },
    )


@router.get(
    "/pacientes/documentos/{documento_id}/descargar"
)
def descargar_documento_propio(
    documento_id: UUID,
    perfil: dict = Depends(
        obtener_paciente_autenticado
    ),
):

    try:

        with engine.begin() as c:

            paciente_id = verificar_cuenta_activa(
                c,
                perfil,
            )

            documento = recuperar_documento(
                c,
                paciente_id,
                documento_id,
            )

            if documento is None:

                raise HTTPException(
                    status_code=404,
                    detail="Documento no disponible",
                )

            registrar_evento_documento(
                c,
                perfil["usuario"]["id"],
                paciente_id,
                documento_id,
                "descargar_documento",
            )

    except (
        SQLAlchemyError,
        IntegridadDocumentoError,
    ) as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible recuperar el documento",
        ) from error

    return construir_descarga_documento(
        documento
    )


@router.get(
    "/medicos/pacientes/{paciente_id}/"
    "documentos/{documento_id}/descargar"
)
def descargar_documento_medico(
    paciente_id: UUID,
    documento_id: UUID,
    perfil: dict = Depends(
        obtener_medico_verificado
    ),
):

    try:

        with engine.begin() as c:

            autorizacion = autorizar_acceso_clinico(
                c,
                perfil,
                paciente_id,
                "consultar_antecedentes",
            )

            verificar_medico_activo(
                c,
                perfil,
            )

            paciente_activo = c.execute(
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
                {
                    "paciente_id": paciente_id,
                },
            ).scalar_one_or_none()

            if paciente_activo is None:

                raise HTTPException(
                    status_code=403,
                    detail="Paciente no autorizado",
                )

            documento = recuperar_documento(
                c,
                paciente_id,
                documento_id,
            )

            if documento is None:

                raise HTTPException(
                    status_code=404,
                    detail="Documento no disponible",
                )

            registrar_acceso_clinico(
                c,
                autorizacion,
            )

            registrar_evento_documento(
                c,
                perfil["usuario"]["id"],
                paciente_id,
                documento_id,
                "descargar_documento_medico",
            )

    except (
        SQLAlchemyError,
        IntegridadDocumentoError,
    ) as error:

        raise HTTPException(
            status_code=503,
            detail="No fue posible recuperar el documento",
        ) from error

    return construir_descarga_documento(
        documento
    )