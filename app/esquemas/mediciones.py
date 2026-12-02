from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from decimal import Decimal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    AwareDatetime,
    StringConstraints,
    field_validator,
    model_validator,
)


TipoMedicion = Literal[
    "frecuencia_cardiaca",
    "spo2",
]

OrigenMedicion = Literal[
    "manual",
    "pulsera",
]

EstadoDispositivo = Literal[
    "activo",
    "inactivo",
    "perdido",
    "desvinculado",
]


class RegistroDispositivo(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    identificador: Annotated[
        str,
        StringConstraints(
            min_length=8,
            max_length=128,
            pattern=r"^[A-Za-z0-9:_-]+$",
        ),
    ]

    nombre: str = Field(
        min_length=2,
        max_length=100,
    )

    modelo: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )


class RespuestaDispositivo(BaseModel):

    id: UUID
    identificador: str
    nombre: str
    modelo: str | None
    estado: EstadoDispositivo
    fecha_registro: AwareDatetime
    ultima_conexion: AwareDatetime | None


class RespuestaRegistroDispositivo(
    RespuestaDispositivo
):

    paciente_id: UUID
    existente: bool


class RespuestaDispositivos(BaseModel):

    total: int = Field(ge=0)
    dispositivos: list[RespuestaDispositivo]


class RegistroMedicion(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
    )

    tipo: TipoMedicion

    valor: Decimal = Field(
        max_digits=6,
        decimal_places=2,
    )

    origen: OrigenMedicion

    fecha_medicion: AwareDatetime

    dispositivo_id: UUID | None = None

    @field_validator("valor", mode="before")
    @classmethod
    def validar_valor_numerico(cls, valor):

        if isinstance(valor, bool):
            raise ValueError(
                "El valor no puede ser booleano"
            )

        if not isinstance(
            valor,
            (int, float, Decimal),
        ):
            raise ValueError(
                "Se requiere un valor numerico"
            )

        return valor

    @model_validator(mode="after")
    def validar_medicion_completa(self):

        if self.tipo == "frecuencia_cardiaca":

            if not Decimal("1") <= self.valor <= Decimal("300"):
                raise ValueError(
                    "Frecuencia cardiaca fuera del rango admitido"
                )

        elif self.tipo == "spo2":

            if not Decimal("0") <= self.valor <= Decimal("100"):
                raise ValueError(
                    "Saturacion de oxigeno fuera del rango admitido"
                )

        if (
            self.origen == "manual"
            and self.dispositivo_id is not None
        ):
            raise ValueError(
                "La medicion manual no requiere dispositivo"
            )

        if (
            self.origen == "pulsera"
            and self.dispositivo_id is None
        ):
            raise ValueError(
                "Se requiere un dispositivo asociado"
            )

        return self


class RespuestaMedicion(BaseModel):

    id: UUID
    paciente_id: UUID
    dispositivo_id: UUID | None

    tipo_medicion: TipoMedicion

    valor: float

    unidad: Literal["bpm", "%"]

    origen: OrigenMedicion

    fecha_medicion: AwareDatetime
    fecha_registro: AwareDatetime


class RespuestaHistorialMediciones(BaseModel):

    mediciones: list[RespuestaMedicion]

    total: int = Field(ge=0)

    pagina: int = Field(ge=1)

    por_pagina: int = Field(
        ge=1,
        le=100,
    )

    total_paginas: int = Field(ge=0)


class RespuestaUltimasMediciones(BaseModel):

    frecuencia_cardiaca: RespuestaMedicion | None

    spo2: RespuestaMedicion | None