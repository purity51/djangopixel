# payments/mpesa.py

import base64
import requests
from datetime import datetime
from django.conf import settings


class MpesaClient:
    """
    Core client for interacting with the Safaricom Daraja API.
    Handles authentication and STK Push initiation.
    """

    def __init__(self):
        cfg = settings.MPESA_CONFIG
        self.consumer_key = cfg['CONSUMER_KEY']
        self.consumer_secret = cfg['CONSUMER_SECRET']
        self.shortcode = cfg['SHORTCODE']
        self.passkey = cfg['PASSKEY']
        self.callback_url = cfg['CALLBACK_URL']
        self.env = cfg.get('ENV', 'sandbox')

        # Daraja API base URLs
        if self.env == 'production':
            self.base_url = 'https://api.safaricom.co.ke'
        else:
            self.base_url = 'https://sandbox.safaricom.co.ke'

    # ------------------------------------------------------------------
    # 1. Authentication — Get Bearer Token
    # ------------------------------------------------------------------
    def get_access_token(self):
        """
        Fetches an OAuth access token from Daraja.
        Returns the token string or raises an exception on failure.
        """
        url = f"{self.base_url}/oauth/v1/generate?grant_type=client_credentials"

        credentials = f"{self.consumer_key}:{self.consumer_secret}"
        encoded = base64.b64encode(credentials.encode()).decode('utf-8')

        headers = {'Authorization': f'Basic {encoded}'}

        try:
            response = requests.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            data = response.json()
            return data.get('access_token')
        except requests.exceptions.RequestException as e:
            raise Exception(f"Failed to get access token: {str(e)}")

    # ------------------------------------------------------------------
    # 2. Generate Password & Timestamp
    # ------------------------------------------------------------------
    def generate_password(self):
        """
        Generates the base64 encoded password for STK Push.
        Password = Base64(Shortcode + Passkey + Timestamp)
        """
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        raw = f"{self.shortcode}{self.passkey}{timestamp}"
        password = base64.b64encode(raw.encode()).decode('utf-8')
        return password, timestamp

    # ------------------------------------------------------------------
    # 3. Initiate STK Push
    # ------------------------------------------------------------------
    def stk_push(self, phone_number, amount, account_reference, description):
        """
        Initiates an STK Push payment request.

        Args:
            phone_number (str): Customer phone in format 254XXXXXXXXX
            amount (int):       Amount to charge (whole number)
            account_reference (str): Your order/reference number
            description (str):  Short description of the transaction

        Returns:
            dict: Daraja API response
        """
        access_token = self.get_access_token()
        password, timestamp = self.generate_password()

        url = f"{self.base_url}/mpesa/stkpush/v1/processrequest"

        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json',
        }

        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": password,
            "Timestamp": timestamp,
            "TransactionType": "CustomerPayBillOnline",  # Use CustomerBuyGoodsOnline for Till
            "Amount": int(amount),
            "PartyA": phone_number,          # Customer phone
            "PartyB": self.shortcode,        # Your Paybill/Till
            "PhoneNumber": phone_number,     # Customer phone
            "CallBackURL": self.callback_url,
            "AccountReference": account_reference,
            "TransactionDesc": description,
        }

        try:
            response = requests.post(url, json=payload, headers=headers, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            raise Exception(f"STK Push failed: {str(e)}")

    # ------------------------------------------------------------------
    # 4. Check Transaction Status
    # ------------------------------------------------------------------
    def check_transaction_status(self, checkout_request_id):
        """
        Queries the status of an STK Push transaction.

        Args:
            checkout_request_id (str): The CheckoutRequestID from STK Push response

        Returns:
            dict: Transaction status from Daraja
        """
        access_token = self.get_access_token()
        password, timestamp = self.generate_password()

        url = f"{self.base_url}/mpesa/stkpushquery/v1/query"

        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json',
        }

        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": password,
            "Timestamp": timestamp,
            "CheckoutRequestID": checkout_request_id,
        }

        try:
            response = requests.post(url, json=payload, headers=headers, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            raise Exception(f"Status check failed: {str(e)}")
