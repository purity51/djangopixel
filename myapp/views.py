
# payments/views.py

import json
import logging
from django.http import JsonResponse
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.shortcuts import render

from .mpesa import MpesaClient
from .models import MpesaTransaction

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------
# Helper: Format phone number to 254XXXXXXXXX
# -----------------------------------------------------------------------
def format_phone_number(phone):
    """
    Normalizes a phone number to the 254XXXXXXXXX format required by Daraja.
    Handles formats: 07XXXXXXXX, +2547XXXXXXXX, 2547XXXXXXXX
    """
    phone = str(phone).strip().replace(' ', '').replace('-', '')

    if phone.startswith('+'):
        phone = phone[1:]

    if phone.startswith('07') or phone.startswith('01'):
        phone = '254' + phone[1:]

    if not phone.startswith('254'):
        raise ValueError(f"Invalid phone number format: {phone}")

    if len(phone) != 12:
        raise ValueError(f"Phone number must be 12 digits: {phone}")

    return phone


# -----------------------------------------------------------------------
# View 1: Initiate STK Push
# -----------------------------------------------------------------------
@method_decorator(csrf_exempt, name='dispatch')
class InitiatePaymentView(View):
    """
    POST /payments/initiate/
    Triggers an M-Pesa STK Push prompt on the customer's phone.
    """

    def post(self, request, *args, **kwargs):
        try:
            body = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid JSON body.'}, status=400)

        # --- Validate Required Fields ---
        required_fields = ['phone_number', 'amount', 'account_reference']
        missing = [f for f in required_fields if not body.get(f)]
        if missing:
            return JsonResponse(
                {'error': f"Missing required fields: {', '.join(missing)}"},
                status=400
            )

        # --- Sanitize Inputs ---
        try:
            phone = format_phone_number(body['phone_number'])
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)

        try:
            amount = int(float(body['amount']))
            if amount < 1:
                raise ValueError("Amount must be at least KES 1.")
        except (ValueError, TypeError) as e:
            return JsonResponse({'error': str(e)}, status=400)

        account_reference = body['account_reference'][:12]   # Daraja limit
        description       = body.get('description', 'Payment')[:13]  # Daraja limit

        # --- Create Pending Transaction Record ---
        transaction = MpesaTransaction.objects.create(
            phone_number=phone,
            amount=amount,
            account_reference=account_reference,
            description=description,
            status=MpesaTransaction.Status.PENDING,
        )

        # --- Initiate STK Push ---
        client = MpesaClient()
        try:
            response = client.stk_push(phone, amount, account_reference, description)
        except Exception as e:
            logger.error(f"STK Push error: {e}")
            transaction.status = MpesaTransaction.Status.FAILED
            transaction.result_desc = str(e)
            transaction.save()
            return JsonResponse({'error': 'Failed to initiate payment. Try again.'}, status=502)

        # --- Check Daraja Response ---
        response_code = response.get('ResponseCode')

        if response_code == '0':
            # Success — STK Push sent to phone
            transaction.merchant_request_id = response.get('MerchantRequestID')
            transaction.checkout_request_id = response.get('CheckoutRequestID')
            transaction.save()

            return JsonResponse({
                'success': True,
                'message': 'Payment prompt sent to your phone. Enter your M-Pesa PIN to complete.',
                'checkout_request_id': transaction.checkout_request_id,
                'transaction_id': transaction.id,
            })
        else:
            # Daraja returned an error
            transaction.status = MpesaTransaction.Status.FAILED
            transaction.result_desc = response.get('ResponseDescription', 'Unknown error')
            transaction.save()

            return JsonResponse({
                'success': False,
                'error': response.get('ResponseDescription', 'Payment initiation failed.'),
            }, status=400)


# -----------------------------------------------------------------------
# View 2: M-Pesa Callback (Daraja calls this after customer pays)
# -----------------------------------------------------------------------
@method_decorator(csrf_exempt, name='dispatch')
class MpesaCallbackView(View):
    """
    POST /payments/callback/
    Receives the transaction result from Daraja after the customer
    enters their M-Pesa PIN (or cancels/times out).
    This URL must be publicly accessible (use ngrok for local testing).
    """

    def post(self, request, *args, **kwargs):
        try:
            data = json.loads(request.body)
            logger.info(f"M-Pesa Callback received: {json.dumps(data, indent=2)}")
        except json.JSONDecodeError:
            logger.error("Invalid JSON in M-Pesa callback")
            return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Invalid JSON'}, status=400)

        # --- Parse the Callback Body ---
        try:
            stk_callback = data['Body']['stkCallback']
            merchant_request_id  = stk_callback.get('MerchantRequestID')
            checkout_request_id  = stk_callback.get('CheckoutRequestID')
            result_code          = stk_callback.get('ResultCode')
            result_desc          = stk_callback.get('ResultDesc')
        except (KeyError, TypeError) as e:
            logger.error(f"Malformed callback data: {e}")
            return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Malformed data'}, status=400)

        # --- Find the Transaction ---
        try:
            transaction = MpesaTransaction.objects.get(
                checkout_request_id=checkout_request_id
            )
        except MpesaTransaction.DoesNotExist:
            logger.warning(f"Transaction not found for CheckoutRequestID: {checkout_request_id}")
            return JsonResponse({'ResultCode': 0, 'ResultDesc': 'Accepted'})

        # --- Update Transaction Based on Result ---
        transaction.result_code = result_code
        transaction.result_desc = result_desc

        if result_code == 0:
            # --- Payment Successful ---
            transaction.status = MpesaTransaction.Status.SUCCESS

            # Extract callback metadata (receipt, date, amount, phone)
            callback_metadata = stk_callback.get('CallbackMetadata', {})
            items = callback_metadata.get('Item', [])

            meta = {item['Name']: item.get('Value') for item in items}

            transaction.mpesa_receipt_number = meta.get('MpesaReceiptNumber')
            transaction.transaction_date     = str(meta.get('TransactionDate', ''))

            logger.info(
                f"Payment SUCCESS | Receipt: {transaction.mpesa_receipt_number} "
                f"| Phone: {transaction.phone_number} | KES {transaction.amount}"
            )

            # TODO: Trigger your order fulfillment logic here
            # e.g., mark_order_as_paid(transaction.account_reference)

        else:
            # --- Payment Failed or Cancelled ---
            if result_code == 1032:
                transaction.status = MpesaTransaction.Status.CANCELLED
                logger.info(f"Payment CANCELLED by user | {transaction.phone_number}")
            else:
                transaction.status = MpesaTransaction.Status.FAILED
                logger.warning(f"Payment FAILED | Code: {result_code} | {result_desc}")

        transaction.save()

        # Always respond with success to Daraja to acknowledge receipt
        return JsonResponse({'ResultCode': 0, 'ResultDesc': 'Accepted'})


# -----------------------------------------------------------------------
# View 3: Check Payment Status (Polling from frontend)
# -----------------------------------------------------------------------
@method_decorator(csrf_exempt, name='dispatch')
class CheckPaymentStatusView(View):
    """
    GET /payments/status/<checkout_request_id>/
    Frontend polls this endpoint to check if payment completed.
    """

    def get(self, request, checkout_request_id, *args, **kwargs):
        try:
            transaction = MpesaTransaction.objects.get(
                checkout_request_id=checkout_request_id
            )
        except MpesaTransaction.DoesNotExist:
            return JsonResponse({'error': 'Transaction not found.'}, status=404)

        return JsonResponse({
            'status': transaction.status,
            'receipt': transaction.mpesa_receipt_number,
            'amount': str(transaction.amount),
            'phone': transaction.phone_number,
            'description': transaction.result_desc,
        })

# Create your views here.
def index(request):
    return render(request, 'index.html') 
def school(request):
    return render(request, 'school.html')   