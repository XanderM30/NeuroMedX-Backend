from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)


class ActualizarExpediente(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        strict=True,
    )

    tipo_sangre: Literal[
        "A+", "A-",
        "B+", "B-",
        "AB+", "AB-",
        "O+", "O-",
    ] | None

    alergias: str | None = Field(
        max_length=5000,
    )

    enfermedades_cronicas: str | None = Field(
        max_length=5000,
    )

    antecedentes_familiares: str | None = Field(
        max_length=5000,
    )

    observaciones: str | None = Field(
        max_length=5000,
    )