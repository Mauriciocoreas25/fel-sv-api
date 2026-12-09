import io
import json
from typing import Any

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.timezone import to_el_salvador
from app.models.dte import Dte

DTE_TITLES_A4: dict[str, str] = {
    "01": "FACTURA ELECTRÓNICA",
    "03": "COMPROBANTE DE CRÉDITO FISCAL",
    "04": "NOTA DE REMISIÓN",
    "05": "NOTA DE CRÉDITO",
    "06": "NOTA DE DÉBITO",
    "07": "COMPROBANTE DE RETENCIÓN",
    "08": "COMPROBANTE DE LIQUIDACIÓN",
    "09": "DOCUMENTO CONTABLE DE LIQUIDACIÓN",
    "11": "FACTURA DE EXPORTACIÓN",
    "14": "FACTURA DE SUJETO EXCLUIDO",
    "15": "COMPROBANTE DE DONACIÓN",
    "17": "EVENTO DE OPERACIONES ESPECIALES",
    "18": "EVENTO DE RETORNO",
}

DTE_TITLES_TICKET: dict[str, str] = {
    "01": "FACTURA ELECTRÓNICA",
    "03": "CRÉDITO FISCAL",
    "04": "NOTA DE REMISIÓN",
    "05": "NOTA DE CRÉDITO",
    "06": "NOTA DE DÉBITO",
    "07": "COMP. RETENCIÓN",
    "08": "COMP. LIQUIDACIÓN",
    "09": "DOC. CONT. LIQUIDACIÓN",
    "11": "FACTURA EXPORTACIÓN",
    "14": "SUJETO EXCLUIDO",
    "15": "COMP. DONACIÓN",
    "17": "EVENTO OP. ESPECIALES",
    "18": "EVENTO DE RETORNO",
}


class DteReportService:
    """Genera la Representación Gráfica oficial en PDF A4 y Ticket térmico 80mm con QR del MH."""

    @staticmethod
    def _build_qr_image(dte: Dte) -> io.BytesIO:
        fecha_str = to_el_salvador(dte.fecha_emision).strftime("%Y-%m-%d")
        ambiente = dte.tenant.ambiente if dte.tenant else "00"
        qr_url = (
            f"https://admin.factura.gob.sv/consultaPublica"
            f"?ambiente={ambiente}&codGen={dte.codigo_generacion}&fechaEmi={fecha_str}"
        )
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_Q,
            box_size=6,
            border=1,
        )
        qr.add_data(qr_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf

    @staticmethod
    def _extract_apendice_transport(root: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
        motorista = placa = fecha = None
        apendice = root.get("apendice")
        if isinstance(apendice, list):
            for item in apendice:
                if not isinstance(item, dict):
                    continue
                campo = item.get("campo")
                valor = item.get("valor")
                if campo == "transporte_motorista":
                    motorista = valor
                elif campo == "transporte_placa":
                    placa = valor
                elif campo == "transporte_fecha":
                    fecha = valor
        return motorista, placa, fecha

    @staticmethod
    def _extract_item_total(item: dict[str, Any]) -> float:
        for key in ("ventaGravada", "compra", "ventaExenta", "ventaNoSuj", "montoEntrega", "ivaRetenido", "valor"):
            if key in item and item[key] is not None:
                val = float(item[key])
                if val > 0 or key == "ventaGravada":
                    return val
        return float(item.get("cantidad", 1.0)) * float(item.get("precioUni", 0.0))

    def generate_pdf(self, dte: Dte) -> bytes:
        root = json.loads(dte.dte_json_original)
        resumen = root.get("resumen") or {}
        total_gravado = float(resumen.get("totalGravada") or 0.0)
        total_iva = float(resumen.get("totalIva") or 0.0)
        total_pagar = float(resumen.get("totalPagar") or dte.monto_total)

        if total_iva == 0.0 and isinstance(resumen.get("tributos"), list):
            for trib in resumen["tributos"]:
                if isinstance(trib, dict) and trib.get("codigo") == "20":
                    total_iva = float(trib.get("valor") or 0.0)

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=1.5 * cm,
            rightMargin=1.5 * cm,
            topMargin=1.5 * cm,
            bottomMargin=1.5 * cm,
            title=f"DTE {dte.numero_control or dte.codigo_generacion}",
        )

        styles = getSampleStyleSheet()
        navy = colors.HexColor("#0D47A1")
        grey_bg = colors.HexColor("#F3F4F6")
        title_style = ParagraphStyle("EmisorTitle", parent=styles["Normal"], fontSize=13, leading=16, textColor=navy, fontName="Helvetica-Bold")
        small_style = ParagraphStyle("Small", parent=styles["Normal"], fontSize=8, leading=11)
        tiny_style = ParagraphStyle("Tiny", parent=styles["Normal"], fontSize=7, leading=9.5)
        bold_small = ParagraphStyle("BoldSmall", parent=small_style, fontName="Helvetica-Bold")
        doc_title_style = ParagraphStyle("DocTitle", parent=styles["Normal"], fontSize=9, leading=11, textColor=navy, fontName="Helvetica-Bold", alignment=1)

        elements: list[Any] = []

        # Normativa DTE 2.0 Sec. 11.3 (pág. 25): advertencia obligatoria en ambiente de pruebas ("00")
        ambiente = dte.tenant.ambiente if dte.tenant else "00"
        if ambiente == "00":
            warn_style = ParagraphStyle(
                "TestWarn",
                parent=small_style,
                fontName="Helvetica-Bold",
                textColor=colors.HexColor("#991B1B"),
                alignment=1,
            )
            warn_tbl = Table(
                [
                    [
                        Paragraph(
                            "AMBIENTE DE PRUEBAS MH — ESTE DOCUMENTO CARECE DE VALOR LEGAL (DOCUMENTO DE ENSAYO)",
                            warn_style,
                        )
                    ]
                ],
                colWidths=[18 * cm],
            )
            warn_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEE2E2")),
                        ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#DC2626")),
                        ("PADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            elements.append(warn_tbl)
            elements.append(Spacer(1, 8))

        # Encabezado: Emisor + Cuadro de Identificación DTE
        emisor_name = dte.tenant.nombre_emisor if dte.tenant else "EMISOR DTE"
        emisor_nit = dte.tenant.nit if dte.tenant else ""
        emisor_nrc = dte.tenant.nrc if dte.tenant else ""
        doc_title = DTE_TITLES_A4.get(dte.tipo_dte, "DOCUMENTO TRIBUTARIO ELECTRÓNICO")

        left_header = [
            Paragraph(emisor_name, title_style),
            Paragraph(f"NIT: {emisor_nit} | NRC: {emisor_nrc}", small_style),
            Paragraph("EL SALVADOR - EMISOR DTE", tiny_style),
        ]
        right_header = [
            Paragraph(doc_title, doc_title_style),
            Spacer(1, 3),
            Paragraph(f"<b>No. Control:</b><br/>{dte.numero_control or 'N/A (Evento DTE 2.0)'}", tiny_style),
            Paragraph(f"<b>Cod. Generación:</b><br/>{dte.codigo_generacion}", tiny_style),
            Paragraph(
                f"<b>Fecha Emisión:</b> {to_el_salvador(dte.fecha_emision).strftime('%d/%m/%Y %H:%M:%S')}",
                tiny_style,
            ),
        ]

        header_table = Table([[left_header, right_header]], colWidths=[11.2 * cm, 6.8 * cm])
        header_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOX", (1, 0), (1, 0), 0.75, colors.grey),
                    ("BACKGROUND", (1, 0), (1, 0), grey_bg),
                    ("PADDING", (1, 0), (1, 0), 8),
                ]
            )
        )
        elements.append(header_table)
        elements.append(Spacer(1, 12))

        # Receptor
        rec_header = Table([[Paragraph("<b>RECEPTOR</b>", small_style)]], colWidths=[18 * cm])
        rec_header.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), grey_bg), ("PADDING", (0, 0), (-1, -1), 5)]))
        elements.append(rec_header)
        elements.append(Spacer(1, 4))
        elements.append(Paragraph(f"<b>Nombre:</b> {dte.receptor_nombre}", small_style))
        elements.append(Paragraph(f"<b>Doc. Identificación:</b> {dte.receptor_documento}", small_style))

        # Bloque Transporte para Nota de Remisión (04)
        if dte.tipo_dte == "04":
            motorista, placa, fecha_traslado = self._extract_apendice_transport(root)
            elements.append(Spacer(1, 8))
            tr_header = Table([[Paragraph("<b>DATOS DE TRASLADO / TRANSPORTE</b>", small_style)]], colWidths=[18 * cm])
            tr_header.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), grey_bg), ("PADDING", (0, 0), (-1, -1), 5)]))
            elements.append(tr_header)
            elements.append(Spacer(1, 4))
            elements.append(Paragraph(f"Motorista: {motorista or 'N/D'}", small_style))
            elements.append(Paragraph(f"Vehículo Placa: {placa or 'N/D'}", small_style))
            elements.append(
                Paragraph(
                    f"Fecha Traslado: {fecha_traslado or to_el_salvador(dte.fecha_emision).strftime('%d/%m/%Y')}",
                    small_style,
                )
            )

        elements.append(Spacer(1, 12))

        # Tabla de ítems
        items_data: list[list[Any]] = [
            [
                Paragraph("<b>Cant.</b>", ParagraphStyle("TH", parent=small_style, textColor=colors.white, alignment=1)),
                Paragraph("<b>Descripción</b>", ParagraphStyle("THL", parent=small_style, textColor=colors.white)),
                Paragraph("<b>P. Unit</b>", ParagraphStyle("THR", parent=small_style, textColor=colors.white, alignment=2)),
                Paragraph("<b>Total</b>", ParagraphStyle("THR2", parent=small_style, textColor=colors.white, alignment=2)),
            ]
        ]

        for item in root.get("cuerpoDocumento") or []:
            qty = float(item.get("cantidad", 1.0))
            desc = str(item.get("descripcion") or "")
            p_unit = float(item.get("precioUni", item.get("montoSujetoGrav", 0.0)))
            line_total = self._extract_item_total(item)
            items_data.append(
                [
                    Paragraph(f"{qty:g}", ParagraphStyle("TC", parent=small_style, alignment=1)),
                    Paragraph(desc, small_style),
                    Paragraph(f"${p_unit:.2f}", ParagraphStyle("TR", parent=small_style, alignment=2)),
                    Paragraph(f"${line_total:.2f}", ParagraphStyle("TR2", parent=small_style, alignment=2)),
                ]
            )

        items_table = Table(items_data, colWidths=[1.8 * cm, 11.2 * cm, 2.5 * cm, 2.5 * cm])
        items_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.lightgrey),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(items_table)
        elements.append(Spacer(1, 14))

        # Sello + QR a la izquierda, Totales a la derecha
        qr_buf = self._build_qr_image(dte)
        qr_img = Image(qr_buf, width=2.8 * cm, height=2.8 * cm)

        left_footer: list[Any] = []
        if dte.sello_recepcion:
            left_footer.append(
                Paragraph(
                    "<b>SELLO DE RECEPCIÓN HACIENDA</b>",
                    ParagraphStyle("Green", parent=small_style, textColor=colors.HexColor("#047857")),
                )
            )
            left_footer.append(Paragraph(dte.sello_recepcion, small_style))
            if dte.fecha_recepcion:
                left_footer.append(
                    Paragraph(
                        f"<i>Fecha Recepción: {to_el_salvador(dte.fecha_recepcion).strftime('%d/%m/%Y %H:%M:%S')}</i>",
                        tiny_style,
                    )
                )
        elif dte.es_contingencia:
            left_footer.append(
                Paragraph(
                    "<b>DOCUMENTO EMITIDO EN CONTINGENCIA</b><br/>EMISIÓN DIFERIDA - PENDIENTE DE SELLO LEGAL",
                    ParagraphStyle("Red", parent=tiny_style, textColor=colors.HexColor("#B91C1C")),
                )
            )
        left_footer.append(Spacer(1, 6))
        left_footer.append(qr_img)

        totals_rows: list[list[Any]] = []
        right_align = ParagraphStyle("RA", parent=small_style, alignment=2)
        right_bold = ParagraphStyle("RAB", parent=bold_small, alignment=2)

        if dte.tipo_dte == "14":
            total_compra = float(resumen.get("totalCompra") or total_pagar)
            rete_renta = float(resumen.get("reteRenta") or 0.0)
            totals_rows.append([Paragraph("Total Compra:", right_align), Paragraph(f"${total_compra:.2f}", right_align)])
            if rete_renta > 0:
                totals_rows.append([Paragraph("Retención Renta:", right_align), Paragraph(f"${rete_renta:.2f}", right_align)])
            totals_rows.append([Paragraph("TOTAL A PAGAR:", right_bold), Paragraph(f"${total_pagar:.2f}", right_bold)])
        elif dte.tipo_dte == "04":
            totals_rows.append([Paragraph("Total Exento:", right_align), Paragraph(f"${total_pagar:.2f}", right_align)])
            totals_rows.append([Paragraph("Valor Estimado:", right_bold), Paragraph(f"${total_pagar:.2f}", right_bold)])
        else:
            totals_rows.append([Paragraph("Total Gravado:", right_align), Paragraph(f"${total_gravado:.2f}", right_align)])
            if dte.tipo_dte != "01" and total_iva > 0:
                totals_rows.append([Paragraph("IVA (13%):", right_align), Paragraph(f"${total_iva:.2f}", right_align)])
            totals_rows.append([Paragraph("TOTAL A PAGAR:", right_bold), Paragraph(f"${total_pagar:.2f}", right_bold)])

        totals_table = Table(totals_rows, colWidths=[3.8 * cm, 2.5 * cm])
        totals_table.setStyle(TableStyle([("PADDING", (0, 0), (-1, -1), 2)]))

        bottom_table = Table([[left_footer, totals_table]], colWidths=[11.7 * cm, 6.3 * cm])
        bottom_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        elements.append(bottom_table)

        elements.append(Spacer(1, 16))
        elements.append(
            Paragraph(
                "<i>Este documento es una representación gráfica de un Documento Tributario Electrónico emitido en El Salvador.</i>",
                tiny_style,
            )
        )

        doc.build(elements)
        return buffer.getvalue()

    def generate_ticket(self, dte: Dte) -> bytes:
        root = json.loads(dte.dte_json_original)
        buffer = io.BytesIO()
        ticket_width = 80 * mm
        ticket_height = 230 * mm

        doc = SimpleDocTemplate(
            buffer,
            pagesize=(ticket_width, ticket_height),
            leftMargin=4 * mm,
            rightMargin=4 * mm,
            topMargin=4 * mm,
            bottomMargin=4 * mm,
            title=f"Ticket DTE {dte.numero_control}",
        )

        styles = getSampleStyleSheet()
        center_bold = ParagraphStyle("TCB", parent=styles["Normal"], fontSize=8.5, leading=10, alignment=1, fontName="Helvetica-Bold")
        center_sm = ParagraphStyle("TCS", parent=styles["Normal"], fontSize=7, leading=9, alignment=1)
        left_sm = ParagraphStyle("TLS", parent=styles["Normal"], fontSize=6.8, leading=8.5)
        right_sm = ParagraphStyle("TRS", parent=styles["Normal"], fontSize=6.8, leading=8.5, alignment=2)
        bold_left = ParagraphStyle("TBL", parent=left_sm, fontName="Helvetica-Bold")
        bold_right = ParagraphStyle("TBR", parent=right_sm, fontName="Helvetica-Bold")

        emisor_name = dte.tenant.nombre_emisor if dte.tenant else "EMISOR DTE"
        emisor_nit = dte.tenant.nit if dte.tenant else ""
        emisor_nrc = dte.tenant.nrc if dte.tenant else ""
        doc_title = DTE_TITLES_TICKET.get(dte.tipo_dte, "DTE TRIBUTARIO")
        sep = "-" * 38

        elements: list[Any] = []
        ambiente = dte.tenant.ambiente if dte.tenant else "00"
        if ambiente == "00":
            elements.append(
                Paragraph(
                    "*** AMBIENTE DE PRUEBAS — SIN VALOR LEGAL ***",
                    ParagraphStyle(
                        "TW",
                        parent=center_bold,
                        fontSize=7,
                        textColor=colors.HexColor("#991B1B"),
                    ),
                )
            )
            elements.append(Paragraph(sep, center_sm))

        elements.extend([
            Paragraph(emisor_name, center_bold),
            Paragraph(f"NIT: {emisor_nit}", center_sm),
            Paragraph(f"NRC: {emisor_nrc}", center_sm),
            Paragraph(sep, center_sm),
            Paragraph(doc_title, center_bold),
            Paragraph(f"No. Control: {dte.numero_control or 'N/A (Evento)'}", left_sm),
            Paragraph(f"Generación: {dte.codigo_generacion}", left_sm),
            Paragraph(sep, center_sm),
            Paragraph(f"Receptor: {dte.receptor_nombre}", left_sm),
            Paragraph(f"Doc: {dte.receptor_documento}", left_sm),
        ])

        if dte.tipo_dte == "04":
            motorista, placa, fecha_traslado = self._extract_apendice_transport(root)
            elements.append(Paragraph("--- TRANSPORTE ---", center_bold))
            elements.append(Paragraph(f"Motorista: {motorista or 'N/D'}", left_sm))
            elements.append(Paragraph(f"Placa: {placa or 'N/D'}", left_sm))
            elements.append(
                Paragraph(
                    f"F. Traslado: {fecha_traslado or to_el_salvador(dte.fecha_emision).strftime('%d/%m/%Y')}",
                    left_sm,
                )
            )

        elements.append(Paragraph(sep, center_sm))

        item_rows: list[list[Any]] = []
        for item in root.get("cuerpoDocumento") or []:
            qty = float(item.get("cantidad", 1.0))
            desc = str(item.get("descripcion") or "")
            total = self._extract_item_total(item)
            item_rows.append([Paragraph(f"{qty:g} x {desc}", left_sm), Paragraph(f"${total:.2f}", right_sm)])

        if item_rows:
            t_items = Table(item_rows, colWidths=[52 * mm, 20 * mm])
            t_items.setStyle(TableStyle([("PADDING", (0, 0), (-1, -1), 1.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            elements.append(t_items)

        elements.append(Paragraph(sep, center_sm))
        total_label = "VALOR ESTIMADO:" if dte.tipo_dte == "04" else "TOTAL:"
        t_tot = Table(
            [[Paragraph(total_label, bold_left), Paragraph(f"${float(dte.monto_total):.2f}", bold_right)]],
            colWidths=[48 * mm, 24 * mm],
        )
        t_tot.setStyle(TableStyle([("PADDING", (0, 0), (-1, -1), 1.5)]))
        elements.append(t_tot)
        elements.append(Paragraph(sep, center_sm))

        if dte.sello_recepcion:
            elements.append(Paragraph("<b>SELLO RECEPCIÓN MH:</b>", left_sm))
            elements.append(Paragraph(dte.sello_recepcion, left_sm))
            if dte.fecha_recepcion:
                elements.append(
                    Paragraph(
                        f"F.Rec: {to_el_salvador(dte.fecha_recepcion).strftime('%d/%m/%Y %H:%M:%S')}",
                        left_sm,
                    )
                )
        elif dte.es_contingencia:
            elements.append(Paragraph("EMISIÓN DIFERIDA POR CONTINGENCIA", center_bold))
            elements.append(Paragraph("DOCUMENTO EN PROCESO DE REGISTRO", center_sm))

        elements.append(Spacer(1, 5))
        qr_buf = self._build_qr_image(dte)
        qr_img = Image(qr_buf, width=26 * mm, height=26 * mm)
        qr_img.hAlign = "CENTER"
        elements.append(qr_img)
        elements.append(Spacer(1, 4))
        elements.append(Paragraph("<i>¡Gracias por su compra!</i>", center_sm))

        doc.build(elements)
        return buffer.getvalue()
