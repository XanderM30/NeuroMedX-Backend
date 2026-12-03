from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
)


class EsquemaSenal(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )


class DescripcionSDP(EsquemaSenal):

    sdp: StrictStr = Field(
        min_length=1,
        max_length=60000,
    )


class CandidatoICE(EsquemaSenal):

    candidate: StrictStr = Field(
        min_length=1,
        max_length=4096,
    )

    sdpMid: StrictStr | None = Field(
        default=None,
        max_length=256,
    )

    sdpMLineIndex: StrictInt | None = Field(
        default=None,
        ge=0,
        le=255,
    )

    usernameFragment: StrictStr | None = Field(
        default=None,
        max_length=256,
    )


class OfertaSDP(EsquemaSenal):

    tipo: Literal["oferta"]

    contenido: DescripcionSDP


class RespuestaSDP(EsquemaSenal):

    tipo: Literal["respuesta"]

    contenido: DescripcionSDP


class SenalICE(EsquemaSenal):

    tipo: Literal["candidato_ice"]

    contenido: CandidatoICE


SenalWebRTC = Annotated[
    OfertaSDP | RespuestaSDP | SenalICE,
    Field(discriminator="tipo"),
]