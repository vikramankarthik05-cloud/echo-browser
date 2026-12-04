from django.urls import include, path
from rest_framework.routers import DefaultRouter
from core import views

router = DefaultRouter()
router.register(r"employees", views.EmployeeViewSet, basename="employee")
router.register(r"purchase-orders", views.DirectPurchaseOrderViewSet, basename="direct-po")
router.register(r"goods-receipts", views.GoodsReceiptViewSet, basename="direct-grn")
router.register(r"supplier-invoices", views.SupplierInvoiceViewSet, basename="direct-invoice")
router.register(r"payments", views.VendorPaymentViewSet, basename="vendor-payment")

urlpatterns = [
    path("auth/csrf/", views.csrf_token_view, name="auth-csrf"),
    path("auth/login/", views.login_view, name="auth-login"),
    path("auth/logout/", views.logout_view, name="auth-logout"),
    path("auth/user/", views.current_user_view, name="auth-user"),
    path("private-media/<path:path>", views.private_media_download_view, name="private-media-download"),
    path("accounting/ledger/", views.accounting_ledger_view, name="accounting-ledger"),
    path("", include(router.urls)),
]
