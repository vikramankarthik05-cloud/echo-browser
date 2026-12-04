from django.contrib import admin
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

for model in [
    Vendor, StockItem, StockTransaction, PurchaseRequisition, PRLineItem,
    OfficerAssignment, RFQ, RFQVendor, VendorQuotation, QuotationLineItem,
    TechnicalEvaluation, QuotationCorrectionHistory, ComparativeStatement,
    ProcurementPurchaseOrder, ProcurementPOItem, ProcurementGRN, ProcurementGRNItem,
    ProcurementSupplierInvoice, ProcurementInvoiceItem, ProcurementAuditLog,
    WorkflowHistory, ProcurementNotification,
]:
    admin.site.register(model)
