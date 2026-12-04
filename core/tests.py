import io
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase
from psycopg import OperationalError as PostgresOperationalError
from pymysql.err import OperationalError as MySQLOperationalError
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient
from unittest.mock import patch

from erp_project import settings as erp_settings
from core.models import DirectPurchaseOrder, DirectPurchaseOrderItem, Employee, SupplierInvoice, UserProfile


class CoreERPTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user("admin_u", password="pw", is_superuser=True)
        UserProfile.objects.create(user=self.admin, role=UserProfile.ROLE_ADMIN, department="IT")

        self.admin_lite = User.objects.create_user("lite_u", password="pw")
        UserProfile.objects.create(user=self.admin_lite, role=UserProfile.ROLE_ADMIN_LITE, department="Operations")

    def test_auth_login_and_admin_lite_isolation(self):
        res = self.client.post("/api/auth/login/", {"username": "lite_u", "password": "pw"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["user"]["role"], "ADMIN_LITE")

        # ADMIN_LITE can access Employee Master, Purchase Orders, Accounting
        self.assertEqual(self.client.get("/api/employees/").status_code, 200)
        self.assertEqual(self.client.get("/api/purchase-orders/").status_code, 200)
        self.assertEqual(self.client.get("/api/accounting/ledger/").status_code, 200)

        # ADMIN_LITE MUST get 403 Forbidden on ALL /api/procurement/* endpoints
        for endpoint in [
            "/api/procurement/prs/",
            "/api/procurement/dashboard/",
            "/api/procurement/vendors/",
            "/api/procurement/stock/",
            "/api/procurement/users/",
            "/api/procurement/notifications/",
            "/api/procurement/audit-logs/",
            "/api/procurement/reports/",
        ]:
            r = self.client.get(endpoint)
            self.assertEqual(r.status_code, 403, f"Expected 403 for ADMIN_LITE on {endpoint}, got {r.status_code}")

    def test_employee_crud_and_filter(self):
        self.client.force_authenticate(user=self.admin_lite)
        res = self.client.post(
            "/api/employees/",
            {
                "emp_id": "EMP-101",
                "name": "Meera Nair",
                "email": "meera@echo.in",
                "department": "Finance",
                "designation": "Controller",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Employee.objects.count(), 1)
        search_res = self.client.get("/api/employees/?search=Meera&department=Finance")
        self.assertEqual(len(search_res.data), 1)

    def test_user_management_requires_a_valid_explicit_password(self):
        self.client.force_authenticate(user=self.admin)
        payload = {
            "username": "new_store",
            "email": "new_store@echo.in",
            "role": "STORE_USER",
            "department": "Warehouse",
        }

        missing_password = self.client.post("/api/procurement/users/", payload, format="json")
        self.assertEqual(missing_password.status_code, 400)
        self.assertFalse(User.objects.filter(username="new_store").exists())

        weak_password = self.client.post(
            "/api/procurement/users/",
            {**payload, "password": "short"},
            format="json",
        )
        self.assertEqual(weak_password.status_code, 400)
        self.assertFalse(User.objects.filter(username="new_store").exists())

        created = self.client.post(
            "/api/procurement/users/",
            {**payload, "password": "Complex!Unrelated987"},
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        self.assertTrue(User.objects.get(username="new_store").check_password("Complex!Unrelated987"))

    def test_demo_seed_requires_explicit_password_before_writing_data(self):
        with patch.dict("os.environ", {"ECHO_SEED_PASSWORD": ""}):
            with self.assertRaises(CommandError):
                call_command("seed_erp")
        self.assertEqual(Employee.objects.count(), 0)

    def test_direct_purchase_invoice_parse_and_accounting_payments(self):
        self.client.force_authenticate(user=self.admin_lite)
        po_res = self.client.post(
            "/api/purchase-orders/",
            {
                "vendor_name": "Nova Tech Systems",
                "vendor_gstin": "27AAACN1234F1Z2",
                "department": "IT",
                "tax_percent": "18.00",
                "discount_type": "percent",
                "discount_value": "10.00",
                "items": [
                    {"item_name": "Workstation", "quantity": "2", "unit_price": "50000.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(po_res.status_code, 201)
        # 100000 - 10% (10000) = 90000 + 18% GST (16200) = 106200.00
        self.assertEqual(po_res.data["grand_total"], "106200.00")
        po_id = po_res.data["id"]
        po_num = po_res.data["po_number"]

        # Create GRN
        po_item_id = po_res.data["items"][0]["id"]
        grn_res = self.client.post(
            "/api/goods-receipts/",
            {
                "purchase_order": po_id,
                "challan_number": "CH-55",
                "items": [
                    {"po_item": po_item_id, "item_name": "Workstation", "ordered_qty": "2", "received_qty": "2", "accepted_qty": "2", "rejected_qty": "0"},
                ],
            },
            format="json",
        )
        self.assertEqual(grn_res.status_code, 201)

        # Build a PDF invoice and test /api/supplier-invoices/parse-invoice/
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(72, 760, "Vendor: Nova Tech Systems")
        c.drawString(72, 740, "Invoice Number: INV-NOVA-99")
        c.drawString(72, 720, f"PO Number: {po_num}")
        c.drawString(72, 700, "GSTIN: 27AAACN1234F1Z2")
        c.drawString(72, 680, "SubTotal: 90,000.00")
        c.drawString(72, 660, "Total GST: 16,200.00")
        c.drawString(72, 640, "Grand Total: 1,06,200.00")
        c.save()
        pdf_file = SimpleUploadedFile("invoice.pdf", buf.getvalue(), content_type="application/pdf")

        parse_res = self.client.post("/api/supplier-invoices/parse-invoice/", {"file": pdf_file}, format="multipart")
        self.assertEqual(parse_res.status_code, 200)
        self.assertEqual(parse_res.data["extracted"]["invoice_number"], "INV-NOVA-99")
        self.assertEqual(parse_res.data["matched_po"]["po_number"], po_num)

        # Save Supplier Invoice & test Half + Custom payments in Accounting
        inv_res = self.client.post(
            "/api/supplier-invoices/",
            {
                "invoice_number": "INV-NOVA-99",
                "purchase_order": po_id,
                "vendor_name": "Nova Tech Systems",
                "subtotal": "90000.00",
                "tax_amount": "16200.00",
                "grand_total": "106200.00",
            },
            format="json",
        )
        self.assertEqual(inv_res.status_code, 201)
        inv_id = inv_res.data["id"]

        p1 = self.client.post("/api/payments/", {"supplier_invoice": inv_id, "payment_mode": "HALF"}, format="json")
        self.assertEqual(p1.status_code, 201)
        self.assertEqual(p1.data["amount_paid"], "53100.00")

        p2 = self.client.post("/api/payments/", {"supplier_invoice": inv_id, "payment_mode": "CUSTOM", "amount_paid": "53100.00"}, format="json")
        self.assertEqual(p2.status_code, 201)

        ledger = self.client.get("/api/accounting/ledger/")
        self.assertEqual(ledger.status_code, 200)
        self.assertEqual(ledger.data["ledger"][0]["settlement_status"], "Settled")
        self.assertEqual(ledger.data["ledger"][0]["reconciliation_status"], "3-Way Matched")

    def test_direct_invoice_download_requires_an_authorized_role(self):
        order = DirectPurchaseOrder.objects.create(vendor_name="Nova Tech Systems")
        invoice = SupplierInvoice.objects.create(
            invoice_number="INV-PRIVATE-1",
            purchase_order=order,
            vendor_name=order.vendor_name,
            invoice_pdf="direct_invoices/private.pdf",
        )
        store_user = User.objects.create_user("store_u", password="pw")
        UserProfile.objects.create(user=store_user, role=UserProfile.ROLE_STORE_USER)
        url = f"/api/private-media/{invoice.invoice_pdf.name}"

        self.client.force_authenticate(user=store_user)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_authenticate(user=self.admin_lite)
        with patch("core.views.default_storage.open", return_value=io.BytesIO(b"private invoice")):
            response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"private invoice")

    def test_vercel_blob_storage_missing_blob_raises_file_not_found(self):
        from vercel.blob import sync as blob
        from core.storage import VercelBlobStorage

        storage = VercelBlobStorage()
        with patch("core.storage.blob.get_blob", side_effect=blob.BlobNotFoundError("missing")):
            with self.assertRaises(FileNotFoundError):
                storage.open("direct_invoices/missing.pdf", "rb")


class HealthCheckTests(TestCase):
    def test_health_check_responds_when_database_is_available(self):
        response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")


class DatabaseResolutionTests(TestCase):
    @patch.dict("os.environ", {"DATABASE_URL": "postgres://erp:secret@db.example/enterprise"}, clear=True)
    def test_database_url_takes_precedence_and_uses_postgresql(self):
        config = erp_settings.resolve_database_config()

        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["NAME"], "enterprise")

    @patch.dict("os.environ", {"DATABASE_URL": "sqlite:///not-postgresql.sqlite3"}, clear=True)
    def test_database_url_rejects_non_postgresql_engines(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DATABASE_URL must use a PostgreSQL"):
            erp_settings.resolve_database_config()

    @patch.object(erp_settings, "IS_VERCEL", True)
    @patch.dict("os.environ", {}, clear=True)
    def test_vercel_requires_a_persistent_postgresql_database(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "persistent PostgreSQL database"):
            erp_settings.resolve_database_config()

    @patch.object(erp_settings, "IS_VERCEL", True)
    @patch.dict("os.environ", {"FORCE_SQLITE": "1"}, clear=True)
    def test_vercel_rejects_sqlite_override(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "FORCE_SQLITE is not supported on Vercel"):
            erp_settings.resolve_database_config()

    @patch.dict("os.environ", {"MYSQL_DATABASE": "enterprise"}, clear=True)
    @patch.object(erp_settings, "_port_open", return_value=True)
    @patch("pymysql.connect", side_effect=MySQLOperationalError(1045, "access denied"))
    def test_invalid_local_mysql_credentials_do_not_silently_fall_back(self, _connect, _port_open):
        with self.assertRaisesMessage(ImproperlyConfigured, "configured local MySQL"):
            erp_settings.resolve_database_config()

    @patch.dict("os.environ", {"POSTGRES_DB": "enterprise"}, clear=True)
    @patch.object(erp_settings, "_port_open", return_value=True)
    @patch("psycopg.connect", side_effect=PostgresOperationalError("access denied"))
    def test_invalid_local_postgresql_credentials_do_not_silently_fall_back(self, _connect, _port_open):
        with self.assertRaisesMessage(ImproperlyConfigured, "configured local PostgreSQL"):
            erp_settings.resolve_database_config()

    @patch.dict("os.environ", {"MYSQL_DATABASE": "enterprise", "POSTGRES_DB": "enterprise"}, clear=True)
    @patch.object(erp_settings, "_port_open", return_value=False)
    def test_unavailable_local_databases_fall_back_to_sqlite(self, _port_open):
        config = erp_settings.resolve_database_config()

        self.assertEqual(config["ENGINE"], "django.db.backends.sqlite3")
