BEGIN;

DO $$
BEGIN

    IF current_database() <> 'neuromedx_connect_test' THEN
        RAISE EXCEPTION 'Base de datos incorrecta';
    END IF;

    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Usuario administrador incorrecto';
    END IF;

    IF inet_server_addr() IS NULL
       OR inet_server_addr() NOT IN (
           '127.0.0.1'::inet,
           '::1'::inet
       ) THEN
        RAISE EXCEPTION 'Servidor no autorizado';
    END IF;

END;
$$;

GRANT SELECT, INSERT
ON public.mensajes
TO neuromedx_test;

GRANT UPDATE (estado, fecha_lectura)
ON public.mensajes
TO neuromedx_test;

DO $$
BEGIN

    IF NOT has_table_privilege(
        'neuromedx_test',
        'public.mensajes',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Falta permiso SELECT';
    END IF;

    IF NOT has_table_privilege(
        'neuromedx_test',
        'public.mensajes',
        'INSERT'
    ) THEN
        RAISE EXCEPTION 'Falta permiso INSERT';
    END IF;

    IF NOT has_column_privilege(
        'neuromedx_test',
        'public.mensajes',
        'estado',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION 'Falta permiso UPDATE estado';
    END IF;

    IF NOT has_column_privilege(
        'neuromedx_test',
        'public.mensajes',
        'fecha_lectura',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION 'Falta permiso UPDATE fecha_lectura';
    END IF;

END;
$$;

COMMIT;

SELECT
    current_database() AS base_datos,
    current_user AS administrador,

    has_table_privilege(
        'neuromedx_test',
        'public.mensajes',
        'SELECT'
    ) AS lectura,

    has_table_privilege(
        'neuromedx_test',
        'public.mensajes',
        'INSERT'
    ) AS insercion,

    has_column_privilege(
        'neuromedx_test',
        'public.mensajes',
        'estado',
        'UPDATE'
    ) AS actualizar_estado,

    has_column_privilege(
        'neuromedx_test',
        'public.mensajes',
        'fecha_lectura',
        'UPDATE'
    ) AS actualizar_lectura,

    has_table_privilege(
        'neuromedx_test',
        'public.mensajes',
        'DELETE'
    ) AS eliminacion;