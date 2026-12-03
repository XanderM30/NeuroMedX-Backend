BEGIN;

DO $$
BEGIN

    IF current_database() NOT IN (
        'neuromedx_connect',
        'neuromedx_connect_test'
    ) THEN
        RAISE EXCEPTION 'Base de datos no autorizada';
    END IF;

    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Usuario no autorizado';
    END IF;

    IF inet_server_addr() IS NULL
       OR inet_server_addr() NOT IN (
           '127.0.0.1'::inet,
           '::1'::inet
       ) THEN
        RAISE EXCEPTION 'Conexion no local';
    END IF;

END
$$;

ALTER TABLE public.reportes

    ADD COLUMN contenido_pdf bytea,

    ADD COLUMN tamano_bytes integer,

    ADD COLUMN sha256 varchar(64),

    ADD COLUMN secciones jsonb,

    ADD COLUMN periodo_desde timestamptz,

    ADD COLUMN periodo_hasta timestamptz;


ALTER TABLE public.reportes

    ADD CONSTRAINT chk_reporte_contenido_pdf

    CHECK (

        (
            contenido_pdf IS NULL
            AND tamano_bytes IS NULL
            AND sha256 IS NULL
            AND secciones IS NULL
            AND periodo_desde IS NULL
            AND periodo_hasta IS NULL
        )

        OR

        (
            contenido_pdf IS NOT NULL

            AND tamano_bytes IS NOT NULL

            AND tamano_bytes BETWEEN 1 AND 5242880

            AND tamano_bytes =
                octet_length(contenido_pdf)

            AND substring(contenido_pdf FROM 1 FOR 5) =
                decode('255044462d', 'hex')

            AND sha256 IS NOT NULL

            AND sha256 ~ '^[a-f0-9]{64}$'

            AND sha256 =
                encode(sha256(contenido_pdf), 'hex')

            AND secciones IS NOT NULL

            AND jsonb_typeof(secciones) = 'array'

            AND secciones IN (
                '["antecedentes"]'::jsonb,
                '["mediciones"]'::jsonb,
                '["resultados_ia"]'::jsonb,
                '["antecedentes","mediciones"]'::jsonb,
                '["antecedentes","resultados_ia"]'::jsonb,
                '["mediciones","resultados_ia"]'::jsonb,
                '["antecedentes","mediciones","resultados_ia"]'::jsonb
            )

            AND periodo_desde IS NOT NULL

            AND periodo_hasta IS NOT NULL

            AND periodo_desde < periodo_hasta

            AND periodo_hasta - periodo_desde
                <= interval '744 hours'

            AND periodo_hasta <= fecha_generacion

            AND ruta_archivo = 'postgresql:' || id::text
        )

    );


CREATE INDEX idx_reportes_medico_paciente_fecha

    ON public.reportes (
        medico_id,
        paciente_id,
        fecha_generacion DESC
    )

    WHERE estado = 'disponible';


DO $$
BEGIN

    IF current_database() = 'neuromedx_connect_test' THEN

        GRANT SELECT, INSERT
        ON public.reportes
        TO neuromedx_test;

    END IF;

END
$$;

COMMIT;