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

    IF EXISTS (
        SELECT 1
        FROM public.videollamadas
    ) THEN
        RAISE EXCEPTION
            'Existen videollamadas previas. Revisar migracion';
    END IF;

END
$$;

ALTER TABLE public.videollamadas

    ADD COLUMN fecha_aceptacion
        timestamp with time zone,

    ADD COLUMN fecha_expiracion
        timestamp with time zone NOT NULL
        DEFAULT (
            statement_timestamp()
            + interval '2 minutes'
        );

ALTER TABLE public.videollamadas

    ADD CONSTRAINT chk_videollamada_expiracion

    CHECK (
        fecha_expiracion > fecha_inicio
        AND fecha_expiracion <=
            fecha_inicio + interval '5 minutes'
    );

ALTER TABLE public.videollamadas

    ADD CONSTRAINT chk_videollamada_aceptacion

    CHECK (

        (
            estado IN (
                'pendiente',
                'cancelada',
                'sin_respuesta'
            )
            AND fecha_aceptacion IS NULL
        )

        OR

        (
            estado IN (
                'en_curso',
                'finalizada'
            )
            AND fecha_aceptacion IS NOT NULL
            AND fecha_aceptacion >= fecha_inicio
            AND fecha_aceptacion <= fecha_expiracion
            AND (
                fecha_fin IS NULL
                OR fecha_fin >= fecha_aceptacion
            )
        )

    );

CREATE UNIQUE INDEX
    uq_videollamada_activa_relacion

ON public.videollamadas (
    relacion_id
)

WHERE estado IN (
    'pendiente',
    'en_curso'
);

CREATE INDEX
    idx_videollamadas_relacion_fecha

ON public.videollamadas (
    relacion_id,
    fecha_inicio DESC
);

CREATE INDEX
    idx_videollamadas_pendientes_expiracion

ON public.videollamadas (
    fecha_expiracion
)

WHERE estado = 'pendiente';

COMMIT;