import json
import os
from uuid import uuid4
from unittest.mock import patch

import pytest

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.clinica import autorizar_acceso_clinico

from test_relaciones_clinicas import entorno_relacion


pytestmark = pytest.mark.skipif(
    os.getenv("NEUROMEDX_PRUEBAS_POSTGRESQL") != "1",
    reason="Pruebas PostgreSQL no habilitadas",
)


PERMISO = "consultar_mediciones"


@pytest.fixture
def entorno_clinico(entorno_relacion):

    entorno = entorno_relacion
    conexion = entorno["conexion"]

    conexion.execute(
        text("""
            INSERT INTO public.permisos_relacion (
                relacion_id,
                consultar_mediciones,
                consultar_antecedentes,
                consultar_reportes,
                consultar_resultados_ia
            )
            VALUES (
                :relacion,
                true,
                false,
                false,
                false
            )
        """),
        {"relacion": entorno["relacion_id"]},
    )

    entorno["perfil"] = {
        "usuario": {
            "id": entorno["medico_usuario"],
            "rol": "medico",
            "estado": True,
        },
        "medico": {
            "id": entorno["medico_id"],
            "usuario_id": entorno["medico_usuario"],
            "estado_verificacion": "verificado",
        },
    }

    return entorno


def crear_consentimiento(
    entorno,
    permisos,
    estado="aceptado",
    desplazamiento=0,
    relacion_id=None,
):

    return entorno["conexion"].execute(
        text("""
            INSERT INTO public.consentimientos (
                relacion_id,
                paciente_id,
                version,
                permisos,
                estado,
                fecha_aceptacion,
                fecha_revocacion
            )
            VALUES (
                :relacion,
                :paciente,
                '1.0',
                CAST(:permisos AS jsonb),
                CAST(:estado AS varchar),
                now() + (
                    :desplazamiento * interval '1 second'
                ),
                CASE
                    WHEN CAST(:estado AS varchar) = 'revocado'
                    THEN now() + (
                        :desplazamiento * interval '1 second'
                    )
                    ELSE NULL
                END
            )
            RETURNING id
        """),
        {
            "relacion": (
                relacion_id or entorno["relacion_id"]
            ),
            "paciente": entorno["paciente_id"],
            "permisos": json.dumps(permisos),
            "estado": estado,
            "desplazamiento": desplazamiento,
        },
    ).scalar_one()


def autorizar(entorno, permiso=PERMISO):

    return autorizar_acceso_clinico(
        entorno["conexion"],
        entorno["perfil"],
        entorno["paciente_id"],
        permiso,
    )


def comprobar_denegacion(entorno, permiso=PERMISO):

    with pytest.raises(HTTPException) as error:
        autorizar(entorno, permiso)

    assert error.value.status_code == 403

    assert error.value.detail == (
        "No existe autorizacion para consultar "
        "esta informacion clinica"
    )


def consentimiento_valido(entorno):

    return crear_consentimiento(
        entorno,
        {PERMISO: True},
    )


def test_autorizacion_completa(entorno_clinico):

    consentimiento_id = consentimiento_valido(
        entorno_clinico
    )

    resultado = autorizar(entorno_clinico)

    assert resultado["consentimiento_id"] == consentimiento_id
    assert resultado["permiso"] == PERMISO
    assert resultado["version_consentimiento"] == "1.0"

    for campo in (
        "medico_id",
        "paciente_id",
        "relacion_id",
    ):
        assert resultado[campo] == entorno_clinico[campo]

    assert resultado["usuario_id"] == (
        entorno_clinico["medico_usuario"]
    )


def test_consentimiento_inexistente(entorno_clinico):

    comprobar_denegacion(entorno_clinico)


@pytest.mark.parametrize(
    "estado",
    ["revocado", "reemplazado"],
)
def test_consentimiento_no_vigente(
    entorno_clinico,
    estado,
):

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        estado=estado,
    )

    comprobar_denegacion(entorno_clinico)


def test_consentimiento_futuro(entorno_clinico):

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        desplazamiento=86400,
    )

    comprobar_denegacion(entorno_clinico)


def test_consentimientos_ambiguos(entorno_clinico):

    consentimiento_valido(entorno_clinico)
    consentimiento_valido(entorno_clinico)

    comprobar_denegacion(entorno_clinico)


@pytest.mark.parametrize(
    "valor",
    [True, False, "true", 1, None],
)
def test_valores_de_permiso(
    entorno_clinico,
    valor,
):

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: valor},
    )

    if valor is True:
        assert autorizar(entorno_clinico)
    else:
        comprobar_denegacion(entorno_clinico)


def test_permiso_ausente(entorno_clinico):

    crear_consentimiento(
        entorno_clinico,
        {"consultar_reportes": True},
    )

    comprobar_denegacion(entorno_clinico)


@pytest.mark.parametrize(
    "permisos",
    [
        [],
        ["consultar_mediciones"],
        "true",
        None,
    ],
)
def test_json_incorrecto(
    entorno_clinico,
    permisos,
):

    crear_consentimiento(
        entorno_clinico,
        permisos,
    )

    comprobar_denegacion(entorno_clinico)


def test_permiso_desconocido(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    comprobar_denegacion(
        entorno_clinico,
        "permiso_desconocido",
    )


def test_permiso_relacional_desactivado(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["conexion"].execute(
        text("""
            UPDATE public.permisos_relacion
            SET consultar_mediciones = false
            WHERE relacion_id = :id
        """),
        {"id": entorno_clinico["relacion_id"]},
    )

    comprobar_denegacion(entorno_clinico)


def test_sin_permisos_relacionales(entorno_relacion):

    entorno = entorno_relacion

    entorno["perfil"] = {
        "usuario": {
            "id": entorno["medico_usuario"],
            "rol": "medico",
            "estado": True,
        },
        "medico": {
            "id": entorno["medico_id"],
            "usuario_id": entorno["medico_usuario"],
            "estado_verificacion": "verificado",
        },
    }

    consentimiento_valido(entorno)

    comprobar_denegacion(entorno)


@pytest.mark.parametrize(
    "estado",
    [
        "pendiente",
        "revocada",
        "rechazada",
        "expirada",
    ],
)
def test_vinculacion_no_autorizada(
    entorno_clinico,
    estado,
):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["conexion"].execute(
        text("""
            UPDATE public.relaciones_medico_paciente
            SET
                estado = CAST(:estado AS varchar),
                fecha_respuesta = CASE
                    WHEN CAST(:estado AS varchar) = 'pendiente'
                    THEN NULL
                    ELSE now()
                END,
                fecha_revocacion = CASE
                    WHEN CAST(:estado AS varchar) = 'revocada'
                    THEN now()
                    ELSE NULL
                END
            WHERE id = :id
        """),
        {
            "estado": estado,
            "id": entorno_clinico["relacion_id"],
        },
    )

    comprobar_denegacion(entorno_clinico)


def test_medico_no_verificado(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["perfil"]["medico"][
        "estado_verificacion"
    ] = "pendiente"

    comprobar_denegacion(entorno_clinico)


def test_medico_desactivado(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["perfil"]["usuario"][
        "estado"
    ] = False

    comprobar_denegacion(entorno_clinico)


def test_paciente_desactivado(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["conexion"].execute(
        text("""
            UPDATE public.usuarios
            SET estado = false
            WHERE id = :id
        """),
        {"id": entorno_clinico["paciente_usuario"]},
    )

    comprobar_denegacion(entorno_clinico)


def test_identidad_inconsistente(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["perfil"]["medico"][
        "usuario_id"
    ] = uuid4()

    comprobar_denegacion(entorno_clinico)


def test_identificador_invalido(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    entorno_clinico["paciente_id"] = "id-invalido"

    comprobar_denegacion(entorno_clinico)


def test_medico_ajeno(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    otro_usuario = entorno_clinico["conexion"].execute(
        text("""
            SELECT usuario_id
            FROM public.medicos
            WHERE id = :id
        """),
        {"id": entorno_clinico["otro_medico_id"]},
    ).scalar_one()

    entorno_clinico["perfil"]["usuario"][
        "id"
    ] = otro_usuario

    entorno_clinico["perfil"]["medico"][
        "usuario_id"
    ] = otro_usuario

    entorno_clinico["perfil"]["medico"][
        "id"
    ] = entorno_clinico["otro_medico_id"]

    comprobar_denegacion(entorno_clinico)


def test_ultimo_consentimiento_revocado(entorno_clinico):

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        desplazamiento=-60,
    )

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        estado="revocado",
    )

    comprobar_denegacion(entorno_clinico)


def test_ultimo_consentimiento_valido(entorno_clinico):

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        estado="revocado",
        desplazamiento=-60,
    )

    ultimo = consentimiento_valido(entorno_clinico)

    resultado = autorizar(entorno_clinico)

    assert resultado["consentimiento_id"] == ultimo


def test_consentimiento_de_otra_relacion(entorno_clinico):

    otra_relacion = entorno_clinico["conexion"].execute(
        text("""
            INSERT INTO public.relaciones_medico_paciente (
                medico_id,
                paciente_id,
                estado,
                fecha_solicitud,
                fecha_respuesta
            )
            VALUES (
                :medico,
                :paciente,
                'activa',
                now(),
                now()
            )
            RETURNING id
        """),
        {
            "medico": entorno_clinico["otro_medico_id"],
            "paciente": entorno_clinico["paciente_id"],
        },
    ).scalar_one()

    crear_consentimiento(
        entorno_clinico,
        {PERMISO: True},
        relacion_id=otra_relacion,
    )

    comprobar_denegacion(entorno_clinico)


def test_error_postgresql(entorno_clinico):

    consentimiento_valido(entorno_clinico)

    with patch(
        "app.auth.clinica.obtener_consentimiento_vigente",
        side_effect=SQLAlchemyError("Error simulado"),
    ):

        with pytest.raises(HTTPException) as error:
            autorizar(entorno_clinico)

    assert error.value.status_code == 503


@pytest.mark.parametrize(
    "permiso",
    [
        "consultar_antecedentes",
        "consultar_reportes",
        "consultar_resultados_ia",
    ],
)
def test_otros_permisos_clinicos(
    entorno_clinico,
    permiso,
):

    entorno_clinico["conexion"].execute(
        text("""
            UPDATE public.permisos_relacion
            SET
                consultar_antecedentes = true,
                consultar_reportes = true,
                consultar_resultados_ia = true
            WHERE relacion_id = :id
        """),
        {"id": entorno_clinico["relacion_id"]},
    )

    crear_consentimiento(
        entorno_clinico,
        {permiso: True},
    )

    resultado = autorizar(
        entorno_clinico,
        permiso,
    )

    assert resultado["permiso"] == permiso

    comprobar_denegacion(
        entorno_clinico,
        PERMISO,
    )