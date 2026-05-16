from django.urls import path

from .views import (
    AccountLookupAPIView,
    DashboardStatsAPIView,
    DisbursePayrollAPIView,
    DisbursePayslipViaSquadView,
    EnrollWorkerAPIView,
    KioskCheckInAPIView,
    PayContractorViaSquadView,
    RefundGhostPaymentAPIView,
    SquadWalletBalanceView,
    SquadWebhookAPIView,
    WorkerVerifyAPIView,
)

urlpatterns = [
    path("verify/", WorkerVerifyAPIView.as_view(), name="ghost-verify"),
    path("kiosk-checkin/", KioskCheckInAPIView.as_view(), name="ghost-kiosk-checkin"),
    path("demo-checkin/", KioskCheckInAPIView.as_view(), name="ghost-demo-checkin"),  # alias
    path("enroll/", EnrollWorkerAPIView.as_view(), name="ghost-enroll"),
    path("disburse/", DisbursePayrollAPIView.as_view(), name="ghost-disburse"),
    path("disburse-payslip/", DisbursePayslipViaSquadView.as_view(), name="disburse-payslip"),
    path("wallet-balance/", SquadWalletBalanceView.as_view(), name="squad-wallet-balance"),
    path("webhook/", SquadWebhookAPIView.as_view(), name="ghost-squad-webhook"),
    path("refund/", RefundGhostPaymentAPIView.as_view(), name="ghost-refund"),
    path("dashboard/", DashboardStatsAPIView.as_view(), name="ghost-dashboard-api"),
    path("account-lookup/", AccountLookupAPIView.as_view(), name="ghost-account-lookup"),
    path("pay-contractor/", PayContractorViaSquadView.as_view(), name="ghost-pay-contractor"),
]
