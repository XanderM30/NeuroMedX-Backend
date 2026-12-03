from app.database.notificaciones import crear_notificacion


EVENTOS = {
    "solicitud_medico": (
        "Nueva solicitud de vinculacion",
        "Un medico ha solicitado vincularse contigo. "
        "Consulta tus solicitudes pendientes.",
    ),
    "solicitud_aceptada": (
        "Solicitud aceptada",
        "Tu solicitud de vinculacion ha sido aceptada.",
    ),
    "solicitud_rechazada": (
        "Solicitud rechazada",
        "Tu solicitud de vinculacion ha sido rechazada.",
    ),
    "consentimiento_revocado": (
        "Vinculacion revocada",
        "Una vinculacion ha sido revocada. "
        "Consulta el estado de tus vinculaciones.",
    ),
    "mensaje_nuevo": (
        "Nuevo mensaje",
        "Has recibido un nuevo mensaje. "
        "Consulta tus conversaciones autorizadas.",
    ),
    "reporte_generado": (
        "Reporte disponible",
        "El reporte solicitado se ha generado correctamente. "
        "Consulta tu historial de reportes.",
    ),
    "videollamada": (
        "Solicitud de videollamada",
        "Has recibido una solicitud de videollamada. "
        "Consulta el estado de la llamada.",
    ),
}


def notificar_evento(
    connection,
    usuario_id,
    evento,
    referencia_id,
):

    if evento not in EVENTOS:
        raise ValueError(
            "Evento de notificacion no permitido."
        )

    if referencia_id is None:
        raise ValueError(
            "El evento requiere una referencia."
        )

    titulo, mensaje = EVENTOS[evento]

    return crear_notificacion(
        connection=connection,
        usuario_id=usuario_id,
        tipo=evento,
        titulo=titulo,
        mensaje=mensaje,
        referencia_id=referencia_id,
    )