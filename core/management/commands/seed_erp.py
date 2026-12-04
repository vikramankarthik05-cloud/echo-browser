from datetime import timedelta
from decimal import Decimal
import os
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models import (
    DirectPurchaseOrder,
    DirectPurchaseOrderItem,
    Employee,
    GoodsReceipt,
    GoodsReceiptItem,
    SupplierInvoice,
    UserProfile,
    VendorPayment,
)
from procurement.models import (
    PRLineItem,
    PurchaseRequisition,
    RFQ,
    RFQVendor,
    StockItem,
    Vendor,
    VendorQuotation,
)
from procurement.utils import log_audit, log_workflow


class Command(BaseCommand):
    help = "Seed realistic Enterprise ERP & 14-Stage Procurement demo data"

    def handle(self, *args, **options):
        seed_password = os.environ.get("ECHO_SEED_PASSWORD", "")
        if not seed_password:
            raise CommandError("Set ECHO_SEED_PASSWORD before creating demo accounts.")

        employees_data = [
            ("EMP-001", "Arjun Mehta", "arjun.mehta@echo.in", "IT", "System Administrator"),
            ("EMP-002", "Priya Nair", "priya.nair@echo.in", "Operations", "Operations Coordinator"),
            ("EMP-003", "Rohan Deshmukh", "rohan.d@echo.in", "IT", "Senior Infrastructure Engineer"),
            ("EMP-004", "Kavita Iyer", "kavita.iyer@echo.in", "IT", "Head of IT"),
            ("EMP-005", "Vikram Malhotra", "vikram.m@echo.in", "Procurement", "Head of Procurement"),
            ("EMP-006", "Sneha Kulkarni", "sneha.k@echo.in", "Procurement", "Procurement Officer"),
            ("EMP-007", "Ananya Sharma", "ananya.s@echo.in", "Finance", "Senior Chartered Accountant"),
            ("EMP-008", "Rajesh Verma", "rajesh.v@echo.in", "Warehouse", "Central Store Manager"),
        ]
        emp_map = {}
        for emp_id, name, email, dept, desig in employees_data:
            emp, _ = Employee.objects.get_or_create(
                emp_id=emp_id,
                defaults={"name": name, "email": email, "department": dept, "designation": desig},
            )
            emp_map[emp_id] = emp

        users_spec = [
            ("admin", UserProfile.ROLE_ADMIN, "IT", "EMP-001", True),
            ("admin_lite", UserProfile.ROLE_ADMIN_LITE, "Operations", "EMP-002", False),
            ("requester_it", UserProfile.ROLE_REQUESTER, "IT", "EMP-003", False),
            ("hod_it", UserProfile.ROLE_HOD, "IT", "EMP-004", False),
            ("proc_head", UserProfile.ROLE_PROCUREMENT_HEAD, "Procurement", "EMP-005", False),
            ("proc_officer1", UserProfile.ROLE_PROCUREMENT_OFFICER, "Procurement", "EMP-006", False),
            ("proc_officer2", UserProfile.ROLE_PROCUREMENT_OFFICER, "Procurement", None, False),
            ("accountant", UserProfile.ROLE_ACCOUNTANT, "Finance", "EMP-007", False),
            ("store_user", UserProfile.ROLE_STORE_USER, "Warehouse", "EMP-008", False),
            ("hod_fin", UserProfile.ROLE_HOD, "Finance", None, False),
        ]
        user_map = {}
        for username, role, dept, emp_id, is_super in users_spec:
            u, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@echo.in", "is_superuser": is_super, "is_staff": is_super},
            )
            if created:
                u.set_password(seed_password)
                u.save()
            emp = emp_map.get(emp_id) if emp_id else None
            UserProfile.objects.update_or_create(
                user=u,
                defaults={"role": role, "department": dept, "employee": emp},
            )
            user_map[username] = u

        # Direct Purchase seed
        if not DirectPurchaseOrder.objects.exists():
            dpo = DirectPurchaseOrder.objects.create(
                po_number="DPO-2026-0001",
                vendor_name="Apex Office Solutions Pvt Ltd",
                vendor_gstin="27AABCA1234F1Z5",
                department="Operations",
                tax_percent=Decimal("18.00"),
                discount_type="fixed",
                discount_value=Decimal("5000.00"),
                status="Received",
                created_by=user_map["admin_lite"],
            )
            pi1 = DirectPurchaseOrderItem.objects.create(
                purchase_order=dpo,
                item_name="Ergonomic Workstation Chairs",
                unit="Nos",
                quantity=Decimal("20.00"),
                unit_price=Decimal("6500.00"),
            )
            dpo.recalculate_totals()

            grn = GoodsReceipt.objects.create(
                grn_number="DGRN-2026-0001",
                purchase_order=dpo,
                challan_number="CHN-9821",
                received_by=user_map["admin_lite"],
                status="Verified",
            )
            GoodsReceiptItem.objects.create(
                grn=grn,
                po_item=pi1,
                item_name=pi1.item_name,
                ordered_qty=Decimal("20.00"),
                received_qty=Decimal("20.00"),
                accepted_qty=Decimal("20.00"),
                rejected_qty=Decimal("0.00"),
            )
            inv = SupplierInvoice.objects.create(
                invoice_number="INV-APEX-2026-44",
                purchase_order=dpo,
                vendor_name=dpo.vendor_name,
                vendor_gstin=dpo.vendor_gstin,
                subtotal=dpo.subtotal - dpo.discount_amount,
                tax_amount=dpo.tax_amount,
                grand_total=dpo.grand_total,
                match_status="Matched",
                created_by=user_map["admin_lite"],
            )
            VendorPayment.objects.create(
                supplier_invoice=inv,
                payment_mode="HALF",
                payment_method="NEFT/RTGS",
                amount_paid=(inv.grand_total * Decimal("0.50")).quantize(Decimal("0.01")),
                remarks="Initial 50% advance settlement",
                recorded_by=user_map["accountant"],
            )

        # Procurement Vendors & Stock
        vendors_data = [
            ("VND-0001", "Bharat Precision Systems Ltd", "sales@bharatprecision.in", "27AABCB2211C1Z9", "IT Hardware"),
            ("VND-0002", "Vanguard Cloud & Infra Pvt Ltd", "rfq@vanguardinfra.in", "29AAACV4411K1Z2", "IT Hardware"),
            ("VND-0003", "Deccan Industrial Supplies", "quotes@deccanind.in", "36AAACD7722M1Z8", "Electrical & Infra"),
            ("VND-0004", "Metro Enterprise Distributors", "orders@metrodist.in", "07AAACM9911Q1Z1", "General Supplies"),
        ]
        vendors = []
        for code, name, email, gstin, cat in vendors_data:
            v, _ = Vendor.objects.get_or_create(
                vendor_code=code,
                defaults={"name": name, "email": email, "gstin": gstin, "category": cat},
            )
            vendors.append(v)

        stock_data = [
            ("STK-1001", "Enterprise L3 Managed Switch (48-Port)", "IT Networking", "Nos", Decimal("4.00"), Decimal("10.00"), Decimal("48000.00")),
            ("STK-1002", "CAT6A Shielded Patch Panel (24-Port)", "IT Networking", "Nos", Decimal("18.00"), Decimal("10.00"), Decimal("4200.00")),
            ("STK-1003", "Online UPS 10KVA Rack Mount", "Power Backup", "Nos", Decimal("2.00"), Decimal("5.00"), Decimal("95000.00")),
        ]
        stock_items = []
        for code, name, cat, unit, qty, reorder, cost in stock_data:
            s, _ = StockItem.objects.get_or_create(
                item_code=code,
                defaults={"item_name": name, "category": cat, "unit": unit, "current_stock": qty, "reorder_level": reorder, "unit_cost": cost},
            )
            stock_items.append(s)

        if not PurchaseRequisition.objects.exists():
            # PR 1: Stage 3 HOD Approved (in Procurement Team Queue)
            pr1 = PurchaseRequisition.objects.create(
                pr_number="PR-2026-0001",
                title="Core Data Center Network Switch Upgrade",
                department="IT",
                requester=user_map["requester_it"],
                priority="High",
                required_by_date=timezone.localdate() + timedelta(days=20),
                justification="Replace aging core switches for campus redundancy.",
                budget_code="IT-CAPEX-2026",
                current_stage=3,
                status=PurchaseRequisition.STATUS_HOD_APPROVED,
                hod_approved_by=user_map["hod_it"],
                hod_approved_at=timezone.now(),
                hod_remarks="Approved within Q4 IT infrastructure budget.",
            )
            PRLineItem.objects.create(
                purchase_requisition=pr1,
                stock_item=stock_items[0],
                item_code="STK-1001",
                item_name="Enterprise L3 Managed Switch (48-Port)",
                unit="Nos",
                quantity=Decimal("5.00"),
                estimated_unit_price=Decimal("48000.00"),
            )
            PRLineItem.objects.create(
                purchase_requisition=pr1,
                stock_item=stock_items[1],
                item_code="STK-1002",
                item_name="CAT6A Shielded Patch Panel (24-Port)",
                unit="Nos",
                quantity=Decimal("10.00"),
                estimated_unit_price=Decimal("4200.00"),
            )
            pr1.recalculate_estimated_total()
            log_workflow(pr=pr1, from_stage=1, to_stage=2, from_status="Draft", to_status="Pending HOD Approval", action="Submitted PR to HOD", actor=user_map["requester_it"])
            log_workflow(pr=pr1, from_stage=2, to_stage=3, from_status="Pending HOD Approval", to_status="HOD Approved", action="HOD Approved PR", actor=user_map["hod_it"], remarks="Approved within Q4 IT infrastructure budget.")
            log_audit(pr=pr1, actor=user_map["hod_it"], action="HOD Approved PR", stage=3, entity_type="PurchaseRequisition", entity_id=pr1.id)

            # PR 2: Stage 5 RFQ Dispatched with 2 quotations ready
            pr2 = PurchaseRequisition.objects.create(
                pr_number="PR-2026-0002",
                title="Server Room 10KVA UPS Expansion",
                department="IT",
                requester=user_map["requester_it"],
                assigned_officer=user_map["proc_officer1"],
                priority="Urgent",
                required_by_date=timezone.localdate() + timedelta(days=12),
                justification="Provide N+1 power backup for rack B.",
                budget_code="IT-CAPEX-2026",
                current_stage=5,
                status=PurchaseRequisition.STATUS_RFQ_DISPATCHED,
                hod_approved_by=user_map["hod_it"],
                hod_approved_at=timezone.now(),
            )
            PRLineItem.objects.create(
                purchase_requisition=pr2,
                stock_item=stock_items[2],
                item_code="STK-1003",
                item_name="Online UPS 10KVA Rack Mount",
                unit="Nos",
                quantity=Decimal("2.00"),
                estimated_unit_price=Decimal("95000.00"),
            )
            pr2.recalculate_estimated_total()
            rfq = RFQ.objects.create(
                rfq_number="RFQ-2026-0001",
                purchase_requisition=pr2,
                title="RFQ for Server Room 10KVA UPS Expansion",
                submission_deadline=timezone.now() + timedelta(days=5),
                created_by=user_map["proc_officer1"],
            )
            RFQVendor.objects.create(rfq=rfq, vendor=vendors[0], response_status="Quoted")
            RFQVendor.objects.create(rfq=rfq, vendor=vendors[1], response_status="Quoted")

            VendorQuotation.objects.create(
                quotation_number="QTN-BHARAT-101",
                rfq=rfq,
                purchase_requisition=pr2,
                vendor=vendors[0],
                gross_amount=Decimal("185000.00"),
                discount_amount=Decimal("5000.00"),
                gst_amount=Decimal("32400.00"),
                freight_charges=Decimal("2500.00"),
                installation_charges=Decimal("4000.00"),
                uploaded_by=user_map["proc_officer1"],
            )
            VendorQuotation.objects.create(
                quotation_number="QTN-VANG-202",
                rfq=rfq,
                purchase_requisition=pr2,
                vendor=vendors[1],
                gross_amount=Decimal("192000.00"),
                discount_amount=Decimal("2000.00"),
                gst_amount=Decimal("34200.00"),
                freight_charges=Decimal("0.00"),
                installation_charges=Decimal("3000.00"),
                uploaded_by=user_map["proc_officer1"],
            )

        self.stdout.write(self.style.SUCCESS("Seeded Enterprise ERP & 14-Stage Procurement demo data successfully."))
