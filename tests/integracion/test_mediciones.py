from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.database.dispositivos import (
    registrar_dispositivo,
    consultar_dispositivos_paciente,
    DispositivoNoDisponibleError,
)

from app.database.mediciones import (
    registrar_medicion,
    consultar_mediciones_paciente,
    consultar_ultimas_mediciones,
    MedicionInvalidaError,
    PacienteNoDisponibleError,
)

pytestmark = [
    pytest.mark.integracion,
    pytest.mark.postgresql,
]


def crear_paciente(c):
    token = uuid4().hex

    usuario = c.execute(text("""
        INSERT INTO public.usuarios (
            firebase_uid, correo, nombre,
            apellido, rol, estado
        )
        VALUES (
            :uid, :correo, 'Paciente',
            'Prueba', 'paciente', true
        )
        RETURNING id
    """), {
        "uid": f"prueba_mediciones_{token}",
        "correo": f"{token}@example.invalid",
    }).scalar_one()

    paciente = c.execute(text("""
        INSERT INTO public.pacientes (usuario_id)
        VALUES (:usuario)
        RETURNING id
    """), {"usuario": usuario}).scalar_one()

    return usuario, paciente


@pytest.fixture
def escenario(conexion_postgresql_pruebas):
    c = conexion_postgresql_pruebas

    usuario, paciente = crear_paciente(c)
    _, otro = crear_paciente(c)

    dispositivo = registrar_dispositivo(
        c, paciente,
        f"NEUROMEDX-{uuid4().hex}",
        "Pulsera de prueba",
        "ESP32-C3",
    )

    return c, usuario, paciente, otro, dispositivo


def guardar(e, **cambios):
    c, usuario, paciente, otro, dispositivo = e

    datos = {
        "connection": c,
        "paciente_id": paciente,
        "tipo": "frecuencia_cardiaca",
        "valor": 75,
        "origen": "manual",
        "fecha_medicion": datetime.now(timezone.utc),
        "dispositivo_id": None,
    }

    datos.update(cambios)

    return registrar_medicion(**datos)


def consultar(e, **filtros):
    hasta = datetime.now(timezone.utc)

    return consultar_mediciones_paciente(
        e[0], e[2],
        hasta - timedelta(days=7),
        hasta,
        **filtros,
    )


def test_registro_dispositivo(escenario):
    e = escenario
    assert e[4]["existente"] is False
    assert e[4]["estado"] == "activo"
    assert e[4]["paciente_id"] == e[2]


def test_registro_repetido(escenario):
    e = escenario

    d = registrar_dispositivo(
        e[0], e[2], e[4]["identificador"],
        "Pulsera de prueba", "ESP32-C3",
    )

    assert d["existente"] is True
    assert d["id"] == e[4]["id"]


def test_registro_dispositivo_ajeno(escenario):
    e = escenario

    with pytest.raises(DispositivoNoDisponibleError):
        registrar_dispositivo(
            e[0], e[3], e[4]["identificador"],
            "Pulsera ajena", "ESP32-C3",
        )


def test_listado_dispositivos(escenario):
    e = escenario

    assert len(consultar_dispositivos_paciente(
        e[0], e[2]
    )) == 1

    assert consultar_dispositivos_paciente(
        e[0], e[3]
    ) == []


@pytest.mark.parametrize("tipo,valor,unidad", [
    ("frecuencia_cardiaca", 75, "bpm"),
    ("spo2", 98, "%"),
])
@pytest.mark.parametrize("origen", ["manual", "pulsera"])
def test_guardar_medicion(escenario, tipo, valor, unidad, origen):
    e = escenario

    r = guardar(
        e, tipo=tipo, valor=valor, origen=origen,
        dispositivo_id=e[4]["id"] if origen == "pulsera" else None,
    )

    assert r["tipo_medicion"] == tipo
    assert r["valor"] == Decimal(str(valor))
    assert r["unidad"] == unidad
    assert r["origen"] == origen

    almacenada = e[0].execute(text("""
        SELECT valor FROM public.mediciones
        WHERE id = :id
    """), {"id": r["id"]}).scalar_one()

    assert almacenada == Decimal(str(valor))


def test_ultima_conexion(escenario):
    e = escenario

    guardar(e, origen="pulsera", dispositivo_id=e[4]["id"])

    fecha = e[0].execute(text("""
        SELECT ultima_conexion
        FROM public.dispositivos
        WHERE id = :id
    """), {"id": e[4]["id"]}).scalar_one()

    assert fecha is not None


def test_historial(escenario):
    guardar(escenario)
    guardar(escenario, tipo="spo2", valor=98)

    r = consultar(escenario)

    assert r["total"] == 2
    assert len(r["mediciones"]) == 2


def test_ultimas_mediciones(escenario):
    e = escenario

    guardar(e, valor=70, fecha_medicion=(
        datetime.now(timezone.utc) - timedelta(minutes=10)
    ))

    reciente = guardar(e, valor=80)
    guardar(e, tipo="spo2", valor=98)

    r = consultar_ultimas_mediciones(e[0], e[2])

    assert r["frecuencia_cardiaca"]["id"] == reciente["id"]
    assert r["spo2"]["valor"] == Decimal("98")


def test_filtro_tipo(escenario):
    guardar(escenario)
    guardar(escenario, tipo="spo2", valor=98)

    r = consultar(escenario, tipo="spo2")

    assert r["total"] == 1
    assert r["mediciones"][0]["tipo_medicion"] == "spo2"


def test_filtro_origen(escenario):
    e = escenario

    guardar(e)
    guardar(e, origen="pulsera", dispositivo_id=e[4]["id"])

    r = consultar(e, origen="pulsera")

    assert r["total"] == 1
    assert r["mediciones"][0]["origen"] == "pulsera"


def test_paginacion(escenario):
    for valor in range(70, 75):
        guardar(escenario, valor=valor)

    a = consultar(escenario, pagina=1, por_pagina=2)
    b = consultar(escenario, pagina=2, por_pagina=2)

    assert a["total"] == 5
    assert a["total_paginas"] == 3
    assert len(a["mediciones"]) == 2
    assert len(b["mediciones"]) == 2

    assert {
        x["id"] for x in a["mediciones"]
    }.isdisjoint({
        x["id"] for x in b["mediciones"]
    })


def test_aislamiento(escenario):
    e = escenario

    guardar(e)
    guardar(e, paciente_id=e[3])

    r = consultar(e)

    assert r["total"] == 1
    assert r["mediciones"][0]["paciente_id"] == e[2]


def test_medicion_dispositivo_ajeno(escenario):
    e = escenario

    with pytest.raises(DispositivoNoDisponibleError):
        guardar(
            e, paciente_id=e[3], origen="pulsera",
            dispositivo_id=e[4]["id"],
        )


@pytest.mark.parametrize("estado", [
    "inactivo", "perdido", "desvinculado",
])
def test_dispositivo_no_activo(escenario, estado):
    e = escenario

    e[0].execute(text("""
        UPDATE public.dispositivos
        SET estado = CAST(:estado AS varchar)
        WHERE id = :id
    """), {
        "estado": estado,
        "id": e[4]["id"],
    })

    with pytest.raises(DispositivoNoDisponibleError):
        guardar(
            e, origen="pulsera",
            dispositivo_id=e[4]["id"],
        )


@pytest.mark.parametrize("tipo,valor", [
    ("frecuencia_cardiaca", -1),
    ("frecuencia_cardiaca", 301),
    ("spo2", -1),
    ("spo2", 101),
    ("spo2", float("nan")),
    ("spo2", float("inf")),
    ("spo2", True),
    ("temperatura", 36.5),
])
def test_valor_invalido(escenario, tipo, valor):
    with pytest.raises(MedicionInvalidaError):
        guardar(escenario, tipo=tipo, valor=valor)


def test_fecha_futura(escenario):
    with pytest.raises(MedicionInvalidaError):
        guardar(escenario, fecha_medicion=(
            datetime.now(timezone.utc) + timedelta(days=1)
        ))


def test_fecha_sin_zona(escenario):
    with pytest.raises(MedicionInvalidaError):
        guardar(escenario, fecha_medicion=datetime.now())


def test_paciente_desactivado(escenario):
    e = escenario

    e[0].execute(text("""
        UPDATE public.usuarios
        SET estado = false
        WHERE id = :id
    """), {"id": e[1]})

    with pytest.raises(PacienteNoDisponibleError):
        guardar(e)


def test_pulsera_sin_dispositivo(escenario):
    with pytest.raises(MedicionInvalidaError):
        guardar(escenario, origen="pulsera")


def test_manual_con_dispositivo(escenario):
    with pytest.raises(MedicionInvalidaError):
        guardar(
            escenario,
            dispositivo_id=escenario[4]["id"],
        )


def test_historial_vacio(escenario):
    r = consultar(escenario)

    assert r["total"] == 0
    assert r["mediciones"] == []
    assert r["total_paginas"] == 0


def test_ultimas_mediciones_vacias(escenario):
    e = escenario

    assert consultar_ultimas_mediciones(e[0], e[2]) == {
        "frecuencia_cardiaca": None,
        "spo2": None,
    }