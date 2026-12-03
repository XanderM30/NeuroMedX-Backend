import hashlib
import hmac
import re
import unicodedata

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection


MAXIMO_DOCUMENTO = 5 * 1024 * 1024

CUOTA_PACIENTE = 100 * 1024 * 1024

MAXIMO_DOCUMENTOS = 50

CATEGORIAS = frozenset({
    "receta",
    "estudio_clinico",
    "documento",
    "otro",
})


class DocumentoInvalidoError(ValueError):
    pass


class CuotaDocumentosError(RuntimeError):
    pass


class IntegridadDocumentoError(RuntimeError):
    pass


class PacienteDocumentoError(PermissionError):
    pass


def exigir_transaccion(connection: Connection):

    if not connection.in_transaction():

        raise RuntimeError(
            "Se requiere una transaccion activa"
        )


def validar_pdf(pdf: bytes):

    if not isinstance(pdf, bytes):

        raise DocumentoInvalidoError(
            "Contenido binario no valido"
        )

    if not 10 <= len(pdf) <= MAXIMO_DOCUMENTO:

        raise DocumentoInvalidoError(
            "Tamano de documento no permitido"
        )

    if not re.match(
        rb"^%PDF-(?:1\.[0-7]|2\.0)(?:\r\n|\r|\n)",
        pdf,
    ):

        raise DocumentoInvalidoError(
            "Cabecera PDF no valida"
        )

    if not pdf.rstrip().endswith(b"%%EOF"):

        raise DocumentoInvalidoError(
            "Documento PDF incompleto"
        )


def normalizar_nombre(nombre: str) -> str:

    if not isinstance(nombre, str):

        raise DocumentoInvalidoError(
            "Nombre no valido"
        )

    nombre = unicodedata.normalize(
        "NFC",
        nombre.strip(),
    )

    if (
        not 5 <= len(nombre) <= 150
        or not nombre.lower().endswith(".pdf")
        or nombre.startswith(".")
        or any(
            caracter in nombre
            for caracter in '/\\:*?"<>|'
        )
        or any(
            unicodedata.category(c).startswith("C")
            for c in nombre
        )
    ):

        raise DocumentoInvalidoError(
            "Nombre de documento no permitido"
        )

    return nombre


def guardar_documento(
    connection: Connection,
    paciente_id: UUID,
    usuario_id: UUID,
    nombre: str,
    categoria: str,
    pdf: bytes,
) -> dict:

    exigir_transaccion(connection)

    validar_pdf(pdf)

    nombre = normalizar_nombre(nombre)

    if categoria not in CATEGORIAS:

        raise DocumentoInvalidoError(
            "Categoria no permitida"
        )

    # Serializar cargas del mismo paciente.

    connection.execute(
        text("""
            SELECT pg_advisory_xact_lock(
                hashtextextended(
                    :clave,
                    0
                )
            )
        """),
        {
            "clave": (
                f"neuromedx:documentos:v1:{paciente_id}"
            ),
        },
    )

    propietario = connection.execute(
        text("""
            SELECT p.id

            FROM public.pacientes p

            JOIN public.usuarios u
                ON u.id = p.usuario_id

            WHERE p.id = :paciente_id
              AND u.id = :usuario_id
              AND u.estado IS TRUE
              AND u.rol = 'paciente'

            FOR SHARE OF p, u
        """),
        {
            "paciente_id": paciente_id,
            "usuario_id": usuario_id,
        },
    ).scalar_one_or_none()

    if propietario is None:

        raise PacienteDocumentoError(
            "Paciente no autorizado"
        )

    cuota = connection.execute(
        text("""
            SELECT
                COUNT(*) AS total,

                COALESCE(
                    SUM(tamano_bytes),
                    0
                ) AS bytes_utilizados

            FROM public.archivos

            WHERE paciente_id = :paciente_id
        """),
        {
            "paciente_id": paciente_id,
        },
    ).mappings().one()

    if cuota["total"] >= MAXIMO_DOCUMENTOS:

        raise CuotaDocumentosError(
            "Limite de documentos alcanzado"
        )

    if (
        cuota["bytes_utilizados"] + len(pdf)
        > CUOTA_PACIENTE
    ):

        raise CuotaDocumentosError(
            "Cuota de almacenamiento alcanzada"
        )

    documento_id = uuid4()

    huella = hashlib.sha256(pdf).hexdigest()

    fila = connection.execute(
        text("""
            INSERT INTO public.archivos (
                id,
                paciente_id,
                usuario_id,
                nombre_archivo,
                nombre_almacenado,
                ruta_archivo,
                tipo_archivo,
                categoria,
                estado_ocr,
                fecha_subida,
                contenido_pdf,
                tamano_bytes,
                sha256
            )

            VALUES (
                :id,
                :paciente_id,
                :usuario_id,
                :nombre,
                :almacenado,
                :ruta,
                'application/pdf',
                :categoria,
                'no_aplica',
                statement_timestamp(),
                :pdf,
                :tamano,
                :sha256
            )

            RETURNING
                id,
                paciente_id,
                nombre_archivo,
                tipo_archivo,
                categoria,
                fecha_subida,
                tamano_bytes
        """),
        {
            "id": documento_id,
            "paciente_id": paciente_id,
            "usuario_id": usuario_id,
            "nombre": nombre,
            "almacenado": f"{documento_id}.pdf",
            "ruta": f"postgresql:{documento_id}",
            "categoria": categoria,
            "pdf": pdf,
            "tamano": len(pdf),
            "sha256": huella,
        },
    ).mappings().one()

    return dict(fila)


def recuperar_documento(
    connection: Connection,
    paciente_id: UUID,
    documento_id: UUID,
) -> dict | None:

    exigir_transaccion(connection)

    fila = connection.execute(
        text("""
            SELECT
                id,
                paciente_id,
                nombre_archivo,
                contenido_pdf,
                tamano_bytes,
                sha256

            FROM public.archivos

            WHERE id = :documento_id

              AND paciente_id = :paciente_id

              AND tipo_archivo = 'application/pdf'

              AND contenido_pdf IS NOT NULL
        """),
        {
            "documento_id": documento_id,
            "paciente_id": paciente_id,
        },
    ).mappings().one_or_none()

    if fila is None:

        return None

    pdf = bytes(fila["contenido_pdf"])

    try:

        validar_pdf(pdf)

    except DocumentoInvalidoError as error:

        raise IntegridadDocumentoError(
            "Contenido PDF invalido"
        ) from error

    huella = hashlib.sha256(pdf).hexdigest()

    if (
        len(pdf) != fila["tamano_bytes"]

        or not hmac.compare_digest(
            huella,
            fila["sha256"],
        )
    ):

        raise IntegridadDocumentoError(
            "Integridad del documento incorrecta"
        )

    return {
        "id": fila["id"],
        "paciente_id": fila["paciente_id"],
        "nombre_archivo": fila["nombre_archivo"],
        "contenido_pdf": pdf,
        "tamano_bytes": len(pdf),
    }