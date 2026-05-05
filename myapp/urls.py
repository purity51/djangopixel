# payments/urls.py

from django.urls import path
from .views import InitiatePaymentView, MpesaCallbackView, CheckPaymentStatusView, index, school

app_name = 'payments'

urlpatterns = [
    path('', index, name='index'),
    path('school/', school, name='school'),
    path('initiate/',          InitiatePaymentView.as_view(),    name='initiate'),
    path('callback/',          MpesaCallbackView.as_view(),       name='callback'),
    path('status/<str:checkout_request_id>/', CheckPaymentStatusView.as_view(), name='status'),
    
]
