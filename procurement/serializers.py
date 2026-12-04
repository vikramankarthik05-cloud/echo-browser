from decimal import Decimal
from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from core.models import UserProfile
from procurement.models import (
    ComparativeStatement,
    OfficerAssignment,
    PRLineItem,
    ProcurementAuditLog,
    ProcurementGRN,
    ProcurementGRNItem,
    ProcurementInvoiceItem,
    ProcurementNotification,
    ProcurementPOItem,
    ProcurementPurchaseOrder,
    ProcurementSupplierInvoice,
    PurchaseRequisition,
    QuotationCorrectionHistory,
    QuotationLineItem,
    RFQ,
    RFQVendor,
    StockItem,
    StockTransaction,
    TechnicalEvaluation,
    Vendor,
    VendorQuotation,
    WorkflowHistory,
)


class VendorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vendor
        fields = "__all__"


class StockTransactionSerializer(serializers.ModelSerializer):
    stock_item_code = serializers.CharField(source="stock_item.item_code", read_only=True)
    stock_item_name = serializers.CharField(source="stock_item.item_name", read_only=True)
    performed_by_name = serializers.CharField(source="performed_by.username", read_only=True)

    class Meta:
        model = StockTransaction
        fields = "__all__"


class StockItemSerializer(serializers.ModelSerializer):
    transactions = StockTransactionSerializer(many=True, read_only=True)

    class Meta:
        model = StockItem
        fields = [
            "id",
            "item_code",
            "item_name",
            "category",
            "unit",
            "current_stock",
            "reorder_level",
            "unit_cost",
            "warehouse_location",
            "updated_at",
            "transactions",
        ]


class PRLineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = PRLineItem
        fields = [
            "id",
            "stock_item",
            "item_code",
            "item_name",
            "description",
            "specification",
            "unit",
            "quantity",
            "estimated_unit_price",
            "estimated_total",
        ]
        read_only_fields = ["estimated_total"]


class OfficerAssignmentSerializer(serializers.ModelSerializer):
    officer_name = serializers.CharField(source="officer.username", read_only=True)
    officer_full_name = serializers.SerializerMethodField()
    assigned_by_name = serializers.CharField(source="assigned_by.username", read_only=True)

    class Meta:
        model = OfficerAssignment
        fields = "__all__"

    def get_officer_full_name(self, obj):
        return obj.officer.get_full_name() or obj.officer.username


class RFQVendorSerializer(serializers.ModelSerializer):
    vendor_name = serializers.CharField(source="vendor.name", read_only=True)
    vendor_code = serializers.CharField(source="vendor.vendor_code", read_only=True)
    vendor_email = serializers.CharField(source="vendor.email", read_only=True)

    class Meta:
        model = RFQVendor
        fields = ["id", "vendor", "vendor_name", "vendor_code", "vendor_email", "invited_at", "response_status"]


class RFQSerializer(serializers.ModelSerializer):
    invited_vendors = RFQVendorSerializer(many=True, read_only=True)
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True)
    late_approved_by_name = serializers.CharField(source="late_submission_approved_by.username", read_only=True)

    class Meta:
        model = RFQ
        fields = "__all__"


class QuotationLineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuotationLineItem
        fields = "__all__"
        read_only_fields = ["quotation", "line_total"]


class TechnicalEvaluationSerializer(serializers.ModelSerializer):
    evaluated_by_name = serializers.CharField(source="evaluated_by.username", read_only=True)

    class Meta:
        model = TechnicalEvaluation
        fields = "__all__"
        read_only_fields = ["quotation", "evaluated_by", "evaluated_at"]


class QuotationCorrectionHistorySerializer(serializers.ModelSerializer):
    corrected_by_name = serializers.CharField(source="corrected_by.username", read_only=True)

    class Meta:
        model = QuotationCorrectionHistory
        fields = "__all__"


class VendorQuotationSerializer(serializers.ModelSerializer):
    vendor_name = serializers.CharField(source="vendor.name", read_only=True)
    vendor_code = serializers.CharField(source="vendor.vendor_code", read_only=True)
    rfq_number = serializers.CharField(source="rfq.rfq_number", read_only=True)
    items = QuotationLineItemSerializer(many=True, read_only=True)
    technical_evaluation = TechnicalEvaluationSerializer(read_only=True)
    corrections = QuotationCorrectionHistorySerializer(many=True, read_only=True)
    quote_pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = VendorQuotation
        fields = "__all__"

    def get_quote_pdf_url(self, obj):
        return obj.quote_pdf.url if obj.quote_pdf else ""


class ComparativeStatementSerializer(serializers.ModelSerializer):
    lowest_landed_vendor_name = serializers.CharField(source="lowest_landed_vendor.name", read_only=True)
    recommended_vendor_name = serializers.CharField(source="recommended_vendor.name", read_only=True)
    recommended_quotation_number = serializers.CharField(source="recommended_quotation.quotation_number", read_only=True)
    prepared_by_name = serializers.CharField(source="prepared_by.username", read_only=True)
    decision_by_name = serializers.CharField(source="decision_by.username", read_only=True)

    class Meta:
        model = ComparativeStatement
        fields = "__all__"


class ProcurementPOItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProcurementPOItem
        fields = "__all__"
        read_only_fields = ["purchase_order", "line_total"]


class ProcurementPurchaseOrderSerializer(serializers.ModelSerializer):
    items = ProcurementPOItemSerializer(many=True, read_only=True)
    vendor_name = serializers.CharField(source="vendor.name", read_only=True)
    vendor_gstin = serializers.CharField(source="vendor.gstin", read_only=True)
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)
    issued_by_name = serializers.CharField(source="issued_by.username", read_only=True)

    class Meta:
        model = ProcurementPurchaseOrder
        fields = "__all__"


class ProcurementGRNItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProcurementGRNItem
        fields = "__all__"
        read_only_fields = ["grn"]


class ProcurementGRNSerializer(serializers.ModelSerializer):
    items = ProcurementGRNItemSerializer(many=True, read_only=True)
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)
    received_by_name = serializers.CharField(source="received_by.username", read_only=True)
    confirmed_by_name = serializers.CharField(source="confirmed_by.username", read_only=True)

    class Meta:
        model = ProcurementGRN
        fields = "__all__"


class ProcurementInvoiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProcurementInvoiceItem
        fields = "__all__"
        read_only_fields = ["invoice", "line_total"]


class ProcurementSupplierInvoiceSerializer(serializers.ModelSerializer):
    items = ProcurementInvoiceItemSerializer(many=True, read_only=True)
    vendor_name = serializers.CharField(source="vendor.name", read_only=True)
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)
    entered_by_name = serializers.CharField(source="entered_by.username", read_only=True)
    resolved_by_name = serializers.CharField(source="resolved_by.username", read_only=True)
    invoice_pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = ProcurementSupplierInvoice
        fields = "__all__"

    def get_invoice_pdf_url(self, obj):
        return obj.invoice_pdf.url if obj.invoice_pdf else ""


class WorkflowHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", read_only=True)

    class Meta:
        model = WorkflowHistory
        fields = "__all__"


class ProcurementAuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", read_only=True)
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)

    class Meta:
        model = ProcurementAuditLog
        fields = "__all__"


class ProcurementNotificationSerializer(serializers.ModelSerializer):
    pr_number = serializers.CharField(source="purchase_requisition.pr_number", read_only=True)

    class Meta:
        model = ProcurementNotification
        fields = "__all__"


class PurchaseRequisitionListSerializer(serializers.ModelSerializer):
    requester_name = serializers.CharField(source="requester.username", read_only=True)
    assigned_officer_name = serializers.CharField(source="assigned_officer.username", read_only=True)
    line_item_count = serializers.IntegerField(source="line_items.count", read_only=True)

    class Meta:
        model = PurchaseRequisition
        fields = [
            "id",
            "pr_number",
            "title",
            "department",
            "requester",
            "requester_name",
            "priority",
            "required_by_date",
            "budget_code",
            "estimated_total",
            "current_stage",
            "status",
            "assigned_officer",
            "assigned_officer_name",
            "final_hod_approval_status",
            "line_item_count",
            "created_at",
            "updated_at",
            "completed_at",
        ]


class PurchaseRequisitionDetailSerializer(serializers.ModelSerializer):
    requester_name = serializers.CharField(source="requester.username", read_only=True)
    assigned_officer_name = serializers.CharField(source="assigned_officer.username", read_only=True)
    hod_approved_by_name = serializers.CharField(source="hod_approved_by.username", read_only=True)
    final_hod_approved_by_name = serializers.CharField(source="final_hod_approved_by.username", read_only=True)
    line_items = PRLineItemSerializer(many=True)
    assignments = OfficerAssignmentSerializer(many=True, read_only=True)
    rfqs = RFQSerializer(many=True, read_only=True)
    quotations = VendorQuotationSerializer(many=True, read_only=True)
    comparative_statements = ComparativeStatementSerializer(many=True, read_only=True)
    purchase_orders = ProcurementPurchaseOrderSerializer(many=True, read_only=True)
    grns = ProcurementGRNSerializer(many=True, read_only=True)
    invoices = ProcurementSupplierInvoiceSerializer(many=True, read_only=True)
    workflow_history = WorkflowHistorySerializer(many=True, read_only=True)
    audit_logs = ProcurementAuditLogSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseRequisition
        fields = "__all__"
        read_only_fields = [
            "pr_number",
            "requester",
            "estimated_total",
            "current_stage",
            "status",
            "hod_approved_by",
            "hod_approved_at",
            "assigned_officer",
            "final_hod_approval_status",
            "final_hod_approved_by",
            "final_hod_approved_at",
            "completed_at",
        ]

    def create(self, validated_data):
        items_data = validated_data.pop("line_items", [])
        pr = PurchaseRequisition.objects.create(**validated_data)
        for item_data in items_data:
            PRLineItem.objects.create(purchase_requisition=pr, **item_data)
        pr.recalculate_estimated_total()
        return pr

    def update(self, instance, validated_data):
        items_data = validated_data.pop("line_items", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if items_data is not None:
            instance.line_items.all().delete()
            for item_data in items_data:
                PRLineItem.objects.create(purchase_requisition=instance, **item_data)
        instance.recalculate_estimated_total()
        return instance


class ProcurementUserManagementSerializer(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=UserProfile.ROLE_CHOICES, write_only=False)
    department = serializers.CharField(required=False, allow_blank=True, default="")
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    password = serializers.CharField(write_only=True, required=False, allow_blank=False, trim_whitespace=False)

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "email", "is_active", "role", "department", "phone", "password"]

    def to_representation(self, instance):
        return {
            "id": instance.id,
            "username": instance.username,
            "first_name": instance.first_name,
            "last_name": instance.last_name,
            "email": instance.email,
            "is_active": instance.is_active,
            "role": instance.profile.role if hasattr(instance, "profile") else UserProfile.ROLE_REQUESTER,
            "department": instance.profile.department if hasattr(instance, "profile") else "",
            "phone": instance.profile.phone if hasattr(instance, "profile") else "",
        }

    def validate(self, attrs):
        password = attrs.get("password")
        if self.instance is None and not password:
            raise serializers.ValidationError({"password": "A password is required for new users."})
        if password:
            user = self.instance
            if user is None:
                user_fields = {"username", "first_name", "last_name", "email", "is_active"}
                user = User(**{key: value for key, value in attrs.items() if key in user_fields})
            try:
                password_validation.validate_password(password, user=user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs

    def create(self, validated_data):
        role = validated_data.pop("role")
        department = validated_data.pop("department", "")
        phone = validated_data.pop("phone", "")
        password = validated_data.pop("password")
        user = User.objects.create_user(password=password, **validated_data)
        UserProfile.objects.create(user=user, role=role, department=department, phone=phone)
        return user

    def update(self, instance, validated_data):
        role = validated_data.pop("role", None)
        department = validated_data.pop("department", None)
        phone = validated_data.pop("phone", None)
        password = validated_data.pop("password", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        if password:
            instance.set_password(password)
        instance.save()
        profile, _ = UserProfile.objects.get_or_create(user=instance)
        if role is not None:
            profile.role = role
        if department is not None:
            profile.department = department
        if phone is not None:
            profile.phone = phone
        profile.save()
        return instance
