from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class Vendor(models.Model):
    vendor_code = models.CharField(max_length=30, unique=True, blank=True)
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    gstin = models.CharField(max_length=20, blank=True, default="")
    address = models.TextField(blank=True, default="")
    city = models.CharField(max_length=80, blank=True, default="")
    state = models.CharField(max_length=80, blank=True, default="")
    category = models.CharField(max_length=100, blank=True, default="General")
    rating = models.DecimalField(max_digits=3, decimal_places=1, default=Decimal("4.5"))
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.vendor_code:
            last = Vendor.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.vendor_code = f"VND-{next_num:04d}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.vendor_code} - {self.name}"


class StockItem(models.Model):
    item_code = models.CharField(max_length=40, unique=True)
    item_name = models.CharField(max_length=200)
    category = models.CharField(max_length=100, blank=True, default="General")
    unit = models.CharField(max_length=30, default="Nos")
    current_stock = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    reorder_level = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("10.00"))
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    warehouse_location = models.CharField(max_length=100, blank=True, default="Main Store")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["item_code"]

    def __str__(self):
        return f"{self.item_code} - {self.item_name}"


class StockTransaction(models.Model):
    TYPE_IN_GR = "IN_GR"
    TYPE_OUT_ISSUE = "OUT_ISSUE"
    TYPE_ADJUSTMENT = "ADJUSTMENT"
    TYPE_CHOICES = [
        (TYPE_IN_GR, "Goods Receipt Inward (IN_GR)"),
        (TYPE_OUT_ISSUE, "Material Issue Outward (OUT_ISSUE)"),
        (TYPE_ADJUSTMENT, "Stock Adjustment"),
    ]

    stock_item = models.ForeignKey(StockItem, on_delete=models.CASCADE, related_name="transactions")
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_IN_GR)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    reference_type = models.CharField(max_length=60, blank=True, default="")
    reference_id = models.IntegerField(null=True, blank=True)
    reference_number = models.CharField(max_length=60, blank=True, default="")
    remarks = models.TextField(blank=True, default="")
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PurchaseRequisition(models.Model):
    PRIORITY_CHOICES = [
        ("Low", "Low"),
        ("Medium", "Medium"),
        ("High", "High"),
        ("Urgent", "Urgent"),
    ]

    STATUS_DRAFT = "Draft"
    STATUS_PENDING_HOD = "Pending HOD Approval"
    STATUS_CLARIFICATION = "Clarification Requested"
    STATUS_REJECTED = "Rejected"
    STATUS_HOD_APPROVED = "HOD Approved"
    STATUS_ASSIGNED = "Assigned to Officer"
    STATUS_RFQ_DISPATCHED = "RFQ Dispatched"
    STATUS_TECH_EVAL = "Technical Evaluation"
    STATUS_TECH_CLARIFICATION = "Technical Clarification"
    STATUS_COMM_EVAL = "Commercial Evaluation"
    STATUS_CS = "Comparative Statement"
    STATUS_REVISED_CS = "Revised CS Requested"
    STATUS_PENDING_PROC_HEAD = "Pending Procurement Approval"
    STATUS_PENDING_FINAL_HOD = "Pending Final HOD Approval"
    STATUS_FINAL_HOD_APPROVED = "Final HOD Approved"
    STATUS_PO_ISSUED = "PO Issued"
    STATUS_PARTIAL_GRN = "Partially Received"
    STATUS_GOODS_RECEIVED = "Goods Received"
    STATUS_INVOICE_EXCEPTION = "Invoice Exception"
    STATUS_INVOICE_MATCHED = "Invoice Matched"
    STATUS_COMPLETE = "Process Complete"

    STATUS_CHOICES = [
        (STATUS_DRAFT, STATUS_DRAFT),
        (STATUS_PENDING_HOD, STATUS_PENDING_HOD),
        (STATUS_CLARIFICATION, STATUS_CLARIFICATION),
        (STATUS_REJECTED, STATUS_REJECTED),
        (STATUS_HOD_APPROVED, STATUS_HOD_APPROVED),
        (STATUS_ASSIGNED, STATUS_ASSIGNED),
        (STATUS_RFQ_DISPATCHED, STATUS_RFQ_DISPATCHED),
        (STATUS_TECH_EVAL, STATUS_TECH_EVAL),
        (STATUS_TECH_CLARIFICATION, STATUS_TECH_CLARIFICATION),
        (STATUS_COMM_EVAL, STATUS_COMM_EVAL),
        (STATUS_CS, STATUS_CS),
        (STATUS_REVISED_CS, STATUS_REVISED_CS),
        (STATUS_PENDING_PROC_HEAD, STATUS_PENDING_PROC_HEAD),
        (STATUS_PENDING_FINAL_HOD, STATUS_PENDING_FINAL_HOD),
        (STATUS_FINAL_HOD_APPROVED, STATUS_FINAL_HOD_APPROVED),
        (STATUS_PO_ISSUED, STATUS_PO_ISSUED),
        (STATUS_PARTIAL_GRN, STATUS_PARTIAL_GRN),
        (STATUS_GOODS_RECEIVED, STATUS_GOODS_RECEIVED),
        (STATUS_INVOICE_EXCEPTION, STATUS_INVOICE_EXCEPTION),
        (STATUS_INVOICE_MATCHED, STATUS_INVOICE_MATCHED),
        (STATUS_COMPLETE, STATUS_COMPLETE),
    ]

    FINAL_HOD_CHOICES = [
        ("Pending", "Pending"),
        ("Approved", "Approved"),
        ("Rejected", "Rejected"),
        ("Clarification Requested", "Clarification Requested"),
    ]

    pr_number = models.CharField(max_length=40, unique=True, blank=True)
    title = models.CharField(max_length=255)
    department = models.CharField(max_length=100)
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="requested_prs",
    )
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default="Medium")
    required_by_date = models.DateField(null=True, blank=True)
    justification = models.TextField(blank=True, default="")
    budget_code = models.CharField(max_length=60, blank=True, default="")
    estimated_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    current_stage = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default=STATUS_DRAFT)

    # Stage 2 HOD Approval
    hod_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="hod_approved_prs",
    )
    hod_approved_at = models.DateTimeField(null=True, blank=True)
    hod_remarks = models.TextField(blank=True, default="")

    # Stage 4 Officer Assignment
    assigned_officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_prs",
    )

    # Stage 10 Final HOD Approval
    final_hod_approval_status = models.CharField(max_length=30, choices=FINAL_HOD_CHOICES, default="Pending")
    final_hod_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="final_hod_approved_prs",
    )
    final_hod_approved_at = models.DateTimeField(null=True, blank=True)
    final_hod_remarks = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.pr_number:
            year = timezone.localdate().year
            last = PurchaseRequisition.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.pr_number = f"PR-{year}-{next_num:04d}"
        super().save(*args, **kwargs)

    def recalculate_estimated_total(self):
        total = sum((item.estimated_total for item in self.line_items.all()), Decimal("0.00"))
        self.estimated_total = total.quantize(Decimal("0.01"))
        self.save(update_fields=["estimated_total", "updated_at"])

    def __str__(self):
        return f"{self.pr_number} - {self.title}"


class PRLineItem(models.Model):
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="line_items",
    )
    stock_item = models.ForeignKey(
        StockItem,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pr_line_items",
    )
    item_code = models.CharField(max_length=40, blank=True, default="")
    item_name = models.CharField(max_length=200)
    description = models.CharField(max_length=300, blank=True, default="")
    specification = models.TextField(blank=True, default="")
    unit = models.CharField(max_length=30, default="Nos")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    estimated_unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    estimated_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.estimated_total = (Decimal(self.quantity) * Decimal(self.estimated_unit_price)).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class OfficerAssignment(models.Model):
    STATUS_CHOICES = [
        ("Active", "Active"),
        ("Reassigned", "Reassigned"),
        ("Completed", "Completed"),
    ]

    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="officer_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assignments_made",
    )
    priority = models.CharField(max_length=20, default="Medium")
    instructions = models.TextField(blank=True, default="")
    target_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="Active")
    assigned_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-assigned_at"]


class RFQ(models.Model):
    STATUS_CHOICES = [
        ("Draft", "Draft"),
        ("Dispatched", "Dispatched"),
        ("Closed", "Closed"),
    ]

    rfq_number = models.CharField(max_length=40, unique=True, blank=True)
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="rfqs",
    )
    title = models.CharField(max_length=255)
    issue_date = models.DateField(default=timezone.localdate)
    submission_deadline = models.DateTimeField()
    terms_and_conditions = models.TextField(blank=True, default="Standard delivery & GST compliance terms apply.")
    allow_late_submission = models.BooleanField(default=False)
    late_submission_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="late_rfq_approvals",
    )
    late_submission_reason = models.TextField(blank=True, default="")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="Dispatched")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rfqs_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.rfq_number:
            year = timezone.localdate().year
            last = RFQ.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.rfq_number = f"RFQ-{year}-{next_num:04d}"
        super().save(*args, **kwargs)


class RFQVendor(models.Model):
    rfq = models.ForeignKey(RFQ, on_delete=models.CASCADE, related_name="invited_vendors")
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="rfq_invitations")
    invited_at = models.DateTimeField(auto_now_add=True)
    response_status = models.CharField(
        max_length=20,
        choices=[("Invited", "Invited"), ("Quoted", "Quoted"), ("Declined", "Declined")],
        default="Invited",
    )

    class Meta:
        unique_together = ("rfq", "vendor")


class VendorQuotation(models.Model):
    TECH_CHOICES = [
        ("Pending", "Pending"),
        ("Technically Accepted", "Technically Accepted"),
        ("Technically Rejected", "Technically Rejected"),
        ("Clarification Needed", "Clarification Needed"),
    ]
    COMM_CHOICES = [
        ("Pending", "Pending"),
        ("Commercially Verified", "Commercially Verified"),
        ("Corrected", "Corrected"),
    ]

    quotation_number = models.CharField(max_length=60)
    rfq = models.ForeignKey(RFQ, on_delete=models.CASCADE, related_name="quotations")
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="quotations",
    )
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="quotations")
    submitted_at = models.DateTimeField(default=timezone.now)
    is_late_submission = models.BooleanField(default=False)
    quote_pdf = models.FileField(upload_to="procurement_quotes/", null=True, blank=True)
    validity_days = models.PositiveIntegerField(default=30)
    delivery_days = models.PositiveIntegerField(default=14)
    payment_terms = models.CharField(max_length=120, default="Net 30 Days")
    warranty_terms = models.CharField(max_length=120, default="12 Months Standard Warranty")

    # Commercial breakdown
    gross_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    gst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    other_taxes = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    freight_charges = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    installation_charges = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    other_charges = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_landed_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    # Stage 6 Technical Eval
    technical_status = models.CharField(max_length=30, choices=TECH_CHOICES, default="Pending")
    technical_remarks = models.TextField(blank=True, default="")
    technically_evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tech_evaluated_quotes",
    )
    technically_evaluated_at = models.DateTimeField(null=True, blank=True)

    # Stage 7 Commercial Eval
    commercial_status = models.CharField(max_length=30, choices=COMM_CHOICES, default="Pending")
    commercial_remarks = models.TextField(blank=True, default="")
    commercially_evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="comm_evaluated_quotes",
    )
    commercially_evaluated_at = models.DateTimeField(null=True, blank=True)

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="quotes_uploaded",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["total_landed_cost", "-created_at"]

    def compute_landed_cost(self):
        landed = (
            Decimal(self.gross_amount or 0)
            - Decimal(self.discount_amount or 0)
            + Decimal(self.gst_amount or 0)
            + Decimal(self.other_taxes or 0)
            + Decimal(self.freight_charges or 0)
            + Decimal(self.installation_charges or 0)
            + Decimal(self.other_charges or 0)
        )
        self.total_landed_cost = max(Decimal("0.00"), landed).quantize(Decimal("0.01"))
        return self.total_landed_cost

    def save(self, *args, **kwargs):
        self.compute_landed_cost()
        super().save(*args, **kwargs)


class QuotationLineItem(models.Model):
    quotation = models.ForeignKey(VendorQuotation, on_delete=models.CASCADE, related_name="items")
    pr_line_item = models.ForeignKey(PRLineItem, null=True, blank=True, on_delete=models.SET_NULL)
    item_name = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_percent = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("18.00"))
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.line_total = (Decimal(self.quantity) * Decimal(self.unit_price)).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class TechnicalEvaluation(models.Model):
    CRITERIA_STATUS = [
        ("Pass", "Pass"),
        ("Fail", "Fail"),
        ("Conditional", "Conditional"),
    ]
    quotation = models.OneToOneField(
        VendorQuotation,
        on_delete=models.CASCADE,
        related_name="technical_evaluation",
    )
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    evaluated_at = models.DateTimeField(auto_now=True)

    # 7 technical criteria with mandatory remarks
    spec_compliance_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    spec_compliance_remarks = models.TextField()

    quality_standards_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    quality_standards_remarks = models.TextField()

    delivery_feasibility_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    delivery_feasibility_remarks = models.TextField()

    warranty_support_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    warranty_support_remarks = models.TextField()

    vendor_capability_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    vendor_capability_remarks = models.TextField()

    compatibility_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    compatibility_remarks = models.TextField()

    safety_regulatory_status = models.CharField(max_length=20, choices=CRITERIA_STATUS, default="Pass")
    safety_regulatory_remarks = models.TextField()

    overall_status = models.CharField(
        max_length=30,
        choices=VendorQuotation.TECH_CHOICES,
        default="Technically Accepted",
    )
    overall_remarks = models.TextField()


class QuotationCorrectionHistory(models.Model):
    quotation = models.ForeignKey(
        VendorQuotation,
        on_delete=models.CASCADE,
        related_name="corrections",
    )
    field_name = models.CharField(max_length=80)
    old_value = models.CharField(max_length=255)
    new_value = models.CharField(max_length=255)
    reason = models.TextField()
    corrected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    corrected_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-corrected_at"]


class ComparativeStatement(models.Model):
    STATUS_CHOICES = [
        ("Draft", "Draft"),
        ("Submitted", "Submitted"),
        ("Approved", "Approved"),
        ("Rejected", "Rejected"),
        ("Clarification Requested", "Clarification Requested"),
        ("Revised CS Requested", "Revised CS Requested"),
    ]

    cs_number = models.CharField(max_length=40, unique=True, blank=True)
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="comparative_statements",
    )
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="prepared_cs",
    )
    lowest_landed_vendor = models.ForeignKey(
        Vendor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="l1_statements",
    )
    recommended_vendor = models.ForeignKey(
        Vendor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recommended_statements",
    )
    recommended_quotation = models.ForeignKey(
        VendorQuotation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recommended_in_cs",
    )
    selection_justification = models.TextField()
    comparison_snapshot = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="Submitted")
    decision_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cs_decisions",
    )
    decision_remarks = models.TextField(blank=True, default="")
    decision_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.cs_number:
            year = timezone.localdate().year
            last = ComparativeStatement.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.cs_number = f"CS-{year}-{next_num:04d}"
        super().save(*args, **kwargs)


class ProcurementPurchaseOrder(models.Model):
    STATUS_CHOICES = [
        ("Draft", "Draft"),
        ("Issued", "Issued"),
        ("Partially Received", "Partially Received"),
        ("Fully Received", "Fully Received"),
        ("Closed", "Closed"),
    ]

    po_number = models.CharField(max_length=40, unique=True, blank=True)
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="purchase_orders",
    )
    comparative_statement = models.ForeignKey(
        ComparativeStatement,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_orders",
    )
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="procurement_pos")
    quotation = models.ForeignKey(
        VendorQuotation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_orders",
    )
    po_date = models.DateField(default=timezone.localdate)
    delivery_date = models.DateField(null=True, blank=True)
    payment_terms = models.CharField(max_length=120, default="Net 30 Days")
    delivery_address = models.TextField(default="Central Warehouse, Enterprise Campus")
    net_basic_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    gst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    other_charges = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="Issued")
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="procurement_pos_issued",
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.po_number:
            year = timezone.localdate().year
            last = ProcurementPurchaseOrder.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.po_number = f"PPO-{year}-{next_num:04d}"
        super().save(*args, **kwargs)


class ProcurementPOItem(models.Model):
    purchase_order = models.ForeignKey(
        ProcurementPurchaseOrder,
        on_delete=models.CASCADE,
        related_name="items",
    )
    pr_line_item = models.ForeignKey(PRLineItem, null=True, blank=True, on_delete=models.SET_NULL)
    stock_item = models.ForeignKey(StockItem, null=True, blank=True, on_delete=models.SET_NULL)
    item_code = models.CharField(max_length=40, blank=True, default="")
    item_name = models.CharField(max_length=200)
    unit = models.CharField(max_length=30, default="Nos")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_percent = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("18.00"))
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.line_total = (Decimal(self.quantity) * Decimal(self.unit_price)).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class ProcurementGRN(models.Model):
    DELIVERY_STATUS = [
        ("Full", "Full"),
        ("Partial", "Partial"),
        ("Disputed", "Disputed"),
        ("Damaged", "Damaged"),
    ]

    grn_number = models.CharField(max_length=40, unique=True, blank=True)
    purchase_order = models.ForeignKey(
        ProcurementPurchaseOrder,
        on_delete=models.CASCADE,
        related_name="grns",
    )
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="grns",
    )
    received_date = models.DateField(default=timezone.localdate)
    challan_number = models.CharField(max_length=80, blank=True, default="")
    delivery_status = models.CharField(max_length=20, choices=DELIVERY_STATUS, default="Full")
    remarks = models.TextField(blank=True, default="")
    is_confirmed = models.BooleanField(default=False)
    stock_updated = models.BooleanField(default=False)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="procurement_grns_received",
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="procurement_grns_confirmed",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.grn_number:
            year = timezone.localdate().year
            last = ProcurementGRN.objects.order_by("-id").first()
            next_num = (last.id + 1) if last else 1
            self.grn_number = f"PGRN-{year}-{next_num:04d}"
        super().save(*args, **kwargs)


class ProcurementGRNItem(models.Model):
    grn = models.ForeignKey(ProcurementGRN, on_delete=models.CASCADE, related_name="items")
    po_item = models.ForeignKey(ProcurementPOItem, on_delete=models.CASCADE, related_name="grn_items")
    item_name = models.CharField(max_length=200)
    ordered_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    received_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    accepted_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    rejected_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    damaged_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    dispute_notes = models.CharField(max_length=255, blank=True, default="")


class ProcurementSupplierInvoice(models.Model):
    MATCH_CHOICES = [
        ("Pending", "Pending"),
        ("Matched", "Matched"),
        ("Exception / On Hold", "Exception / On Hold"),
        ("Resolved", "Resolved"),
    ]
    RESOLUTION_CHOICES = [
        ("Pending", "Pending"),
        ("Credit Note Received", "Credit Note Received"),
        ("Invoice Revised", "Invoice Revised"),
        ("Approved Override", "Approved Override"),
        ("Vendor Clarification", "Vendor Clarification"),
    ]

    invoice_number = models.CharField(max_length=80)
    purchase_order = models.ForeignKey(
        ProcurementPurchaseOrder,
        on_delete=models.CASCADE,
        related_name="invoices",
    )
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="invoices",
    )
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="procurement_invoices")
    invoice_date = models.DateField(default=timezone.localdate)
    net_basic_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    gst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    other_charges = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    invoice_pdf = models.FileField(upload_to="procurement_invoices/", null=True, blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)

    match_status = models.CharField(max_length=30, choices=MATCH_CHOICES, default="Pending")
    match_details = models.JSONField(default=dict, blank=True)
    exception_reason = models.TextField(blank=True, default="")
    investigation_notes = models.TextField(blank=True, default="")
    resolution_action = models.CharField(max_length=40, choices=RESOLUTION_CHOICES, default="Pending")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_procurement_invoices",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entered_procurement_invoices",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ProcurementInvoiceItem(models.Model):
    invoice = models.ForeignKey(
        ProcurementSupplierInvoice,
        on_delete=models.CASCADE,
        related_name="items",
    )
    po_item = models.ForeignKey(ProcurementPOItem, null=True, blank=True, on_delete=models.SET_NULL)
    item_name = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    def save(self, *args, **kwargs):
        self.line_total = (Decimal(self.quantity) * Decimal(self.unit_price)).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)


class ProcurementAuditLog(models.Model):
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    actor_role = models.CharField(max_length=40, blank=True, default="")
    action = models.CharField(max_length=120)
    stage = models.PositiveSmallIntegerField(null=True, blank=True)
    entity_type = models.CharField(max_length=60, blank=True, default="")
    entity_id = models.IntegerField(null=True, blank=True)
    details = models.JSONField(default=dict, blank=True)
    remarks = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class WorkflowHistory(models.Model):
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        on_delete=models.CASCADE,
        related_name="workflow_history",
    )
    from_stage = models.PositiveSmallIntegerField()
    to_stage = models.PositiveSmallIntegerField()
    from_status = models.CharField(max_length=50)
    to_status = models.CharField(max_length=50)
    action = models.CharField(max_length=120)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    actor_role = models.CharField(max_length=40, blank=True, default="")
    remarks = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class ProcurementNotification(models.Model):
    SEVERITY_CHOICES = [
        ("info", "Info"),
        ("warning", "Warning"),
        ("error", "Error"),
        ("success", "Success"),
    ]

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="procurement_notifications",
    )
    target_role = models.CharField(max_length=40, blank=True, default="")
    target_department = models.CharField(max_length=100, blank=True, default="")
    purchase_requisition = models.ForeignKey(
        PurchaseRequisition,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=200)
    message = models.TextField()
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default="info")
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
