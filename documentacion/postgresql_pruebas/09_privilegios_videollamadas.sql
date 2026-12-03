BEGIN;

DO $$
BEGIN

    IF current_database() <> 'neuromedx_connect_test'
       OR current_user <> 'postgres'
       OR inet_client_addr() IS NULL
       OR inet_client_addr() NOT IN (
           '127.0.0.1'::inet,
           '::1'::inet
       ) THEN

        RAISE EXCEPTION 'Entorno de pruebas incorrecto';

    END IF;

END
$$;

GRANT SELECT, INSERT
ON public.videollamadas
TO neuromedx_test;

GRANT UPDATE (
    estado,
    fecha_aceptacion,
    fecha_fin
)
ON public.videollamadas
TO neuromedx_test;

COMMIT;