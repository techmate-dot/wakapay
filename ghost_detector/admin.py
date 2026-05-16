from django.contrib import admin

from .models import GhostDetectionLog, PayrollDisbursement, WorkerVerification


@admin.register(WorkerVerification)
class WorkerVerificationAdmin(admin.ModelAdmin):
    list_display = [
        "employee_id",
        "trust_score",
        "risk_level",
        "bvn_verified",
        "last_verified",
        "payroll_blocked",
    ]
    list_filter = ["risk_level", "bvn_verified", "payroll_blocked"]
    search_fields = ["employee_id__employee_first_name", "employee_id__email"]
    readonly_fields = ["trust_score", "face_match_score", "last_verified", "created_at"]


@admin.register(GhostDetectionLog)
class GhostDetectionLogAdmin(admin.ModelAdmin):
    list_display = ["worker_verification", "verdict", "trust_score", "source", "device_id", "created_at"]
    list_filter = ["verdict", "source", "risk_level"]
    readonly_fields = ["created_at"]


@admin.register(PayrollDisbursement)
class PayrollDisbursementAdmin(admin.ModelAdmin):
    list_display = [
        "worker_verification",
        "amount",
        "status",
        "squad_transaction_ref",
        "trust_score_at_disbursement",
        "disbursed_at",
    ]
    list_filter = ["status", "currency"]
    search_fields = ["squad_transaction_ref", "payslip_reference"]
