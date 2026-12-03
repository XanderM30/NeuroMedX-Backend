BEGIN;

DO $$
BEGIN

    IF current_database() <> 'neuromedx_connect_test' THEN
        RAISE EXCEPTION 'Base de datos no autorizada';
    END IF;

    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Usuario no autorizado';
    END IF;

END
$$;

GRANT UPDATE (id)
ON public.reportes
TO neuromedx_test;

SELECT
    has_table_privilege(
        'neuromedx_test',
        'public.reportes',
        'SELECT'
    ) AS lectura,

    has_table_privilege(
        'neuromedx_test',
        'public.reportes',
        'INSERT'
    ) AS insercion,

    has_column_privilege(
        'neuromedx_test',
        'public.reportes',
        'id',
        'UPDATE'
    ) AS permiso_bloqueo,

    has_table_privilege(
        'neuromedx_test',
        'public.reportes',
        'UPDATE'
    ) AS actualizacion_completa,

    has_table_privilege(
        'neuromedx_test',
        'public.reportes',
        'DELETE'
    ) AS eliminacion;

COMMIT;