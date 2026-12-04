from decimal import Decimal
from procurement.models import ProcurementGRN


TOLERANCE = Decimal("2.00")


def run_three_way_match(invoice) -> dict:
    """
    Automated Stage 13 3-Way Match: PO vs Confirmed GRN vs Supplier Invoice.
    Checks:
      1. Vendor Match
      2. Quantity Match (against confirmed GRN accepted qty & PO qty)
      3. Line Items Match
      4. Net Basic Price (INR 2 tolerance)
      5. GST (INR 2 tolerance)
      6. Grand Total (INR 2 tolerance)
    """
    po = invoice.purchase_order
    confirmed_grns = ProcurementGRN.objects.filter(purchase_order=po, is_confirmed=True).prefetch_related("items")

    # 1. Vendor check
    vendor_passed = invoice.vendor_id == po.vendor_id

    # Aggregate PO items & GRN accepted qty per PO item
    po_items = list(po.items.all())
    grn_qty_by_po_item = {pi.id: Decimal("0.00") for pi in po_items}
    grn_item_issues = []
    for grn in confirmed_grns:
        for gi in grn.items.all():
            if gi.po_item_id not in grn_qty_by_po_item:
                grn_item_issues.append(
                    f"GRN item '{gi.item_name}' does not belong to this purchase order."
                )
                continue
            grn_qty_by_po_item[gi.po_item_id] += gi.accepted_qty

    total_po_qty = sum((pi.quantity for pi in po_items), Decimal("0.00"))
    total_grn_accepted_qty = sum(grn_qty_by_po_item.values(), Decimal("0.00"))

    inv_items = list(invoice.items.all())
    if inv_items:
        total_inv_qty = sum((ii.quantity for ii in inv_items), Decimal("0.00"))
    else:
        total_inv_qty = total_grn_accepted_qty if confirmed_grns.exists() else total_po_qty

    # 2. Quantity check
    qty_issues = list(grn_item_issues)
    if not confirmed_grns.exists():
        qty_passed = False
        qty_issues.append("No confirmed Goods Receipt (GRN) exists for this PO.")
    elif inv_items:
        invoice_qty_by_po_item = {}
        for ii in inv_items:
            matched_pi = ii.po_item
            if not matched_pi:
                matched_pi = next((p for p in po_items if p.item_name.strip().lower() == ii.item_name.strip().lower()), None)
            if not matched_pi:
                qty_issues.append(f"Item '{ii.item_name}' not found on PO.")
            elif matched_pi.purchase_order_id != po.id:
                qty_issues.append(f"Item '{ii.item_name}' belongs to a different purchase order.")
            else:
                invoice_qty_by_po_item[matched_pi.id] = (
                    invoice_qty_by_po_item.get(matched_pi.id, Decimal("0.00")) + ii.quantity
                )
        for po_item_id, invoice_qty in invoice_qty_by_po_item.items():
            accepted = grn_qty_by_po_item.get(po_item_id, Decimal("0.00"))
            if invoice_qty > accepted:
                po_item = next(item for item in po_items if item.id == po_item_id)
                qty_issues.append(
                    f"'{po_item.item_name}' invoiced quantity ({invoice_qty}) exceeds confirmed GRN accepted quantity ({accepted})."
                )
        if total_inv_qty > total_po_qty:
            qty_issues.append(
                f"Total invoiced quantity ({total_inv_qty}) exceeds PO quantity ({total_po_qty})."
            )
        qty_passed = len(qty_issues) == 0 and total_inv_qty <= total_po_qty
    else:
        qty_passed = (
            total_grn_accepted_qty > Decimal("0.00")
            and total_grn_accepted_qty == total_po_qty
            and not qty_issues
        )
        if total_grn_accepted_qty != total_po_qty:
            qty_issues.append(
                "Invoice line items are required to reconcile a partial or over-received delivery."
            )
        if not qty_issues and not qty_passed:
            qty_issues.append("No accepted quantity is available to match against the invoice.")

    # 3. Line items check
    line_item_issues = []
    if inv_items:
        po_item_names = {p.item_name.strip().lower() for p in po_items}
        for ii in inv_items:
            if ii.po_item_id:
                if ii.po_item.purchase_order_id != po.id:
                    line_item_issues.append(f"Line item '{ii.item_name}' belongs to a different PO.")
            elif ii.item_name.strip().lower() not in po_item_names:
                line_item_issues.append(f"Line item '{ii.item_name}' does not match any PO item.")
    else:
        line_item_issues.append("Supplier invoice has no line items to compare with the PO.")
    line_items_passed = len(line_item_issues) == 0

    # 4. Net Basic Price (within INR 2 tolerance)
    net_diff = abs((invoice.net_basic_price or Decimal("0.00")) - (po.net_basic_price or Decimal("0.00")))
    net_basic_passed = net_diff <= TOLERANCE

    # 5. GST (within INR 2 tolerance)
    gst_diff = abs((invoice.gst_amount or Decimal("0.00")) - (po.gst_amount or Decimal("0.00")))
    gst_passed = gst_diff <= TOLERANCE

    # 6. Grand Total (within INR 2 tolerance)
    grand_diff = abs((invoice.grand_total or Decimal("0.00")) - (po.grand_total or Decimal("0.00")))
    grand_total_passed = grand_diff <= TOLERANCE

    checks = {
        "vendor_match": {
            "passed": vendor_passed,
            "po_vendor": po.vendor.name,
            "invoice_vendor": invoice.vendor.name,
        },
        "quantity_match": {
            "passed": qty_passed,
            "po_qty": str(total_po_qty),
            "grn_accepted_qty": str(total_grn_accepted_qty),
            "invoice_qty": str(total_inv_qty),
            "issues": qty_issues,
        },
        "line_items_match": {
            "passed": line_items_passed,
            "po_item_count": len(po_items),
            "invoice_item_count": len(inv_items),
            "issues": line_item_issues,
        },
        "net_basic_price": {
            "passed": net_basic_passed,
            "po_value": str(po.net_basic_price),
            "invoice_value": str(invoice.net_basic_price),
            "difference": str(net_diff.quantize(Decimal("0.01"))),
            "tolerance": str(TOLERANCE),
        },
        "gst_match": {
            "passed": gst_passed,
            "po_value": str(po.gst_amount),
            "invoice_value": str(invoice.gst_amount),
            "difference": str(gst_diff.quantize(Decimal("0.01"))),
            "tolerance": str(TOLERANCE),
        },
        "grand_total_match": {
            "passed": grand_total_passed,
            "po_value": str(po.grand_total),
            "invoice_value": str(invoice.grand_total),
            "difference": str(grand_diff.quantize(Decimal("0.01"))),
            "tolerance": str(TOLERANCE),
        },
    }

    failures = []
    if not vendor_passed:
        failures.append("Vendor mismatch between PO and Supplier Invoice")
    if not qty_passed:
        failures.append("; ".join(qty_issues) if qty_issues else "Quantity mismatch vs confirmed GRN")
    if not line_items_passed:
        failures.append("; ".join(line_item_issues))
    if not net_basic_passed:
        failures.append(f"Net Basic Price variance INR {net_diff:.2f} exceeds INR 2.00 tolerance")
    if not gst_passed:
        failures.append(f"GST variance INR {gst_diff:.2f} exceeds INR 2.00 tolerance")
    if not grand_total_passed:
        failures.append(f"Grand Total variance INR {grand_diff:.2f} exceeds INR 2.00 tolerance")

    all_passed = len(failures) == 0
    return {
        "all_passed": all_passed,
        "status": "Matched" if all_passed else "Exception / On Hold",
        "checks": checks,
        "exception_reason": " | ".join(failures),
    }
