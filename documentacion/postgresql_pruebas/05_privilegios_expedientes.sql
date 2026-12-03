BEGIN;

DO $$
BEGIN
    IF current_database() <> 'neuromedx_connect_test' THEN
        RAISE EXCEPTION 'Base de datos incorrecta';
    END IF;

    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Usuario administrador incorrecto';
    END IF;
END
$$;

GRANT SELECT, INSERT, UPDATE
ON TABLE public.expedientes_medicos
TO neuromedx_test;

GRANT SELECT, INSERT
ON TABLE public.archivos, public.resultados_ia
TO neuromedx_test;

COMMIT;

SELECT
    tabla,
    has_table_privilege(
        'neuromedx_test', tabla, 'SELECT'
    ) AS lectura,
    has_table_privilege(
        'neuromedx_test', tabla, 'INSERT'
    ) AS insercion,
    has_table_privilege(
        'neuromedx_test', tabla, 'UPDATE'
    ) AS actualizacion,
    has_table_privilege(
        'neuromedx_test', tabla, 'DELETE'
    ) AS eliminacion
FROM (
    VALUES
        ('public.expedientes_medicos'),
        ('public.archivos'),
        ('public.resultados_ia')
) AS tablas(tabla);