from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database.dispositivos import (
    obtener_dispositivo_activo,
    DispositivoNoDisponibleError,
)


TIPOS_MEDICION = {
    "frecuencia_cardiaca": {
        "unidad": "bpm",
        "minimo": Decimal("1"),
        "maximo": Decimal("300"),
    },
    "spo2": {
        "unidad": "%",
        "minimo": Decimal("0"),
        "maximo": Decimal("100"),
    },
}


class MedicionInvalidaError(ValueError):
    pass


class PacienteNoDisponibleError(Exception):
    pass


def validar_medicion(
    tipo: str,
    valor,
) -> tuple[Decimal, str]:

    if tipo not in TIPOS_MEDICION:
        raise MedicionInvalidaError(
            "Tipo de medicion no admitido"
        )

    if isinstance(valor, bool):
        raise MedicionInvalidaError(
            "Valor de medicion invalido"
        )

    try:
        numero = Decimal(str(valor))

    except (InvalidOperation, ValueError, TypeError):
        raise MedicionInvalidaError(
            "Valor de medicion invalido"
        )

    if not numero.is_finite():
        raise MedicionInvalidaError(
            "La medicion debe ser un numero finito"
        )

    configuracion = TIPOS_MEDICION[tipo]

    if not (
        configuracion["minimo"]
        <= numero
        <= configuracion["maximo"]
    ):
        raise MedicionInvalidaError(
            "Valor fuera del rango admitido"
        )

    return numero, configuracion["unidad"]


def validar_fecha_medicion(
    fecha: datetime,
) -> datetime:

    if not isinstance(fecha, datetime):
        raise MedicionInvalidaError(
            "Fecha de medicion invalida"
        )

    if fecha.tzinfo is None or fecha.utcoffset() is None:
        raise MedicionInvalidaError(
            "La fecha debe incluir zona horaria"
        )

    fecha = fecha.astimezone(timezone.utc)

    if fecha > datetime.now(timezone.utc):
        raise MedicionInvalidaError(
            "No se admiten mediciones futuras"
        )

    return fecha


def registrar_medicion(
    connection: Connection,
    paciente_id: UUID,
    tipo: str,
    valor,
    origen: str,
    fecha_medicion: datetime,
    dispositivo_id: UUID | None = None,
) -> dict:

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    numero, unidad = validar_medicion(
        tipo,
        valor,
    )

    fecha = validar_fecha_medicion(
        fecha_medicion
    )

    if origen not in ("manual", "pulsera"):
        raise MedicionInvalidaError(
            "Origen de medicion invalido"
        )

    if origen == "manual" and dispositivo_id is not None:
        raise MedicionInvalidaError(
            "Una medicion manual no requiere dispositivo"
        )

    if origen == "pulsera" and dispositivo_id is None:
        raise MedicionInvalidaError(
            "Se requiere un dispositivo asociado"
        )

    paciente = connection.execute(
        text("""
            SELECT p.id
            FROM public.pacientes p
            JOIN public.usuarios u
                ON u.id = p.usuario_id
            WHERE p.id = :paciente_id
              AND u.rol = 'paciente'
              AND u.estado IS TRUE
            FOR SHARE OF p, u
        """),
        {"paciente_id": paciente_id},
    ).scalar_one_or_none()

    if paciente is None:
        raise PacienteNoDisponibleError(
            "Paciente no disponible"
        )

    if origen == "pulsera":

        dispositivo = obtener_dispositivo_activo(
            connection,
            paciente_id,
            dispositivo_id,
        )

        if dispositivo is None:
            raise DispositivoNoDisponibleError(
                "Dispositivo no disponible"
            )

    resultado = connection.execute(
        text("""
            INSERT INTO public.mediciones (
                paciente_id,
                dispositivo_id,
                tipo_medicion,
                valor,
                unidad,
                origen,
                fecha_medicion
            )
            VALUES (
                :paciente_id,
                :dispositivo_id,
                :tipo,
                :valor,
                :unidad,
                :origen,
                :fecha
            )
            RETURNING
                id,
                paciente_id,
                dispositivo_id,
                tipo_medicion,
                valor,
                unidad,
                origen,
                fecha_medicion,
                fecha_registro
        """),
        {
            "paciente_id": paciente_id,
            "dispositivo_id": dispositivo_id,
            "tipo": tipo,
            "valor": numero,
            "unidad": unidad,
            "origen": origen,
            "fecha": fecha,
        },
    ).mappings().one()

    if origen == "pulsera":

        connection.execute(
            text("""
                UPDATE public.dispositivos
                SET ultima_conexion = GREATEST(
                    ultima_conexion,
                    statement_timestamp()
                )
                WHERE id = :dispositivo_id
                  AND paciente_id = :paciente_id
            """),
            {
                "dispositivo_id": dispositivo_id,
                "paciente_id": paciente_id,
            },
        )

    return dict(resultado)


def consultar_mediciones_paciente(
    connection: Connection,
    paciente_id: UUID,
    desde: datetime,
    hasta: datetime,
    tipo: str | None = None,
    origen: str | None = None,
    pagina: int = 1,
    por_pagina: int = 50,
) -> dict:

    """
    Consulta mediciones de un paciente previamente
    autorizado por la capa de servicios.

    No concede autorizacion por si misma.
    """

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    desde = validar_fecha_medicion(desde)
    hasta = validar_fecha_medicion(hasta)

    if desde >= hasta:
        raise MedicionInvalidaError(
            "Intervalo de fechas invalido"
        )

    if (hasta - desde).total_seconds() > 31 * 86400:
        raise MedicionInvalidaError(
            "El periodo maximo de consulta es de 31 dias"
        )

    if tipo is not None and tipo not in TIPOS_MEDICION:
        raise MedicionInvalidaError(
            "Tipo de medicion no admitido"
        )

    if origen not in (None, "manual", "pulsera"):
        raise MedicionInvalidaError(
            "Origen de medicion invalido"
        )

    if not 1 <= pagina <= 10000:
        raise MedicionInvalidaError(
            "Pagina invalida"
        )

    if not 1 <= por_pagina <= 100:
        raise MedicionInvalidaError(
            "Cantidad de registros invalida"
        )

    condiciones = [
        "m.paciente_id = :paciente_id",
        "m.fecha_medicion >= :desde",
        "m.fecha_medicion <= :hasta",
        "m.tipo_medicion IN ('frecuencia_cardiaca', 'spo2')",
    ]

    parametros = {
        "paciente_id": paciente_id,
        "desde": desde,
        "hasta": hasta,
    }

    if tipo is not None:
        condiciones.append(
            "m.tipo_medicion = :tipo"
        )
        parametros["tipo"] = tipo

    if origen is not None:
        condiciones.append(
            "m.origen = :origen"
        )
        parametros["origen"] = origen

    filtros = " AND ".join(condiciones)

    resultados = connection.execute(
        text(f"""
            WITH filtradas AS MATERIALIZED (
                SELECT
                    m.id,
                    m.paciente_id,
                    m.dispositivo_id,
                    m.tipo_medicion,
                    m.valor,
                    m.unidad,
                    m.origen,
                    m.fecha_medicion,
                    m.fecha_registro
                FROM public.mediciones m
                WHERE {filtros}
            ),
            total AS (
                SELECT COUNT(*) AS cantidad
                FROM filtradas
            ),
            registros AS (
                SELECT *
                FROM filtradas
                ORDER BY fecha_medicion DESC, id DESC
                LIMIT :limite
                OFFSET :desplazamiento
            )
            SELECT
                total.cantidad,
                registros.*
            FROM total
            LEFT JOIN registros ON true
            ORDER BY
                registros.fecha_medicion DESC,
                registros.id DESC
        """),
        {
            **parametros,
            "limite": por_pagina,
            "desplazamiento": (
                (pagina - 1) * por_pagina
            ),
        },
    ).mappings().all()

    total = int(resultados[0]["cantidad"])

    mediciones = [
        {
            clave: valor
            for clave, valor in fila.items()
            if clave != "cantidad"
        }
        for fila in resultados
        if fila["id"] is not None
    ]

    return {
        "mediciones": mediciones,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": (
            (total + por_pagina - 1) // por_pagina
        ),
    }


def consultar_ultimas_mediciones(
    connection: Connection,
    paciente_id: UUID,
) -> dict:

    """
    Recupera la ultima medicion registrada
    de cada signo vital admitido.

    Requiere autorizacion previa del paciente.
    """

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    resultados = connection.execute(
        text("""
            SELECT DISTINCT ON (m.tipo_medicion)
                m.id,
                m.paciente_id,
                m.dispositivo_id,
                m.tipo_medicion,
                m.valor,
                m.unidad,
                m.origen,
                m.fecha_medicion,
                m.fecha_registro
            FROM public.mediciones m
            WHERE m.paciente_id = :paciente_id
              AND m.tipo_medicion IN (
                  'frecuencia_cardiaca',
                  'spo2'
              )
              AND m.fecha_medicion <= statement_timestamp()
            ORDER BY
                m.tipo_medicion,
                m.fecha_medicion DESC,
                m.id DESC
        """),
        {"paciente_id": paciente_id},
    ).mappings().all()

    respuesta = {
        "frecuencia_cardiaca": None,
        "spo2": None,
    }

    for fila in resultados:
        respuesta[fila["tipo_medicion"]] = dict(fila)

    return respuesta


def consultar_resumen_mediciones(
    connection: Connection,
    paciente_id: UUID,
    desde: datetime,
    hasta: datetime,
    tipo: str | None = None,
    origen: str | None = None,
) -> dict:

    """
    Calcula estadisticas sobre las mediciones del
    periodo completo, sin aplicar paginacion.

    Requiere autorizacion clinica previa.
    """

    if not connection.in_transaction():
        raise RuntimeError(
            "Se requiere una transaccion activa"
        )

    desde = validar_fecha_medicion(desde)
    hasta = validar_fecha_medicion(hasta)

    if desde >= hasta:
        raise MedicionInvalidaError(
            "Intervalo de fechas invalido"
        )

    if (hasta - desde).total_seconds() > 31 * 86400:
        raise MedicionInvalidaError(
            "El periodo maximo es de 31 dias"
        )

    if tipo is not None and tipo not in TIPOS_MEDICION:
        raise MedicionInvalidaError(
            "Tipo de medicion no admitido"
        )

    if origen not in (None, "manual", "pulsera"):
        raise MedicionInvalidaError(
            "Origen de medicion invalido"
        )

    resultados = connection.execute(
        text("""
            WITH filtradas AS MATERIALIZED (
                SELECT
                    id,
                    tipo_medicion,
                    valor,
                    unidad,
                    fecha_medicion
                FROM public.mediciones
                WHERE paciente_id = :paciente_id
                  AND fecha_medicion >= :desde
                  AND fecha_medicion <= :hasta
                  AND tipo_medicion IN (
                      'frecuencia_cardiaca',
                      'spo2'
                  )
                  AND (
                      CAST(:tipo AS varchar) IS NULL
                      OR tipo_medicion = :tipo
                  )
                  AND (
                      CAST(:origen AS varchar) IS NULL
                      OR origen = :origen
                  )
            ),
            estadisticas AS (
                SELECT
                    tipo_medicion,
                    COUNT(*) AS cantidad,
                    ROUND(AVG(valor), 2) AS promedio,
                    MIN(valor) AS minimo,
                    MAX(valor) AS maximo
                FROM filtradas
                GROUP BY tipo_medicion
            ),
            recientes AS (
                SELECT DISTINCT ON (tipo_medicion)
                    tipo_medicion,
                    valor AS ultimo_valor,
                    fecha_medicion AS ultima_medicion
                FROM filtradas
                ORDER BY
                    tipo_medicion,
                    fecha_medicion DESC,
                    id DESC
            )
            SELECT
                e.tipo_medicion,
                e.cantidad,
                e.promedio,
                e.minimo,
                e.maximo,
                r.ultimo_valor,
                r.ultima_medicion
            FROM estadisticas e
            JOIN recientes r
                ON r.tipo_medicion = e.tipo_medicion
        """),
        {
            "paciente_id": paciente_id,
            "desde": desde,
            "hasta": hasta,
            "tipo": tipo,
            "origen": origen,
        },
    ).mappings().all()

    resumen = {}

    for nombre, configuracion in TIPOS_MEDICION.items():

        resumen[nombre] = {
            "unidad": configuracion["unidad"],
            "cantidad": 0,
            "promedio": None,
            "minimo": None,
            "maximo": None,
            "ultimo_valor": None,
            "ultima_medicion": None,
        }

    for fila in resultados:

        nombre = fila["tipo_medicion"]

        resumen[nombre].update({
            "cantidad": int(fila["cantidad"]),
            "promedio": float(fila["promedio"]),
            "minimo": float(fila["minimo"]),
            "maximo": float(fila["maximo"]),
            "ultimo_valor": float(
                fila["ultimo_valor"]
            ),
            "ultima_medicion": fila["ultima_medicion"],
        })

    return resumen
