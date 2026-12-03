from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
)


SeccionReporte = Literal[
    "antecedentes",
    "mediciones",
    "resultados_ia",
]


class GenerarReporte(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    dias: StrictInt = Field(
        default=7,
        ge=1,
        le=31,
    )

    secciones: list[SeccionReporte] = Field(
        min_length=1,
        max_length=3,
    )

    @field_validator("secciones")
    @classmethod
    def validar_secciones(cls, valor):

        if len(valor) != len(set(valor)):
            raise ValueError(
                "No se permiten secciones duplicadas"
            )

        orden = (
            "antecedentes",
            "mediciones",
            "resultados_ia",
        )

        return [
            seccion
            for seccion in orden
            if seccion in valor
        ]