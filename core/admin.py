from django.contrib import admin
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

admin.site.register(Employee)
admin.site.register(UserProfile)
admin.site.register(DirectPurchaseOrder)
admin.site.register(DirectPurchaseOrderItem)
admin.site.register(GoodsReceipt)
admin.site.register(GoodsReceiptItem)
admin.site.register(SupplierInvoice)
admin.site.register(VendorPayment)
