from decimal import Decimal
import json
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.models import UserProfile
from core.pdf_parser import extract_invoice_fields_from_pdf
from core.permissions import (
    BlockAdminLiteFromProcurement,
    RolePermission,
    get_user_department,
    get_user_role,
)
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
)
from procurement.pdf_generator import (
    generate_cs_pdf,
    generate_po_pdf,
    generate_pr_pdf,
    generate_rfq_pdf,
)
from procurement.serializers import (
    ComparativeStatementSerializer,
    ProcurementAuditLogSerializer,
    ProcurementGRNSerializer,
    ProcurementNotificationSerializer,
    ProcurementPurchaseOrderSerializer,
    ProcurementSupplierInvoiceSerializer,
    ProcurementUserManagementSerializer,
    PurchaseRequisitionDetailSerializer,
    PurchaseRequisitionListSerializer,
    RFQSerializer,
    StockItemSerializer,
    StockTransactionSerializer,
    VendorQuotationSerializer,
    VendorSerializer,
)
from procurement.three_way_match import run_three_way_match
from procurement.utils import assert_pr_access, log_audit, log_workflow, notify_role


def _require_roles(user, allowed_roles, message="You do not have permission for this action."):
    role = get_user_role(user)
    if role == UserProfile.ROLE_ADMIN_LITE:
        raise PermissionDenied("ADMIN_LITE is restricted from Procurement endpoints.")
    if role not in allowed_roles:
        raise PermissionDenied(message)


def _parse_json_field(val, default):
    if val is None:
        return default
    if isinstance(val, (list, dict)):
        return val
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return default
        return json.loads(val)
    return default


class ProcurementUserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.select_related("profile").all().order_by("id")
    serializer_class = ProcurementUserManagementSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement, RolePermission]
    allowed_roles = {UserProfile.ROLE_ADMIN}


@api_view(["GET"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def list_procurement_officers(request):
    _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_HEAD})
    officers = User.objects.filter(profile__role=UserProfile.ROLE_PROCUREMENT_OFFICER, is_active=True).select_related("profile")
    data = [
        {
            "id": u.id,
            "username": u.username,
            "full_name": u.get_full_name() or u.username,
            "email": u.email,
            "department": u.profile.department if hasattr(u, "profile") else "",
        }
        for u in officers
    ]
    return Response(data)


class VendorViewSet(viewsets.ModelViewSet):
    queryset = Vendor.objects.all().order_by("name")
    serializer_class = VendorSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_REQUESTER,
        UserProfile.ROLE_HOD,
        UserProfile.ROLE_PROCUREMENT_HEAD,
        UserProfile.ROLE_PROCUREMENT_OFFICER,
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }
    write_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_PROCUREMENT_HEAD,
        UserProfile.ROLE_PROCUREMENT_OFFICER,
    }

    def get_queryset(self):
        qs = super().get_queryset()
        search = (self.request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(vendor_code__icontains=search)
                | Q(name__icontains=search)
                | Q(gstin__icontains=search)
                | Q(category__icontains=search)
            )
        return qs


class StockItemViewSet(viewsets.ModelViewSet):
    queryset = StockItem.objects.prefetch_related("transactions").all().order_by("item_code")
    serializer_class = StockItemSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement, RolePermission]
    read_roles = {
        UserProfile.ROLE_ADMIN,
        UserProfile.ROLE_REQUESTER,
        UserProfile.ROLE_HOD,
        UserProfile.ROLE_PROCUREMENT_HEAD,
        UserProfile.ROLE_PROCUREMENT_OFFICER,
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }
    write_roles = {UserProfile.ROLE_ADMIN, UserProfile.ROLE_STORE_USER}

    @action(detail=False, methods=["get"], url_path="transactions")
    def transactions(self, request):
        txs = StockTransaction.objects.select_related("stock_item", "performed_by").all()[:100]
        return Response(StockTransactionSerializer(txs, many=True).data)


class PurchaseRequisitionViewSet(viewsets.ModelViewSet):
    queryset = PurchaseRequisition.objects.select_related(
        "requester", "assigned_officer", "hod_approved_by", "final_hod_approved_by"
    ).prefetch_related("line_items").all()
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_serializer_class(self):
        if self.action == "list":
            return PurchaseRequisitionListSerializer
        return PurchaseRequisitionDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        role = get_user_role(user)

        if self.action == "list":
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(assigned_officer=user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(user)
                qs = qs.filter(department__iexact=dept) if dept else qs.none()
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(requester=user)
            elif role == UserProfile.ROLE_PROCUREMENT_HEAD:
                qs = qs.filter(Q(current_stage__gte=3) | Q(assignments__isnull=False)).distinct()

        params = self.request.query_params
        search = (params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(pr_number__icontains=search)
                | Q(title__icontains=search)
                | Q(department__icontains=search)
                | Q(requester__username__icontains=search)
            )
        status_filter = (params.get("status") or "").strip()
        if status_filter:
            qs = qs.filter(status=status_filter)
        dept_filter = (params.get("department") or "").strip()
        if dept_filter:
            qs = qs.filter(department__iexact=dept_filter)
        stage_filter = (params.get("stage") or "").strip()
        if stage_filter.isdigit():
            qs = qs.filter(current_stage=int(stage_filter))
        priority_filter = (params.get("priority") or "").strip()
        if priority_filter:
            qs = qs.filter(priority=priority_filter)
        if params.get("queue") == "true":
            qs = qs.filter(status=PurchaseRequisition.STATUS_HOD_APPROVED)
        return qs

    def list(self, request, *args, **kwargs):
        qs = self.get_queryset()
        page = request.query_params.get("page")
        page_size = request.query_params.get("page_size")
        if page is not None:
            try:
                p = max(1, int(page))
                ps = min(100, max(1, int(page_size or 10)))
            except ValueError:
                p, ps = 1, 10
            total = qs.count()
            start = (p - 1) * ps
            items = qs[start : start + ps]
            serializer = self.get_serializer(items, many=True)
            return Response({
                "count": total,
                "page": p,
                "page_size": ps,
                "total_pages": max(1, (total + ps - 1) // ps),
                "results": serializer.data,
            })
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    def retrieve(self, request, *args, **kwargs):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    def create(self, request, *args, **kwargs):
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_REQUESTER},
            "Only Requester or Admin can create Purchase Requisitions.",
        )
        submit_now = bool(request.data.get("submit", False))
        serializer = PurchaseRequisitionDetailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pr = serializer.save(requester=request.user, current_stage=1, status=PurchaseRequisition.STATUS_DRAFT)

        log_audit(
            pr=pr,
            actor=request.user,
            action="PR Created",
            stage=1,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
            remarks=f"Created PR {pr.pr_number} as Draft",
        )

        if submit_now:
            if pr.line_items.count() == 0:
                return Response(
                    {"detail": "At least one line item is required to submit a PR."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            self._submit_pr_to_hod(pr, request.user)

        return Response(PurchaseRequisitionDetailSerializer(pr).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        role = get_user_role(request.user)
        if role not in {UserProfile.ROLE_ADMIN, UserProfile.ROLE_REQUESTER}:
            raise PermissionDenied("Only the Requester or Admin can edit a PR.")
        if role == UserProfile.ROLE_REQUESTER and pr.requester_id != request.user.id:
            raise PermissionDenied("You can only edit your own PR.")
        if pr.status not in {PurchaseRequisition.STATUS_DRAFT, PurchaseRequisition.STATUS_CLARIFICATION}:
            return Response(
                {"detail": "Only Draft or Clarification Requested PRs can be edited."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        partial = kwargs.pop("partial", False)
        serializer = PurchaseRequisitionDetailSerializer(pr, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        pr = serializer.save()
        log_audit(
            pr=pr,
            actor=request.user,
            action="PR Updated",
            stage=pr.current_stage,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
        )
        if request.data.get("submit"):
            if pr.line_items.count() == 0:
                return Response(
                    {"detail": "At least one line item is required to submit a PR."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            self._submit_pr_to_hod(pr, request.user)
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    def _submit_pr_to_hod(self, pr, user):
        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 2
        pr.status = PurchaseRequisition.STATUS_PENDING_HOD
        pr.save(update_fields=["current_stage", "status", "updated_at"])
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=2,
            from_status=old_status,
            to_status=pr.status,
            action="Submitted PR to HOD",
            actor=user,
        )
        log_audit(
            pr=pr,
            actor=user,
            action="PR Submitted to HOD",
            stage=2,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
        )
        notify_role(
            target_role=UserProfile.ROLE_HOD,
            target_department=pr.department,
            pr=pr,
            title=f"PR {pr.pr_number} Awaiting HOD Approval",
            message=f"{pr.title} ({pr.department}) submitted by {user.username} for Stage 2 approval.",
            severity="info",
        )

    @action(detail=True, methods=["post"], url_path="submit")
    def submit_pr(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_REQUESTER})
        if pr.status not in {PurchaseRequisition.STATUS_DRAFT, PurchaseRequisition.STATUS_CLARIFICATION}:
            return Response({"detail": "PR is not in Draft or Clarification state."}, status=status.HTTP_400_BAD_REQUEST)
        if pr.line_items.count() == 0:
            return Response({"detail": "At least one line item is required before submission."}, status=status.HTTP_400_BAD_REQUEST)
        self._submit_pr_to_hod(pr, request.user)
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        pdf_bytes = generate_pr_pdf(pr)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{pr.pr_number}.pdf"'
        return resp

    @action(detail=True, methods=["post"], url_path="hod-decision")
    def hod_decision(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_HOD}, "Only HOD or Admin can perform Stage 2 PR approval.")
        if pr.current_stage != 2 or pr.status != PurchaseRequisition.STATUS_PENDING_HOD:
            return Response({"detail": "PR is not pending Stage 2 HOD approval."}, status=status.HTTP_400_BAD_REQUEST)

        decision = (request.data.get("decision") or "").lower().strip()
        remarks = (request.data.get("remarks") or "").strip()
        if decision not in {"approve", "reject", "clarify"}:
            return Response({"detail": "Invalid decision. Must be approve, reject, or clarify."}, status=status.HTTP_400_BAD_REQUEST)
        if decision in {"reject", "clarify"} and not remarks:
            return Response({"detail": "Remarks / reason are mandatory when rejecting or requesting clarification."}, status=status.HTTP_400_BAD_REQUEST)

        old_stage, old_status = pr.current_stage, pr.status
        pr.hod_approved_by = request.user
        pr.hod_approved_at = timezone.now()
        pr.hod_remarks = remarks

        if decision == "approve":
            pr.current_stage = 3
            pr.status = PurchaseRequisition.STATUS_HOD_APPROVED
            notify_role(
                target_role=UserProfile.ROLE_PROCUREMENT_HEAD,
                pr=pr,
                title=f"PR {pr.pr_number} Approved by HOD",
                message=f"PR {pr.pr_number} ({pr.department}) is now in Procurement Team Queue for officer assignment.",
                severity="success",
            )
            action_label = "HOD Approved PR"
        elif decision == "reject":
            pr.status = PurchaseRequisition.STATUS_REJECTED
            notify_role(
                recipient=pr.requester,
                pr=pr,
                title=f"PR {pr.pr_number} Rejected by HOD",
                message=f"Reason: {remarks}",
                severity="error",
            )
            action_label = "HOD Rejected PR"
        else:
            pr.current_stage = 1
            pr.status = PurchaseRequisition.STATUS_CLARIFICATION
            notify_role(
                recipient=pr.requester,
                pr=pr,
                title=f"PR {pr.pr_number} Clarification Requested",
                message=f"HOD requested clarification: {remarks}",
                severity="warning",
            )
            action_label = "HOD Requested Clarification"

        pr.save()
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=pr.current_stage,
            from_status=old_status,
            to_status=pr.status,
            action=action_label,
            actor=request.user,
            remarks=remarks,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action=action_label,
            stage=pr.current_stage,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
            remarks=remarks,
        )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["post"], url_path="assign-officer")
    def assign_officer(self, request, pk=None):
        pr = self.get_object()
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_HEAD},
            "Only Procurement Head or Admin can assign Procurement Officers.",
        )
        if pr.current_stage < 3 or pr.status in {PurchaseRequisition.STATUS_REJECTED, PurchaseRequisition.STATUS_COMPLETE}:
            return Response(
                {"detail": "PR must be HOD Approved (Stage 3+) and not Rejected/Complete to assign an officer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        officer_id = request.data.get("officer_id")
        try:
            officer = User.objects.select_related("profile").get(pk=officer_id)
        except (User.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Procurement Officer user not found."}, status=status.HTTP_404_NOT_FOUND)

        if get_user_role(officer) != UserProfile.ROLE_PROCUREMENT_OFFICER:
            return Response(
                {"detail": "Selected user must have the PROCUREMENT_OFFICER role."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        priority = request.data.get("priority") or pr.priority
        instructions = (request.data.get("instructions") or "").strip()
        target_date = request.data.get("target_date") or None

        is_reassignment = pr.assigned_officer_id is not None
        OfficerAssignment.objects.filter(purchase_requisition=pr, status="Active").update(status="Reassigned")

        assignment = OfficerAssignment.objects.create(
            purchase_requisition=pr,
            officer=officer,
            assigned_by=request.user,
            priority=priority,
            instructions=instructions,
            target_date=target_date,
            status="Active",
        )

        old_stage, old_status = pr.current_stage, pr.status
        pr.assigned_officer = officer
        if pr.current_stage <= 4:
            pr.current_stage = 4
            pr.status = PurchaseRequisition.STATUS_ASSIGNED
        pr.save(update_fields=["assigned_officer", "current_stage", "status", "updated_at"])

        action_label = "Officer Reassigned" if is_reassignment else "Officer Assigned"
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=pr.current_stage,
            from_status=old_status,
            to_status=pr.status,
            action=f"{action_label}: {officer.username}",
            actor=request.user,
            remarks=instructions,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action=action_label,
            stage=4,
            entity_type="OfficerAssignment",
            entity_id=assignment.id,
            details={"officer_id": officer.id, "officer": officer.username, "priority": priority},
            remarks=instructions,
        )
        notify_role(
            recipient=officer,
            pr=pr,
            title=f"Assigned PR {pr.pr_number}",
            message=f"You have been assigned PR {pr.pr_number} ({pr.title}) with priority {priority}.",
            severity="info",
        )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["post"], url_path="advance-to-tech-eval")
    def advance_to_tech_eval(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_OFFICER})
        if pr.quotations.count() == 0:
            return Response({"detail": "Upload at least one vendor quotation before starting Technical Evaluation."}, status=status.HTTP_400_BAD_REQUEST)

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 6
        pr.status = PurchaseRequisition.STATUS_TECH_EVAL
        pr.save(update_fields=["current_stage", "status", "updated_at"])
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=6,
            from_status=old_status,
            to_status=pr.status,
            action="Advanced to Stage 6 Technical Evaluation",
            actor=request.user,
        )
        log_audit(pr=pr, actor=request.user, action="Moved to Technical Evaluation", stage=6, entity_type="PurchaseRequisition", entity_id=pr.id)
        notify_role(
            recipient=pr.requester,
            pr=pr,
            title=f"PR {pr.pr_number} Ready for Technical Evaluation",
            message=f"Please evaluate the {pr.quotations.count()} quotation(s) on 7 technical criteria.",
            severity="info",
        )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["post"], url_path="advance-to-cs")
    def advance_to_cs(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ACCOUNTANT})
        accepted_quotes = pr.quotations.filter(technical_status="Technically Accepted")
        if not accepted_quotes.exists():
            return Response({"detail": "No Technically Accepted quotations exist."}, status=status.HTTP_400_BAD_REQUEST)
        pending_comm = accepted_quotes.filter(commercial_status="Pending")
        if pending_comm.exists():
            return Response(
                {"detail": "All Technically Accepted quotations must complete Stage 7 Commercial Evaluation first."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 8
        pr.status = PurchaseRequisition.STATUS_CS
        pr.save(update_fields=["current_stage", "status", "updated_at"])
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=8,
            from_status=old_status,
            to_status=pr.status,
            action="Commercial Evaluation Completed -> Comparative Statement",
            actor=request.user,
        )
        log_audit(pr=pr, actor=request.user, action="Commercial Evaluation Completed", stage=8, entity_type="PurchaseRequisition", entity_id=pr.id)
        if pr.assigned_officer:
            notify_role(
                recipient=pr.assigned_officer,
                pr=pr,
                title=f"PR {pr.pr_number} Ready for Comparative Statement",
                message="Commercial evaluation is complete. Prepare Stage 8 Comparative Statement.",
                severity="info",
            )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["post"], url_path="comparative-statement")
    def create_comparative_statement(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_OFFICER})
        if pr.current_stage not in {7, 8, 9} and pr.status not in {
            PurchaseRequisition.STATUS_CS,
            PurchaseRequisition.STATUS_REVISED_CS,
            PurchaseRequisition.STATUS_COMM_EVAL,
        }:
            return Response({"detail": "PR is not at Stage 8 Comparative Statement."}, status=status.HTTP_400_BAD_REQUEST)

        accepted_quotes = pr.quotations.filter(technical_status="Technically Accepted").select_related("vendor").order_by("total_landed_cost")
        if not accepted_quotes.exists():
            return Response({"detail": "No Technically Accepted quotations available for Comparative Statement."}, status=status.HTTP_400_BAD_REQUEST)

        rec_quote_id = request.data.get("recommended_quotation_id")
        justification = (request.data.get("selection_justification") or "").strip()
        if not rec_quote_id:
            return Response({"detail": "Officer must manually select a recommended quotation (L1 is highlighted, never auto-selected)."}, status=status.HTTP_400_BAD_REQUEST)
        if not justification:
            return Response({"detail": "selection_justification is mandatory when submitting a Comparative Statement."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            rec_quote = accepted_quotes.get(pk=rec_quote_id)
        except VendorQuotation.DoesNotExist:
            return Response({"detail": "Recommended quotation must belong to this PR and be Technically Accepted."}, status=status.HTTP_400_BAD_REQUEST)

        l1_quote = accepted_quotes.first()
        snapshot = [
            {
                "quotation_id": q.id,
                "quotation_number": q.quotation_number,
                "vendor_id": q.vendor_id,
                "vendor_name": q.vendor.name,
                "gross_amount": str(q.gross_amount),
                "discount_amount": str(q.discount_amount),
                "gst_amount": str(q.gst_amount),
                "other_taxes": str(q.other_taxes),
                "freight_charges": str(q.freight_charges),
                "installation_charges": str(q.installation_charges),
                "other_charges": str(q.other_charges),
                "total_landed_cost": str(q.total_landed_cost),
                "delivery_days": q.delivery_days,
                "is_l1": q.id == l1_quote.id,
                "is_recommended": q.id == rec_quote.id,
            }
            for q in accepted_quotes
        ]

        cs = ComparativeStatement.objects.create(
            purchase_requisition=pr,
            prepared_by=request.user,
            lowest_landed_vendor=l1_quote.vendor,
            recommended_vendor=rec_quote.vendor,
            recommended_quotation=rec_quote,
            selection_justification=justification,
            comparison_snapshot=snapshot,
            status="Submitted",
        )

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 9
        pr.status = PurchaseRequisition.STATUS_PENDING_PROC_HEAD
        pr.save(update_fields=["current_stage", "status", "updated_at"])

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=9,
            from_status=old_status,
            to_status=pr.status,
            action=f"Submitted Comparative Statement {cs.cs_number}",
            actor=request.user,
            remarks=justification,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action="Comparative Statement Submitted",
            stage=9,
            entity_type="ComparativeStatement",
            entity_id=cs.id,
            details={"l1_vendor": l1_quote.vendor.name, "recommended_vendor": rec_quote.vendor.name},
            remarks=justification,
        )
        notify_role(
            target_role=UserProfile.ROLE_PROCUREMENT_HEAD,
            pr=pr,
            title=f"CS {cs.cs_number} Awaiting Procurement Approval",
            message=f"Officer {request.user.username} recommended {rec_quote.vendor.name} for PR {pr.pr_number}.",
            severity="info",
        )
        return Response(ComparativeStatementSerializer(cs).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="final-hod-decision")
    def final_hod_decision(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_HOD}, "Only HOD or Admin can perform Stage 10 Final HOD Vendor Approval.")
        if pr.current_stage != 10 or pr.status != PurchaseRequisition.STATUS_PENDING_FINAL_HOD:
            return Response({"detail": "PR is not pending Stage 10 Final HOD Approval."}, status=status.HTTP_400_BAD_REQUEST)

        decision = (request.data.get("decision") or "").lower().strip()
        remarks = (request.data.get("remarks") or "").strip()
        if decision not in {"approve", "reject", "clarify"}:
            return Response({"detail": "Decision must be approve, reject, or clarify."}, status=status.HTTP_400_BAD_REQUEST)
        if decision in {"reject", "clarify"} and not remarks:
            return Response({"detail": "Remarks are mandatory for reject or clarify."}, status=status.HTTP_400_BAD_REQUEST)

        old_stage, old_status = pr.current_stage, pr.status
        pr.final_hod_approved_by = request.user
        pr.final_hod_approved_at = timezone.now()
        pr.final_hod_remarks = remarks

        if decision == "approve":
            pr.final_hod_approval_status = "Approved"
            pr.current_stage = 11
            pr.status = PurchaseRequisition.STATUS_FINAL_HOD_APPROVED
            action_label = "Final HOD Vendor Approval Granted (PO Unlocked)"
            if pr.assigned_officer:
                notify_role(
                    recipient=pr.assigned_officer,
                    pr=pr,
                    title=f"PR {pr.pr_number} Final HOD Approved - PO Unlocked",
                    message="You can now create and issue the Purchase Order in Stage 11.",
                    severity="success",
                )
        elif decision == "reject":
            pr.final_hod_approval_status = "Rejected"
            pr.status = PurchaseRequisition.STATUS_REJECTED
            action_label = "Final HOD Rejected Vendor Selection"
            notify_role(
                target_role=UserProfile.ROLE_PROCUREMENT_HEAD,
                pr=pr,
                title=f"PR {pr.pr_number} Final HOD Rejected",
                message=f"Reason: {remarks}",
                severity="error",
            )
        else:
            pr.final_hod_approval_status = "Clarification Requested"
            pr.current_stage = 8
            pr.status = PurchaseRequisition.STATUS_REVISED_CS
            action_label = "Final HOD Requested Clarification / CS Revision"
            if pr.assigned_officer:
                notify_role(
                    recipient=pr.assigned_officer,
                    pr=pr,
                    title=f"PR {pr.pr_number} Final HOD Clarification",
                    message=f"HOD requested clarification: {remarks}",
                    severity="warning",
                )

        pr.save()
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=pr.current_stage,
            from_status=old_status,
            to_status=pr.status,
            action=action_label,
            actor=request.user,
            remarks=remarks,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action=action_label,
            stage=pr.current_stage,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
            remarks=remarks,
        )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)

    @action(detail=True, methods=["post"], url_path="create-po")
    def create_po(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_OFFICER})

        # Backend block until final_hod_approval_status == "Approved"
        if pr.final_hod_approval_status != "Approved":
            return Response(
                {
                    "detail": (
                        "Stage 11 Purchase Order creation is blocked until Stage 10 "
                        "final_hod_approval_status is 'Approved'."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        approved_cs = pr.comparative_statements.filter(status="Approved").order_by("-created_at").first()
        if not approved_cs or not approved_cs.recommended_quotation:
            return Response({"detail": "An approved Comparative Statement with a recommended quotation is required."}, status=status.HTTP_400_BAD_REQUEST)

        quote = approved_cs.recommended_quotation
        vendor = approved_cs.recommended_vendor

        net_basic = max(Decimal("0.00"), quote.gross_amount - quote.discount_amount)
        gst_amt = quote.gst_amount
        other_charges = quote.other_taxes + quote.freight_charges + quote.installation_charges + quote.other_charges
        grand_total = quote.total_landed_cost

        delivery_date = request.data.get("delivery_date") or None
        delivery_address = request.data.get("delivery_address") or "Central Warehouse, Enterprise Campus"
        payment_terms = request.data.get("payment_terms") or quote.payment_terms

        po = ProcurementPurchaseOrder.objects.create(
            purchase_requisition=pr,
            comparative_statement=approved_cs,
            vendor=vendor,
            quotation=quote,
            delivery_date=delivery_date,
            payment_terms=payment_terms,
            delivery_address=delivery_address,
            net_basic_price=net_basic,
            gst_amount=gst_amt,
            other_charges=other_charges,
            grand_total=grand_total,
            status="Issued",
            issued_by=request.user,
            issued_at=timezone.now(),
        )

        q_items = list(quote.items.all())
        if q_items:
            for qi in q_items:
                pr_item = qi.pr_line_item
                ProcurementPOItem.objects.create(
                    purchase_order=po,
                    pr_line_item=pr_item,
                    stock_item=pr_item.stock_item if pr_item else None,
                    item_code=pr_item.item_code if pr_item else "",
                    item_name=qi.item_name,
                    unit=pr_item.unit if pr_item else "Nos",
                    quantity=qi.quantity,
                    unit_price=qi.unit_price,
                    tax_percent=qi.tax_percent,
                )
        else:
            # Scale PR items proportionally if quote didn't break down line items
            pr_items = list(pr.line_items.all())
            pr_est = sum((i.estimated_total for i in pr_items), Decimal("0.00"))
            ratio = (net_basic / pr_est) if pr_est > 0 else Decimal("1.00")
            for pi in pr_items:
                unit_p = (pi.estimated_unit_price * ratio).quantize(Decimal("0.01"))
                ProcurementPOItem.objects.create(
                    purchase_order=po,
                    pr_line_item=pi,
                    stock_item=pi.stock_item,
                    item_code=pi.item_code,
                    item_name=pi.item_name,
                    unit=pi.unit,
                    quantity=pi.quantity,
                    unit_price=unit_p,
                    tax_percent=Decimal("18.00"),
                )

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 12
        pr.status = PurchaseRequisition.STATUS_PO_ISSUED
        pr.save(update_fields=["current_stage", "status", "updated_at"])

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=12,
            from_status=old_status,
            to_status=pr.status,
            action=f"Purchase Order {po.po_number} Issued",
            actor=request.user,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action="Procurement PO Created & Issued",
            stage=11,
            entity_type="ProcurementPurchaseOrder",
            entity_id=po.id,
            details={"po_number": po.po_number, "vendor": vendor.name, "grand_total": str(grand_total)},
        )
        notify_role(
            target_role=UserProfile.ROLE_STORE_USER,
            pr=pr,
            title=f"PO {po.po_number} Issued - Awaiting Delivery",
            message=f"PO {po.po_number} for {vendor.name} is ready for Stage 12 Goods Receipt.",
            severity="info",
        )
        notify_role(
            target_role=UserProfile.ROLE_ACCOUNTANT,
            pr=pr,
            title=f"PO {po.po_number} Issued",
            message=f"PO {po.po_number} issued for INR {grand_total}.",
            severity="info",
        )
        return Response(ProcurementPurchaseOrderSerializer(po).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="complete")
    def complete_process(self, request, pk=None):
        pr = self.get_object()
        assert_pr_access(request.user, pr)
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_HEAD, UserProfile.ROLE_ACCOUNTANT},
            "Only Admin, Procurement Head, or Accountant can mark PR Process Complete.",
        )
        if pr.status not in {PurchaseRequisition.STATUS_INVOICE_MATCHED}:
            return Response(
                {"detail": "PR can only be marked Process Complete after Stage 13 Invoice 3-Way Match succeeds."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 14
        pr.status = PurchaseRequisition.STATUS_COMPLETE
        pr.completed_at = timezone.now()
        pr.save(update_fields=["current_stage", "status", "completed_at", "updated_at"])

        OfficerAssignment.objects.filter(purchase_requisition=pr, status="Active").update(
            status="Completed",
            completed_at=timezone.now(),
        )
        pr.purchase_orders.update(status="Closed")

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=14,
            from_status=old_status,
            to_status=pr.status,
            action="Procurement Process Completed (Stage 14)",
            actor=request.user,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action="Process Complete",
            stage=14,
            entity_type="PurchaseRequisition",
            entity_id=pr.id,
        )
        notify_role(
            recipient=pr.requester,
            pr=pr,
            title=f"PR {pr.pr_number} Process Complete",
            message="All 14 procurement stages including GRN and 3-way invoice matching are complete.",
            severity="success",
        )
        return Response(PurchaseRequisitionDetailSerializer(pr).data)


class RFQViewSet(viewsets.ModelViewSet):
    queryset = RFQ.objects.select_related("purchase_requisition", "created_by").prefetch_related("invited_vendors__vendor").all()
    serializer_class = RFQSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                if dept:
                    qs = qs.filter(purchase_requisition__department__iexact=dept)
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        pr_id = self.request.query_params.get("pr_id")
        if pr_id:
            qs = qs.filter(purchase_requisition_id=pr_id)
        return qs

    def retrieve(self, request, *args, **kwargs):
        rfq = self.get_object()
        assert_pr_access(request.user, rfq.purchase_requisition)
        return Response(RFQSerializer(rfq).data)

    def create(self, request, *args, **kwargs):
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_OFFICER})
        pr_id = request.data.get("purchase_requisition")
        try:
            pr = PurchaseRequisition.objects.get(pk=pr_id)
        except (PurchaseRequisition.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Purchase Requisition not found."}, status=status.HTTP_404_NOT_FOUND)
        assert_pr_access(request.user, pr)
        if pr.current_stage < 4:
            return Response({"detail": "PR must be assigned to an officer before dispatching an RFQ."}, status=status.HTTP_400_BAD_REQUEST)

        vendor_ids = request.data.get("vendor_ids") or []
        if not vendor_ids:
            return Response({"detail": "Select at least one vendor for the RFQ."}, status=status.HTTP_400_BAD_REQUEST)

        deadline_raw = request.data.get("submission_deadline")
        deadline = parse_datetime(str(deadline_raw)) if deadline_raw else None
        if not deadline:
            return Response({"detail": "Valid ISO submission_deadline is required."}, status=status.HTTP_400_BAD_REQUEST)
        if timezone.is_naive(deadline):
            deadline = timezone.make_aware(deadline)

        rfq = RFQ.objects.create(
            purchase_requisition=pr,
            title=request.data.get("title") or f"RFQ for {pr.pr_number}: {pr.title}",
            submission_deadline=deadline,
            terms_and_conditions=request.data.get("terms_and_conditions") or "Standard delivery & GST compliance terms apply.",
            status="Dispatched",
            created_by=request.user,
        )
        for vid in vendor_ids:
            try:
                v = Vendor.objects.get(pk=vid)
                RFQVendor.objects.get_or_create(rfq=rfq, vendor=v)
            except Vendor.DoesNotExist:
                pass

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 5
        pr.status = PurchaseRequisition.STATUS_RFQ_DISPATCHED
        pr.save(update_fields=["current_stage", "status", "updated_at"])

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=5,
            from_status=old_status,
            to_status=pr.status,
            action=f"Dispatched RFQ {rfq.rfq_number} to {rfq.invited_vendors.count()} vendors",
            actor=request.user,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action="RFQ Created & Dispatched",
            stage=5,
            entity_type="RFQ",
            entity_id=rfq.id,
            details={"rfq_number": rfq.rfq_number, "vendor_count": rfq.invited_vendors.count()},
        )
        return Response(RFQSerializer(rfq).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        rfq = self.get_object()
        assert_pr_access(request.user, rfq.purchase_requisition)
        pdf_bytes = generate_rfq_pdf(rfq)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{rfq.rfq_number}.pdf"'
        return resp

    @action(detail=True, methods=["post"], url_path="allow-late")
    def allow_late(self, request, pk=None):
        rfq = self.get_object()
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_HEAD},
            "Only Procurement Head or Admin can permit late RFQ submissions.",
        )
        reason = (request.data.get("reason") or "").strip()
        if not reason:
            return Response({"detail": "Reason is mandatory when permitting late RFQ submission."}, status=status.HTTP_400_BAD_REQUEST)
        rfq.allow_late_submission = True
        rfq.late_submission_approved_by = request.user
        rfq.late_submission_reason = reason
        rfq.save(update_fields=["allow_late_submission", "late_submission_approved_by", "late_submission_reason"])
        log_audit(
            pr=rfq.purchase_requisition,
            actor=request.user,
            action="Permitted Late RFQ Submission",
            stage=5,
            entity_type="RFQ",
            entity_id=rfq.id,
            remarks=reason,
        )
        return Response(RFQSerializer(rfq).data)


class VendorQuotationViewSet(viewsets.ModelViewSet):
    queryset = VendorQuotation.objects.select_related("rfq", "purchase_requisition", "vendor").prefetch_related("items", "corrections").all()
    serializer_class = VendorQuotationSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                if dept:
                    qs = qs.filter(purchase_requisition__department__iexact=dept)
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        pr_id = self.request.query_params.get("pr_id")
        if pr_id:
            qs = qs.filter(purchase_requisition_id=pr_id)
        return qs

    def retrieve(self, request, *args, **kwargs):
        q = self.get_object()
        assert_pr_access(request.user, q.purchase_requisition)
        return Response(VendorQuotationSerializer(q).data)

    def create(self, request, *args, **kwargs):
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_OFFICER})
        rfq_id = request.data.get("rfq")
        vendor_id = request.data.get("vendor")
        try:
            rfq = RFQ.objects.select_related("purchase_requisition").get(pk=rfq_id)
            vendor = Vendor.objects.get(pk=vendor_id)
        except (RFQ.DoesNotExist, Vendor.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Valid RFQ and Vendor are required."}, status=status.HTTP_404_NOT_FOUND)

        pr = rfq.purchase_requisition
        assert_pr_access(request.user, pr)

        # Enforce submission_deadline unless allow_late_submission is approved by PROCUREMENT_HEAD
        now = timezone.now()
        is_late = now > rfq.submission_deadline
        if is_late and not rfq.allow_late_submission:
            return Response(
                {
                    "detail": (
                        f"RFQ {rfq.rfq_number} submission deadline ({rfq.submission_deadline.strftime('%Y-%m-%d %H:%M')}) "
                        "has passed. Procurement Head must approve allow_late_submission first."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        q_number = (request.data.get("quotation_number") or "").strip() or f"QTN-{rfq.id}-{vendor.id}-{int(now.timestamp()) % 10000}"

        def dec(key, default="0.00"):
            try:
                return Decimal(str(request.data.get(key, default) or default))
            except Exception:
                return Decimal(default)

        quote = VendorQuotation.objects.create(
            quotation_number=q_number,
            rfq=rfq,
            purchase_requisition=pr,
            vendor=vendor,
            submitted_at=now,
            is_late_submission=is_late,
            quote_pdf=request.FILES.get("quote_pdf"),
            validity_days=int(request.data.get("validity_days") or 30),
            delivery_days=int(request.data.get("delivery_days") or 14),
            payment_terms=request.data.get("payment_terms") or "Net 30 Days",
            warranty_terms=request.data.get("warranty_terms") or "12 Months Standard Warranty",
            gross_amount=dec("gross_amount"),
            discount_amount=dec("discount_amount"),
            gst_amount=dec("gst_amount"),
            other_taxes=dec("other_taxes"),
            freight_charges=dec("freight_charges"),
            installation_charges=dec("installation_charges"),
            other_charges=dec("other_charges"),
            uploaded_by=request.user,
        )

        items_data = _parse_json_field(request.data.get("items"), [])
        for it in items_data:
            QuotationLineItem.objects.create(
                quotation=quote,
                pr_line_item_id=it.get("pr_line_item"),
                item_name=it.get("item_name", "Item"),
                quantity=Decimal(str(it.get("quantity", 1))),
                unit_price=Decimal(str(it.get("unit_price", 0))),
                tax_percent=Decimal(str(it.get("tax_percent", 18))),
            )

        RFQVendor.objects.filter(rfq=rfq, vendor=vendor).update(response_status="Quoted")
        log_audit(
            pr=pr,
            actor=request.user,
            action="Vendor Quotation Uploaded" + (" (Late Approved)" if is_late else ""),
            stage=5,
            entity_type="VendorQuotation",
            entity_id=quote.id,
            details={"vendor": vendor.name, "landed_cost": str(quote.total_landed_cost), "is_late": is_late},
        )
        return Response(VendorQuotationSerializer(quote).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="technical-evaluate")
    def technical_evaluate(self, request, pk=None):
        quote = self.get_object()
        pr = quote.purchase_requisition
        assert_pr_access(request.user, pr)
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_REQUESTER},
            "Only the PR Requester or Admin can perform Stage 6 Technical Evaluation.",
        )
        if get_user_role(request.user) == UserProfile.ROLE_REQUESTER and pr.requester_id != request.user.id:
            raise PermissionDenied("Requesters can only evaluate quotations for their own PRs.")

        criteria = [
            ("spec_compliance_status", "spec_compliance_remarks", "Technical Specification Compliance"),
            ("quality_standards_status", "quality_standards_remarks", "Quality & Standards Certification"),
            ("delivery_feasibility_status", "delivery_feasibility_remarks", "Delivery Timeline Feasibility"),
            ("warranty_support_status", "warranty_support_remarks", "Warranty & After-Sales Support"),
            ("vendor_capability_status", "vendor_capability_remarks", "Vendor Technical Capability"),
            ("compatibility_status", "compatibility_remarks", "Compatibility / Integration Readiness"),
            ("safety_regulatory_status", "safety_regulatory_remarks", "Safety / Regulatory Compliance"),
        ]
        eval_payload = {}
        for status_key, remarks_key, label in criteria:
            st = (request.data.get(status_key) or "").strip()
            rm = (request.data.get(remarks_key) or "").strip()
            if st not in {"Pass", "Fail", "Conditional"}:
                return Response({"detail": f"Invalid status for {label}. Must be Pass, Fail, or Conditional."}, status=status.HTTP_400_BAD_REQUEST)
            if not rm:
                return Response({"detail": f"Remarks are mandatory for criterion: {label}."}, status=status.HTTP_400_BAD_REQUEST)
            eval_payload[status_key] = st
            eval_payload[remarks_key] = rm

        overall_status = (request.data.get("overall_status") or "").strip()
        overall_remarks = (request.data.get("overall_remarks") or "").strip()
        if overall_status not in {"Technically Accepted", "Technically Rejected", "Clarification Needed"}:
            return Response({"detail": "Invalid overall_status."}, status=status.HTTP_400_BAD_REQUEST)
        if not overall_remarks:
            return Response({"detail": "overall_remarks is mandatory for Technical Evaluation."}, status=status.HTTP_400_BAD_REQUEST)

        TechnicalEvaluation.objects.update_or_create(
            quotation=quote,
            defaults={
                **eval_payload,
                "overall_status": overall_status,
                "overall_remarks": overall_remarks,
                "evaluated_by": request.user,
            },
        )
        quote.technical_status = overall_status
        quote.technical_remarks = overall_remarks
        quote.technically_evaluated_by = request.user
        quote.technically_evaluated_at = timezone.now()
        quote.save(update_fields=["technical_status", "technical_remarks", "technically_evaluated_by", "technically_evaluated_at"])

        log_audit(
            pr=pr,
            actor=request.user,
            action=f"Technical Evaluation: {quote.vendor.name} -> {overall_status}",
            stage=6,
            entity_type="VendorQuotation",
            entity_id=quote.id,
            remarks=overall_remarks,
        )

        # Check if all quotations on this PR have been evaluated
        all_quotes = pr.quotations.all()
        if all_quotes.exists() and not all_quotes.filter(technical_status="Pending").exists():
            accepted_count = all_quotes.filter(technical_status="Technically Accepted").count()
            old_stage, old_status = pr.current_stage, pr.status
            if accepted_count == 0:
                pr.status = PurchaseRequisition.STATUS_TECH_CLARIFICATION
                pr.save(update_fields=["status", "updated_at"])
                log_workflow(
                    pr=pr,
                    from_stage=old_stage,
                    to_stage=6,
                    from_status=old_status,
                    to_status=pr.status,
                    action="All quotations failed technical acceptance -> Technical Clarification",
                    actor=request.user,
                    remarks=overall_remarks,
                )
                if pr.assigned_officer:
                    notify_role(
                        recipient=pr.assigned_officer,
                        pr=pr,
                        title=f"PR {pr.pr_number} Technical Clarification Required",
                        message="No vendor quotations passed Stage 6 Technical Evaluation.",
                        severity="warning",
                    )
            else:
                pr.current_stage = 7
                pr.status = PurchaseRequisition.STATUS_COMM_EVAL
                pr.save(update_fields=["current_stage", "status", "updated_at"])
                log_workflow(
                    pr=pr,
                    from_stage=old_stage,
                    to_stage=7,
                    from_status=old_status,
                    to_status=pr.status,
                    action=f"Technical Evaluation Complete ({accepted_count} accepted) -> Commercial Evaluation",
                    actor=request.user,
                )
                notify_role(
                    target_role=UserProfile.ROLE_ACCOUNTANT,
                    pr=pr,
                    title=f"PR {pr.pr_number} Ready for Commercial Evaluation",
                    message=f"{accepted_count} quotation(s) technically accepted for Stage 7 Commercial Evaluation.",
                    severity="info",
                )

        fresh_quote = VendorQuotation.objects.select_related("rfq", "purchase_requisition", "vendor").prefetch_related("items", "corrections").get(pk=quote.pk)
        return Response(VendorQuotationSerializer(fresh_quote).data)

    @action(detail=True, methods=["post"], url_path="commercial-evaluate")
    def commercial_evaluate(self, request, pk=None):
        quote = self.get_object()
        pr = quote.purchase_requisition
        assert_pr_access(request.user, pr)
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ACCOUNTANT},
            "Only Accountant or Admin can perform Stage 7 Commercial Evaluation.",
        )
        if quote.technical_status != "Technically Accepted":
            return Response(
                {"detail": "Only Technically Accepted quotations can undergo Stage 7 Commercial Evaluation."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        commercial_fields = [
            "gross_amount",
            "discount_amount",
            "gst_amount",
            "other_taxes",
            "freight_charges",
            "installation_charges",
            "other_charges",
        ]
        changes = []
        for f in commercial_fields:
            if f in request.data and request.data[f] not in (None, ""):
                old_val = getattr(quote, f)
                new_val = Decimal(str(request.data[f])).quantize(Decimal("0.01"))
                if new_val != old_val:
                    changes.append((f, old_val, new_val))

        correction_reason = (request.data.get("correction_reason") or "").strip()
        if changes and not correction_reason:
            return Response(
                {"detail": "correction_reason is mandatory when modifying quotation commercial figures."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for f, old_val, new_val in changes:
            setattr(quote, f, new_val)
            QuotationCorrectionHistory.objects.create(
                quotation=quote,
                field_name=f,
                old_value=str(old_val),
                new_value=str(new_val),
                reason=correction_reason,
                corrected_by=request.user,
            )

        quote.commercial_status = "Corrected" if changes else "Commercially Verified"
        quote.commercial_remarks = (request.data.get("commercial_remarks") or "").strip() or quote.commercial_remarks
        quote.commercially_evaluated_by = request.user
        quote.commercially_evaluated_at = timezone.now()
        quote.save()

        log_audit(
            pr=pr,
            actor=request.user,
            action=f"Commercial Evaluation ({quote.commercial_status}): {quote.vendor.name}",
            stage=7,
            entity_type="VendorQuotation",
            entity_id=quote.id,
            details={"total_landed_cost": str(quote.total_landed_cost), "corrections": len(changes)},
            remarks=correction_reason or quote.commercial_remarks,
        )
        fresh_quote = VendorQuotation.objects.select_related("rfq", "purchase_requisition", "vendor").prefetch_related("items", "corrections").get(pk=quote.pk)
        return Response(VendorQuotationSerializer(fresh_quote).data)


class ComparativeStatementViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ComparativeStatement.objects.select_related(
        "purchase_requisition", "lowest_landed_vendor", "recommended_vendor", "recommended_quotation"
    ).all()
    serializer_class = ComparativeStatementSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                if dept:
                    qs = qs.filter(purchase_requisition__department__iexact=dept)
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        return qs

    def retrieve(self, request, *args, **kwargs):
        cs = self.get_object()
        assert_pr_access(request.user, cs.purchase_requisition)
        return Response(ComparativeStatementSerializer(cs).data)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        cs = self.get_object()
        assert_pr_access(request.user, cs.purchase_requisition)
        pdf_bytes = generate_cs_pdf(cs)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{cs.cs_number}.pdf"'
        return resp

    @action(detail=True, methods=["post"], url_path="proc-head-decision")
    def proc_head_decision(self, request, pk=None):
        cs = self.get_object()
        pr = cs.purchase_requisition
        _require_roles(
            request.user,
            {UserProfile.ROLE_ADMIN, UserProfile.ROLE_PROCUREMENT_HEAD},
            "Only Procurement Head or Admin can decide on Comparative Statements.",
        )
        decision = (request.data.get("decision") or "").lower().strip()
        remarks = (request.data.get("remarks") or "").strip()
        if decision not in {"approve", "reject", "clarify", "revise_cs"}:
            return Response({"detail": "Decision must be approve, reject, clarify, or revise_cs."}, status=status.HTTP_400_BAD_REQUEST)
        if decision in {"reject", "clarify", "revise_cs"} and not remarks:
            return Response({"detail": "Remarks are mandatory for reject, clarify, or revise_cs."}, status=status.HTTP_400_BAD_REQUEST)

        old_stage, old_status = pr.current_stage, pr.status
        cs.decision_by = request.user
        cs.decision_remarks = remarks
        cs.decision_at = timezone.now()

        if decision == "approve":
            cs.status = "Approved"
            pr.current_stage = 10
            pr.status = PurchaseRequisition.STATUS_PENDING_FINAL_HOD
            action_label = f"Procurement Head Approved CS {cs.cs_number}"
            notify_role(
                target_role=UserProfile.ROLE_HOD,
                target_department=pr.department,
                pr=pr,
                title=f"PR {pr.pr_number} Awaiting Final HOD Vendor Approval",
                message=f"Recommended vendor {cs.recommended_vendor.name if cs.recommended_vendor else ''} awaits Stage 10 sign-off.",
                severity="info",
            )
        elif decision == "reject":
            cs.status = "Rejected"
            pr.status = PurchaseRequisition.STATUS_REJECTED
            action_label = f"Procurement Head Rejected CS {cs.cs_number}"
        elif decision == "clarify":
            cs.status = "Clarification Requested"
            pr.current_stage = 8
            pr.status = PurchaseRequisition.STATUS_CLARIFICATION
            action_label = f"Procurement Head Requested Clarification on CS {cs.cs_number}"
            if pr.assigned_officer:
                notify_role(
                    recipient=pr.assigned_officer,
                    pr=pr,
                    title=f"CS {cs.cs_number} Clarification Requested",
                    message=remarks,
                    severity="warning",
                )
        else:
            cs.status = "Revised CS Requested"
            pr.current_stage = 8
            pr.status = PurchaseRequisition.STATUS_REVISED_CS
            action_label = f"Procurement Head Requested Revised CS ({cs.cs_number})"
            if pr.assigned_officer:
                notify_role(
                    recipient=pr.assigned_officer,
                    pr=pr,
                    title=f"Revised Comparative Statement Requested for {pr.pr_number}",
                    message=remarks,
                    severity="warning",
                )

        cs.save()
        pr.save(update_fields=["current_stage", "status", "updated_at"])
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=pr.current_stage,
            from_status=old_status,
            to_status=pr.status,
            action=action_label,
            actor=request.user,
            remarks=remarks,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action=action_label,
            stage=pr.current_stage,
            entity_type="ComparativeStatement",
            entity_id=cs.id,
            remarks=remarks,
        )
        return Response(ComparativeStatementSerializer(cs).data)


class ProcurementPurchaseOrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ProcurementPurchaseOrder.objects.select_related(
        "purchase_requisition", "vendor", "issued_by"
    ).prefetch_related("items", "grns__items", "invoices__items").all()
    serializer_class = ProcurementPurchaseOrderSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                if dept:
                    qs = qs.filter(purchase_requisition__department__iexact=dept)
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        return qs

    def retrieve(self, request, *args, **kwargs):
        po = self.get_object()
        assert_pr_access(request.user, po.purchase_requisition)
        return Response(ProcurementPurchaseOrderSerializer(po).data)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        po = self.get_object()
        assert_pr_access(request.user, po.purchase_requisition)
        pdf_bytes = generate_po_pdf(po)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{po.po_number}.pdf"'
        return resp

    @action(detail=True, methods=["post"], url_path="grn")
    def create_grn(self, request, pk=None):
        po = self.get_object()
        pr = po.purchase_requisition
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_STORE_USER}, "Only Store User or Admin can record Goods Receipts.")

        items_data = _parse_json_field(request.data.get("items"), [])
        if not items_data:
            return Response({"detail": "Provide at least one GRN item."}, status=status.HTTP_400_BAD_REQUEST)

        delivery_status = request.data.get("delivery_status") or "Full"
        grn = ProcurementGRN.objects.create(
            purchase_order=po,
            purchase_requisition=pr,
            challan_number=request.data.get("challan_number") or "",
            delivery_status=delivery_status,
            remarks=request.data.get("remarks") or "",
            received_by=request.user,
        )
        for row in items_data:
            po_item = ProcurementPOItem.objects.get(pk=row["po_item_id"], purchase_order=po)
            ProcurementGRNItem.objects.create(
                grn=grn,
                po_item=po_item,
                item_name=po_item.item_name,
                ordered_qty=po_item.quantity,
                received_qty=Decimal(str(row.get("received_qty", 0))),
                accepted_qty=Decimal(str(row.get("accepted_qty", 0))),
                rejected_qty=Decimal(str(row.get("rejected_qty", 0))),
                damaged_qty=Decimal(str(row.get("damaged_qty", 0))),
                dispute_notes=row.get("dispute_notes") or "",
            )

        log_audit(
            pr=pr,
            actor=request.user,
            action=f"GRN {grn.grn_number} Recorded ({delivery_status})",
            stage=12,
            entity_type="ProcurementGRN",
            entity_id=grn.id,
        )

        if request.data.get("confirm_immediately"):
            return _confirm_grn_and_update_stock(grn, request.user)

        return Response(ProcurementGRNSerializer(grn).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="invoices", parser_classes=[MultiPartParser, FormParser, JSONParser])
    def create_invoice(self, request, pk=None):
        po = self.get_object()
        pr = po.purchase_requisition
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ACCOUNTANT}, "Only Accountant or Admin can enter Supplier Invoices.")

        vendor_id = request.data.get("vendor") or po.vendor_id
        try:
            vendor = Vendor.objects.get(pk=vendor_id)
        except Vendor.DoesNotExist:
            return Response({"detail": "Vendor not found."}, status=status.HTTP_404_NOT_FOUND)

        def dec(key, default="0.00"):
            try:
                return Decimal(str(request.data.get(key, default) or default)).quantize(Decimal("0.01"))
            except Exception:
                return Decimal(default)

        invoice = ProcurementSupplierInvoice.objects.create(
            invoice_number=request.data.get("invoice_number") or f"INV-{po.po_number}",
            purchase_order=po,
            purchase_requisition=pr,
            vendor=vendor,
            invoice_date=request.data.get("invoice_date") or timezone.localdate(),
            net_basic_price=dec("net_basic_price", str(po.net_basic_price)),
            gst_amount=dec("gst_amount", str(po.gst_amount)),
            other_charges=dec("other_charges", str(po.other_charges)),
            grand_total=dec("grand_total", str(po.grand_total)),
            invoice_pdf=request.FILES.get("invoice_pdf"),
            entered_by=request.user,
        )

        items_data = _parse_json_field(request.data.get("items"), [])
        if items_data:
            for row in items_data:
                ProcurementInvoiceItem.objects.create(
                    invoice=invoice,
                    po_item_id=row.get("po_item_id"),
                    item_name=row.get("item_name", "Item"),
                    quantity=Decimal(str(row.get("quantity", 0))),
                    unit_price=Decimal(str(row.get("unit_price", 0))),
                    tax_amount=Decimal(str(row.get("tax_amount", 0))),
                )
        else:
            for pi in po.items.all():
                ProcurementInvoiceItem.objects.create(
                    invoice=invoice,
                    po_item=pi,
                    item_name=pi.item_name,
                    quantity=pi.quantity,
                    unit_price=pi.unit_price,
                    tax_amount=(pi.line_total * pi.tax_percent / Decimal("100.00")).quantize(Decimal("0.01")),
                )

        match_result = run_three_way_match(invoice)
        invoice.match_status = match_result["status"]
        invoice.match_details = match_result["checks"]
        invoice.exception_reason = match_result["exception_reason"]
        invoice.save()

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 13
        if match_result["all_passed"]:
            pr.status = PurchaseRequisition.STATUS_INVOICE_MATCHED
            action_label = f"3-Way Match Passed for Invoice {invoice.invoice_number}"
        else:
            pr.status = PurchaseRequisition.STATUS_INVOICE_EXCEPTION
            action_label = f"3-Way Match Exception for Invoice {invoice.invoice_number}"
            notify_role(
                target_role=UserProfile.ROLE_PROCUREMENT_HEAD,
                pr=pr,
                title=f"Invoice Exception on {pr.pr_number}",
                message=match_result["exception_reason"],
                severity="error",
            )
            notify_role(
                target_role=UserProfile.ROLE_ACCOUNTANT,
                pr=pr,
                title=f"Invoice {invoice.invoice_number} On Hold",
                message=match_result["exception_reason"],
                severity="error",
            )

        pr.save(update_fields=["current_stage", "status", "updated_at"])
        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=13,
            from_status=old_status,
            to_status=pr.status,
            action=action_label,
            actor=request.user,
            remarks=match_result["exception_reason"],
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action=action_label,
            stage=13,
            entity_type="ProcurementSupplierInvoice",
            entity_id=invoice.id,
            details=match_result["checks"],
            remarks=match_result["exception_reason"],
        )
        return Response(ProcurementSupplierInvoiceSerializer(invoice).data, status=status.HTTP_201_CREATED)


def _confirm_grn_and_update_stock(grn: ProcurementGRN, user):
    with transaction.atomic():
        locked_grn = ProcurementGRN.objects.select_for_update().get(pk=grn.pk)
        if locked_grn.stock_updated:
            return Response(
                {"detail": "Duplicate stock update prevented: stock has already been updated for this GRN."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for gi in locked_grn.items.select_related("po_item").all():
            if gi.accepted_qty > Decimal("0.00"):
                stock_item = gi.po_item.stock_item
                if not stock_item:
                    code = gi.po_item.item_code or f"STK-{gi.po_item_id:04d}"
                    stock_item, _ = StockItem.objects.select_for_update().get_or_create(
                        item_code=code,
                        defaults={
                            "item_name": gi.item_name,
                            "unit": gi.po_item.unit,
                            "unit_cost": gi.po_item.unit_price,
                        },
                    )
                    gi.po_item.stock_item = stock_item
                    gi.po_item.save(update_fields=["stock_item"])
                else:
                    stock_item = StockItem.objects.select_for_update().get(pk=stock_item.pk)

                stock_item.current_stock = (stock_item.current_stock + gi.accepted_qty).quantize(Decimal("0.01"))
                stock_item.unit_cost = gi.po_item.unit_price
                stock_item.save(update_fields=["current_stock", "unit_cost", "updated_at"])

                StockTransaction.objects.create(
                    stock_item=stock_item,
                    transaction_type=StockTransaction.TYPE_IN_GR,
                    quantity=gi.accepted_qty,
                    reference_type="ProcurementGRN",
                    reference_id=locked_grn.id,
                    reference_number=locked_grn.grn_number,
                    remarks=f"GRN {locked_grn.grn_number} against PO {locked_grn.purchase_order.po_number}",
                    performed_by=user,
                )

        locked_grn.is_confirmed = True
        locked_grn.stock_updated = True
        locked_grn.confirmed_by = user
        locked_grn.confirmed_at = timezone.now()
        locked_grn.save(update_fields=["is_confirmed", "stock_updated", "confirmed_by", "confirmed_at"])

        po = locked_grn.purchase_order
        pr = locked_grn.purchase_requisition
        ordered_total = sum((i.quantity for i in po.items.all()), Decimal("0.00"))
        confirmed_accepted_total = Decimal("0.00")
        for cg in po.grns.filter(is_confirmed=True).prefetch_related("items"):
            confirmed_accepted_total += sum((i.accepted_qty for i in cg.items.all()), Decimal("0.00"))

        old_stage, old_status = pr.current_stage, pr.status
        if ordered_total > 0 and confirmed_accepted_total >= ordered_total:
            po.status = "Fully Received"
            pr.current_stage = 13
            pr.status = PurchaseRequisition.STATUS_GOODS_RECEIVED
            action_label = f"GRN {locked_grn.grn_number} Confirmed (Full Delivery) -> Stock Updated"
            notify_role(
                target_role=UserProfile.ROLE_ACCOUNTANT,
                pr=pr,
                title=f"PO {po.po_number} Fully Received",
                message="Goods Receipt confirmed and stock updated. Ready for Stage 13 Supplier Invoice & 3-Way Match.",
                severity="success",
            )
        else:
            po.status = "Partially Received"
            pr.current_stage = 12
            pr.status = PurchaseRequisition.STATUS_PARTIAL_GRN
            action_label = f"GRN {locked_grn.grn_number} Confirmed (Partial Delivery) -> Stock Updated"

        po.save(update_fields=["status"])
        pr.save(update_fields=["current_stage", "status", "updated_at"])

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=pr.current_stage,
            from_status=old_status,
            to_status=pr.status,
            action=action_label,
            actor=user,
        )
        log_audit(
            pr=pr,
            actor=user,
            action=action_label,
            stage=12,
            entity_type="ProcurementGRN",
            entity_id=locked_grn.id,
        )
        return Response(ProcurementGRNSerializer(locked_grn).data)


class ProcurementGRNViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ProcurementGRN.objects.select_related("purchase_order", "purchase_requisition").prefetch_related("items").all()
    serializer_class = ProcurementGRNSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                qs = qs.filter(purchase_requisition__department__iexact=dept) if dept else qs.none()
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        return qs

    def retrieve(self, request, *args, **kwargs):
        grn = self.get_object()
        assert_pr_access(request.user, grn.purchase_requisition)
        return Response(ProcurementGRNSerializer(grn).data)

    @action(detail=True, methods=["post"], url_path="confirm")
    def confirm(self, request, pk=None):
        grn = self.get_object()
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_STORE_USER}, "Only Store User or Admin can confirm GRN & update stock.")
        return _confirm_grn_and_update_stock(grn, request.user)


class ProcurementInvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ProcurementSupplierInvoice.objects.select_related("purchase_order", "purchase_requisition", "vendor").prefetch_related("items").all()
    serializer_class = ProcurementSupplierInvoiceSerializer
    permission_classes = [IsAuthenticated, BlockAdminLiteFromProcurement]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            role = get_user_role(self.request.user)
            if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
                qs = qs.filter(purchase_requisition__assigned_officer=self.request.user)
            elif role == UserProfile.ROLE_HOD:
                dept = get_user_department(self.request.user)
                qs = qs.filter(purchase_requisition__department__iexact=dept) if dept else qs.none()
            elif role == UserProfile.ROLE_REQUESTER:
                qs = qs.filter(purchase_requisition__requester=self.request.user)
        return qs

    def retrieve(self, request, *args, **kwargs):
        inv = self.get_object()
        assert_pr_access(request.user, inv.purchase_requisition)
        return Response(ProcurementSupplierInvoiceSerializer(inv).data)

    @action(detail=False, methods=["post"], url_path="parse-invoice", parser_classes=[MultiPartParser, FormParser])
    def parse_invoice(self, request):
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ACCOUNTANT})
        upload = request.FILES.get("file") or request.FILES.get("invoice_pdf")
        if not upload:
            return Response({"detail": "Attach a PDF under 'file'."}, status=status.HTTP_400_BAD_REQUEST)
        extracted = extract_invoice_fields_from_pdf(upload)
        matched_po = None
        if extracted.get("po_number"):
            matched_po = ProcurementPurchaseOrder.objects.filter(po_number__iexact=extracted["po_number"]).first()
        return Response({
            "extracted": extracted,
            "matched_po": ProcurementPurchaseOrderSerializer(matched_po).data if matched_po else None,
        })

    @action(detail=True, methods=["post"], url_path="resolve-exception")
    def resolve_exception(self, request, pk=None):
        invoice = self.get_object()
        pr = invoice.purchase_requisition
        _require_roles(request.user, {UserProfile.ROLE_ADMIN, UserProfile.ROLE_ACCOUNTANT}, "Only Accountant or Admin can resolve invoice exceptions.")

        notes = (request.data.get("investigation_notes") or "").strip()
        resolution_action = (request.data.get("resolution_action") or "").strip()
        if not notes or not resolution_action:
            return Response(
                {"detail": "investigation_notes and resolution_action are mandatory to resolve an invoice exception."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Optional revised amounts
        for field in ["net_basic_price", "gst_amount", "other_charges", "grand_total"]:
            if field in request.data and request.data[field] not in (None, ""):
                setattr(invoice, field, Decimal(str(request.data[field])).quantize(Decimal("0.01")))

        invoice.investigation_notes = notes
        invoice.resolution_action = resolution_action
        invoice.resolved_by = request.user
        invoice.resolved_at = timezone.now()

        re_match = run_three_way_match(invoice)
        invoice.match_details = re_match["checks"]
        if re_match["all_passed"]:
            invoice.match_status = "Matched"
            invoice.exception_reason = ""
        else:
            invoice.match_status = "Resolved"

        invoice.save()

        old_stage, old_status = pr.current_stage, pr.status
        pr.current_stage = 13
        pr.status = PurchaseRequisition.STATUS_INVOICE_MATCHED
        pr.save(update_fields=["current_stage", "status", "updated_at"])

        log_workflow(
            pr=pr,
            from_stage=old_stage,
            to_stage=13,
            from_status=old_status,
            to_status=pr.status,
            action=f"Invoice Exception Resolved ({resolution_action})",
            actor=request.user,
            remarks=notes,
        )
        log_audit(
            pr=pr,
            actor=request.user,
            action="Invoice Exception Resolved",
            stage=13,
            entity_type="ProcurementSupplierInvoice",
            entity_id=invoice.id,
            details={"resolution_action": resolution_action, "match_status": invoice.match_status},
            remarks=notes,
        )
        return Response(ProcurementSupplierInvoiceSerializer(invoice).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def procurement_dashboard_view(request):
    user = request.user
    role = get_user_role(user)
    prs = PurchaseRequisition.objects.all()

    if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
        prs = prs.filter(assigned_officer=user)
    elif role == UserProfile.ROLE_HOD:
        dept = get_user_department(user)
        prs = prs.filter(department__iexact=dept) if dept else prs.none()
    elif role == UserProfile.ROLE_REQUESTER:
        prs = prs.filter(requester=user)
    elif role == UserProfile.ROLE_PROCUREMENT_HEAD:
        prs = prs.filter(Q(current_stage__gte=3) | Q(assignments__isnull=False)).distinct()

    stage_labels = {
        1: "Purchase Requisition",
        2: "HOD PR Approval",
        3: "Procurement Queue",
        4: "Officer Assignment",
        5: "RFQ & Quotations",
        6: "Technical Evaluation",
        7: "Commercial Evaluation",
        8: "Comparative Statement",
        9: "Procurement Approval",
        10: "Final HOD Approval",
        11: "PO Creation",
        12: "Goods Receipt & Stock",
        13: "Invoice & 3-Way Match",
        14: "Process Complete",
    }
    stage_counts = {i: 0 for i in range(1, 15)}
    for row in prs.values("current_stage").annotate(c=Count("id")):
        stage_counts[row["current_stage"]] = row["c"]

    bpm_stages = [
        {"stage": i, "name": stage_labels[i], "count": stage_counts[i]}
        for i in range(1, 15)
    ]

    # 8 decision/exception branches tracked in BPM Flowchart
    bpm_branches = [
        {"id": "B1", "label": "Stage 2: HOD Clarification -> Stage 1", "count": prs.filter(status=PurchaseRequisition.STATUS_CLARIFICATION).count(), "severity": "warning"},
        {"id": "B2", "label": "Stage 2/9/10: PR Rejected (Terminal)", "count": prs.filter(status=PurchaseRequisition.STATUS_REJECTED).count(), "severity": "error"},
        {"id": "B3", "label": "Stage 5: Late RFQ Submission Approved", "count": RFQ.objects.filter(allow_late_submission=True).count(), "severity": "info"},
        {"id": "B4", "label": "Stage 6: Zero Tech Pass -> Tech Clarification", "count": prs.filter(status=PurchaseRequisition.STATUS_TECH_CLARIFICATION).count(), "severity": "warning"},
        {"id": "B5", "label": "Stage 7: Audited Commercial Correction", "count": QuotationCorrectionHistory.objects.count(), "severity": "info"},
        {"id": "B6", "label": "Stage 9: Proc Head -> Revised CS (Stage 8)", "count": prs.filter(status=PurchaseRequisition.STATUS_REVISED_CS).count(), "severity": "warning"},
        {"id": "B7", "label": "Stage 12: Partial / Disputed GRN", "count": ProcurementGRN.objects.filter(delivery_status__in=["Partial", "Disputed", "Damaged"]).count(), "severity": "warning"},
        {"id": "B8", "label": "Stage 13: 3-Way Match Exception / On Hold", "count": ProcurementSupplierInvoice.objects.filter(match_status="Exception / On Hold").count(), "severity": "error"},
    ]

    total_pr_value = prs.aggregate(total=Sum("estimated_total"))["total"] or Decimal("0.00")
    total_po_value = ProcurementPurchaseOrder.objects.aggregate(total=Sum("grand_total"))["total"] or Decimal("0.00")
    stock_value = sum((s.current_stock * s.unit_cost for s in StockItem.objects.all()), Decimal("0.00"))

    return Response({
        "kpis": {
            "total_prs": prs.count(),
            "active_prs": prs.exclude(status__in=[PurchaseRequisition.STATUS_COMPLETE, PurchaseRequisition.STATUS_REJECTED]).count(),
            "completed_prs": prs.filter(status=PurchaseRequisition.STATUS_COMPLETE).count(),
            "pending_hod_queue": prs.filter(status=PurchaseRequisition.STATUS_PENDING_HOD).count(),
            "proc_queue": prs.filter(status=PurchaseRequisition.STATUS_HOD_APPROVED).count(),
            "invoice_exceptions": ProcurementSupplierInvoice.objects.filter(match_status="Exception / On Hold").count(),
            "total_estimated_spend": str(total_pr_value.quantize(Decimal("0.01"))),
            "total_po_spend": str(total_po_value.quantize(Decimal("0.01"))),
            "total_stock_value": str(stock_value.quantize(Decimal("0.01"))),
        },
        "bpm_stages": bpm_stages,
        "bpm_branches": bpm_branches,
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def procurement_reports_view(request):
    dept_spend = list(
        PurchaseRequisition.objects.values("department")
        .annotate(pr_count=Count("id"), estimated_spend=Sum("estimated_total"))
        .order_by("-estimated_spend")
    )
    for d in dept_spend:
        d["estimated_spend"] = str((d["estimated_spend"] or Decimal("0.00")).quantize(Decimal("0.01")))

    vendor_perf = list(
        ProcurementPurchaseOrder.objects.values("vendor__name", "vendor__vendor_code")
        .annotate(po_count=Count("id"), total_value=Sum("grand_total"))
        .order_by("-total_value")
    )
    for v in vendor_perf:
        v["total_value"] = str((v["total_value"] or Decimal("0.00")).quantize(Decimal("0.01")))

    exceptions = ProcurementSupplierInvoiceSerializer(
        ProcurementSupplierInvoice.objects.filter(match_status__in=["Exception / On Hold", "Resolved"]),
        many=True,
    ).data

    completed_prs = PurchaseRequisition.objects.filter(completed_at__isnull=False)
    cycle_days = []
    for p in completed_prs:
        delta = (p.completed_at - p.created_at).total_seconds() / 86400.0
        cycle_days.append(round(delta, 2))
    avg_cycle_days = round(sum(cycle_days) / len(cycle_days), 2) if cycle_days else 0

    return Response({
        "spend_by_department": dept_spend,
        "vendor_performance": vendor_perf,
        "invoice_exceptions": exceptions,
        "avg_cycle_days": avg_cycle_days,
        "completed_count": completed_prs.count(),
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def procurement_audit_logs_view(request):
    logs = ProcurementAuditLog.objects.select_related("actor", "purchase_requisition").all()
    pr_id = request.query_params.get("pr_id")
    if pr_id:
        logs = logs.filter(purchase_requisition_id=pr_id)
    role = get_user_role(request.user)
    if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
        logs = logs.filter(purchase_requisition__assigned_officer=request.user)
    return Response(ProcurementAuditLogSerializer(logs[:200], many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def procurement_notifications_view(request):
    user = request.user
    role = get_user_role(user)
    dept = get_user_department(user)

    qs = ProcurementNotification.objects.select_related("purchase_requisition").filter(
        Q(recipient=user)
        | (Q(recipient__isnull=True) & Q(target_role=role) & (Q(target_department="") | Q(target_department__iexact=dept)))
    )
    unread_count = qs.filter(is_read=False).count()
    return Response({
        "unread_count": unread_count,
        "notifications": ProcurementNotificationSerializer(qs[:50], many=True).data,
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def mark_notification_read_view(request, pk):
    notif = ProcurementNotification.objects.filter(pk=pk).first()
    if not notif:
        return Response({"detail": "Notification not found."}, status=status.HTTP_404_NOT_FOUND)
    notif.is_read = True
    notif.save(update_fields=["is_read"])
    return Response({"ok": True})


@api_view(["POST"])
@permission_classes([IsAuthenticated, BlockAdminLiteFromProcurement])
def mark_all_notifications_read_view(request):
    user = request.user
    role = get_user_role(user)
    dept = get_user_department(user)
    ProcurementNotification.objects.filter(
        Q(recipient=user)
        | (Q(recipient__isnull=True) & Q(target_role=role) & (Q(target_department="") | Q(target_department__iexact=dept)))
    ).update(is_read=True)
    return Response({"ok": True})
