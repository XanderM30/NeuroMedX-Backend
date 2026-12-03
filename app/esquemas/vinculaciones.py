from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)


VERSION_CONSENTIMIENTO = "1.2"


class EsquemaVinculacion(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )


class SolicitudVinculacion(EsquemaVinculacion):
    correo_paciente: str = Field(
        min_length=5,
        max_length=255,
    )

    @field_validator("correo_paciente")
    @classmethod
    def validar_correo(cls, valor: str) -> str:
        valor = valor.strip().lower()

        if valor.count("@") != 1:
            raise ValueError("Correo no valido")

        usuario, dominio = valor.split("@")

        if (
            not usuario
            or not dominio
            or "." not in dominio
            or any(c.isspace() for c in valor)
        ):
            raise ValueError("Correo no valido")

        return valor


class PermisosClinicos(EsquemaVinculacion):
    consultar_mediciones: StrictBool = False
    consultar_antecedentes: StrictBool = False
    consultar_reportes: StrictBool = False
    consultar_resultados_ia: StrictBool = False
    comunicacion_mensajes: StrictBool = False
    comunicacion_videollamadas: StrictBool = False


class AceptarVinculacion(EsquemaVinculacion):
    consentimiento_aceptado: Literal[True]
    version_consentimiento: Literal["1.0", "1.1", "1.2"]
    permisos: PermisosClinicos

    @field_validator("consentimiento_aceptado", mode="before")
    @classmethod
    def validar_aceptacion(cls, valor):
        if valor is not True:
            raise ValueError(
                "Se requiere consentimiento explicito"
            )
        return valor


    @model_validator(mode="after")
    def validar_version_permisos(self):

        if (
            self.version_consentimiento == "1.0"
            and self.permisos.comunicacion_mensajes
        ):
            raise ValueError(
                "La mensajeria requiere consentimiento 1.1"
            )

        if (
            self.version_consentimiento != "1.2"
            and self.permisos.comunicacion_videollamadas
        ):
            raise ValueError(
                "Las videollamadas requieren consentimiento 1.2"
            )

        return self


class ActualizarPermisos(AceptarVinculacion):
    pass


class RevocarVinculacion(EsquemaVinculacion):
    motivo: str | None = Field(
        default=None,
        max_length=500,
    )