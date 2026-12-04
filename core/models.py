from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class Employee(models.Model):
    emp_id = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=100)
    designation = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["emp_id"]

    def __str__(self):
        return f"{self.emp_id} - {self.name}"


class UserProfile(models.Model):
    ROLE_ADMIN = "ADMIN"
    ROLE_ADMIN_LITE = "ADMIN_LITE"
    ROLE_REQUESTER = "REQUESTER"
    ROLE_HOD = "HOD"
    ROLE_PROCUREMENT_HEAD = "PROCUREMENT_HEAD"
    ROLE_PROCUREMENT_OFFICER = "PROCUREMENT_OFFICER"
    ROLE_ACCOUNTANT = "ACCOUNTANT"
    ROLE_STORE_USER = "STORE_USER"

    ROLE_CHOICES = [
        (ROLE_ADMIN, "Admin"),
        (ROLE_ADMIN_LITE, "Admin Lite"),
        (ROLE_REQUESTER, "Requester"),
        (ROLE_HOD, "Head of Department (HOD)"),
        (ROLE_PROCUREMENT_HEAD, "Procurement Head"),
        (ROLE_PROCUREMENT_OFFICER, "Procurement Officer"),
        (ROLE_ACCOUNTANT, "Accountant"),
        (ROLE_STORE_USER, "Store User"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(max_length=32, choices=ROLE_CHOICES, default=ROLE_REQUESTER)
    department = models.CharField(max_length=100, blank=True, default="")
    employee = models.OneToOneField(
        Employee,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="user_profile",
    )
    phone = models.CharField(max_length=30, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


class DirectPurchaseOrder(models.Model):
    DISCOUNT_FIXED = "fixed"
    DISCOUNT_PERCENT = "percent"
    DISCOUNT_CHOICES = [
        (DISCOUNT_FIXED, "Fixed (INR)"),
        (DISCOUNT_PERCENT, "Percentage (%)"),
    ]

    STATUS_CHOICES = [
        ("Draft", "Draft"),
        ("Issued", "Issued"),
        ("Partially Received", "Partially Received"),
        ("Received", "Received"),
        ("Cancelled", "Cancelled"),
    ]

    po_number = models.CharField(max_length=40, unique=True, blank=True)
    vendor_name = models.CharField(max_length=200)
    vendor_email = models.EmailField(blank=True, default="")
    vendor_gstin = models.CharField(max_length=20, blank=True, default="")
    department = models.CharField(max_length=100, blank=True, default="General")
    order_date = models.DateField(default=timezone.localdate)
    expected_delivery = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    discount_type = models.CharField(max_length=10, choices=DISCOUNT_CHOICES, default=DISCOUNT_FIXED)
    discount_value = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_percent = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("18.00"))
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="Issued")
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="direct_pos_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.po_number:
            year = timezone.localdate().year
            last = DirectPurchaseOrder.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.po_number = f"DPO-{year}-{next_num:04d}"
        super().save(*args, **kwargs)

    def recalculate_totals(self):
        subtotal = sum((item.line_total for item in self.items.all()), Decimal("0.00"))
        if self.discount_type == self.DISCOUNT_PERCENT:
            discount_amt = (subtotal * (self.discount_value or Decimal("0.00"))) / Decimal("100.00")
        else:
            discount_amt = self.discount_value or Decimal("0.00")
        if discount_amt > subtotal:
            discount_amt = subtotal
        taxable = subtotal - discount_amt
        tax_amt = (taxable * (self.tax_percent or Decimal("0.00"))) / Decimal("100.00")
        self.subtotal = subtotal.quantize(Decimal("0.01"))
        self.discount_amount = discount_amt.quantize(Decimal("0.01"))
        self.tax_amount = tax_amt.quantize(Decimal("0.01"))
        self.grand_total = (taxable + tax_amt).quantize(Decimal("0.01"))
        self.save(update_fields=["subtotal", "discount_amount", "tax_amount", "grand_total", "updated_at"])

    def __str__(self):
        return f"{self.po_number} - {self.vendor_name}"


class DirectPurchaseOrderItem(models.Model):
    purchase_order = models.ForeignKey(
        DirectPurchaseOrder,
        on_delete=models.CASCADE,
        related_name="items",
    )
    item_name = models.CharField(max_length=200)
    description = models.CharField(max_length=300, blank=True, default="")
    unit = models.CharField(max_length=30, default="Nos")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.line_total = (Decimal(self.quantity) * Decimal(self.unit_price)).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class GoodsReceipt(models.Model):
    STATUS_CHOICES = [
        ("Recorded", "Recorded"),
        ("Verified", "Verified"),
        ("Disputed", "Disputed"),
    ]

    grn_number = models.CharField(max_length=40, unique=True, blank=True)
    purchase_order = models.ForeignKey(
        DirectPurchaseOrder,
        on_delete=models.CASCADE,
        related_name="grns",
    )
    received_date = models.DateField(default=timezone.localdate)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    challan_number = models.CharField(max_length=80, blank=True, default="")
    remarks = models.TextField(blank=True, default="")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="Verified")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.grn_number:
            year = timezone.localdate().year
            last = GoodsReceipt.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.grn_number = f"DGRN-{year}-{next_num:04d}"
        super().save(*args, **kwargs)


class GoodsReceiptItem(models.Model):
    grn = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="items")
    po_item = models.ForeignKey(
        DirectPurchaseOrderItem,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    item_name = models.CharField(max_length=200)
    ordered_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    received_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    accepted_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    rejected_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    rejection_reason = models.CharField(max_length=255, blank=True, default="")


class SupplierInvoice(models.Model):
    MATCH_CHOICES = [
        ("Pending", "Pending"),
        ("Matched", "Matched"),
        ("Variance", "Variance"),
    ]

    invoice_number = models.CharField(max_length=80)
    purchase_order = models.ForeignKey(
        DirectPurchaseOrder,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoices",
    )
    vendor_name = models.CharField(max_length=200)
    vendor_gstin = models.CharField(max_length=20, blank=True, default="")
    invoice_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    invoice_pdf = models.FileField(upload_to="direct_invoices/", null=True, blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)
    match_status = models.CharField(max_length=30, choices=MATCH_CHOICES, default="Pending")
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class VendorPayment(models.Model):
    MODE_FULL = "FULL"
    MODE_HALF = "HALF"
    MODE_CUSTOM = "CUSTOM"
    MODE_CHOICES = [
        (MODE_FULL, "Full (100%)"),
        (MODE_HALF, "Half (50%)"),
        (MODE_CUSTOM, "Custom Partial"),
    ]

    payment_reference = models.CharField(max_length=60, unique=True, blank=True)
    supplier_invoice = models.ForeignKey(
        SupplierInvoice,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    payment_mode = models.CharField(max_length=20, choices=MODE_CHOICES, default=MODE_FULL)
    payment_method = models.CharField(max_length=40, default="NEFT/RTGS")
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2)
    payment_date = models.DateField(default=timezone.localdate)
    remarks = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.payment_reference:
            year = timezone.localdate().year
            last = VendorPayment.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.payment_reference = f"PAY-{year}-{next_num:04d}"
        super().save(*args, **kwargs)
