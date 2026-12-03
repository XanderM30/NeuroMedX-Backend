BEGIN;

DO $$
BEGIN

    IF current_database() <> 'neuromedx_connect_test' THEN
        RAISE EXCEPTION 'Base de datos incorrecta';
    END IF;

    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Administrador incorrecto';
    END IF;

    IF inet_client_addr() IS NULL
       OR inet_client_addr() NOT IN (
           '127.0.0.1'::inet,
           '::1'::inet
       ) THEN

        RAISE EXCEPTION 'Conexion no local';

    END IF;

END
$$;

GRANT SELECT, INSERT
ON public.notificaciones
TO neuromedx_test;

GRANT UPDATE (leida)
ON public.notificaciones
TO neuromedx_test;

DO $$
BEGIN

    IF NOT has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Falta privilegio SELECT';
    END IF;

    IF NOT has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'INSERT'
    ) THEN
        RAISE EXCEPTION 'Falta privilegio INSERT';
    END IF;

    IF NOT has_column_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'leida',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION 'Falta privilegio UPDATE';
    END IF;

    IF has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'DELETE'
    ) THEN
        RAISE EXCEPTION 'Privilegio DELETE no permitido';
    END IF;

END
$$;

COMMIT;

SELECT
    current_database() AS base_datos,
    current_user AS administrador,
    has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'SELECT'
    ) AS lectura,
    has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'INSERT'
    ) AS insercion,
    has_column_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'leida',
        'UPDATE'
    ) AS actualizar_lectura,
    has_table_privilege(
        'neuromedx_test',
        'public.notificaciones',
        'DELETE'
    ) AS eliminacion;