import io
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from unittest.mock import patch

from core.models import UserProfile
from procurement.models import (
    ProcurementGRN,
    ProcurementGRNItem,
    ProcurementInvoiceItem,
    ProcurementPOItem,
    ProcurementPurchaseOrder,
    ProcurementSupplierInvoice,
    PurchaseRequisition,
    StockItem,
    StockTransaction,
    Vendor,
)
from procurement.three_way_match import run_three_way_match


class FourteenStageProcurementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user("admin", password="pw", is_superuser=True)
        UserProfile.objects.create(user=self.admin, role=UserProfile.ROLE_ADMIN, department="IT")

        self.req_it = User.objects.create_user("req_it", password="pw")
        UserProfile.objects.create(user=self.req_it, role=UserProfile.ROLE_REQUESTER, department="IT")

        self.hod_it = User.objects.create_user("hod_it", password="pw")
        UserProfile.objects.create(user=self.hod_it, role=UserProfile.ROLE_HOD, department="IT")

        self.hod_fin = User.objects.create_user("hod_fin", password="pw")
        UserProfile.objects.create(user=self.hod_fin, role=UserProfile.ROLE_HOD, department="Finance")

        self.proc_head = User.objects.create_user("proc_head", password="pw")
        UserProfile.objects.create(user=self.proc_head, role=UserProfile.ROLE_PROCUREMENT_HEAD, department="Procurement")

        self.officer1 = User.objects.create_user("officer1", password="pw")
        UserProfile.objects.create(user=self.officer1, role=UserProfile.ROLE_PROCUREMENT_OFFICER, department="Procurement")

        self.officer2 = User.objects.create_user("officer2", password="pw")
        UserProfile.objects.create(user=self.officer2, role=UserProfile.ROLE_PROCUREMENT_OFFICER, department="Procurement")

        self.accountant = User.objects.create_user("acct", password="pw")
        UserProfile.objects.create(user=self.accountant, role=UserProfile.ROLE_ACCOUNTANT, department="Finance")

        self.store_user = User.objects.create_user("store", password="pw")
        UserProfile.objects.create(user=self.store_user, role=UserProfile.ROLE_STORE_USER, department="Warehouse")

        self.v1 = Vendor.objects.create(name="Alpha Corp", email="a@alpha.in", gstin="27AAAAA1111A1Z1")
        self.v2 = Vendor.objects.create(name="Beta Systems", email="b@beta.in", gstin="27BBBBB2222B1Z2")
        self.stock = StockItem.objects.create(item_code="STK-900", item_name="Rack Server", current_stock=Decimal("2.00"), unit_cost=Decimal("100000.00"))

    def test_end_to_end_14_stage_procurement_and_rbac_isolation(self):
        # Stage 1: Requester creates & submits PR
        self.client.force_authenticate(user=self.req_it)
        pr_res = self.client.post(
            "/api/procurement/prs/",
            {
                "title": "Data Center Rack Servers",
                "department": "IT",
                "priority": "High",
                "justification": "Compute capacity expansion",
                "line_items": [
                    {"stock_item": self.stock.id, "item_code": "STK-900", "item_name": "Rack Server", "unit": "Nos", "quantity": "3.00", "estimated_unit_price": "100000.00"},
                ],
                "submit": True,
            },
            format="json",
        )
        self.assertEqual(pr_res.status_code, 201)
        pr_id = pr_res.data["id"]
        self.assertEqual(pr_res.data["current_stage"], 2)
        self.assertEqual(pr_res.data["status"], "Pending HOD Approval")

        # PR PDF works
        pdf_res = self.client.get(f"/api/procurement/prs/{pr_id}/pdf/")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b"%PDF"))

        # Stage 2: HOD from Finance MUST get 403 on IT PR
        self.client.force_authenticate(user=self.hod_fin)
        self.assertEqual(
            self.client.post(f"/api/procurement/prs/{pr_id}/hod-decision/", {"decision": "approve"}, format="json").status_code,
            403,
        )

        # IT HOD approves -> Stage 3
        self.client.force_authenticate(user=self.hod_it)
        res = self.client.post(f"/api/procurement/prs/{pr_id}/hod-decision/", {"decision": "approve", "remarks": "Approved"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["current_stage"], 3)
        self.assertEqual(res.data["status"], "HOD Approved")

        # Stage 4: Proc Head assigns officer1
        self.client.force_authenticate(user=self.proc_head)
        res = self.client.post(
            f"/api/procurement/prs/{pr_id}/assign-officer/",
            {"officer_id": self.officer1.id, "priority": "Urgent", "instructions": "Source 2 quotes"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["current_stage"], 4)

        # Isolation check: officer2 MUST get 403 on unassigned PR
        self.client.force_authenticate(user=self.officer2)
        self.assertEqual(self.client.get(f"/api/procurement/prs/{pr_id}/").status_code, 403)

        # Stage 5: officer1 creates RFQ with past deadline -> blocked until proc_head approves late submission
        self.client.force_authenticate(user=self.officer1)
        past_deadline = (timezone.now() - timedelta(hours=2)).isoformat()
        rfq_res = self.client.post(
            "/api/procurement/rfqs/",
            {
                "purchase_requisition": pr_id,
                "title": "RFQ Servers",
                "submission_deadline": past_deadline,
                "vendor_ids": [self.v1.id, self.v2.id],
            },
            format="json",
        )
        self.assertEqual(rfq_res.status_code, 201)
        rfq_id = rfq_res.data["id"]

        # RFQ PDF works
        self.assertTrue(self.client.get(f"/api/procurement/rfqs/{rfq_id}/pdf/").content.startswith(b"%PDF"))

        # Upload past deadline -> blocked (403)
        q_blocked = self.client.post(
            "/api/procurement/quotations/",
            {"rfq": rfq_id, "vendor": self.v1.id, "gross_amount": "290000.00", "gst_amount": "52200.00"},
            format="json",
        )
        self.assertEqual(q_blocked.status_code, 403)

        # Proc Head permits late submission
        self.client.force_authenticate(user=self.proc_head)
        self.assertEqual(
            self.client.post(f"/api/procurement/rfqs/{rfq_id}/allow-late/", {"reason": "Vendor requested 1-day extension"}, format="json").status_code,
            200,
        )

        # officer1 uploads 2 quotes & advances to Stage 6
        self.client.force_authenticate(user=self.officer1)
        q1 = self.client.post(
            "/api/procurement/quotations/",
            {"rfq": rfq_id, "vendor": self.v1.id, "gross_amount": "280000.00", "gst_amount": "50400.00", "freight_charges": "2000.00"},
            format="json",
        ).data
        q2 = self.client.post(
            "/api/procurement/quotations/",
            {"rfq": rfq_id, "vendor": self.v2.id, "gross_amount": "300000.00", "gst_amount": "54000.00"},
            format="json",
        ).data
        self.assertTrue(q1["is_late_submission"])
        self.assertEqual(self.client.post(f"/api/procurement/prs/{pr_id}/advance-to-tech-eval/").status_code, 200)

        # Stage 6: Requester evaluates 7 criteria on both quotes -> auto-moves to Stage 7
        self.client.force_authenticate(user=self.req_it)
        tech_payload = {
            "spec_compliance_status": "Pass", "spec_compliance_remarks": "OK",
            "quality_standards_status": "Pass", "quality_standards_remarks": "ISO certified",
            "delivery_feasibility_status": "Pass", "delivery_feasibility_remarks": "7 days",
            "warranty_support_status": "Pass", "warranty_support_remarks": "3 yrs onsite",
            "vendor_capability_status": "Pass", "vendor_capability_remarks": "Verified",
            "compatibility_status": "Pass", "compatibility_remarks": "Rack compatible",
            "safety_regulatory_status": "Pass", "safety_regulatory_remarks": "BIS compliant",
            "overall_status": "Technically Accepted",
            "overall_remarks": "Passed all 7 criteria",
        }
        self.assertEqual(self.client.post(f"/api/procurement/quotations/{q1['id']}/technical-evaluate/", tech_payload, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/procurement/quotations/{q2['id']}/technical-evaluate/", tech_payload, format="json").status_code, 200)

        pr_state = self.client.get(f"/api/procurement/prs/{pr_id}/").data
        self.assertEqual(pr_state["current_stage"], 7)

        # Stage 7: Accountant performs Commercial Evaluation with audited correction
        self.client.force_authenticate(user=self.accountant)
        ce1 = self.client.post(
            f"/api/procurement/quotations/{q1['id']}/commercial-evaluate/",
            {"freight_charges": "3000.00", "correction_reason": "Freight updated per revised docket", "commercial_remarks": "Verified"},
            format="json",
        )
        self.assertEqual(ce1.status_code, 200)
        self.assertEqual(ce1.data["commercial_status"], "Corrected")
        self.assertEqual(len(ce1.data["corrections"]), 1)
        self.assertEqual(ce1.data["total_landed_cost"], "333400.00")

        ce2 = self.client.post(
            f"/api/procurement/quotations/{q2['id']}/commercial-evaluate/",
            {"commercial_remarks": "Verified"},
            format="json",
        )
        self.assertEqual(ce2.status_code, 200)
        self.assertEqual(self.client.post(f"/api/procurement/prs/{pr_id}/advance-to-cs/").status_code, 200)

        # Stage 8: officer1 submits Comparative Statement (v1 is L1, officer recommends v1 with justification)
        self.client.force_authenticate(user=self.officer1)
        cs_res = self.client.post(
            f"/api/procurement/prs/{pr_id}/comparative-statement/",
            {"recommended_quotation_id": q1["id"], "selection_justification": "Lowest landed cost and fastest delivery"},
            format="json",
        )
        self.assertEqual(cs_res.status_code, 201)
        cs_id = cs_res.data["id"]
        self.assertEqual(cs_res.data["lowest_landed_vendor"], self.v1.id)
        self.assertTrue(self.client.get(f"/api/procurement/comparative-statements/{cs_id}/pdf/").content.startswith(b"%PDF"))

        # Stage 9: Proc Head approves CS -> Stage 10
        self.client.force_authenticate(user=self.proc_head)
        self.assertEqual(
            self.client.post(f"/api/procurement/comparative-statements/{cs_id}/proc-head-decision/", {"decision": "approve", "remarks": "Approved CS"}, format="json").status_code,
            200,
        )

        # Stage 11 MUST be blocked before Stage 10 Final HOD Approval
        self.client.force_authenticate(user=self.officer1)
        self.assertEqual(self.client.post(f"/api/procurement/prs/{pr_id}/create-po/", {}, format="json").status_code, 403)

        # Stage 10: IT HOD gives Final Vendor Approval -> unlocks PO
        self.client.force_authenticate(user=self.hod_it)
        self.assertEqual(
            self.client.post(f"/api/procurement/prs/{pr_id}/final-hod-decision/", {"decision": "approve", "remarks": "Final HOD Signoff"}, format="json").status_code,
            200,
        )

        # Stage 11: officer1 creates PO
        self.client.force_authenticate(user=self.officer1)
        po_res = self.client.post(f"/api/procurement/prs/{pr_id}/create-po/", {}, format="json")
        self.assertEqual(po_res.status_code, 201)
        po_id = po_res.data["id"]
        po_item_id = po_res.data["items"][0]["id"]
        self.assertTrue(self.client.get(f"/api/procurement/pos/{po_id}/pdf/").content.startswith(b"%PDF"))

        # Stage 12: Store User records & confirms GRN -> atomically increments StockItem (2 -> 5) + logs IN_GR + prevents duplicate update
        self.client.force_authenticate(user=self.store_user)
        grn_res = self.client.post(
            f"/api/procurement/pos/{po_id}/grn/",
            {
                "delivery_status": "Full",
                "confirm_immediately": True,
                "items": [{"po_item_id": po_item_id, "received_qty": "3", "accepted_qty": "3", "rejected_qty": "0", "damaged_qty": "0"}],
            },
            format="json",
        )
        self.assertEqual(grn_res.status_code, 200)
        grn_id = grn_res.data["id"]
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.current_stock, Decimal("5.00"))
        self.assertEqual(StockTransaction.objects.filter(transaction_type="IN_GR", reference_id=grn_id).count(), 1)
        # Duplicate confirmation blocked
        self.assertEqual(self.client.post(f"/api/procurement/grns/{grn_id}/confirm/").status_code, 400)

        # Stage 13: Accountant submits invoice with variance -> triggers Exception / On Hold, then resolves within INR 2 tolerance
        self.client.force_authenticate(user=self.accountant)
        bad_inv = self.client.post(
            f"/api/procurement/pos/{po_id}/invoices/",
            {
                "invoice_number": "INV-ALPHA-77",
                "net_basic_price": "280500.00",
                "gst_amount": "50400.00",
                "other_charges": "3000.00",
                "grand_total": "333900.00",
            },
            format="json",
        )
        self.assertEqual(bad_inv.status_code, 201)
        self.assertEqual(bad_inv.data["match_status"], "Exception / On Hold")

        resolved = self.client.post(
            f"/api/procurement/invoices/{bad_inv.data['id']}/resolve-exception/",
            {
                "net_basic_price": "280000.00",
                "gst_amount": "50400.00",
                "other_charges": "3000.00",
                "grand_total": "333400.00",
                "resolution_action": "Invoice Revised",
                "investigation_notes": "Vendor issued revised invoice matching PO",
            },
            format="json",
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.data["match_status"], "Matched")

        # Stage 14: Mark Process Complete
        comp = self.client.post(f"/api/procurement/prs/{pr_id}/complete/")
        self.assertEqual(comp.status_code, 200)
        self.assertEqual(comp.data["current_stage"], 14)
        self.assertEqual(comp.data["status"], "Process Complete")

    def test_branches_spa_assets_and_user_management(self):
        # Verify SPA assets served cleanly by Django
        for path, ctype in [
            ("/", "text/html"),
            ("/style.css", "text/css"),
            ("/app.js", "application/javascript"),
            ("/procurement.js", "application/javascript"),
        ]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(ctype, resp["Content-Type"])
        self.assertNotContains(self.client.get("/"), "Enterprise@123")
        self.assertNotContains(self.client.get("/"), "demo-role-btn")

        # Draft PR is hidden from Procurement Head (403)
        self.client.force_authenticate(user=self.req_it)
        draft_res = self.client.post(
            "/api/procurement/prs/",
            {
                "title": "Lab Oscilloscopes",
                "department": "IT",
                "line_items": [{"item_name": "Oscilloscope", "quantity": "2", "estimated_unit_price": "25000.00"}],
                "submit": True,
            },
            format="json",
        )
        pr_id = draft_res.data["id"]

        self.client.force_authenticate(user=self.proc_head)
        self.assertEqual(self.client.get(f"/api/procurement/prs/{pr_id}/").status_code, 403)

        # Stage 2 Clarification returns to Stage 1
        self.client.force_authenticate(user=self.hod_it)
        clar_res = self.client.post(
            f"/api/procurement/prs/{pr_id}/hod-decision/",
            {"decision": "clarify", "remarks": "Specify bandwidth"},
            format="json",
        )
        self.assertEqual(clar_res.status_code, 200)
        self.assertEqual(clar_res.data["current_stage"], 1)
        self.assertEqual(clar_res.data["status"], "Clarification Requested")

        # Admin user management endpoint
        self.client.force_authenticate(user=self.admin)
        u_res = self.client.post(
            "/api/procurement/users/",
            {"username": "new_store", "email": "ns@echo.in", "role": "STORE_USER", "department": "Warehouse", "password": "Password@123"},
            format="json",
        )
        self.assertEqual(u_res.status_code, 201)
        self.assertEqual(u_res.data["role"], "STORE_USER")

    def _create_invoice_match_fixture(self):
        pr = PurchaseRequisition.objects.create(
            title="Rack Server",
            department="IT",
            requester=self.req_it,
        )
        po = ProcurementPurchaseOrder.objects.create(
            purchase_requisition=pr,
            vendor=self.v1,
            net_basic_price=Decimal("100.00"),
            gst_amount=Decimal("18.00"),
            grand_total=Decimal("118.00"),
        )
        po_item = ProcurementPOItem.objects.create(
            purchase_order=po,
            item_name="Rack Server",
            quantity=Decimal("10.00"),
            unit_price=Decimal("10.00"),
        )
        grn = ProcurementGRN.objects.create(
            purchase_order=po,
            purchase_requisition=pr,
            delivery_status="Partial",
            is_confirmed=True,
        )
        ProcurementGRNItem.objects.create(
            grn=grn,
            po_item=po_item,
            item_name="Rack Server",
            ordered_qty=Decimal("10.00"),
            received_qty=Decimal("4.00"),
            accepted_qty=Decimal("4.00"),
        )
        invoice = ProcurementSupplierInvoice.objects.create(
            invoice_number=f"INV-{po.id}",
            purchase_order=po,
            purchase_requisition=pr,
            vendor=self.v1,
            net_basic_price=Decimal("100.00"),
            gst_amount=Decimal("18.00"),
            grand_total=Decimal("118.00"),
        )
        return po_item, invoice

    def test_three_way_match_aggregates_duplicate_invoice_lines_against_grn(self):
        po_item, invoice = self._create_invoice_match_fixture()
        for _ in range(2):
            ProcurementInvoiceItem.objects.create(
                invoice=invoice,
                po_item=po_item,
                item_name="Rack Server",
                quantity=Decimal("3.00"),
                unit_price=Decimal("10.00"),
            )

        result = run_three_way_match(invoice)

        self.assertFalse(result["checks"]["quantity_match"]["passed"])
        self.assertIn("invoiced quantity (6.00)", result["checks"]["quantity_match"]["issues"][0])
        self.assertEqual(result["status"], "Exception / On Hold")

    def test_three_way_match_requires_invoice_lines_for_partial_receipts(self):
        _, invoice = self._create_invoice_match_fixture()

        result = run_three_way_match(invoice)

        self.assertFalse(result["checks"]["quantity_match"]["passed"])
        self.assertFalse(result["checks"]["line_items_match"]["passed"])
        self.assertEqual(result["status"], "Exception / On Hold")

    def test_procurement_file_download_obeys_pr_visibility_and_admin_lite_block(self):
        _, invoice = self._create_invoice_match_fixture()
        invoice.invoice_pdf = "procurement_invoices/private.pdf"
        invoice.save(update_fields=["invoice_pdf"])
        other_requester = User.objects.create_user("other_requester", password="pw")
        UserProfile.objects.create(
            user=other_requester,
            role=UserProfile.ROLE_REQUESTER,
            department="Finance",
        )
        admin_lite = User.objects.create_user("admin_lite_u", password="pw")
        UserProfile.objects.create(user=admin_lite, role=UserProfile.ROLE_ADMIN_LITE)
        url = f"/api/private-media/{invoice.invoice_pdf.name}"

        self.client.force_authenticate(user=other_requester)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_authenticate(user=admin_lite)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_authenticate(user=self.req_it)
        with patch("core.views.default_storage.open", return_value=io.BytesIO(b"private quotation")):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"private quotation")
