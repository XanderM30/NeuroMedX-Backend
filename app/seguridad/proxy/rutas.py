import re

from app.seguridad.proxy.configuracion import (
    RUTAS_PERMITIDAS,
)


UUID_PATRON = (
    r"[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{4}-"
    r"[0-9a-f]{12}"
)

RUTA_PERFIL = re.compile(
    rf"/medicos/pacientes/{UUID_PATRON}"
)

RUTA_MONITOREO = re.compile(
    rf"/medicos/pacientes/{UUID_PATRON}/monitoreo"
)

PARAMETROS_PAGINACION = frozenset({
    "pagina",
    "por_pagina",
})

PARAMETROS_MEDICIONES = frozenset({
    "pagina",
    "por_pagina",
    "dias",
    "tipo",
    "origen",
})

LIMITES_NUMERICOS = {
    "pagina": 10000,
    "por_pagina": 100,
    "dias": 31,
}


def ruta_permitida(
    metodo: str,
    path: str,
) -> bool:

    if (metodo, path) in RUTAS_PERMITIDAS:
        return True

    if metodo != "GET":
        return False

    return bool(
        RUTA_PERFIL.fullmatch(path)
        or RUTA_MONITOREO.fullmatch(path)
    )


def validar_parametros(
    metodo: str,
    path: str,
    query_string: bytes,
) -> str:

    if not query_string:
        return ""

    if metodo != "GET":
        raise ValueError("Parametros no permitidos.")

    if len(query_string) > 256:
        raise ValueError("Consulta demasiado extensa.")

    if path == "/medicos/pacientes":
        permitidos = PARAMETROS_PAGINACION

    elif (
        path == "/pacientes/mediciones"
        or RUTA_MONITOREO.fullmatch(path)
    ):
        permitidos = PARAMETROS_MEDICIONES

    else:
        raise ValueError("Parametros no permitidos.")

    try:
        consulta = query_string.decode("ascii")

    except UnicodeDecodeError as exc:
        raise ValueError("Consulta invalida.") from exc

    if not re.fullmatch(
        r"[a-z0-9_=&]+",
        consulta,
    ):
        raise ValueError("Consulta invalida.")

    parametros = {}

    for fragmento in consulta.split("&"):

        if fragmento.count("=") != 1:
            raise ValueError("Parametro invalido.")

        clave, valor = fragmento.split("=", 1)

        if (
            clave not in permitidos
            or clave in parametros
            or not valor
        ):
            raise ValueError("Parametro no permitido.")

        if clave in LIMITES_NUMERICOS:

            if not re.fullmatch(r"[1-9][0-9]{0,4}", valor):
                raise ValueError("Valor numerico invalido.")

            if int(valor) > LIMITES_NUMERICOS[clave]:
                raise ValueError("Valor fuera del limite.")

        elif clave == "tipo":

            if valor not in {
                "frecuencia_cardiaca",
                "spo2",
            }:
                raise ValueError("Tipo no permitido.")

        elif clave == "origen":

            if valor not in {"manual", "pulsera"}:
                raise ValueError("Origen no permitido.")

        parametros[clave] = valor

    return "&".join(
        f"{clave}={valor}"
        for clave, valor in parametros.items()
    )