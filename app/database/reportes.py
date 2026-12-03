import hashlib
import hmac
import json

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


MAXIMO_PDF = 5 * 1024 * 1024

SECCIONES_VALIDAS = (
    "antecedentes",
    "mediciones",
    "resultados_ia",
)


class ReporteInvalidoError(ValueError):
    pass


class IntegridadReporteError(RuntimeError):
    pass


def exigir_transaccion(connection: Connection):

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )


def normalizar_secciones(secciones: list[str]) -> list[str]:

    if (
        not secciones
        or len(secciones) != len(set(secciones))
        or not set(secciones).issubset(SECCIONES_VALIDAS)
    ):
        raise ReporteInvalidoError(
            "Secciones del reporte no validas"
        )

    return [
        seccion
        for seccion in SECCIONES_VALIDAS
        if seccion in secciones
    ]


def validar_pdf(pdf: bytes):

    if (
        not isinstance(pdf, bytes)
        or not 0 < len(pdf) <= MAXIMO_PDF
        or not pdf.startswith(b"%PDF-")
        or not pdf.rstrip().endswith(b"%%EOF")
    ):
        raise ReporteInvalidoError(
            "Contenido PDF no valido"
        )


def guardar_reporte(
    connection: Connection,
    reporte_id: UUID,
    paciente_id: UUID,
    medico_id: UUID,
    pdf: bytes,
    secciones: list[str],
    desde: datetime,
    hasta: datetime,
) -> dict:

    exigir_transaccion(connection)

    validar_pdf(pdf)

    secciones = normalizar_secciones(secciones)

    if (
        desde.utcoffset() is None
        or hasta.utcoffset() is None
        or desde >= hasta
        or (hasta - desde).total_seconds() > 31 * 86400
    ):
        raise ReporteInvalidoError(
            "Periodo del reporte no valido"
        )

    huella = hashlib.sha256(pdf).hexdigest()

    nombre = f"NeuroMedX_Reporte_{reporte_id}.pdf"

    fila = connection.execute(text("""
        INSERT INTO public.reportes (
            id,
            paciente_id,
            medico_id,
            nombre_archivo,
            ruta_archivo,
            tipo_reporte,
            generado_por,
            fecha_generacion,
            estado,
            contenido_pdf,
            tamano_bytes,
            sha256,
            secciones,
            periodo_desde,
            periodo_hasta
        )
        VALUES (
            :id,
            :paciente_id,
            :medico_id,
            :nombre,
            :ruta,
            'clinico',
            'medico',
            statement_timestamp(),
            'disponible',
            :pdf,
            :tamano,
            :sha256,
            CAST(:secciones AS jsonb),
            :desde,
            :hasta
        )
        RETURNING
            id,
            paciente_id,
            medico_id,
            nombre_archivo,
            tipo_reporte,
            generado_por,
            fecha_generacion,
            estado,
            tamano_bytes,
            secciones,
            periodo_desde,
            periodo_hasta
    """), {
        "id": reporte_id,
        "paciente_id": paciente_id,
        "medico_id": medico_id,
        "nombre": nombre,
        "ruta": f"postgresql:{reporte_id}",
        "pdf": pdf,
        "tamano": len(pdf),
        "sha256": huella,
        "secciones": json.dumps(secciones),
        "desde": desde,
        "hasta": hasta,
    }).mappings().one()

    return dict(fila)


def consultar_reportes(
    connection: Connection,
    paciente_id: UUID,
    medico_id: UUID,
    secciones_permitidas: list[str],
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:

    exigir_transaccion(connection)

    if (
        type(pagina) is not int
        or type(por_pagina) is not int
        or not 1 <= pagina <= 10000
        or not 1 <= por_pagina <= 100
    ):
        raise ReporteInvalidoError(
            "Paginacion no valida"
        )

    if not set(secciones_permitidas).issubset(
        SECCIONES_VALIDAS
    ):
        raise ReporteInvalidoError(
            "Secciones permitidas no validas"
        )

    filas = connection.execute(text("""
        WITH filtrados AS MATERIALIZED (
            SELECT
                id,
                paciente_id,
                medico_id,
                nombre_archivo,
                tipo_reporte,
                generado_por,
                fecha_generacion,
                estado,
                tamano_bytes,
                secciones,
                periodo_desde,
                periodo_hasta
            FROM public.reportes
            WHERE paciente_id = :paciente_id
              AND medico_id = :medico_id
              AND generado_por = 'medico'
              AND estado = 'disponible'
              AND contenido_pdf IS NOT NULL
              AND secciones <@
                  CAST(:permitidas AS jsonb)
        ),
        totales AS (
            SELECT COUNT(*) AS total
            FROM filtrados
        ),
        paginados AS (
            SELECT *
            FROM filtrados
            ORDER BY fecha_generacion DESC, id DESC
            LIMIT :limite
            OFFSET :desplazamiento
        )
        SELECT
            totales.total,
            paginados.*
        FROM totales
        LEFT JOIN paginados ON TRUE
        ORDER BY
            paginados.fecha_generacion DESC,
            paginados.id DESC
    """), {
        "paciente_id": paciente_id,
        "medico_id": medico_id,
        "permitidas": json.dumps(
            secciones_permitidas
        ),
        "limite": por_pagina,
        "desplazamiento": (
            pagina - 1
        ) * por_pagina,
    }).mappings().all()

    total = int(filas[0]["total"])

    reportes = []

    for fila in filas:

        if fila["id"] is not None:

            reporte = dict(fila)
            reporte.pop("total")

            reportes.append(reporte)

    return {
        "paciente_id": paciente_id,
        "reportes": reportes,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def consultar_metadatos_reporte(
    connection: Connection,
    reporte_id: UUID,
    paciente_id: UUID,
    medico_id: UUID,
) -> dict | None:

    exigir_transaccion(connection)

    fila = connection.execute(text("""
        SELECT
            id,
            paciente_id,
            medico_id,
            nombre_archivo,
            secciones,
            tamano_bytes,
            sha256
        FROM public.reportes
        WHERE id = :id
          AND paciente_id = :paciente_id
          AND medico_id = :medico_id
          AND generado_por = 'medico'
          AND estado = 'disponible'
          AND contenido_pdf IS NOT NULL
        FOR SHARE
    """), {
        "id": reporte_id,
        "paciente_id": paciente_id,
        "medico_id": medico_id,
    }).mappings().one_or_none()

    return dict(fila) if fila else None


def recuperar_pdf(
    connection: Connection,
    reporte_id: UUID,
    paciente_id: UUID,
    medico_id: UUID,
    secciones_permitidas: list[str],
) -> dict | None:

    exigir_transaccion(connection)

    if not set(secciones_permitidas).issubset(
        SECCIONES_VALIDAS
    ):
        raise ReporteInvalidoError(
            "Secciones permitidas no validas"
        )

    fila = connection.execute(text("""
        SELECT
            id,
            nombre_archivo,
            contenido_pdf,
            tamano_bytes,
            sha256
        FROM public.reportes
        WHERE id = :id
          AND paciente_id = :paciente_id
          AND medico_id = :medico_id
          AND generado_por = 'medico'
          AND estado = 'disponible'
          AND contenido_pdf IS NOT NULL
          AND secciones <@
              CAST(:permitidas AS jsonb)
        FOR SHARE
    """), {
        "id": reporte_id,
        "paciente_id": paciente_id,
        "medico_id": medico_id,
        "permitidas": json.dumps(
            secciones_permitidas
        ),
    }).mappings().one_or_none()

    if fila is None:
        return None

    pdf = bytes(fila["contenido_pdf"])

    try:
        validar_pdf(pdf)
    except ReporteInvalidoError as error:
        raise IntegridadReporteError(
            "Contenido PDF invalido"
        ) from error

    huella = hashlib.sha256(pdf).hexdigest()

    if (
        len(pdf) != fila["tamano_bytes"]
        or not hmac.compare_digest(
            huella,
            fila["sha256"],
        )
    ):
        raise IntegridadReporteError(
            "La integridad del reporte no coincide"
        )

    return {
        "id": fila["id"],
        "nombre_archivo": (
            f"NeuroMedX_Reporte_{reporte_id}.pdf"
        ),
        "contenido_pdf": pdf,
        "tamano_bytes": len(pdf),
    }


def consultar_reportes_propios(
    connection: Connection,
    paciente_id: UUID,
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:

    exigir_transaccion(connection)

    if (
        type(pagina) is not int
        or type(por_pagina) is not int
        or not 1 <= pagina <= 10000
        or not 1 <= por_pagina <= 100
    ):
        raise ReporteInvalidoError("Paginacion no valida")

    filas = connection.execute(text("""
        WITH propios AS MATERIALIZED (
            SELECT
                id,
                paciente_id,
                medico_id,
                nombre_archivo,
                tipo_reporte,
                generado_por,
                fecha_generacion,
                estado,
                tamano_bytes,
                secciones,
                periodo_desde,
                periodo_hasta
            FROM public.reportes
            WHERE paciente_id = :paciente_id
              AND generado_por = 'medico'
              AND estado = 'disponible'
              AND contenido_pdf IS NOT NULL
        ),
        totales AS (
            SELECT COUNT(*) AS total
            FROM propios
        ),
        paginados AS (
            SELECT *
            FROM propios
            ORDER BY fecha_generacion DESC, id DESC
            LIMIT :limite
            OFFSET :desplazamiento
        )
        SELECT totales.total, paginados.*
        FROM totales
        LEFT JOIN paginados ON TRUE
        ORDER BY
            paginados.fecha_generacion DESC,
            paginados.id DESC
    """), {
        "paciente_id": paciente_id,
        "limite": por_pagina,
        "desplazamiento": (pagina - 1) * por_pagina,
    }).mappings().all()

    total = int(filas[0]["total"])

    reportes = []

    for fila in filas:
        if fila["id"] is None:
            continue

        registro = dict(fila)
        registro.pop("total")
        reportes.append(registro)

    return {
        "paciente_id": paciente_id,
        "reportes": reportes,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def recuperar_pdf_propio(
    connection: Connection,
    reporte_id: UUID,
    paciente_id: UUID,
) -> dict | None:

    exigir_transaccion(connection)

    fila = connection.execute(text("""
        SELECT
            id,
            contenido_pdf,
            tamano_bytes,
            sha256
        FROM public.reportes
        WHERE id = :id
          AND paciente_id = :paciente_id
          AND generado_por = 'medico'
          AND estado = 'disponible'
          AND contenido_pdf IS NOT NULL
        FOR SHARE
    """), {
        "id": reporte_id,
        "paciente_id": paciente_id,
    }).mappings().one_or_none()

    if fila is None:
        return None

    pdf = bytes(fila["contenido_pdf"])

    try:
        validar_pdf(pdf)
    except ReporteInvalidoError as error:
        raise IntegridadReporteError(
            "Contenido PDF invalido"
        ) from error

    huella = hashlib.sha256(pdf).hexdigest()

    if (
        len(pdf) != fila["tamano_bytes"]
        or not isinstance(fila["sha256"], str)
        or not hmac.compare_digest(
            huella,
            fila["sha256"],
        )
    ):
        raise IntegridadReporteError(
            "La integridad del reporte no coincide"
        )

    return {
        "id": fila["id"],
        "nombre_archivo": (
            f"NeuroMedX_Reporte_{reporte_id}.pdf"
        ),
        "contenido_pdf": pdf,
        "tamano_bytes": len(pdf),
    }
