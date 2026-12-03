import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.medicos import obtener_medico_verificado
from app.auth.pacientes import obtener_paciente_autenticado
from app.database.connection import engine
from app.database import vinculaciones as db
from app.database.consentimientos import (
    PERMISOS_CLINICOS,
    obtener_consentimiento_vigente,
    consentimiento_autoriza,
)
from app.esquemas.vinculaciones import (
    SolicitudVinculacion,
    AceptarVinculacion,
    ActualizarPermisos,
    RevocarVinculacion,
)
from app.routers.medicos import verificar_medico_activo
from app.routers.pacientes import verificar_cuenta_activa
from app.seguridad.limitador import limitador
from app.seguridad.configuracion import VENTANA_SOLICITUDES


router = APIRouter(tags=["Vinculaciones"])

MEDICO_PRUEBAS = UUID(
    "2007b496-c36b-457a-b08f-524a42b912ce"
)


def identificar(perfil, rol):
    return UUID(str(perfil[rol]["id"]))


def limitar(perfil, escritura):
    uid = perfil["usuario"]["firebase_uid"]

    limitador.verificar(
        clave=f"vinculaciones:{escritura}:{uid}",
        limite=10 if escritura else 60,
        ventana=VENTANA_SOLICITUDES,
    )


def verificar_actor(c, perfil, rol):
    if rol == "medico":
        medico_id, _ = verificar_medico_activo(c, perfil)
        return medico_id

    return verificar_cuenta_activa(c, perfil)


def auditar(c, perfil, accion, resultado):
    descripcion = json.dumps({
        "relacion_id": str(resultado["id"]),
        "estado": resultado.get("estado"),
    }, separators=(",", ":"))

    c.execute(text("""
        INSERT INTO public.auditoria (
            usuario_id, accion, descripcion,
            fecha_evento
        )
        VALUES (
            :usuario_id, :accion, :descripcion,
            statement_timestamp()
        )
    """), {
        "usuario_id": perfil["usuario"]["id"],
        "accion": accion,
        "descripcion": descripcion,
    })


def ejecutar_cambio(
    response,
    perfil,
    rol,
    accion,
    operacion,
):
    limitar(perfil, True)
    actor_id = identificar(perfil, rol)

    try:
        with engine.begin() as c:
            resultado = operacion(c, actor_id)

            verificar_actor(c, perfil, rol)

            auditar(c, perfil, accion, resultado)

        response.headers["Cache-Control"] = "no-store"

        return resultado

    except db.VinculacionNoDisponible as error:
        raise HTTPException(
            status_code=404,
            detail="Vinculacion no disponible",
        ) from error

    except db.EstadoVinculacionInvalido as error:
        raise HTTPException(
            status_code=409,
            detail="Operacion incompatible con el estado actual",
        ) from error

    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error


def consultar_relaciones(
    response,
    perfil,
    rol,
    estado,
    pagina,
    por_pagina,
):
    limitar(perfil, False)

    try:
        with engine.begin() as c:
            actor_id = verificar_actor(c, perfil, rol)

            parametros = {
                "actor_id": actor_id,
                "rol": rol,
                "estado": estado,
                "limite": por_pagina,
                "offset": (pagina - 1) * por_pagina,
            }

            filtro = """
                FROM public.relaciones_medico_paciente r
                JOIN public.medicos m
                    ON m.id = r.medico_id
                JOIN public.usuarios um
                    ON um.id = m.usuario_id
                JOIN public.pacientes p
                    ON p.id = r.paciente_id
                JOIN public.usuarios up
                    ON up.id = p.usuario_id
                WHERE (
                    (:rol = 'medico'
                        AND r.medico_id = :actor_id)
                    OR
                    (:rol = 'paciente'
                        AND r.paciente_id = :actor_id)
                )
                AND r.estado = :estado
            """

            total = c.execute(
                text("SELECT count(*) " + filtro),
                parametros,
            ).scalar_one()

            filas = c.execute(text("""
                SELECT
                    r.id,
                    r.medico_id,
                    r.paciente_id,
                    r.estado,
                    r.fecha_solicitud,
                    r.fecha_respuesta,
                    r.fecha_revocacion,
                    CASE WHEN :rol = 'medico'
                        THEN up.nombre
                        ELSE um.nombre
                    END AS nombre,
                    CASE WHEN :rol = 'medico'
                        THEN up.apellido
                        ELSE um.apellido
                    END AS apellido,
                    CASE WHEN :rol = 'paciente'
                        THEN m.especialidad
                        ELSE NULL
                    END AS especialidad
            """ + filtro + """
                ORDER BY r.fecha_solicitud DESC, r.id DESC
                LIMIT :limite OFFSET :offset
            """), parametros).mappings().all()

            relaciones = [dict(fila) for fila in filas]

            if rol == "paciente" and estado == "activa":
                for relacion in relaciones:
                    vinculacion = c.execute(text("""
                        SELECT
                            consultar_mediciones,
                            consultar_antecedentes,
                            consultar_reportes,
                            consultar_resultados_ia
                        FROM public.permisos_relacion
                        WHERE relacion_id = :id
                    """), {
                        "id": relacion["id"],
                    }).mappings().one_or_none()

                    consentimiento = obtener_consentimiento_vigente(
                        c,
                        relacion["id"],
                        relacion["paciente_id"],
                    )

                    relacion["permisos"] = {
                        permiso: bool(
                            vinculacion
                            and vinculacion[permiso] is True
                            and consentimiento_autoriza(
                                consentimiento, permiso
                            )
                        )
                        for permiso in sorted(PERMISOS_CLINICOS)
                    }

                    version = (
                        consentimiento.get("version")
                        if consentimiento is not None
                        else None
                    )

                    permisos_comunicacion = (
                        consentimiento.get("permisos", {})
                        if consentimiento is not None
                        else {}
                    )

                    relacion["permisos"]["comunicacion_mensajes"] = (
                        version in ("1.1", "1.2")
                        and permisos_comunicacion.get(
                            "comunicacion_mensajes"
                        ) is True
                    )

                    relacion["permisos"]["comunicacion_videollamadas"] = (
                        version == "1.2"
                        and permisos_comunicacion.get(
                            "comunicacion_videollamadas"
                        ) is True
                    )

                    relacion["consentimiento_vigente"] = (
                        consentimiento is not None
                    )

                    relacion["version_consentimiento"] = version

        response.headers["Cache-Control"] = "no-store"

        return {
            "relaciones": relaciones,
            "total": total,
            "pagina": pagina,
            "por_pagina": por_pagina,
            "total_paginas": (
                total + por_pagina - 1
            ) // por_pagina,
        }

    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Servicio temporalmente no disponible",
        ) from error


@router.post("/medicos/solicitudes", status_code=201)
def crear_solicitud(
    datos: SolicitudVinculacion,
    response: Response,
    perfil: dict = Depends(obtener_medico_verificado),
):
    def operacion(c, actor_id):
        if actor_id == MEDICO_PRUEBAS:
            raise HTTPException(
                status_code=403,
                detail="Cuenta de pruebas restringida",
            )

        return db.crear_solicitud(
            c, actor_id, datos.correo_paciente
        )

    return ejecutar_cambio(
        response, perfil, "medico",
        "solicitud_vinculacion",
        operacion,
    )


@router.get("/medicos/solicitudes")
def solicitudes_medico(
    response: Response,
    pagina: int = Query(1, ge=1, le=10000),
    por_pagina: int = Query(20, ge=1, le=100),
    perfil: dict = Depends(obtener_medico_verificado),
):
    return consultar_relaciones(
        response, perfil, "medico",
        "pendiente", pagina, por_pagina,
    )


@router.get("/pacientes/solicitudes")
def solicitudes_paciente(
    response: Response,
    pagina: int = Query(1, ge=1, le=10000),
    por_pagina: int = Query(20, ge=1, le=100),
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    return consultar_relaciones(
        response, perfil, "paciente",
        "pendiente", pagina, por_pagina,
    )


@router.post("/pacientes/solicitudes/{relacion_id}/aceptar")
def aceptar_solicitud(
    relacion_id: UUID,
    datos: AceptarVinculacion,
    response: Response,
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    def operacion(c, actor_id):
        relacion = db.obtener_relacion_propia(
            c, relacion_id, actor_id, "paciente"
        )

        if relacion["medico_id"] == MEDICO_PRUEBAS:
            raise HTTPException(
                status_code=403,
                detail="Cuenta de pruebas restringida",
            )

        return db.aceptar_solicitud(
            c, relacion_id, actor_id,
            datos.permisos.model_dump(),
            datos.version_consentimiento,
        )

    return ejecutar_cambio(
        response, perfil, "paciente",
        "aceptar_vinculacion",
        operacion,
    )


@router.post("/pacientes/solicitudes/{relacion_id}/rechazar")
def rechazar_solicitud(
    relacion_id: UUID,
    response: Response,
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    return ejecutar_cambio(
        response, perfil, "paciente",
        "rechazar_vinculacion",
        lambda c, actor: db.cerrar_solicitud(
            c, relacion_id, actor, "paciente"
        ),
    )


@router.get("/pacientes/medicos")
def medicos_vinculados(
    response: Response,
    pagina: int = Query(1, ge=1, le=10000),
    por_pagina: int = Query(20, ge=1, le=100),
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    return consultar_relaciones(
        response, perfil, "paciente",
        "activa", pagina, por_pagina,
    )


@router.patch("/pacientes/medicos/{relacion_id}/permisos")
def modificar_permisos(
    relacion_id: UUID,
    datos: ActualizarPermisos,
    response: Response,
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    return ejecutar_cambio(
        response, perfil, "paciente",
        "actualizar_permisos_clinicos",
        lambda c, actor: db.actualizar_permisos(
            c, relacion_id, actor,
            datos.permisos.model_dump(),
            datos.version_consentimiento,
        ),
    )


@router.post("/pacientes/medicos/{relacion_id}/revocar")
def revocar_paciente(
    relacion_id: UUID,
    datos: RevocarVinculacion,
    response: Response,
    perfil: dict = Depends(obtener_paciente_autenticado),
):
    return ejecutar_cambio(
        response, perfil, "paciente",
        "revocar_vinculacion",
        lambda c, actor: db.revocar_vinculacion(
            c, relacion_id, actor,
            "paciente", datos.motivo,
        ),
    )


@router.post("/medicos/solicitudes/{relacion_id}/cancelar")
def cancelar_solicitud(
    relacion_id: UUID,
    response: Response,
    perfil: dict = Depends(obtener_medico_verificado),
):
    return ejecutar_cambio(
        response, perfil, "medico",
        "cancelar_solicitud",
        lambda c, actor: db.cerrar_solicitud(
            c, relacion_id, actor, "medico"
        ),
    )


@router.post("/medicos/pacientes/{paciente_id}/revocar")
def revocar_medico(
    paciente_id: UUID,
    datos: RevocarVinculacion,
    response: Response,
    perfil: dict = Depends(obtener_medico_verificado),
):
    def operacion(c, actor_id):
        relacion_id = c.execute(text("""
            SELECT id
            FROM public.relaciones_medico_paciente
            WHERE medico_id = :medico_id
              AND paciente_id = :paciente_id
              AND estado = 'activa'
        """), {
            "medico_id": actor_id,
            "paciente_id": paciente_id,
        }).scalar_one_or_none()

        if relacion_id is None:
            raise db.VinculacionNoDisponible()

        return db.revocar_vinculacion(
            c, relacion_id, actor_id,
            "medico", datos.motivo,
        )

    return ejecutar_cambio(
        response, perfil, "medico",
        "revocar_vinculacion",
        operacion,
    )