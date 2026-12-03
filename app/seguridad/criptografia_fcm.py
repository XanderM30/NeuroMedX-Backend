import base64
import binascii
import hashlib
import hmac
import os

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv


MAXIMO_BYTES_TOKEN = 2048

MAXIMO_BYTES_CIFRADO = 4096


class CriptografiaFcmError(Exception):
    pass


class ConfiguracionCriptograficaFcmError(
    CriptografiaFcmError
):
    pass


def cargar_clave(nombre: str) -> bytes:

    valor = os.environ.get(nombre)

    if not valor:
        raise ConfiguracionCriptograficaFcmError(
            "Configuracion criptografica FCM incompleta."
        )

    try:

        codificada = valor.encode("ascii")

        decodificada = base64.b64decode(
            codificada,
            altchars=b"-_",
            validate=True,
        )

        if len(decodificada) != 32:
            raise ValueError()

        if (
            base64.urlsafe_b64encode(decodificada)
            != codificada
        ):
            raise ValueError()

        return decodificada

    except (
        ValueError,
        UnicodeError,
        binascii.Error,
    ):

        raise ConfiguracionCriptograficaFcmError(
            "Configuracion criptografica FCM invalida."
        ) from None


@lru_cache(maxsize=1)
def obtener_criptografia():

    load_dotenv(override=False)

    clave_cifrado = cargar_clave(
        "NEUROMEDX_FCM_ENCRYPTION_KEY"
    )

    clave_hmac = cargar_clave(
        "NEUROMEDX_FCM_HMAC_KEY"
    )

    if hmac.compare_digest(
        clave_cifrado,
        clave_hmac,
    ):

        raise ConfiguracionCriptograficaFcmError(
            "Las claves FCM deben ser independientes."
        )

    return (
        Fernet(
            base64.urlsafe_b64encode(clave_cifrado)
        ),
        clave_hmac,
    )


def validar_token(token: str) -> bytes:

    if not isinstance(token, str):
        raise CriptografiaFcmError(
            "Token FCM no valido."
        )

    if not token.isascii():
        raise CriptografiaFcmError(
            "Token FCM no valido."
        )

    datos = token.encode("ascii")

    if not 1 <= len(datos) <= MAXIMO_BYTES_TOKEN:
        raise CriptografiaFcmError(
            "Longitud de token FCM no valida."
        )

    if any(
        caracter < 33 or caracter > 126
        for caracter in datos
    ):
        raise CriptografiaFcmError(
            "Token FCM no valido."
        )

    return datos


def cifrar_token_fcm(token: str) -> str:

    datos = validar_token(token)

    fernet, _ = obtener_criptografia()

    cifrado = fernet.encrypt(datos)

    if len(cifrado) > MAXIMO_BYTES_CIFRADO:
        raise CriptografiaFcmError(
            "Longitud de cifrado no valida."
        )

    return cifrado.decode("ascii")


def descifrar_token_fcm(cifrado: str) -> str:

    if not isinstance(cifrado, str):
        raise CriptografiaFcmError(
            "Formato cifrado no valido."
        )

    if not (
        1 <= len(cifrado) <= MAXIMO_BYTES_CIFRADO
    ):
        raise CriptografiaFcmError(
            "Formato cifrado no valido."
        )

    fernet, _ = obtener_criptografia()

    try:

        datos = fernet.decrypt(
            cifrado.encode("ascii")
        )

        token = datos.decode("ascii")

        validar_token(token)

        return token

    except (
        InvalidToken,
        UnicodeError,
        ValueError,
    ):

        raise CriptografiaFcmError(
            "No fue posible recuperar el token FCM."
        ) from None


def calcular_huella_token_fcm(token: str) -> str:

    datos = validar_token(token)

    _, clave_hmac = obtener_criptografia()

    return hmac.new(
        clave_hmac,
        datos,
        hashlib.sha256,
    ).hexdigest()


def verificar_huella_token_fcm(
    token: str,
    huella: str,
) -> bool:

    if not isinstance(huella, str):
        return False

    if len(huella) != 64:
        return False

    if any(
        caracter not in "0123456789abcdef"
        for caracter in huella
    ):
        return False

    return hmac.compare_digest(
        calcular_huella_token_fcm(token),
        huella,
    )
