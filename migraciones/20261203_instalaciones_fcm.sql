BEGIN;

-- NeuroMedX Connect
-- Registro de instalaciones moviles para notificaciones FCM.

CREATE TABLE public.instalaciones_fcm (

    instalacion_id UUID PRIMARY KEY,

    usuario_id UUID NOT NULL,

    token_fcm VARCHAR(4096),

    plataforma VARCHAR(20) NOT NULL DEFAULT 'android',

    estado VARCHAR(20) NOT NULL DEFAULT 'activa',

    version_consentimiento VARCHAR(30) NOT NULL,

    fecha_consentimiento TIMESTAMPTZ NOT NULL DEFAULT now(),

    fecha_registro TIMESTAMPTZ NOT NULL DEFAULT now(),

    fecha_actualizacion TIMESTAMPTZ NOT NULL DEFAULT now(),

    fecha_expiracion TIMESTAMPTZ NOT NULL
        DEFAULT (now() + INTERVAL '30 days'),

    fecha_revocacion TIMESTAMPTZ,

    version_vinculacion UUID NOT NULL
        DEFAULT gen_random_uuid(),

    CONSTRAINT fk_instalacion_fcm_usuario
        FOREIGN KEY (usuario_id)
        REFERENCES public.usuarios(id)
        ON DELETE CASCADE,

    CONSTRAINT uq_instalacion_fcm_token
        UNIQUE (token_fcm),

    CONSTRAINT uq_instalacion_fcm_version
        UNIQUE (version_vinculacion),

    CONSTRAINT chk_instalacion_fcm_plataforma
        CHECK (plataforma IN ('android')),

    CONSTRAINT chk_instalacion_fcm_estado
        CHECK (estado IN ('activa', 'revocada')),

    CONSTRAINT chk_instalacion_fcm_token
        CHECK (
            token_fcm IS NULL
            OR (
                octet_length(token_fcm) BETWEEN 1 AND 2048
                AND token_fcm !~ '[[:space:][:cntrl:]]'
            )
        ),

    CONSTRAINT chk_instalacion_fcm_consentimiento
        CHECK (
            length(btrim(version_consentimiento))
                BETWEEN 1 AND 30
        ),

    CONSTRAINT chk_instalacion_fcm_fechas
        CHECK (
            fecha_actualizacion >= fecha_registro
            AND fecha_consentimiento <= fecha_actualizacion
            AND fecha_expiracion > fecha_consentimiento
            AND (
                fecha_revocacion IS NULL
                OR (
                    fecha_revocacion >= fecha_consentimiento
                    AND fecha_revocacion <= fecha_actualizacion
                )
            )
        ),

    CONSTRAINT chk_instalacion_fcm_vinculacion
        CHECK (
            (
                estado = 'activa'
                AND token_fcm IS NOT NULL
                AND fecha_revocacion IS NULL
            )
            OR
            (
                estado = 'revocada'
                AND token_fcm IS NULL
                AND fecha_revocacion IS NOT NULL
            )
        )
);

CREATE INDEX idx_instalaciones_fcm_usuario
    ON public.instalaciones_fcm (usuario_id);

CREATE INDEX idx_instalaciones_fcm_activas
    ON public.instalaciones_fcm (
        usuario_id,
        fecha_expiracion
    )
    WHERE estado = 'activa';

CREATE INDEX idx_instalaciones_fcm_expiracion
    ON public.instalaciones_fcm (fecha_expiracion)
    WHERE estado = 'activa';

COMMENT ON TABLE public.instalaciones_fcm IS
    'Instalaciones moviles autorizadas para notificaciones push.';

COMMENT ON COLUMN public.instalaciones_fcm.token_fcm IS
    'Token de entrega FCM. No constituye una credencial de autenticacion.';

COMMENT ON COLUMN public.instalaciones_fcm.instalacion_id IS
    'UUID persistente generado por la aplicacion movil.';

COMMENT ON COLUMN public.instalaciones_fcm.version_vinculacion IS
    'Identificador de la vinculacion vigente para controlar operaciones obsoletas.';

COMMENT ON COLUMN public.instalaciones_fcm.fecha_expiracion IS
    'Limite temporal de autorizacion para enviar notificaciones.';

REVOKE ALL PRIVILEGES
    ON TABLE public.instalaciones_fcm
    FROM PUBLIC;

REVOKE ALL PRIVILEGES
    ON TABLE public.instalaciones_fcm
    FROM neuromedx_app;

GRANT SELECT, INSERT, UPDATE
    ON TABLE public.instalaciones_fcm
    TO neuromedx_app;

COMMIT;
