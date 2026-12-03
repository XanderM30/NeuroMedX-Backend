
import re

from urllib.parse import parse_qsl, urlencode

from app.seguridad.proxy.configuracion import (
    RUTAS_PERMITIDAS,
    LIMITES_CUERPO,
    LIMITE_CUERPO_PREDETERMINADO,
)


UUID_PATRON = (
    r"[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}"
)

U = UUID_PATRON

PACIENTE = rf"/medicos/pacientes/{U}"

RUTA_PERFIL = re.compile(PACIENTE)

RUTA_MONITOREO = re.compile(
    rf"{PACIENTE}/monitoreo"
)


# Metodo, ruta, limite de cuerpo.

RUTAS_DINAMICAS = tuple(
    (metodo, re.compile(patron), limite)
    for metodo, patron, limite in (

        ("GET", PACIENTE, 0),

        ("GET", rf"{PACIENTE}/monitoreo", 0),

        ("GET", rf"{PACIENTE}/expediente", 0),

        ("GET", rf"{PACIENTE}/documentos", 0),

        ("GET", rf"{PACIENTE}/resultados-ia", 0),

        ("GET", rf"{PACIENTE}/reportes", 0),

        ("POST", rf"{PACIENTE}/reportes", 4096),

        ("GET",
         rf"{PACIENTE}/(?:reportes|documentos)/{U}/descargar",
         0),

        ("POST", rf"{PACIENTE}/revocar", 4096),

        ("POST",
         rf"/medicos/solicitudes/{U}/cancelar",
         4096),

        ("POST",
         rf"/pacientes/solicitudes/{U}/(?:aceptar|rechazar)",
         8192),

        ("PATCH",
         rf"/pacientes/medicos/{U}/permisos",
         8192),

        ("POST",
         rf"/pacientes/medicos/{U}/revocar",
         4096),

        ("GET",
         rf"/pacientes/documentos/{U}/descargar",
         0),

        ("GET",
         rf"/pacientes/reportes/{U}/descargar",
         0),

        ("GET",
         rf"/mensajes/conversaciones/{U}",
         0),

        ("POST",
         rf"/mensajes/conversaciones/{U}",
         32768),

        ("POST",
         rf"/mensajes/conversaciones/{U}/lectura",
         16384),

        ("POST",
         rf"/notificaciones/{U}/leer",
         4096),

        ("GET",
         rf"/videollamadas/relaciones/{U}",
         0),

        ("POST",
         rf"/videollamadas/relaciones/{U}",
         4096),

        ("GET",
         rf"/videollamadas/relaciones/{U}/{U}",
         0),

        ("POST",
         rf"/videollamadas/relaciones/{U}/{U}/"
         r"(?:aceptar|rechazar|cancelar|finalizar)",
         4096),

        ("GET",
         rf"/videollamadas/senalizacion/{U}/{U}",
         0),

        ("POST",
         rf"/videollamadas/senalizacion/{U}/{U}",
         262144),
    )
)


LIMITES_ESTATICOS = {
    ("POST", "/medicos/solicitudes"): 4096,

    ("PUT", "/pacientes/expediente"): 65536,

    ("POST", "/notificaciones/leer-todas"): 4096,

    ("POST", "/pacientes/documentos"): 5242880,
}


PARAMETROS_PAGINACION = frozenset({
    "pagina",
    "por_pagina",
})

PARAMETROS_MEDICIONES = (
    PARAMETROS_PAGINACION
    | {"dias", "tipo", "origen"}
)

LIMITES_NUMERICOS = {
    "pagina": 10000,
    "por_pagina": 100,
    "dias": 31,
    "despues_de": 9007199254740991,
    "limite": 100,
}


PAGINACION_ESTATICA = frozenset({
    "/medicos/pacientes",
    "/medicos/solicitudes",
    "/pacientes/solicitudes",
    "/pacientes/medicos",
    "/pacientes/documentos",
    "/pacientes/reportes",
    "/mensajes/conversaciones",
})


PAGINACION_DINAMICA = tuple(
    re.compile(patron)
    for patron in (
        rf"{PACIENTE}/(?:documentos|reportes|resultados-ia)",
        rf"/mensajes/conversaciones/{U}",
        rf"/videollamadas/relaciones/{U}",
    )
)


def ruta_permitida(metodo: str, path: str) -> bool:

    if (metodo, path) in RUTAS_PERMITIDAS:
        return True

    return any(
        metodo == permitido
        and patron.fullmatch(path)
        for permitido, patron, _ in RUTAS_DINAMICAS
    )


def limite_cuerpo(metodo: str, path: str) -> int:

    if metodo not in {"POST", "PUT", "PATCH"}:
        return 0

    if not ruta_permitida(metodo, path):
        return 0

    if (metodo, path) in LIMITES_ESTATICOS:
        return LIMITES_ESTATICOS[(metodo, path)]

    for permitido, patron, limite in RUTAS_DINAMICAS:

        if metodo == permitido and patron.fullmatch(path):
            return limite

    return LIMITES_CUERPO.get(
        path,
        LIMITE_CUERPO_PREDETERMINADO,
    )


def es_descarga_pdf(metodo: str, path: str) -> bool:

    return metodo == "GET" and bool(
        re.fullmatch(
            rf"{PACIENTE}/(?:reportes|documentos)/{U}/descargar",
            path,
        )
        or re.fullmatch(
            rf"/pacientes/documentos/{U}/descargar",
            path,
        )
        or re.fullmatch(
            rf"/pacientes/reportes/{U}/descargar",
            path,
        )
    )


def validar_parametros(
    metodo: str,
    path: str,
    query_string: bytes,
) -> str:

    if path == "/notificaciones/fcm/estado":

        if metodo != "GET":
            raise ValueError("Metodo no permitido")

        if len(query_string) != 51:
            raise ValueError("Consulta FCM invalida")

        consulta = query_string.decode("ascii")

        patron = (
            r"instalacion_id="
            r"[0-9a-f]{8}-"
            r"[0-9a-f]{4}-"
            r"4[0-9a-f]{3}-"
            r"[89ab][0-9a-f]{3}-"
            r"[0-9a-f]{12}"
        )

        if not re.fullmatch(patron, consulta):
            raise ValueError("Instalacion no valida")

        return consulta

    if not query_string:
        return ""

    if metodo == "POST" and path == "/pacientes/documentos":

        if len(query_string) > 2048:
            raise ValueError("Consulta demasiado extensa")

        consulta = query_string.decode("ascii")

        if re.search(r"%(?![0-9a-fA-F]{2})", consulta):
            raise ValueError("Codificacion incorrecta")

        pares = parse_qsl(
            consulta,
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=2,
        )

        parametros = {}

        for clave, valor in pares:

            if clave in parametros:
                raise ValueError("Parametro duplicado")

            if clave not in {"nombre", "categoria"}:
                raise ValueError("Parametro no permitido")

            parametros[clave] = valor

        from app.database.documentos import (
            normalizar_nombre,
            CATEGORIAS,
        )

        if "nombre" not in parametros:
            raise ValueError("Nombre obligatorio")

        parametros["nombre"] = normalizar_nombre(
            parametros["nombre"]
        )

        if parametros.get(
            "categoria", "documento"
        ) not in CATEGORIAS:
            raise ValueError("Categoria incorrecta")

        return urlencode(parametros)

    if metodo != "GET":
        raise ValueError("Parametros no permitidos")

    if len(query_string) > 256:
        raise ValueError("Consulta demasiado extensa")

    if path == "/pacientes/mediciones" or RUTA_MONITOREO.fullmatch(path):

        permitidos = PARAMETROS_MEDICIONES

    elif path == "/notificaciones":

        permitidos = (
            PARAMETROS_PAGINACION
            | {"solo_no_leidas"}
        )

    elif re.fullmatch(
        rf"/videollamadas/senalizacion/{U}/{U}",
        path,
    ):

        permitidos = {
            "despues_de",
            "limite",
        }

    elif (
        path in PAGINACION_ESTATICA
        or any(
            patron.fullmatch(path)
            for patron in PAGINACION_DINAMICA
        )
    ):

        permitidos = PARAMETROS_PAGINACION

    else:
        raise ValueError("Parametros no permitidos")

    consulta = query_string.decode("ascii")

    if not re.fullmatch(r"[a-z0-9_=&]+", consulta):
        raise ValueError("Consulta invalida")

    parametros = {}

    for fragmento in consulta.split("&"):

        if fragmento.count("=") != 1:
            raise ValueError("Parametro invalido")

        clave, valor = fragmento.split("=", 1)

        if (
            clave not in permitidos
            or clave in parametros
            or not valor
        ):
            raise ValueError("Parametro no permitido")

        if clave in LIMITES_NUMERICOS:

            if not re.fullmatch(
                r"0|[1-9][0-9]{0,15}",
                valor,
            ):
                raise ValueError("Valor numerico invalido")

            minimo = (
                0 if clave == "despues_de" else 1
            )

            if not minimo <= int(valor) <= LIMITES_NUMERICOS[clave]:
                raise ValueError("Valor fuera del limite")

        elif clave == "tipo":

            if valor not in {
                "frecuencia_cardiaca",
                "spo2",
            }:
                raise ValueError("Tipo no permitido")

        elif clave == "origen":

            if valor not in {"manual", "pulsera"}:
                raise ValueError("Origen no permitido")

        elif clave == "solo_no_leidas":

            if valor not in {"true", "false"}:
                raise ValueError("Filtro incorrecto")

        parametros[clave] = valor

    return "&".join(
        f"{clave}={valor}"
        for clave, valor in parametros.items()
    )
