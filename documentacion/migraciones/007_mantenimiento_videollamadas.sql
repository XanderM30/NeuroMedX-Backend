BEGIN;

DO $$
BEGIN

    IF current_database() NOT IN (
        'neuromedx_connect',
        'neuromedx_connect_test'
    )
    OR current_user <> 'postgres'
    OR inet_client_addr() IS NULL
    OR inet_client_addr() NOT IN (
        '127.0.0.1'::inet,
        '::1'::inet
    ) THEN

        RAISE EXCEPTION 'Entorno incorrecto';

    END IF;

END
$$;

CREATE FUNCTION public.mantener_videollamadas()

RETURNS TABLE (
    llamadas_expiradas bigint,
    llamadas_finalizadas bigint,
    senales_eliminadas bigint
)

LANGUAGE plpgsql

SECURITY DEFINER

SET search_path = pg_catalog, pg_temp

AS $funcion$

DECLARE

    v_expiradas bigint := 0;
    v_finalizadas bigint := 0;
    v_eliminadas bigint := 0;

BEGIN

    IF NOT pg_try_advisory_xact_lock(
        728163901234567001::bigint
    ) THEN

        RETURN QUERY
        SELECT 0::bigint, 0::bigint, 0::bigint;

        RETURN;

    END IF;

    WITH candidatas AS (

        SELECT id

        FROM public.videollamadas

        WHERE estado = 'pendiente'
          AND fecha_expiracion <= statement_timestamp()

        ORDER BY fecha_expiracion

        LIMIT 500

        FOR UPDATE SKIP LOCKED

    )

    UPDATE public.videollamadas v

    SET estado = 'sin_respuesta',
        fecha_fin = statement_timestamp()

    FROM candidatas c

    WHERE v.id = c.id;

    GET DIAGNOSTICS v_expiradas = ROW_COUNT;


    WITH candidatas AS (

        SELECT id

        FROM public.videollamadas

        WHERE estado = 'en_curso'

          AND fecha_aceptacion + interval '60 minutes'
              <= statement_timestamp()

        ORDER BY fecha_aceptacion

        LIMIT 500

        FOR UPDATE SKIP LOCKED

    )

    UPDATE public.videollamadas v

    SET estado = 'finalizada',
        fecha_fin = statement_timestamp()

    FROM candidatas c

    WHERE v.id = c.id;

    GET DIAGNOSTICS v_finalizadas = ROW_COUNT;


    WITH candidatas AS (

        SELECT s.id

        FROM public.senales_videollamada s

        JOIN public.videollamadas v
          ON v.id = s.videollamada_id

        WHERE s.fecha_expiracion <= statement_timestamp()

           OR v.estado IN (
               'finalizada',
               'cancelada',
               'sin_respuesta'
           )

        ORDER BY s.fecha_expiracion

        LIMIT 2000

        FOR UPDATE OF s SKIP LOCKED

    )

    DELETE FROM public.senales_videollamada s

    USING candidatas c

    WHERE s.id = c.id;

    GET DIAGNOSTICS v_eliminadas = ROW_COUNT;


    RETURN QUERY

    SELECT
        v_expiradas,
        v_finalizadas,
        v_eliminadas;

END;

$funcion$;


REVOKE ALL

ON FUNCTION public.mantener_videollamadas()

FROM PUBLIC;


DO $$
BEGIN

    IF current_database() = 'neuromedx_connect' THEN

        GRANT EXECUTE

        ON FUNCTION public.mantener_videollamadas()

        TO neuromedx_app;

    ELSE

        GRANT EXECUTE

        ON FUNCTION public.mantener_videollamadas()

        TO neuromedx_test;

    END IF;

END
$$;

COMMIT;