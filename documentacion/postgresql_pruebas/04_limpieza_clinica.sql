\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF current_database() <> 'neuromedx_connect_test'
       OR current_user <> 'postgres'
       OR inet_server_port() <> 5432 THEN
        RAISE EXCEPTION 'Entorno no autorizado';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'neuromedx_test_cleanup'
          AND NOT rolcanlogin
          AND NOT rolsuper
          AND NOT rolcreaterole
          AND NOT rolcreatedb
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'Rol de limpieza incorrecto';
    END IF;
END
$$;

GRANT SELECT, DELETE
ON public.consentimientos,
   public.permisos_relacion,
   public.relaciones_medico_paciente,
   public.pacientes
TO neuromedx_test_cleanup;

-- Permite bloquear los registros antes de eliminarlos.
GRANT UPDATE (id)
ON public.usuarios,
   public.medicos,
   public.pacientes,
   public.relaciones_medico_paciente,
   public.permisos_relacion,
   public.consentimientos
TO neuromedx_test_cleanup;

-- Lectura de tablas dependientes para impedir
-- eliminaciones indirectas no previstas.

DO $$
DECLARE
    dependencia record;
BEGIN
    FOR dependencia IN
        SELECT DISTINCT
            n.nspname AS esquema,
            t.relname AS tabla
        FROM pg_constraint c
        JOIN pg_class t
            ON t.oid = c.conrelid
        JOIN pg_namespace n
            ON n.oid = t.relnamespace
        WHERE c.contype = 'f'
          AND c.confrelid IN (
              'public.usuarios'::regclass,
              'public.medicos'::regclass,
              'public.pacientes'::regclass,
              'public.relaciones_medico_paciente'::regclass,
              'public.permisos_relacion'::regclass,
              'public.consentimientos'::regclass
          )
          AND n.nspname = 'public'
    LOOP
        EXECUTE format(
            'GRANT SELECT ON %I.%I TO neuromedx_test_cleanup',
            dependencia.esquema,
            dependencia.tabla
        );
    END LOOP;
END
$$;

CREATE FUNCTION pruebas_seguridad.limpiar_escenario_clinico(
    p_token text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_usuario_medico uuid;
    v_usuario_paciente uuid;
    v_medico uuid;
    v_paciente uuid;
    v_relacion uuid;
    v_bloqueado uuid;
    v_existe boolean;
    v_objeto record;
    v_fk record;
    v_tabla text;
BEGIN

    IF current_database() <> 'neuromedx_connect_test'
       OR session_user <> 'neuromedx_test' THEN
        RAISE EXCEPTION 'Entorno no autorizado';
    END IF;

    IF p_token IS NULL
       OR p_token !~ '^[0-9a-f]{32}$' THEN
        RAISE EXCEPTION 'Token de prueba invalido';
    END IF;

    PERFORM set_config('lock_timeout', '5s', true);

    SELECT id INTO v_usuario_medico
    FROM public.usuarios
    WHERE firebase_uid =
        'prueba_clinica_' || p_token || '_medico'
      AND correo =
        'prueba_clinica_' || p_token ||
        '_medico@example.invalid'
      AND rol = 'medico';

    SELECT id INTO v_usuario_paciente
    FROM public.usuarios
    WHERE firebase_uid =
        'prueba_clinica_' || p_token || '_paciente'
      AND correo =
        'prueba_clinica_' || p_token ||
        '_paciente@example.invalid'
      AND rol = 'paciente';

    IF v_usuario_medico IS NULL
       AND v_usuario_paciente IS NULL THEN
        RETURN false;
    END IF;

    IF v_usuario_medico IS NULL
       OR v_usuario_paciente IS NULL THEN
        RAISE EXCEPTION 'Escenario de prueba incompleto';
    END IF;

    SELECT id INTO STRICT v_medico
    FROM public.medicos
    WHERE usuario_id = v_usuario_medico;

    SELECT id INTO STRICT v_paciente
    FROM public.pacientes
    WHERE usuario_id = v_usuario_paciente;

    SELECT id INTO STRICT v_relacion
    FROM public.relaciones_medico_paciente
    WHERE medico_id = v_medico
      AND paciente_id = v_paciente;

    PERFORM pg_advisory_xact_lock(
        hashtextextended(
            'neuromedx:clinica:v1:' ||
            v_medico::text || ':' ||
            v_paciente::text,
            0
        )
    );

    FOR v_objeto IN

        SELECT *
        FROM (
            SELECT
                1 AS orden,
                'consentimientos' AS tabla,
                id
            FROM public.consentimientos
            WHERE relacion_id = v_relacion

            UNION ALL

            SELECT 2, 'permisos_relacion', id
            FROM public.permisos_relacion
            WHERE relacion_id = v_relacion

            UNION ALL

            SELECT 3, 'relaciones_medico_paciente', v_relacion

            UNION ALL

            SELECT 4, 'medicos', v_medico

            UNION ALL

            SELECT 5, 'pacientes', v_paciente

            UNION ALL

            SELECT 6, 'usuarios', v_usuario_medico

            UNION ALL

            SELECT 7, 'usuarios', v_usuario_paciente

        ) AS objetos

        ORDER BY orden, id

    LOOP

        v_tabla := format(
            'public.%I',
            v_objeto.tabla
        );

        EXECUTE format(
            'SELECT id FROM %s WHERE id = $1 FOR UPDATE',
            v_tabla
        )
        INTO STRICT v_bloqueado
        USING v_objeto.id;

        -- Comprueba las claves foraneas entrantes.
        -- Evita depender de eliminaciones en cascada.

        FOR v_fk IN

            SELECT
                n.nspname AS esquema,
                t.relname AS tabla,

                string_agg(
                    format(
                        'h.%I = p.%I',
                        ah.attname,
                        ap.attname
                    ),
                    ' AND '
                    ORDER BY k.orden
                ) AS condicion

            FROM pg_constraint c

            JOIN pg_class t
                ON t.oid = c.conrelid

            JOIN pg_namespace n
                ON n.oid = t.relnamespace

            CROSS JOIN LATERAL
                unnest(c.conkey, c.confkey)
                WITH ORDINALITY
                AS k(hijo, padre, orden)

            JOIN pg_attribute ah
                ON ah.attrelid = c.conrelid
               AND ah.attnum = k.hijo

            JOIN pg_attribute ap
                ON ap.attrelid = c.confrelid
               AND ap.attnum = k.padre

            WHERE c.contype = 'f'
              AND c.confrelid = to_regclass(v_tabla)

            GROUP BY
                c.oid,
                n.nspname,
                t.relname

        LOOP

            IF v_fk.esquema <> 'public' THEN
                RAISE EXCEPTION
                    'Dependencia externa no autorizada';
            END IF;

            EXECUTE format(
                'SELECT EXISTS (
                    SELECT 1
                    FROM %I.%I h
                    JOIN %s p ON %s
                    WHERE p.id = $1
                )',
                v_fk.esquema,
                v_fk.tabla,
                v_tabla,
                v_fk.condicion
            )
            INTO v_existe
            USING v_objeto.id;

            IF v_existe THEN
                RAISE EXCEPTION
                    'Dependencia no prevista: %',
                    v_fk.tabla;
            END IF;

        END LOOP;

        EXECUTE format(
            'DELETE FROM %s WHERE id = $1',
            v_tabla
        )
        USING v_objeto.id;

    END LOOP;

    RETURN true;
END
$$;

ALTER FUNCTION
    pruebas_seguridad.limpiar_escenario_clinico(text)
OWNER TO neuromedx_test_cleanup;

REVOKE ALL ON FUNCTION
    pruebas_seguridad.limpiar_escenario_clinico(text)
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    pruebas_seguridad.limpiar_escenario_clinico(text)
TO neuromedx_test;

COMMIT;