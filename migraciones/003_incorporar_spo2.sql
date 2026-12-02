-- NeuroMedX Connect
-- Migracion 003: incorporar saturacion de oxigeno (SpO2).
-- Conserva los tipos de mediciones existentes.

BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE public.mediciones
    DROP CONSTRAINT mediciones_tipo_medicion_check;

ALTER TABLE public.mediciones
    ADD CONSTRAINT mediciones_tipo_medicion_check
    CHECK (
        tipo_medicion IN (
            'presion_arterial',
            'glucosa',
            'peso',
            'temperatura',
            'frecuencia_cardiaca',
            'spo2'
        )
    );

COMMIT;