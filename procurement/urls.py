from django.urls import include, path
from rest_framework.routers import DefaultRouter
from procurement import views

router = DefaultRouter()
router.register(r"users", views.ProcurementUserViewSet, basename="proc-user")
router.register(r"vendors", views.VendorViewSet, basename="proc-vendor")
router.register(r"stock", views.StockItemViewSet, basename="proc-stock")
router.register(r"prs", views.PurchaseRequisitionViewSet, basename="proc-pr")
router.register(r"rfqs", views.RFQViewSet, basename="proc-rfq")
router.register(r"quotations", views.VendorQuotationViewSet, basename="proc-quotation")
router.register(r"comparative-statements", views.ComparativeStatementViewSet, basename="proc-cs")
router.register(r"pos", views.ProcurementPurchaseOrderViewSet, basename="proc-po")
router.register(r"grns", views.ProcurementGRNViewSet, basename="proc-grn")
router.register(r"invoices", views.ProcurementInvoiceViewSet, basename="proc-invoice")

urlpatterns = [
    path("officers/", views.list_procurement_officers, name="proc-officers"),
    path("dashboard/", views.procurement_dashboard_view, name="proc-dashboard"),
    path("reports/", views.procurement_reports_view, name="proc-reports"),
    path("audit-logs/", views.procurement_audit_logs_view, name="proc-audit-logs"),
    path("notifications/", views.procurement_notifications_view, name="proc-notifications"),
    path("notifications/<int:pk>/read/", views.mark_notification_read_view, name="proc-notification-read"),
    path("notifications/mark-all-read/", views.mark_all_notifications_read_view, name="proc-notifications-read-all"),
    path("", include(router.urls)),
]
