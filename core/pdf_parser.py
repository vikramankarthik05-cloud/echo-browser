import io
import re
from decimal import Decimal, InvalidOperation
from pypdf import PdfReader


def _parse_decimal(raw: str):
    if not raw:
        return None
    cleaned = re.sub(r"[^\d.]", "", raw.replace(",", ""))
    if not cleaned:
        return None
    try:
        return str(Decimal(cleaned).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return None


def extract_invoice_fields_from_pdf(file_obj) -> dict:
    """
    Extract structured invoice fields from an uploaded PDF file-like object.
    """
    raw_text = ""
    try:
        if hasattr(file_obj, "seek"):
            file_obj.seek(0)
        data = file_obj.read()
        if hasattr(file_obj, "seek"):
            file_obj.seek(0)
        reader = PdfReader(io.BytesIO(data))
        pages_text = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            pages_text.append(txt)
        raw_text = "\n".join(pages_text)
    except Exception as exc:
        return {
            "raw_text_preview": "",
            "parse_error": str(exc),
            "invoice_number": "",
            "invoice_date": "",
            "vendor_name": "",
            "vendor_gstin": "",
            "po_number": "",
            "subtotal": None,
            "tax_amount": None,
            "grand_total": None,
        }

    # Invoice Number
    inv_no = ""
    inv_patterns = [
        r"(?:Invoice\s*(?:No\.?|Number|#)\s*[:\-]?\s*)([A-Z0-9\-\/]{3,40})",
        r"(?:INV[\-\/][A-Z0-9\-\/]{2,30})",
    ]
    for pat in inv_patterns:
        m = re.search(pat, raw_text, re.IGNORECASE)
        if m:
            inv_no = (m.group(1) if m.lastindex else m.group(0)).strip()
            break

    # PO Number
    po_no = ""
    po_patterns = [
        r"(?:P\.?O\.?\s*(?:No\.?|Number|#)\s*[:\-]?\s*)([A-Z0-9\-\/]{3,40})",
        r"\b((?:DPO|PPO|PO)[\-\/]\d{4}[\-\/]\d{1,6})\b",
    ]
    for pat in po_patterns:
        m = re.search(pat, raw_text, re.IGNORECASE)
        if m:
            po_no = (m.group(1) if m.lastindex else m.group(0)).strip()
            break

    # GSTIN (15-char Indian GSTIN)
    gstin = ""
    m_gstin = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", raw_text)
    if m_gstin:
        gstin = m_gstin.group(1)

    # Invoice Date
    inv_date = ""
    m_date = re.search(
        r"(?:Invoice\s*Date|Date)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{2}[\/\-]\d{2}[\/\-]\d{4})",
        raw_text,
        re.IGNORECASE,
    )
    if m_date:
        raw_d = m_date.group(1)
        if "/" in raw_d or (len(raw_d) == 10 and raw_d[2] == "-"):
            sep = "/" if "/" in raw_d else "-"
            parts = raw_d.split(sep)
            if len(parts) == 3 and len(parts[2]) == 4:
                inv_date = f"{parts[2]}-{parts[1]}-{parts[0]}"
            else:
                inv_date = raw_d
        else:
            inv_date = raw_d

    # Vendor Name
    vendor_name = ""
    m_vendor = re.search(
        r"(?:Vendor|Supplier|From|Billed\s*By|Seller)\s*[:\-]?\s*([A-Za-z0-9 &.,()\-]{3,100})",
        raw_text,
        re.IGNORECASE,
    )
    if m_vendor:
        vendor_name = m_vendor.group(1).strip().splitlines()[0].strip()

    # Subtotal, Tax/GST, Grand Total
    subtotal = None
    m_sub = re.search(
        r"(?:Sub\s*Total|Taxable\s*(?:Amount|Value)|Net\s*Basic(?:\s*Price)?)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+\.\d{1,2}|\d[\d,]*)",
        raw_text,
        re.IGNORECASE,
    )
    if m_sub:
        subtotal = _parse_decimal(m_sub.group(1))

    tax_amount = None
    m_tax = re.search(
        r"(?:Total\s*GST|GST(?:\s*@\s*\d+%?)?|Tax\s*Amount|IGST|CGST\s*\+\s*SGST)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+\.\d{1,2}|\d[\d,]*)",
        raw_text,
        re.IGNORECASE,
    )
    if m_tax:
        tax_amount = _parse_decimal(m_tax.group(1))

    grand_total = None
    m_total = re.search(
        r"(?:Grand\s*Total|Total\s*Invoice\s*(?:Amount|Value)|Total\s*Amount|Net\s*Payable)\s*[:\-]?\s*(?:INR|Rs\.?|₹)?\s*([\d,]+\.\d{1,2}|\d[\d,]*)",
        raw_text,
        re.IGNORECASE,
    )
    if m_total:
        grand_total = _parse_decimal(m_total.group(1))

    return {
        "invoice_number": inv_no,
        "invoice_date": inv_date,
        "vendor_name": vendor_name,
        "vendor_gstin": gstin,
        "po_number": po_no,
        "subtotal": subtotal,
        "tax_amount": tax_amount,
        "grand_total": grand_total,
        "raw_text_preview": raw_text[:1200],
    }
