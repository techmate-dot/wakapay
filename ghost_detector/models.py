from django.db import models
from django.utils.translation import gettext_lazy as _

from employee.models import Employee
from horilla.models import HorillaModel


class WorkerVerification(HorillaModel):
    RISK_CHOICES = [
        ("LOW", _("Low Risk — Verified")),
        ("MEDIUM", _("Medium Risk — Review")),
        ("HIGH", _("High Risk — Suspected")),
        ("GHOST", _("Ghost Worker — Blocked")),
    ]

    employee_id = models.OneToOneField(
        Employee,
        on_delete=models.CASCADE,
        related_name="ghost_verification",
        verbose_name=_("Employee"),
    )
    trust_score = models.FloatField(default=0.0, verbose_name=_("Trust Score"))
    risk_level = models.CharField(
        max_length=10,
        choices=RISK_CHOICES,
        default="HIGH",
        verbose_name=_("Risk Level"),
    )
    face_match_score = models.FloatField(
        null=True, blank=True, verbose_name=_("Face Match Score")
    )
    squad_account_id = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Squad Account ID")
    )
    squad_account_number = models.CharField(
        max_length=20, null=True, blank=True, verbose_name=_("Squad Account Number")
    )
    bvn_verified = models.BooleanField(default=False, verbose_name=_("BVN Verified"))
    bvn_name_match = models.BooleanField(
        default=False, verbose_name=_("BVN Name Match")
    )
    last_verified = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Last Verified At")
    )
    payroll_blocked = models.BooleanField(
        default=False,
        verbose_name=_("Payroll Blocked"),
        help_text=_("Manually block Squad disbursement for this employee"),
    )

    def __str__(self):
        return f"{self.employee_id.get_full_name()} — {self.risk_level} ({self.trust_score:.2f})"

    class Meta:
        verbose_name = _("Worker Verification")
        verbose_name_plural = _("Worker Verifications")


class GhostDetectionLog(HorillaModel):
    SOURCE_CHOICES = [
        ("iot_face", _("IoT Face Scan")),
        ("bvn_check", _("BVN Check")),
        ("manual", _("Manual Review")),
        ("payroll_trigger", _("Payroll Trigger")),
    ]
    VERDICT_CHOICES = [
        ("verified", _("Verified")),
        ("suspicious", _("Suspicious")),
        ("ghost", _("Ghost")),
    ]

    worker_verification = models.ForeignKey(
        WorkerVerification,
        on_delete=models.CASCADE,
        related_name="detection_logs",
    )
    source = models.CharField(
        max_length=20, choices=SOURCE_CHOICES, default="iot_face"
    )
    face_match_score = models.FloatField(null=True, blank=True)
    trust_score = models.FloatField()
    risk_level = models.CharField(max_length=10)
    verdict = models.CharField(max_length=15, choices=VERDICT_CHOICES)
    device_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("ESP32 Device ID")
    )
    raw_payload = models.JSONField(null=True, blank=True)

    def __str__(self):
        return (
            f"{self.worker_verification.employee_id.get_full_name()} "
            f"— {self.verdict} ({self.trust_score:.2f})"
        )

    class Meta:
        verbose_name = _("Ghost Detection Log")
        verbose_name_plural = _("Ghost Detection Logs")
        ordering = ["-created_at"]


class PayrollDisbursement(HorillaModel):
    STATUS_CHOICES = [
        ("pending", _("Pending")),
        ("approved", _("Approved & Disbursed")),
        ("blocked", _("Blocked — Low Trust Score")),
        ("refunded", _("Refunded")),
        ("failed", _("Failed")),
    ]

    worker_verification = models.ForeignKey(
        WorkerVerification,
        on_delete=models.CASCADE,
        related_name="disbursements",
    )
    payslip = models.ForeignKey(
        "payroll.Payslip",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="squad_disbursements",
    )
    payslip_reference = models.CharField(max_length=255, db_index=True)
    squad_transaction_ref = models.CharField(
        max_length=255, null=True, blank=True, unique=True
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=5, default="NGN")
    trust_score_at_disbursement = models.FloatField()
    status = models.CharField(
        max_length=15, choices=STATUS_CHOICES, default="pending"
    )
    squad_response = models.JSONField(null=True, blank=True)
    disbursed_at = models.DateTimeField(null=True, blank=True)
    refund_reason = models.TextField(null=True, blank=True)

    def __str__(self):
        return (
            f"{self.worker_verification.employee_id.get_full_name()} "
            f"— ₦{self.amount} [{self.status}]"
        )

    class Meta:
        verbose_name = _("Payroll Disbursement")
        verbose_name_plural = _("Payroll Disbursements")
