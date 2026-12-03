import json

from uuid import UUID, uuid4

from sqlalchemy import text

from app.database.connection import engine


MODELOS_PERMITIDOS = frozenset({
    "BERT",
    "MLP",
})

MAXIMO_RESULTADO_BYTES = 262144


def serializar_json(datos: dict) -> str:

    if not isinstance(datos, dict):
        raise ValueError("Se requiere un objeto JSON")

    contenido = json.dumps(
        datos,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )

    if len(contenido.encode("utf-8")) > MAXIMO_RESULTADO_BYTES:
        raise ValueError("El resultado supera el limite permitido")

    return contenido


def registrar_resultado_ia(
    usuario: dict,
    tipo_modelo: str,
    version_modelo: str,
    entrada: dict,
    resultado: dict,
) -> dict:

    if tipo_modelo not in MODELOS_PERMITIDOS:
        raise ValueError("Modelo no admitido")

    if (
        not isinstance(version_modelo, str)
        or not version_modelo.strip()
        or len(version_modelo) > 50
    ):
        raise ValueError("Version de modelo no valida")

    if (
        usuario.get("rol") != "paciente"
        or usuario.get("estado") is not True
    ):
        raise PermissionError(
            "Se requiere un paciente activo"
        )

    usuario_id = UUID(str(usuario["id"]))

    entrada_json = serializar_json(entrada)

    resultado_json = serializar_json(resultado)

    with engine.begin() as connection:

        paciente_id = connection.execute(
            text("""
                SELECT p.id

                FROM public.pacientes p

                JOIN public.usuarios u
                    ON u.id = p.usuario_id

                WHERE u.id = :usuario_id
                  AND u.rol = 'paciente'
                  AND u.estado IS TRUE

                FOR SHARE OF p, u
            """),
            {
                "usuario_id": usuario_id,
            },
        ).scalar_one_or_none()

        if paciente_id is None:

            raise PermissionError(
                "Paciente no autorizado"
            )

        registro = connection.execute(
            text("""
                INSERT INTO public.resultados_ia (
                    id,
                    paciente_id,
                    archivo_id,
                    tipo_modelo,
                    version_modelo,
                    entrada,
                    resultado,
                    confianza,
                    estado,
                    fecha_ejecucion
                )

                VALUES (
                    :id,
                    :paciente_id,
                    NULL,
                    :tipo_modelo,
                    :version_modelo,
                    CAST(:entrada AS jsonb),
                    CAST(:resultado AS jsonb),
                    NULL,
                    'completado',
                    statement_timestamp()
                )

                RETURNING
                    id,
                    paciente_id,
                    tipo_modelo,
                    version_modelo,
                    estado,
                    fecha_ejecucion
            """),
            {
                "id": uuid4(),
                "paciente_id": paciente_id,
                "tipo_modelo": tipo_modelo,
                "version_modelo": version_modelo,
                "entrada": entrada_json,
                "resultado": resultado_json,
            },
        ).mappings().one()

        return dict(registro)