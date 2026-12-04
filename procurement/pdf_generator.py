import io
import os
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from procurement.utils import format_indian_number


def _resolve_pdf_font():
    """
    Try registering a Unicode TTF font that supports the Indian Rupee symbol (₹).
    Falls back cleanly to Helvetica + 'INR ' prefix if no TTF is available.
    """
    candidates = [
        ("EnterpriseFont", r"C:\Windows\Fonts\arial.ttf", "EnterpriseFont-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
        ("EnterpriseFont", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "EnterpriseFont-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for name, path, bold_name, bold_path in candidates:
        if os.path.exists(path):
            try:
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, path))
                if os.path.exists(bold_path) and bold_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                else:
                    bold_name = name
                return name, bold_name, "₹"
            except Exception:
                pass
    return "Helvetica", "Helvetica-Bold", "INR "


def _currency(val, symbol: str) -> str:
    return f"{symbol}{format_indian_number(val)}"


def _base_styles(font_regular: str, font_bold: str):
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=15,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "DocSubtitle",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=11,
        textColor=colors.HexColor("#1E3A8A"),
        spaceBefore=10,
        spaceAfter=6,
    )
    normal_style = ParagraphStyle(
        "BodyTextEnterprise",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
    )
    return title_style, subtitle_style, section_style, normal_style


def _styled_table(data, col_widths, font_regular, font_bold):
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), font_bold),
            ("FONTNAME", (0, 1), (-1, -1), font_regular),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("ALIGN", (0, 0), (-1, 0), "LEFT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    return t


def generate_pr_pdf(pr) -> bytes:
    font_reg, font_bold, sym = _resolve_pdf_font()
    title_s, sub_s, sec_s, body_s = _base_styles(font_reg, font_bold)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)

    elements = [
        Paragraph(f"PURCHASE REQUISITION: {pr.pr_number}", title_s),
        Paragraph(f"Enterprise Procurement Management System | Stage {pr.current_stage} - {pr.status}", sub_s),
    ]

    meta_data = [
        ["Field", "Details", "Field", "Details"],
        ["PR Number", pr.pr_number, "Department", pr.department],
        ["Title", pr.title, "Priority", pr.priority],
        ["Requester", pr.requester.get_full_name() or pr.requester.username, "Required By", str(pr.required_by_date or "-")],
        ["Budget Code", pr.budget_code or "-", "Estimated Total", _currency(pr.estimated_total, sym)],
    ]
    elements.append(_styled_table(meta_data, [32 * mm, 58 * mm, 32 * mm, 58 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))
    elements.append(Paragraph("Business Justification", sec_s))
    elements.append(Paragraph(pr.justification or "Not specified.", body_s))
    elements.append(Spacer(1, 8))
    elements.append(Paragraph("Requested Line Items", sec_s))

    rows = [["#", "Item Code", "Item Name", "Unit", "Qty", "Est. Unit Price", "Est. Total"]]
    for idx, item in enumerate(pr.line_items.all(), 1):
        rows.append([
            str(idx),
            item.item_code or "-",
            item.item_name,
            item.unit,
            str(item.quantity),
            _currency(item.estimated_unit_price, sym),
            _currency(item.estimated_total, sym),
        ])
    elements.append(_styled_table(rows, [10 * mm, 24 * mm, 56 * mm, 18 * mm, 18 * mm, 27 * mm, 27 * mm], font_reg, font_bold))

    doc.build(elements)
    return buf.getvalue()


def generate_rfq_pdf(rfq) -> bytes:
    font_reg, font_bold, sym = _resolve_pdf_font()
    title_s, sub_s, sec_s, body_s = _base_styles(font_reg, font_bold)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    pr = rfq.purchase_requisition

    elements = [
        Paragraph(f"REQUEST FOR QUOTATION: {rfq.rfq_number}", title_s),
        Paragraph(f"Reference PR: {pr.pr_number} | Department: {pr.department} | Status: {rfq.status}", sub_s),
    ]

    meta_data = [
        ["RFQ Attribute", "Value", "RFQ Attribute", "Value"],
        ["RFQ Title", rfq.title, "Issue Date", str(rfq.issue_date)],
        ["Submission Deadline", rfq.submission_deadline.strftime("%Y-%m-%d %H:%M"), "Late Allowed", "Yes" if rfq.allow_late_submission else "No"],
    ]
    elements.append(_styled_table(meta_data, [35 * mm, 55 * mm, 35 * mm, 55 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Invited Vendors", sec_s))
    v_rows = [["Vendor Code", "Vendor Name", "Email", "GSTIN", "Status"]]
    for iv in rfq.invited_vendors.select_related("vendor").all():
        v_rows.append([
            iv.vendor.vendor_code,
            iv.vendor.name,
            iv.vendor.email or "-",
            iv.vendor.gstin or "-",
            iv.response_status,
        ])
    elements.append(_styled_table(v_rows, [25 * mm, 52 * mm, 45 * mm, 35 * mm, 23 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Scope & Technical Requirements", sec_s))
    item_rows = [["#", "Item Name", "Specification", "Unit", "Quantity"]]
    for idx, item in enumerate(pr.line_items.all(), 1):
        item_rows.append([str(idx), item.item_name, item.specification or item.description or "-", item.unit, str(item.quantity)])
    elements.append(_styled_table(item_rows, [10 * mm, 50 * mm, 76 * mm, 20 * mm, 24 * mm], font_reg, font_bold))

    elements.append(Spacer(1, 8))
    elements.append(Paragraph("Terms & Conditions", sec_s))
    elements.append(Paragraph(rfq.terms_and_conditions or "Standard commercial terms apply.", body_s))

    doc.build(elements)
    return buf.getvalue()


def generate_cs_pdf(cs) -> bytes:
    font_reg, font_bold, sym = _resolve_pdf_font()
    title_s, sub_s, sec_s, body_s = _base_styles(font_reg, font_bold)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
    pr = cs.purchase_requisition

    elements = [
        Paragraph(f"COMPARATIVE STATEMENT: {cs.cs_number}", title_s),
        Paragraph(f"PR: {pr.pr_number} ({pr.title}) | Status: {cs.status}", sub_s),
    ]

    summary_rows = [
        ["Parameter", "Value"],
        ["L1 (Lowest Landed Cost Vendor)", cs.lowest_landed_vendor.name if cs.lowest_landed_vendor else "-"],
        ["Recommended Vendor", cs.recommended_vendor.name if cs.recommended_vendor else "-"],
        ["Recommended Quotation", cs.recommended_quotation.quotation_number if cs.recommended_quotation else "-"],
        ["Prepared By", cs.prepared_by.username if cs.prepared_by else "-"],
    ]
    elements.append(_styled_table(summary_rows, [65 * mm, 115 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Quotation Side-by-Side Comparison", sec_s))
    q_rows = [["Vendor", "Quote #", "Gross", "Discount", "GST + Tax", "Freight/Inst", "Landed Cost", "Tech Status"]]
    for q in pr.quotations.select_related("vendor").all():
        taxes = q.gst_amount + q.other_taxes
        extras = q.freight_charges + q.installation_charges + q.other_charges
        l1_tag = " [L1]" if cs.lowest_landed_vendor_id == q.vendor_id else ""
        rec_tag = " [REC]" if cs.recommended_quotation_id == q.id else ""
        q_rows.append([
            f"{q.vendor.name}{l1_tag}{rec_tag}",
            q.quotation_number,
            _currency(q.gross_amount, sym),
            _currency(q.discount_amount, sym),
            _currency(taxes, sym),
            _currency(extras, sym),
            _currency(q.total_landed_cost, sym),
            q.technical_status,
        ])
    elements.append(_styled_table(q_rows, [32 * mm, 22 * mm, 21 * mm, 19 * mm, 21 * mm, 21 * mm, 24 * mm, 20 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Vendor Selection Justification", sec_s))
    elements.append(Paragraph(cs.selection_justification or "-", body_s))
    if cs.decision_remarks:
        elements.append(Paragraph("Procurement Head Decision Remarks", sec_s))
        elements.append(Paragraph(cs.decision_remarks, body_s))

    doc.build(elements)
    return buf.getvalue()


def generate_po_pdf(po) -> bytes:
    font_reg, font_bold, sym = _resolve_pdf_font()
    title_s, sub_s, sec_s, body_s = _base_styles(font_reg, font_bold)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm)

    elements = [
        Paragraph(f"PURCHASE ORDER: {po.po_number}", title_s),
        Paragraph(f"Reference PR: {po.purchase_requisition.pr_number} | PO Status: {po.status}", sub_s),
    ]

    meta = [
        ["PO Details", "Information", "Vendor Details", "Information"],
        ["PO Date", str(po.po_date), "Vendor Name", po.vendor.name],
        ["Delivery Date", str(po.delivery_date or "-"), "Vendor GSTIN", po.vendor.gstin or "-"],
        ["Payment Terms", po.payment_terms, "Vendor Email", po.vendor.email or "-"],
        ["Delivery Address", po.delivery_address, "Vendor Phone", po.vendor.phone or "-"],
    ]
    elements.append(_styled_table(meta, [32 * mm, 58 * mm, 32 * mm, 58 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Order Line Items", sec_s))
    rows = [["#", "Item Code", "Item Name", "Unit", "Qty", "Unit Price", "Tax %", "Line Total"]]
    for idx, item in enumerate(po.items.all(), 1):
        rows.append([
            str(idx),
            item.item_code or "-",
            item.item_name,
            item.unit,
            str(item.quantity),
            _currency(item.unit_price, sym),
            f"{item.tax_percent}%",
            _currency(item.line_total, sym),
        ])
    elements.append(_styled_table(rows, [10 * mm, 22 * mm, 50 * mm, 16 * mm, 16 * mm, 24 * mm, 16 * mm, 26 * mm], font_reg, font_bold))
    elements.append(Spacer(1, 8))

    totals = [
        ["Cost Component", "Amount"],
        ["Net Basic Price", _currency(po.net_basic_price, sym)],
        ["GST Amount", _currency(po.gst_amount, sym)],
        ["Other Charges (Freight / Installation / Misc)", _currency(po.other_charges, sym)],
        ["Grand Total (INR)", _currency(po.grand_total, sym)],
    ]
    elements.append(_styled_table(totals, [120 * mm, 60 * mm], font_reg, font_bold))

    doc.build(elements)
    return buf.getvalue()
