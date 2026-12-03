BEGIN;

SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '60s';

LOCK TABLE public.instalaciones_fcm
    IN ACCESS EXCLUSIVE MODE;

-- Impedir perdida de informacion.

DO $$
BEGIN

    IF EXISTS (
        SELECT 1
        FROM public.instalaciones_fcm
    ) THEN

        RAISE EXCEPTION
            'La tabla FCM contiene registros. '
            'Se requiere una migracion de datos.';

    END IF;

END;
$$;

-- Retirar restricciones del almacenamiento anterior.

ALTER TABLE public.instalaciones_fcm

    DROP CONSTRAINT uq_instalacion_fcm_token,

    DROP CONSTRAINT chk_instalacion_fcm_token,

    DROP CONSTRAINT chk_instalacion_fcm_vinculacion;

-- Sustituir el almacenamiento en texto plano.

ALTER TABLE public.instalaciones_fcm

    DROP COLUMN token_fcm,

    ADD COLUMN token_cifrado VARCHAR(4096),

    ADD COLUMN token_hmac VARCHAR(64);

-- Garantizar unicidad de la huella criptografica.

ALTER TABLE public.instalaciones_fcm

    ADD CONSTRAINT uq_instalacion_fcm_hmac

        UNIQUE (token_hmac);

-- Validar la representacion del contenido cifrado.

ALTER TABLE public.instalaciones_fcm

    ADD CONSTRAINT chk_instalacion_fcm_cifrado

        CHECK (
            token_cifrado IS NULL
            OR (
                octet_length(token_cifrado)
                    BETWEEN 100 AND 4096

                AND token_cifrado
                    ~ '^[A-Za-z0-9_-]+={0,2}$'

                AND token_cifrado
                    !~ '[[:space:][:cntrl:]]'
            )
        );

-- Validar la huella HMAC-SHA256.

ALTER TABLE public.instalaciones_fcm

    ADD CONSTRAINT chk_instalacion_fcm_hmac

        CHECK (
            token_hmac IS NULL
            OR (
                octet_length(token_hmac) = 64

                AND token_hmac
                    ~ '^[0-9a-f]{64}$'
            )
        );

-- Garantizar coherencia entre estado y credenciales.

ALTER TABLE public.instalaciones_fcm

    ADD CONSTRAINT chk_instalacion_fcm_vinculacion

        CHECK (

            (
                estado = 'activa'

                AND token_cifrado IS NOT NULL

                AND token_hmac IS NOT NULL

                AND fecha_revocacion IS NULL
            )

            OR

            (
                estado = 'revocada'

                AND token_cifrado IS NULL

                AND token_hmac IS NULL

                AND fecha_revocacion IS NOT NULL
            )

        );

COMMENT ON COLUMN
    public.instalaciones_fcm.token_cifrado

IS 'Token FCM cifrado mediante Fernet. '
   'Las claves permanecen fuera de PostgreSQL.';

COMMENT ON COLUMN
    public.instalaciones_fcm.token_hmac

IS 'Huella HMAC-SHA256 del token original '
   'para identificacion y unicidad.';

-- Reafirmar el principio de privilegio minimo.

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
