BEGIN;

DO $$
BEGIN

    IF current_database() NOT IN (
        'neuromedx_connect',
        'neuromedx_connect_test'
    ) THEN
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

CREATE TABLE public.senales_videollamada (

    id bigint GENERATED ALWAYS AS IDENTITY
        PRIMARY KEY,

    videollamada_id uuid NOT NULL,

    remitente_id uuid NOT NULL,

    tipo varchar(20) NOT NULL,

    contenido jsonb NOT NULL,

    fecha_creacion timestamp with time zone
        NOT NULL DEFAULT statement_timestamp(),

    fecha_expiracion timestamp with time zone
        NOT NULL DEFAULT (
            statement_timestamp()
            + interval '5 minutes'
        ),

    CONSTRAINT fk_senal_videollamada

        FOREIGN KEY (videollamada_id)
        REFERENCES public.videollamadas(id)
        ON DELETE CASCADE,

    CONSTRAINT fk_senal_remitente

        FOREIGN KEY (remitente_id)
        REFERENCES public.usuarios(id)
        ON DELETE CASCADE,

    CONSTRAINT chk_senal_tipo

        CHECK (
            tipo IN (
                'oferta',
                'respuesta',
                'candidato_ice'
            )
        ),

    CONSTRAINT chk_senal_contenido

        CHECK (
            jsonb_typeof(contenido) = 'object'
            AND octet_length(contenido::text)
                BETWEEN 2 AND 65536
        ),

    CONSTRAINT chk_senal_expiracion

        CHECK (
            fecha_expiracion > fecha_creacion
            AND fecha_expiracion <=
                fecha_creacion + interval '5 minutes'
        )

);

CREATE INDEX idx_senales_videollamada_cursor

ON public.senales_videollamada (
    videollamada_id,
    id
);

CREATE INDEX idx_senales_videollamada_expiracion

ON public.senales_videollamada (
    fecha_expiracion
);

DO $$
BEGIN

    IF current_database() = 'neuromedx_connect' THEN

        GRANT SELECT, INSERT
        ON public.senales_videollamada
        TO neuromedx_app;

        GRANT USAGE
        ON SEQUENCE public.senales_videollamada_id_seq
        TO neuromedx_app;

    ELSE

        GRANT SELECT, INSERT
        ON public.senales_videollamada
        TO neuromedx_test;

        GRANT USAGE
        ON SEQUENCE public.senales_videollamada_id_seq
        TO neuromedx_test;

    END IF;

END
$$;

COMMIT;