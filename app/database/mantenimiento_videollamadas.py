
import asyncio
import logging

from contextlib import asynccontextmanager, suppress

from sqlalchemy import text

from app.database.connection import engine


logger = logging.getLogger(
    "neuromedx.mantenimiento_videollamadas"
)

INTERVALO_SEGUNDOS = 30


def ejecutar_mantenimiento() -> dict:

    with engine.begin() as connection:

        connection.execute(
            text("SET LOCAL statement_timeout = '5s'")
        )

        connection.execute(
            text("SET LOCAL lock_timeout = '2s'")
        )

        resultado = connection.execute(
            text("""
                SELECT *
                FROM public.mantener_videollamadas()
            """)
        ).mappings().one()

        return dict(resultado)


async def ciclo_mantenimiento():

    while True:

        try:

            resultado = await asyncio.to_thread(
                ejecutar_mantenimiento
            )

            if any(resultado.values()):

                logger.info(
                    "Mantenimiento WebRTC: "
                    "expiradas=%s finalizadas=%s "
                    "senales_eliminadas=%s",
                    resultado["llamadas_expiradas"],
                    resultado["llamadas_finalizadas"],
                    resultado["senales_eliminadas"],
                )

        except asyncio.CancelledError:

            raise

        except Exception as error:

            logger.warning(
                "Mantenimiento WebRTC no disponible: %s",
                type(error).__name__,
            )

        await asyncio.sleep(
            INTERVALO_SEGUNDOS
        )


@asynccontextmanager
async def ciclo_vida_api(app):

    tarea = asyncio.create_task(
        ciclo_mantenimiento(),
        name="mantenimiento-videollamadas",
    )

    try:

        yield

    finally:

        tarea.cancel()

        with suppress(asyncio.CancelledError):

            await tarea
