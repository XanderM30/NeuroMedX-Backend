from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection


def consultar_expediente(
    connection: Connection,
    paciente_id: UUID,
) -> dict | None:

    fila = connection.execute(text("""
        SELECT
            id,
            paciente_id,
            tipo_sangre,
            alergias,
            enfermedades_cronicas,
            antecedentes_familiares,
            observaciones,
            fecha_creacion,
            fecha_actualizacion
        FROM public.expedientes_medicos
        WHERE paciente_id = :paciente_id
    """), {
        "paciente_id": paciente_id,
    }).mappings().one_or_none()

    return dict(fila) if fila else None


def validar_paginacion(
    pagina: int,
    por_pagina: int,
) -> None:

    if type(pagina) is not int:
        raise ValueError("Pagina no valida")

    if type(por_pagina) is not int:
        raise ValueError("Tamano de pagina no valido")

    if not 1 <= pagina <= 10000:
        raise ValueError("Pagina fuera de rango")

    if not 1 <= por_pagina <= 100:
        raise ValueError("Tamano de pagina fuera de rango")


def consultar_documentos(
    connection: Connection,
    paciente_id: UUID,
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:

    validar_paginacion(pagina, por_pagina)

    filas = connection.execute(text("""
        WITH filtrados AS (
            SELECT
                id,
                paciente_id,
                nombre_archivo,
                tipo_archivo,
                categoria,
                fecha_subida
            FROM public.archivos
            WHERE paciente_id = :paciente_id
        ),
        conteo AS (
            SELECT count(*) AS total
            FROM filtrados
        ),
        paginados AS (
            SELECT *
            FROM filtrados
            ORDER BY fecha_subida DESC, id DESC
            LIMIT :limite
            OFFSET :desplazamiento
        )
        SELECT
            conteo.total,
            paginados.*
        FROM conteo
        LEFT JOIN paginados ON true
        ORDER BY
            paginados.fecha_subida DESC,
            paginados.id DESC
    """), {
        "paciente_id": paciente_id,
        "limite": por_pagina,
        "desplazamiento": (pagina - 1) * por_pagina,
    }).mappings().all()

    total = int(filas[0]["total"])

    documentos = [
        {
            clave: valor
            for clave, valor in fila.items()
            if clave != "total"
        }
        for fila in filas
        if fila["id"] is not None
    ]

    return {
        "paciente_id": paciente_id,
        "documentos": documentos,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def consultar_resultados_ia(
    connection: Connection,
    paciente_id: UUID,
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:

    validar_paginacion(pagina, por_pagina)

    filas = connection.execute(text("""
        WITH filtrados AS (
            SELECT
                id,
                paciente_id,
                tipo_modelo,
                version_modelo,
                resultado,
                confianza,
                estado,
                fecha_ejecucion
            FROM public.resultados_ia
            WHERE paciente_id = :paciente_id
              AND estado = 'completado'
              AND tipo_modelo <> 'OCR'
        ),
        conteo AS (
            SELECT count(*) AS total
            FROM filtrados
        ),
        paginados AS (
            SELECT *
            FROM filtrados
            ORDER BY fecha_ejecucion DESC, id DESC
            LIMIT :limite
            OFFSET :desplazamiento
        )
        SELECT
            conteo.total,
            paginados.*
        FROM conteo
        LEFT JOIN paginados ON true
        ORDER BY
            paginados.fecha_ejecucion DESC,
            paginados.id DESC
    """), {
        "paciente_id": paciente_id,
        "limite": por_pagina,
        "desplazamiento": (pagina - 1) * por_pagina,
    }).mappings().all()

    total = int(filas[0]["total"])

    resultados = []

    for fila in filas:

        if fila["id"] is None:
            continue

        resultado = {
            clave: valor
            for clave, valor in fila.items()
            if clave != "total"
        }

        if resultado["confianza"] is not None:
            resultado["confianza"] = float(
                resultado["confianza"]
            )

        resultados.append(resultado)

    return {
        "paciente_id": paciente_id,
        "resultados": resultados,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            total + por_pagina - 1
        ) // por_pagina,
    }


def guardar_expediente(
    connection: Connection,
    paciente_id: UUID,
    datos: dict,
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    campos = {
        "tipo_sangre",
        "alergias",
        "enfermedades_cronicas",
        "antecedentes_familiares",
        "observaciones",
    }

    if set(datos) != campos:
        raise ValueError(
            "Campos de expediente no validos"
        )

    parametros = {
        campo: (
            valor.strip() or None
            if isinstance(valor, str)
            else valor
        )
        for campo, valor in datos.items()
    }

    parametros["paciente_id"] = paciente_id

    fila = connection.execute(text("""
        INSERT INTO public.expedientes_medicos (
            paciente_id,
            tipo_sangre,
            alergias,
            enfermedades_cronicas,
            antecedentes_familiares,
            observaciones,
            fecha_creacion,
            fecha_actualizacion
        )
        VALUES (
            :paciente_id,
            :tipo_sangre,
            :alergias,
            :enfermedades_cronicas,
            :antecedentes_familiares,
            :observaciones,
            statement_timestamp(),
            statement_timestamp()
        )
        ON CONFLICT (paciente_id)
        DO UPDATE SET
            tipo_sangre = EXCLUDED.tipo_sangre,
            alergias = EXCLUDED.alergias,
            enfermedades_cronicas =
                EXCLUDED.enfermedades_cronicas,
            antecedentes_familiares =
                EXCLUDED.antecedentes_familiares,
            observaciones = EXCLUDED.observaciones,
            fecha_actualizacion = statement_timestamp()
        RETURNING
            id,
            paciente_id,
            tipo_sangre,
            alergias,
            enfermedades_cronicas,
            antecedentes_familiares,
            observaciones,
            fecha_creacion,
            fecha_actualizacion
    """), parametros).mappings().one()

    return dict(fila)
