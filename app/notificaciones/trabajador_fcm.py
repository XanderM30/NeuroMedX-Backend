import logging
import time

from uuid import UUID

from app.database.connection import engine

from app.notificaciones.fcm import (
    enviar_notificacion_fcm,
)


logger = logging.getLogger("neuromedx.fcm")

CANAL = "neuromedx_notificaciones_fcm"


def escuchar_notificaciones():

    while True:

        try:

            with engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as conexion:

                driver = (
                    conexion.connection.driver_connection
                )

                try:

                    with driver.cursor() as cursor:

                        cursor.execute(
                            "LISTEN neuromedx_notificaciones_fcm"
                        )

                    logger.info(
                        "Escucha FCM iniciada."
                    )

                    while True:

                        for evento in driver.notifies(
                            timeout=10
                        ):

                            if evento.channel != CANAL:
                                continue

                            try:

                                identificador = UUID(
                                    evento.payload
                                )

                                resultado = (
                                    enviar_notificacion_fcm(
                                        identificador
                                    )
                                )

                                logger.info(
                                    "FCM: destinos=%s "
                                    "enviadas=%s fallidas=%s",
                                    resultado["destinatarios"],
                                    resultado["enviadas"],
                                    resultado["fallidas"],
                                )

                            except Exception:

                                logger.warning(
                                    "No fue posible procesar "
                                    "una notificacion FCM."
                                )

                finally:

                    try:

                        with driver.cursor() as cursor:

                            cursor.execute(
                                "UNLISTEN *"
                            )

                    except Exception:

                        conexion.invalidate()

        except KeyboardInterrupt:

            logger.info(
                "Trabajador FCM detenido."
            )

            return

        except Exception:

            logger.warning(
                "Conexion FCM interrumpida. "
                "Reconectando en cinco segundos."
            )

            time.sleep(5)


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | "
            "%(levelname)s | "
            "%(message)s"
        ),
    )

    escuchar_notificaciones()
