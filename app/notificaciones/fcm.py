from datetime import timedelta
from uuid import UUID

from firebase_admin import messaging
from app.auth.firebase import obtener_firebase_app
from sqlalchemy import text

from app.database.connection import engine

from app.seguridad.criptografia_fcm import (
    descifrar_token_fcm,
    calcular_huella_token_fcm,
)

from hmac import compare_digest


CANALES = {
    "mensaje_nuevo": "neuromedx_mensajes_v1",
    "solicitud_medico": "neuromedx_solicitudes_v1",
    "solicitud_aceptada": "neuromedx_solicitudes_v1",
    "solicitud_rechazada": "neuromedx_solicitudes_v1",
    "consentimiento_revocado": "neuromedx_solicitudes_v1",
    "reporte_generado": "neuromedx_documentos_v1",
    "videollamada": "neuromedx_videollamadas_v1",
}

CANAL_GENERAL = "neuromedx_generales_v1"


def enviar_notificacion_fcm(notificacion_id):

    notificacion_id = UUID(str(notificacion_id))

    resultado = {
        "destinatarios": 0,
        "enviadas": 0,
        "fallidas": 0,
    }

    # Consultar exclusivamente notificaciones confirmadas
    # y dispositivos de pacientes activos.

    with engine.connect() as connection:

        filas = connection.execute(
            text("""
                SELECT
                    n.id AS notificacion_id,
                    n.tipo,
                    i.token_cifrado,
                    i.token_hmac

                FROM public.notificaciones n

                JOIN public.usuarios u
                    ON u.id = n.usuario_id

                JOIN public.pacientes p
                    ON p.usuario_id = u.id

                JOIN public.instalaciones_fcm i
                    ON i.usuario_id = u.id

                WHERE n.id = :notificacion_id
                  AND n.leida = false
                  AND u.estado = true
                  AND u.rol = 'paciente'
                  AND i.estado = 'activa'
                  AND i.fecha_expiracion >
                      statement_timestamp()
                  AND i.token_cifrado IS NOT NULL
                  AND i.token_hmac IS NOT NULL
            """),
            {
                "notificacion_id": notificacion_id,
            },
        ).mappings().all()

    resultado["destinatarios"] = len(filas)

    for fila in filas:

        try:

            token = descifrar_token_fcm(
                fila["token_cifrado"]
            )

            huella = calcular_huella_token_fcm(token)

            if not compare_digest(
                huella,
                fila["token_hmac"],
            ):

                resultado["fallidas"] += 1
                continue

            canal = CANALES.get(
                fila["tipo"],
                CANAL_GENERAL,
            )

            mensaje = messaging.Message(

                token=token,

                notification=messaging.Notification(
                    title="NeuroMedX",
                    body=(
                        "Tienes una nueva actualizacion. "
                        "Abre NeuroMedX para consultarla."
                    ),
                ),

                data={
                    "notificacion_id": str(
                        fila["notificacion_id"]
                    ),
                },

                android=messaging.AndroidConfig(
                    priority="high",
                    ttl=timedelta(minutes=1),

                    notification=(
                        messaging.AndroidNotification(
                            channel_id=canal,
                            visibility="private",
                            tag=str(
                                fila["notificacion_id"]
                            ),
                        )
                    ),
                ),
            )

            messaging.send(
                mensaje,
                app=obtener_firebase_app(),
            )

            resultado["enviadas"] += 1

        except Exception:

            # No registrar tokens ni informacion sensible.
            resultado["fallidas"] += 1

    return resultado
