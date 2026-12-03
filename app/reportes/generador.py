from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    getSampleStyleSheet,
    ParagraphStyle,
)
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import mm

from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


PRIMARIO = colors.HexColor("#123B56")
SECUNDARIO = colors.HexColor("#087E8B")
FONDO = colors.HexColor("#F0F5F8")
BORDE = colors.HexColor("#DCE5EC")
TEXTO = colors.HexColor("#263746")


def generar_reporte_clinico(datos: dict) -> bytes:

    memoria = BytesIO()

    documento = SimpleDocTemplate(
        memoria,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=25 * mm,
        bottomMargin=23 * mm,
        title="Reporte clinico NeuroMedX Connect",
        author="NeuroMedX Connect",
    )

    estilos = getSampleStyleSheet()

    estilos.add(ParagraphStyle(
        name="TituloNeuroMedX",
        fontName="Helvetica-Bold",
        fontSize=23,
        leading=28,
        textColor=PRIMARIO,
        alignment=TA_CENTER,
        spaceAfter=8,
    ))

    estilos.add(ParagraphStyle(
        name="SubtituloNeuroMedX",
        fontName="Helvetica",
        fontSize=11,
        leading=16,
        alignment=TA_CENTER,
        textColor=SECUNDARIO,
        spaceAfter=20,
    ))

    estilos.add(ParagraphStyle(
        name="SeccionNeuroMedX",
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=18,
        textColor=PRIMARIO,
        spaceBefore=16,
        spaceAfter=9,
        keepWithNext=True,
    ))

    estilos.add(ParagraphStyle(
        name="TextoNeuroMedX",
        fontName="Helvetica",
        fontSize=10,
        leading=15,
        textColor=TEXTO,
        spaceAfter=6,
        splitLongWords=True,
    ))

    estilos.add(ParagraphStyle(
        name="NotaNeuroMedX",
        fontName="Helvetica",
        fontSize=8,
        leading=12,
        textColor=TEXTO,
        spaceBefore=8,
    ))

    elementos = []

    def seguro(valor):

        if valor is None or valor == "":
            return "Sin informacion registrada"

        return escape(str(valor)).replace(
            "\n", "<br/>"
        )

    def parrafo(valor):

        return Paragraph(
            seguro(valor),
            estilos["TextoNeuroMedX"],
        )

    def seccion(titulo):

        elementos.append(Paragraph(
            seguro(titulo),
            estilos["SeccionNeuroMedX"],
        ))

    def campo(titulo, valor):

        elementos.append(Paragraph(
            f"<b>{seguro(titulo)}</b>",
            estilos["TextoNeuroMedX"],
        ))

        elementos.append(parrafo(valor))
        elementos.append(Spacer(1, 3 * mm))

    def tabla(filas, anchos):

        contenido = [
            [parrafo(valor) for valor in fila]
            for fila in filas
        ]

        resultado = Table(
            contenido,
            colWidths=anchos,
            repeatRows=1,
            hAlign="LEFT",
        )

        resultado.setStyle(TableStyle([
            (
                "BACKGROUND",
                (0, 0), (-1, 0),
                FONDO,
            ),
            (
                "ROWBACKGROUNDS",
                (0, 1), (-1, -1),
                [colors.white, FONDO],
            ),
            (
                "GRID",
                (0, 0), (-1, -1),
                0.4, BORDE,
            ),
            (
                "VALIGN",
                (0, 0), (-1, -1),
                "TOP",
            ),
            (
                "LEFTPADDING",
                (0, 0), (-1, -1),
                8,
            ),
            (
                "RIGHTPADDING",
                (0, 0), (-1, -1),
                8,
            ),
            (
                "TOPPADDING",
                (0, 0), (-1, -1),
                7,
            ),
            (
                "BOTTOMPADDING",
                (0, 0), (-1, -1),
                7,
            ),
        ]))

        elementos.append(resultado)

    elementos.append(Paragraph(
        "NeuroMedX Connect",
        estilos["TituloNeuroMedX"],
    ))

    elementos.append(Paragraph(
        "REPORTE CLÍNICO",
        estilos["SubtituloNeuroMedX"],
    ))

    seccion("1. Identificación del reporte")

    tabla([
        ["Concepto", "Información"],
        ["Folio", datos["folio"]],
        ["Paciente", datos["paciente"]],
        ["Médico generador", datos["medico"]],
        ["Especialidad", datos.get("especialidad")],
        ["Fecha de generación", datos["fecha"]],
        ["Periodo desde", datos["desde"]],
        ["Periodo hasta", datos["hasta"]],
    ], [52 * mm, 118 * mm])

    numero = 2

    if "antecedentes" in datos:

        seccion(f"{numero}. Antecedentes clínicos")

        antecedentes = datos["antecedentes"]

        if antecedentes is None:

            elementos.append(parrafo(
                "El paciente no ha registrado antecedentes."
            ))

        else:

            for titulo, clave in (
                ("Tipo de sangre", "tipo_sangre"),
                ("Alergias", "alergias"),
                (
                    "Enfermedades crónicas",
                    "enfermedades_cronicas",
                ),
                (
                    "Antecedentes familiares",
                    "antecedentes_familiares",
                ),
                ("Observaciones", "observaciones"),
            ):

                campo(
                    titulo,
                    antecedentes.get(clave),
                )

        elementos.append(Paragraph(
            "Información proporcionada por el paciente. "
            "Requiere revisión profesional.",
            estilos["NotaNeuroMedX"],
        ))

        numero += 1

    if "mediciones" in datos:

        seccion(f"{numero}. Signos vitales")

        mediciones = datos["mediciones"]

        filas = [[
            "Indicador",
            "Registros",
            "Promedio",
            "Mínimo",
            "Máximo",
        ]]

        def valor_medicion(valor, unidad):

            if valor is None:
                return "N/D"

            return f"{valor} {unidad}"

        for clave, titulo, unidad in (
            (
                "frecuencia_cardiaca",
                "Frecuencia cardíaca",
                "bpm",
            ),
            (
                "spo2",
                "Saturación de oxígeno",
                "%",
            ),
        ):

            registro = mediciones.get(clave) or {}

            filas.append([
                titulo,
                registro.get("cantidad", 0),
                valor_medicion(
                    registro.get("promedio"), unidad
                ),
                valor_medicion(
                    registro.get("minimo"), unidad
                ),
                valor_medicion(
                    registro.get("maximo"), unidad
                ),
            ])

        tabla(
            filas,
            [
                50 * mm,
                24 * mm,
                32 * mm,
                32 * mm,
                32 * mm,
            ],
        )

        elementos.append(Paragraph(
            "Las mediciones del prototipo no sustituyen "
            "instrumentos médicos clínicamente validados.",
            estilos["NotaNeuroMedX"],
        ))

        numero += 1

    if "resultados_ia" in datos:

        seccion(f"{numero}. Resultados de IA")

        resultados = datos["resultados_ia"]

        if not resultados:

            elementos.append(parrafo(
                "No existen resultados registrados "
                "para el periodo consultado."
            ))

        for indice, resultado in enumerate(
            resultados, start=1
        ):

            campo(
                f"Resultado {indice}",
                resultado.get("descripcion"),
            )

            campo(
                "Modelo",
                resultado.get("modelo"),
            )

            campo(
                "Fecha de ejecución",
                resultado.get("fecha"),
            )

        elementos.append(Paragraph(
            "Los resultados automatizados son informativos "
            "y no constituyen un diagnóstico médico.",
            estilos["NotaNeuroMedX"],
        ))

        numero += 1

    seccion(f"{numero}. Consideraciones")

    elementos.append(parrafo(
        "Este reporte contiene únicamente las secciones "
        "seleccionadas y autorizadas para su generación."
    ))

    elementos.append(parrafo(
        "Documento confidencial. Su tratamiento debe "
        "respetar la privacidad del paciente."
    ))

    def decorar_pagina(canvas, doc):

        ancho, alto = A4

        canvas.saveState()

        canvas.setStrokeColor(SECUNDARIO)
        canvas.setLineWidth(1.5)

        canvas.line(
            20 * mm,
            alto - 15 * mm,
            ancho - 20 * mm,
            alto - 15 * mm,
        )

        canvas.setStrokeColor(BORDE)

        canvas.line(
            20 * mm,
            17 * mm,
            ancho - 20 * mm,
            17 * mm,
        )

        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(TEXTO)

        canvas.drawString(
            20 * mm,
            12 * mm,
            "NeuroMedX Connect | Confidencial",
        )

        canvas.drawRightString(
            ancho - 20 * mm,
            12 * mm,
            f"Página {doc.page}",
        )

        canvas.restoreState()

    documento.build(
        elementos,
        onFirstPage=decorar_pagina,
        onLaterPages=decorar_pagina,
    )

    pdf = memoria.getvalue()
    memoria.close()

    return pdf