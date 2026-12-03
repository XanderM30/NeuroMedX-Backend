from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    UUID4,
    field_validator,
)


VERSION_CONSENTIMIENTO_FCM = "1.0"

MAXIMO_BYTES_TOKEN_FCM = 2048


class EsquemaFcm(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        frozen=True,
    )


class IdentificacionInstalacionFcm(EsquemaFcm):

    instalacion_id: UUID4


class TokenInstalacionFcm(IdentificacionInstalacionFcm):

    token_fcm: SecretStr = Field(
        min_length=1,
        max_length=MAXIMO_BYTES_TOKEN_FCM,
        repr=False,
    )

    @field_validator("token_fcm", mode="before")
    @classmethod
    def validar_tipo_token(cls, valor):

        if not isinstance(valor, str):
            raise ValueError(
                "Formato de token no permitido."
            )

        return valor

    @field_validator("token_fcm")
    @classmethod
    def validar_token(cls, valor):

        token = valor.get_secret_value()

        if not token.isascii():
            raise ValueError(
                "Formato de token no permitido."
            )

        if not (
            1 <= len(token.encode("utf-8"))
            <= MAXIMO_BYTES_TOKEN_FCM
        ):
            raise ValueError(
                "Longitud de token no permitida."
            )

        if any(
            ord(caracter) < 33
            or ord(caracter) > 126
            for caracter in token
        ):
            raise ValueError(
                "Formato de token no permitido."
            )

        return valor


class RegistroInstalacionFcm(TokenInstalacionFcm):

    plataforma: Literal["android"]

    consentimiento: bool = Field(strict=True)

    version_consentimiento: Literal["1.0"]

    @field_validator("consentimiento")
    @classmethod
    def validar_consentimiento(cls, valor):

        if valor is not True:
            raise ValueError(
                "Se requiere consentimiento explicito."
            )

        return valor


class RenovacionInstalacionFcm(TokenInstalacionFcm):

    version_vinculacion: UUID4


class DesvinculacionInstalacionFcm(
    IdentificacionInstalacionFcm
):

    version_vinculacion: UUID4


class RespuestaInstalacionFcm(EsquemaFcm):

    instalacion_id: UUID4

    usuario_id: UUID

    version_vinculacion: UUID4

    plataforma: Literal["android"]

    estado: Literal["activa", "revocada"]

    vigente: bool

    version_consentimiento: str

    fecha_consentimiento: AwareDatetime

    fecha_registro: AwareDatetime

    fecha_actualizacion: AwareDatetime

    fecha_expiracion: AwareDatetime

    fecha_revocacion: AwareDatetime | None = None
