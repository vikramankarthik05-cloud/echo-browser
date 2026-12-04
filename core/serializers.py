from decimal import Decimal
from django.contrib.auth.models import User
from rest_framework import serializers
from core.models import (
    Employee,
    UserProfile,
    DirectPurchaseOrder,
    DirectPurchaseOrderItem,
    GoodsReceipt,
    GoodsReceiptItem,
    SupplierInvoice,
    VendorPayment,
)


class EmployeeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Employee
        fields = ["id", "emp_id", "name", "email", "department", "designation", "created_at", "updated_at"]


class UserSummarySerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    employee_id = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "email", "is_active", "role", "department", "phone", "employee_id"]

    def get_role(self, obj):
        if hasattr(obj, "profile"):
            return obj.profile.role
        return UserProfile.ROLE_ADMIN if obj.is_superuser else UserProfile.ROLE_REQUESTER

    def get_department(self, obj):
        return obj.profile.department if hasattr(obj, "profile") else ""

    def get_phone(self, obj):
        return obj.profile.phone if hasattr(obj, "profile") else ""

    def get_employee_id(self, obj):
        return obj.profile.employee_id if hasattr(obj, "profile") else None


class DirectPurchaseOrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = DirectPurchaseOrderItem
        fields = ["id", "item_name", "description", "unit", "quantity", "unit_price", "line_total"]
        read_only_fields = ["line_total"]


class DirectPurchaseOrderSerializer(serializers.ModelSerializer):
    items = DirectPurchaseOrderItemSerializer(many=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = DirectPurchaseOrder
        fields = [
            "id",
            "po_number",
            "vendor_name",
            "vendor_email",
            "vendor_gstin",
            "department",
            "order_date",
            "expected_delivery",
            "subtotal",
            "discount_type",
            "discount_value",
            "discount_amount",
            "tax_percent",
            "tax_amount",
            "grand_total",
            "status",
            "notes",
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
            "items",
        ]
        read_only_fields = ["subtotal", "discount_amount", "tax_amount", "grand_total", "created_by"]

    def create(self, validated_data):
        items_data = validated_data.pop("items", [])
        po = DirectPurchaseOrder.objects.create(**validated_data)
        for item_data in items_data:
            DirectPurchaseOrderItem.objects.create(purchase_order=po, **item_data)
        po.recalculate_totals()
        return po

    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if items_data is not None:
            instance.items.all().delete()
            for item_data in items_data:
                DirectPurchaseOrderItem.objects.create(purchase_order=instance, **item_data)
        instance.recalculate_totals()
        return instance


class GoodsReceiptItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = GoodsReceiptItem
        fields = [
            "id",
            "po_item",
            "item_name",
            "ordered_qty",
            "received_qty",
            "accepted_qty",
            "rejected_qty",
            "rejection_reason",
        ]


class GoodsReceiptSerializer(serializers.ModelSerializer):
    items = GoodsReceiptItemSerializer(many=True)
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    vendor_name = serializers.CharField(source="purchase_order.vendor_name", read_only=True)
    received_by_name = serializers.CharField(source="received_by.username", read_only=True)

    class Meta:
        model = GoodsReceipt
        fields = [
            "id",
            "grn_number",
            "purchase_order",
            "po_number",
            "vendor_name",
            "received_date",
            "received_by",
            "received_by_name",
            "challan_number",
            "remarks",
            "status",
            "created_at",
            "items",
        ]
        read_only_fields = ["received_by"]

    def create(self, validated_data):
        items_data = validated_data.pop("items", [])
        grn = GoodsReceipt.objects.create(**validated_data)
        for item_data in items_data:
            GoodsReceiptItem.objects.create(grn=grn, **item_data)
        self._update_po_receipt_status(grn.purchase_order)
        return grn

    @staticmethod
    def _update_po_receipt_status(po: DirectPurchaseOrder):
        ordered_total = sum((i.quantity for i in po.items.all()), Decimal("0.00"))
        accepted_total = Decimal("0.00")
        for g in po.grns.all():
            accepted_total += sum((gi.accepted_qty for gi in g.items.all()), Decimal("0.00"))
        if ordered_total > 0 and accepted_total >= ordered_total:
            po.status = "Received"
            po.save(update_fields=["status", "updated_at"])
        elif accepted_total > 0:
            po.status = "Partially Received"
            po.save(update_fields=["status", "updated_at"])


class VendorPaymentSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.CharField(source="recorded_by.username", read_only=True)

    class Meta:
        model = VendorPayment
        fields = [
            "id",
            "payment_reference",
            "supplier_invoice",
            "payment_mode",
            "payment_method",
            "amount_paid",
            "payment_date",
            "remarks",
            "recorded_by",
            "recorded_by_name",
            "created_at",
        ]
        read_only_fields = ["recorded_by"]


class SupplierInvoiceSerializer(serializers.ModelSerializer):
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    payments = VendorPaymentSerializer(many=True, read_only=True)
    total_paid = serializers.SerializerMethodField()
    balance_due = serializers.SerializerMethodField()
    settlement_status = serializers.SerializerMethodField()
    invoice_pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = SupplierInvoice
        fields = [
            "id",
            "invoice_number",
            "purchase_order",
            "po_number",
            "vendor_name",
            "vendor_gstin",
            "invoice_date",
            "due_date",
            "subtotal",
            "tax_amount",
            "grand_total",
            "invoice_pdf",
            "invoice_pdf_url",
            "extracted_data",
            "match_status",
            "notes",
            "created_by",
            "created_at",
            "payments",
            "total_paid",
            "balance_due",
            "settlement_status",
        ]
        read_only_fields = ["created_by"]

    def get_total_paid(self, obj):
        paid = sum((p.amount_paid for p in obj.payments.all()), Decimal("0.00"))
        return str(paid.quantize(Decimal("0.01")))

    def get_balance_due(self, obj):
        paid = sum((p.amount_paid for p in obj.payments.all()), Decimal("0.00"))
        bal = max(Decimal("0.00"), (obj.grand_total or Decimal("0.00")) - paid)
        return str(bal.quantize(Decimal("0.01")))

    def get_settlement_status(self, obj):
        paid = sum((p.amount_paid for p in obj.payments.all()), Decimal("0.00"))
        total = obj.grand_total or Decimal("0.00")
        if total > 0 and paid >= total:
            return "Settled"
        if paid > 0:
            return "Partially Paid"
        return "Unpaid"

    def get_invoice_pdf_url(self, obj):
        if obj.invoice_pdf:
            return obj.invoice_pdf.url
        return ""
