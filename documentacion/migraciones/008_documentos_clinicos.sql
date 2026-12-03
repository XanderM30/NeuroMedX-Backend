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

        RAISE EXCEPTION 'Entorno no autorizado';

    END IF;

END
$$;


-- ==========================================
-- ALMACENAMIENTO PRIVADO DE DOCUMENTOS
-- ==========================================

ALTER TABLE public.archivos

    ADD COLUMN contenido_pdf bytea,

    ADD COLUMN tamano_bytes integer,

    ADD COLUMN sha256 varchar(64);


-- ==========================================
-- INTEGRIDAD DE DOCUMENTOS
-- ==========================================

ALTER TABLE public.archivos

    ADD CONSTRAINT chk_archivo_contenido_pdf

    CHECK (

        (
            contenido_pdf IS NULL

            AND tamano_bytes IS NULL

            AND sha256 IS NULL
        )

        OR

        (
            contenido_pdf IS NOT NULL

            AND tamano_bytes IS NOT NULL

            AND tamano_bytes BETWEEN 10 AND 5242880

            AND tamano_bytes =
                octet_length(contenido_pdf)

            AND substring(
                contenido_pdf FROM 1 FOR 5
            ) = decode('255044462d', 'hex')

            AND sha256 IS NOT NULL

            AND sha256 ~ '^[a-f0-9]{64}$'

            AND sha256 =
                encode(
                    sha256(contenido_pdf),
                    'hex'
                )

            AND tipo_archivo = 'application/pdf'

            AND estado_ocr = 'no_aplica'

            AND nombre_almacenado =
                id::text || '.pdf'

            AND ruta_archivo =
                'postgresql:' || id::text
        )
    );


-- ==========================================
-- INDICE DE CONSULTA
-- ==========================================

CREATE INDEX idx_archivos_documentos_paciente_fecha

    ON public.archivos (
        paciente_id,
        fecha_subida DESC,
        id DESC
    );


-- ==========================================
-- PRIVILEGIOS
-- ==========================================

DO $$
BEGIN

    IF current_database() =
        'neuromedx_connect_test'
    THEN

        GRANT SELECT, INSERT

        ON public.archivos

        TO neuromedx_test;

    ELSE

        GRANT SELECT, INSERT

        ON public.archivos

        TO neuromedx_app;

    END IF;

END
$$;

COMMIT;