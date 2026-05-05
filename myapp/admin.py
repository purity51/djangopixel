from django.contrib import admin
# payments/admin.py

from django.contrib import admin
from .models import MpesaTransaction


@admin.register(MpesaTransaction)
class MpesaTransactionAdmin(admin.ModelAdmin):
    list_display  = ['phone_number', 'amount', 'status', 'mpesa_receipt_number', 'created_at']
    list_filter   = ['status', 'created_at']
    search_fields = ['phone_number', 'mpesa_receipt_number', 'account_reference']
    readonly_fields = [
        'merchant_request_id', 'checkout_request_id',
        'mpesa_receipt_number', 'transaction_date',
        'result_code', 'result_desc', 'created_at', 'updated_at'
    ]
    ordering = ['-created_at']

# Register your models here.
