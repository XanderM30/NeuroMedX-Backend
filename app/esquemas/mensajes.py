from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


MAXIMO_CONTENIDO_MENSAJE = 4000


class EnviarMensaje(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    id: UUID

    contenido: str = Field(
        min_length=1,
        max_length=MAXIMO_CONTENIDO_MENSAJE,
        strict=True,
    )

    @field_validator("contenido")
    @classmethod
    def validar_contenido(cls, valor: str) -> str:

        if not valor.strip():
            raise ValueError(
                "El mensaje no puede estar vacio."
            )

        if any(
            ord(caracter) < 32
            and caracter not in "\n\r\t"
            for caracter in valor
        ):
            raise ValueError(
                "El mensaje contiene caracteres no permitidos."
            )

        return valor


class ConfirmarLectura(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    mensajes: list[UUID] = Field(
        min_length=1,
        max_length=100,
    )

    @field_validator("mensajes")
    @classmethod
    def validar_mensajes(
        cls,
        valores: list[UUID],
    ) -> list[UUID]:

        if len(set(valores)) != len(valores):
            raise ValueError(
                "Los identificadores no pueden repetirse."
            )

        return valores