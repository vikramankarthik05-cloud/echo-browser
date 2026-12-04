from decimal import Decimal
from django.contrib.auth import authenticate, login, logout
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied

from procurement.models import ProcurementSupplierInvoice, VendorQuotation
from procurement.utils import assert_pr_access
from core.models import (
    DirectPurchaseOrder,
    Employee,
    GoodsReceipt,
    SupplierInvoice,
    UserProfile,
    VendorPayment,
)
from core.pdf_parser import extract_invoice_fields_from_pdf
from core.permissions import RolePermission, get_user_role
from core.serializers import (
    DirectPurchaseOrderSerializer,
    EmployeeSerializer,
    GoodsReceiptSerializer,
    SupplierInvoiceSerializer,
    UserSummarySerializer,
    VendorPaymentSerializer,
)


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf_token_view(request):
    return Response({"csrfToken": get_token(request)})


@api_view(["POST"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def login_view(request):
    username = (request.data.get("username") or "").strip()
    password = request.data.get("password") or ""
    if not username or not password:
        return Response(
            {"detail": "Username and password are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    user = authenticate(request, username=username, password=password)
    if user is None:
        return Response(
            {"detail": "Invalid username or password."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    if not user.is_active:
        return Response(
            {"detail": "This user account is inactive."},
            status=status.HTTP_403_FORBIDDEN,
        )
    login(request, user)
    if not hasattr(user, "profile"):
        default_role = UserProfile.ROLE_ADMIN if user.is_superuser else UserProfile.ROLE_REQUESTER
        UserProfile.objects.create(user=user, role=default_role)
    return Response({
        "user": UserSummarySerializer(user).data,
        "csrfToken": get_token(request),
    })


@api_view(["POST"])
@permission_classes([AllowAny])
def logout_view(request):
    logout(request)
    return Response({"detail": "Logged out successfully."})


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def current_user_view(request):
    token = get_token(request)
    if not request.user or not request.user.is_authenticated:
        return Response(
            {"authenticated": False, "user": None, "csrfToken": token},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return Response({
        "authenticated": True,
        "user": UserSummarySerializer(request.user).data,
        "csrfToken": token,
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def private_media_download_view(request, path):
    direct_invoice = SupplierInvoice.objects.filter(invoice_pdf=path).first()
    if direct_invoice:
        if get_user_role(request.user) not in {
            UserProfile.ROLE_ADMIN,
            UserProfile.ROLE_ADMIN_LITE,
            UserProfile.ROLE_ACCOUNTANT,
        }:
            raise PermissionDenied("You do not have access to this supplier invoice.")
    else:
        quotation = VendorQuotation.objects.select_related("purchase_requisition").filter(quote_pdf=path).first()
        invoice = ProcurementSupplierInvoice.objects.select_related("purchase_requisition").filter(invoice_pdf=path).first()
        if quotation:
            assert_pr_access(request.user, quotation.purchase_requisition)
        elif invoice:
            assert_pr_access(request.user, invoice.purchase_requisition)
        else:
            raise Http404

    try:
        file_obj = default_storage.open(path, "rb")
    except FileNotFoundError as exc:
        raise Http404 from exc

    response = FileResponse(file_obj, as_attachment=True, filename=path.rsplit("/", 1)[-1])
    response["X-Content-Type-Options"] = "nosniff"
    return response


class EmployeeViewSet(viewsets.ModelViewSet):
    queryset = Employee.objects.all().order_by("emp_id")
    serializer_class = EmployeeSerializer
    permission_classes = [IsAuthenticated, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_REQUESTER,
        UserProfile.ROLE_HOD,
        UserProfile.ROLE_PROCUREMENT_HEAD,
        UserProfile.ROLE_PROCUREMENT_OFFICER,
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }
    write_roles = {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ADMIN_LITE}

    def get_queryset(self):
        qs = super().get_queryset()
        search = (self.request.query_params.get("search") or "").strip()
        department = (self.request.query_params.get("department") or "").strip()
        if search:
            qs = qs.filter(
                Q(emp_id__icontains=search)
                | Q(name__icontains=search)
                | Q(email__icontains=search)
                | Q(department__icontains=search)
                | Q(designation__icontains=search)
            )
        if department:
            qs = qs.filter(department__iexact=department)
        return qs


class DirectPurchaseOrderViewSet(viewsets.ModelViewSet):
    queryset = DirectPurchaseOrder.objects.prefetch_related("items", "grns", "invoices").all()
    serializer_class = DirectPurchaseOrderSerializer
    permission_classes = [IsAuthenticated, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }
    write_roles = {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ADMIN_LITE}

    def get_queryset(self):
        qs = super().get_queryset()
        search = (self.request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(po_number__icontains=search)
                | Q(vendor_name__icontains=search)
                | Q(department__icontains=search)
            )
        return qs

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class GoodsReceiptViewSet(viewsets.ModelViewSet):
    queryset = GoodsReceipt.objects.select_related("purchase_order", "received_by").prefetch_related("items").all()
    serializer_class = GoodsReceiptSerializer
    permission_classes = [IsAuthenticated, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }
    write_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_STORE_USER,
    }

    def perform_create(self, serializer):
        serializer.save(received_by=self.request.user)


class SupplierInvoiceViewSet(viewsets.ModelViewSet):
    queryset = SupplierInvoice.objects.select_related("purchase_order", "created_by").prefetch_related("payments").all()
    serializer_class = SupplierInvoiceSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    permission_classes = [IsAuthenticated, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_ACCOUNTANT,
    }
    write_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_ACCOUNTANT,
    }

    def perform_create(self, serializer):
        po = serializer.validated_data.get("purchase_order")
        grand_total = serializer.validated_data.get("grand_total") or Decimal("0.00")
        match_status = "Pending"
        if po:
            diff = abs((po.grand_total or Decimal("0.00")) - grand_total)
            match_status = "Matched" if diff <= Decimal("2.00") else "Variance"
        serializer.save(created_by=self.request.user, match_status=match_status)

    @action(detail=False, methods=["post"], url_path="parse-invoice")
    def parse_invoice(self, request):
        upload = request.FILES.get("file") or request.FILES.get("invoice_pdf")
        if not upload:
            return Response(
                {"detail": "Please attach a PDF file under 'file' or 'invoice_pdf'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        extracted = extract_invoice_fields_from_pdf(upload)
        matched_po = None
        po_num = extracted.get("po_number") or ""
        vendor = extracted.get("vendor_name") or ""

        if po_num:
            matched_po = DirectPurchaseOrder.objects.filter(po_number__iexact=po_num).first()
        if not matched_po and vendor:
            matched_po = DirectPurchaseOrder.objects.filter(vendor_name__icontains=vendor).order_by("-created_at").first()

        matched_po_data = None
        if matched_po:
            matched_po_data = {
                "id": matched_po.id,
                "po_number": matched_po.po_number,
                "vendor_name": matched_po.vendor_name,
                "vendor_gstin": matched_po.vendor_gstin,
                "subtotal": str(matched_po.subtotal),
                "tax_amount": str(matched_po.tax_amount),
                "grand_total": str(matched_po.grand_total),
                "status": matched_po.status,
            }

        return Response({
            "extracted": extracted,
            "matched_po": matched_po_data,
        })


class VendorPaymentViewSet(viewsets.ModelViewSet):
    queryset = VendorPayment.objects.select_related("supplier_invoice", "recorded_by").all()
    serializer_class = VendorPaymentSerializer
    permission_classes = [IsAuthenticated, RolePermission]
    allowed_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_ADMIN_LITE,
        UserProfile.ROLE_ACCOUNTANT,
    }

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        invoice_id = request.data.get("supplier_invoice")
        payment_mode = (request.data.get("payment_mode") or VendorPayment.MODE_FULL).upper()
        payment_method = (request.data.get("payment_method") or "NEFT/RTGS").strip()
        remarks = (request.data.get("remarks") or "").strip()

        try:
            invoice = SupplierInvoice.objects.select_for_update().get(pk=invoice_id)
        except (SupplierInvoice.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Supplier invoice not found."}, status=status.HTTP_404_NOT_FOUND)

        already_paid = sum((p.amount_paid for p in invoice.payments.all()), Decimal("0.00"))
        invoice_total = invoice.grand_total or Decimal("0.00")
        remaining = max(Decimal("0.00"), invoice_total - already_paid)

        if remaining <= Decimal("0.00"):
            return Response(
                {"detail": "Invoice is already fully settled."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if payment_mode == VendorPayment.MODE_FULL:
            amount = remaining
        elif payment_mode == VendorPayment.MODE_HALF:
            amount = (invoice_total * Decimal("0.50")).quantize(Decimal("0.01"))
            if amount > remaining:
                amount = remaining
        elif payment_mode == VendorPayment.MODE_CUSTOM:
            try:
                amount = Decimal(str(request.data.get("amount_paid", "0"))).quantize(Decimal("0.01"))
            except Exception:
                return Response({"detail": "Invalid custom payment amount."}, status=status.HTTP_400_BAD_REQUEST)
            if amount <= Decimal("0.00"):
                return Response({"detail": "Payment amount must be greater than zero."}, status=status.HTTP_400_BAD_REQUEST)
            if amount > remaining:
                return Response(
                    {"detail": f"Payment amount (INR {amount}) exceeds remaining balance (INR {remaining})."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            return Response({"detail": "Invalid payment_mode. Use FULL, HALF, or CUSTOM."}, status=status.HTTP_400_BAD_REQUEST)

        payment = VendorPayment.objects.create(
            supplier_invoice=invoice,
            payment_mode=payment_mode,
            payment_method=payment_method,
            amount_paid=amount,
            remarks=remarks,
            recorded_by=request.user,
        )
        return Response(VendorPaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def accounting_ledger_view(request):
    role = get_user_role(request.user)
    if role not in {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ADMIN_LITE, UserProfile.ROLE_ACCOUNTANT}:
        return Response({"detail": "Access denied for accounting ledger."}, status=status.HTTP_403_FORBIDDEN)

    invoices = SupplierInvoice.objects.select_related("purchase_order").prefetch_related(
        "payments", "purchase_order__grns__items", "purchase_order__items"
    ).all()

    rows = []
    total_invoiced = Decimal("0.00")
    total_paid_all = Decimal("0.00")
    total_outstanding = Decimal("0.00")
    settled_count = 0
    matched_count = 0

    for inv in invoices:
        po = inv.purchase_order
        po_total = po.grand_total if po else Decimal("0.00")
        ordered_qty = sum((i.quantity for i in po.items.all()), Decimal("0.00")) if po else Decimal("0.00")
        grns = list(po.grns.all()) if po else []
        accepted_qty = Decimal("0.00")
        rejected_qty = Decimal("0.00")
        for g in grns:
            for gi in g.items.all():
                accepted_qty += gi.accepted_qty
                rejected_qty += gi.rejected_qty

        paid = sum((p.amount_paid for p in inv.payments.all()), Decimal("0.00"))
        inv_total = inv.grand_total or Decimal("0.00")
        balance = max(Decimal("0.00"), inv_total - paid)

        if inv_total > 0 and paid >= inv_total:
            settlement_status = "Settled"
            settled_count += 1
        elif paid > 0:
            settlement_status = "Partially Paid"
        else:
            settlement_status = "Unpaid"

        if not po:
            reconciliation = "Unlinked PO"
        elif not grns:
            reconciliation = "Pending GRN"
        elif abs(po_total - inv_total) <= Decimal("2.00") and accepted_qty > 0:
            reconciliation = "3-Way Matched"
            matched_count += 1
        else:
            reconciliation = "Variance"

        total_invoiced += inv_total
        total_paid_all += paid
        total_outstanding += balance

        rows.append({
            "invoice_id": inv.id,
            "invoice_number": inv.invoice_number,
            "invoice_date": str(inv.invoice_date),
            "vendor_name": inv.vendor_name,
            "vendor_gstin": inv.vendor_gstin,
            "po_id": po.id if po else None,
            "po_number": po.po_number if po else "-",
            "po_total": str(po_total.quantize(Decimal("0.01"))),
            "ordered_qty": str(ordered_qty.quantize(Decimal("0.01"))),
            "grn_count": len(grns),
            "grn_numbers": [g.grn_number for g in grns],
            "grn_accepted_qty": str(accepted_qty.quantize(Decimal("0.01"))),
            "grn_rejected_qty": str(rejected_qty.quantize(Decimal("0.01"))),
            "invoice_subtotal": str((inv.subtotal or Decimal("0.00")).quantize(Decimal("0.01"))),
            "invoice_tax": str((inv.tax_amount or Decimal("0.00")).quantize(Decimal("0.01"))),
            "invoice_total": str(inv_total.quantize(Decimal("0.01"))),
            "total_paid": str(paid.quantize(Decimal("0.01"))),
            "balance_due": str(balance.quantize(Decimal("0.01"))),
            "settlement_status": settlement_status,
            "reconciliation_status": reconciliation,
            "payments": VendorPaymentSerializer(inv.payments.all(), many=True).data,
        })

    # Also include POs without invoices so reconciliation shows open POs
    unbilled_pos = DirectPurchaseOrder.objects.filter(invoices__isnull=True).prefetch_related("grns__items", "items")
    open_po_rows = []
    for po in unbilled_pos:
        ordered_qty = sum((i.quantity for i in po.items.all()), Decimal("0.00"))
        accepted_qty = Decimal("0.00")
        for g in po.grns.all():
            for gi in g.items.all():
                accepted_qty += gi.accepted_qty
        open_po_rows.append({
            "po_id": po.id,
            "po_number": po.po_number,
            "vendor_name": po.vendor_name,
            "po_total": str(po.grand_total.quantize(Decimal("0.01"))),
            "ordered_qty": str(ordered_qty.quantize(Decimal("0.01"))),
            "grn_count": po.grns.count(),
            "grn_accepted_qty": str(accepted_qty.quantize(Decimal("0.01"))),
            "status": po.status,
        })

    return Response({
        "summary": {
            "total_invoices": len(rows),
            "total_invoiced": str(total_invoiced.quantize(Decimal("0.01"))),
            "total_paid": str(total_paid_all.quantize(Decimal("0.01"))),
            "total_outstanding": str(total_outstanding.quantize(Decimal("0.01"))),
            "settled_count": settled_count,
            "matched_count": matched_count,
        },
        "ledger": rows,
        "unbilled_pos": open_po_rows,
    })
