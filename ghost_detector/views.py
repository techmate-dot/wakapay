import logging
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from employee.models import Employee

from .ai_services import FaceVerificationService, TrustScoreCalculator
from .models import GhostDetectionLog, PayrollDisbursement, WorkerVerification
from .squad_client import SquadAPIError, SquadClient

logger = logging.getLogger(__name__)

# Module-level singletons — backend detection runs once at startup
face_svc = FaceVerificationService()
trust_calc = TrustScoreCalculator()


def _create_attendance_record(employee):
    """
    Create Horilla AttendanceActivity + Attendance for a clock-in right now.
    Works even if the employee has no shift/work_type assigned — uses sane defaults.
    Called by both the web webcam check-in and ESP32 IoT endpoint.
    """
    from attendance.methods.utils import shift_schedule_today
    from attendance.models import EmployeeShiftDay
    from attendance.views.clock_in_out import clock_in_attendance_and_activity

    now = timezone.now()
    date_today = now.date()
    day_name = date_today.strftime("%A").lower()
    day = EmployeeShiftDay.objects.filter(day=day_name).first()
    if not day:
        return  # Weekend or shift days not seeded yet
    work_info = getattr(employee, "employee_work_info", None)
    shift = getattr(work_info, "shift_id", None) if work_info else None
    minimum_hour, start_sec, end_sec = shift_schedule_today(day, shift)
    clock_in_attendance_and_activity(
        employee=employee,
        date_today=date_today,
        attendance_date=date_today,
        day=day,
        now=now.strftime("%H:%M"),
        shift=shift,
        minimum_hour=minimum_hour,
        start_time=start_sec,
        end_time=end_sec,
        in_datetime=now,
    )


class WorkerVerifyAPIView(APIView):
    """
    POST /api/ghost-detector/verify/

    IoT endpoint. ESP32-P4 sends:
      {
        "employee_id": 1,
        "image": "<base64 JPEG>",
        "device_id": "ESP32-CAM-001"
      }

    Returns:
      {
        "verified": true,
        "trust_score": 0.84,
        "risk_level": "LOW",
        "face_match_score": 0.91,
        "bvn_verified": true,
        "squad_payment_status": "approved"
      }
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        employee_id = request.data.get("employee_id")
        b64_image = request.data.get("image", "")
        device_id = request.data.get("device_id", "UNKNOWN")

        try:
            employee = Employee.objects.get(id=employee_id, is_active=True)
        except Employee.DoesNotExist:
            return Response(
                {"error": "Employee not found"}, status=status.HTTP_404_NOT_FOUND
            )

        # Face recognition against enrolled photo
        face_score = 0.0
        face_debug = {"note": "no enrolled photo"}
        enrolled_face = employee.face_detection.first()
        if enrolled_face and b64_image:
            try:
                face_score, face_debug = face_svc.verify(
                    enrolled_face.image.path, b64_image
                )
            except Exception as exc:
                face_debug = {"error": str(exc)}
                logger.warning(f"Face verification failed for emp {employee_id}: {exc}")
        elif not enrolled_face:
            face_debug = {"note": "No enrolled face photo — use /enroll/ first"}

        # Get or create verification record
        verification, _ = WorkerVerification.objects.get_or_create(
            employee_id=employee
        )

        # Calculate trust score
        trust_score, risk_level = trust_calc.calculate(
            face_score, verification.bvn_verified
        )

        # Squad payment gate decision
        threshold = getattr(settings, "GHOST_TRUST_SCORE_THRESHOLD", 0.65)
        squad_payment_status = "approved" if trust_score >= threshold else "blocked"

        verdict = (
            "verified"
            if risk_level == "LOW"
            else "ghost"
            if risk_level == "GHOST"
            else "suspicious"
        )

        # Persist log entry (never updated, append-only)
        GhostDetectionLog.objects.create(
            worker_verification=verification,
            source="iot_face",
            face_match_score=face_score,
            trust_score=trust_score,
            risk_level=risk_level,
            verdict=verdict,
            device_id=device_id,
            raw_payload={"face_debug": face_debug},
        )

        # Update live verification record
        verification.trust_score = trust_score
        verification.risk_level = risk_level
        verification.face_match_score = face_score
        verification.last_verified = timezone.now()
        verification.save()

        # Bridge: create real Horilla attendance record so ESP32 check-ins
        # appear on the attendance dashboard alongside web check-ins.
        if risk_level in ("LOW", "MEDIUM"):
            try:
                _create_attendance_record(employee)
            except Exception as esp_err:
                logger.warning(f"ESP32 attendance bridge failed for {employee}: {esp_err}")

        return Response(
            {
                "verified": risk_level in ("LOW", "MEDIUM"),
                "trust_score": trust_score,
                "risk_level": risk_level,
                "face_match_score": round(face_score, 4),
                "bvn_verified": verification.bvn_verified,
                "squad_payment_status": squad_payment_status,
                "employee": employee.get_full_name(),
            },
            status=status.HTTP_200_OK,
        )


class EnrollWorkerAPIView(APIView):
    """
    POST /api/ghost-detector/enroll/

    Registers a worker with Squad (BVN validation) and creates their
    WorkerVerification record. Call this at onboarding before first payroll.

    Request body:
      {
        "employee_id": 1
      }
    The employee must have additional_info.bvn set before calling this.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        employee_id = request.data.get("employee_id")
        try:
            employee = Employee.objects.get(id=employee_id, is_active=True)
        except Employee.DoesNotExist:
            return Response({"error": "Employee not found"}, status=404)

        verification, created = WorkerVerification.objects.get_or_create(
            employee_id=employee
        )

        squad_result = {}
        squad_error = None
        try:
            client = SquadClient()
            result = client.create_virtual_account(employee)
            account_data = result.get("data", {})
            verification.squad_account_id = str(account_data.get("id", ""))
            verification.squad_account_number = account_data.get(
                "virtual_account_number", ""
            )
            verification.bvn_verified = True
            verification.bvn_name_match = True
            verification.save()
            squad_result = account_data
        except SquadAPIError as exc:
            squad_error = str(exc)
            logger.error(f"Squad enroll error for employee {employee_id}: {exc}")

        GhostDetectionLog.objects.create(
            worker_verification=verification,
            source="bvn_check",
            trust_score=verification.trust_score,
            risk_level=verification.risk_level,
            verdict="verified" if not squad_error else "suspicious",
            raw_payload={
                "squad_result": squad_result,
                "squad_error": squad_error,
            },
        )

        return Response(
            {
                "employee_id": employee_id,
                "employee_name": employee.get_full_name(),
                "squad_account_created": not bool(squad_error),
                "bvn_verified": verification.bvn_verified,
                "squad_account_number": verification.squad_account_number,
                "squad_error": squad_error,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class DisbursePayrollAPIView(APIView):
    """
    POST /api/ghost-detector/disburse/

    Monthly attendance-based payroll gate. At payroll time, the system counts
    how many IoT face check-ins the employee made during the pay period and
    computes a monthly trust score. Only employees above the threshold receive
    a Squad payout.

    Request body:
      {
        "employee_id": 1,
        "amount": 150000.00,
        "payslip_ref": "MAY2026-EMP001",
        "bank_code": "058",
        "account_number": "0123456789",
        "pay_period_start": "2026-05-01",   (optional, defaults to 1st of current month)
        "pay_period_end": "2026-05-31",     (optional, defaults to today)
        "expected_days": 22                  (optional, default 22 working days)
      }

    Monthly trust score = 0.60 × attendance_rate + 0.40 × avg_face_score
    where attendance_rate = verified_checkins / expected_days (clamped 0–1).
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        from django.db.models import Avg
        from datetime import date

        employee_id = request.data.get("employee_id")
        amount = request.data.get("amount", 0)
        payslip_ref = request.data.get("payslip_ref", "")
        bank_code = request.data.get("bank_code", "")
        account_number = request.data.get("account_number", "")
        expected_days = int(request.data.get("expected_days", 22))

        today = date.today()
        try:
            period_start = request.data.get("pay_period_start") or today.replace(day=1).isoformat()
            period_end = request.data.get("pay_period_end") or today.isoformat()
        except Exception:
            period_start = today.replace(day=1).isoformat()
            period_end = today.isoformat()

        try:
            employee = Employee.objects.get(id=employee_id, is_active=True)
        except Employee.DoesNotExist:
            return Response({"error": "Employee not found"}, status=404)

        try:
            verification = employee.ghost_verification
        except WorkerVerification.DoesNotExist:
            return Response(
                {"error": "Employee not enrolled in ghost detection. Call /enroll/ first."},
                status=400,
            )

        # Compute monthly attendance-based trust score
        period_logs = GhostDetectionLog.objects.filter(
            worker_verification=verification,
            source="iot_face",
            verdict="verified",
            created_at__date__gte=period_start,
            created_at__date__lte=period_end,
        )
        verified_checkins = period_logs.count()
        avg_face = period_logs.aggregate(avg=Avg("face_match_score"))["avg"] or 0.0

        attendance_rate = min(1.0, verified_checkins / max(expected_days, 1))
        monthly_score = round(0.60 * attendance_rate + 0.40 * avg_face, 4)

        # Re-run risk classification on monthly score
        trust_calc_local = TrustScoreCalculator()
        monthly_trust, risk_level = trust_calc_local.calculate(monthly_score, verification.bvn_verified)

        threshold = getattr(settings, "GHOST_TRUST_SCORE_THRESHOLD", 0.65)

        disbursement = PayrollDisbursement.objects.create(
            worker_verification=verification,
            payslip_reference=payslip_ref,
            amount=amount,
            trust_score_at_disbursement=monthly_trust,
            status="pending",
        )

        if verification.payroll_blocked or monthly_trust < threshold:
            disbursement.status = "blocked"
            disbursement.save()
            return Response(
                {
                    "status": "blocked",
                    "reason": "Monthly trust score below threshold or payroll manually blocked",
                    "monthly_trust_score": monthly_trust,
                    "attendance_rate": round(attendance_rate, 4),
                    "verified_checkins": verified_checkins,
                    "expected_days": expected_days,
                    "avg_face_score": round(avg_face, 4),
                    "threshold": threshold,
                    "risk_level": risk_level,
                    "pay_period": f"{period_start} → {period_end}",
                    "employee": employee.get_full_name(),
                    "disbursement_id": disbursement.id,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        squad_ref = f"SBKA4KHTDJ_{payslip_ref}_{uuid.uuid4().hex[:8].upper()}"
        try:
            client = SquadClient()
            result = client.disburse_payroll(
                employee, amount, squad_ref, bank_code, account_number
            )
            disbursement.squad_transaction_ref = squad_ref
            disbursement.squad_response = result
            disbursement.status = "approved"
            disbursement.disbursed_at = timezone.now()
            disbursement.save()

            return Response(
                {
                    "status": "approved",
                    "squad_transaction_ref": squad_ref,
                    "amount": str(amount),
                    "employee": employee.get_full_name(),
                    "monthly_trust_score": monthly_trust,
                    "attendance_rate": round(attendance_rate, 4),
                    "verified_checkins": verified_checkins,
                    "expected_days": expected_days,
                    "avg_face_score": round(avg_face, 4),
                    "pay_period": f"{period_start} → {period_end}",
                    "disbursement_id": disbursement.id,
                },
                status=status.HTTP_200_OK,
            )
        except SquadAPIError as exc:
            disbursement.status = "failed"
            disbursement.squad_response = {"error": str(exc)}
            disbursement.save()
            return Response(
                {"status": "failed", "error": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )


class SquadWebhookAPIView(APIView):
    """
    POST /api/ghost-detector/webhook/

    Receives real-time payment events from Squad.
    CSRF exempt; HMAC-SHA512 signature-verified instead.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    @csrf_exempt
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def post(self, request):
        signature = request.META.get("HTTP_X_SQUAD_ENCRYPTED_BODY", "")
        payload = request.data

        client = SquadClient()
        if not client.process_webhook(payload, signature):
            return Response(
                {"error": "Invalid webhook signature"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Deduplicate — update matching disbursement record
        transaction_ref = payload.get("data", {}).get("transaction_ref", "")
        if transaction_ref:
            event = payload.get("Event", "").lower()
            new_status = "approved" if "success" in event else "failed"
            PayrollDisbursement.objects.filter(
                squad_transaction_ref=transaction_ref
            ).update(squad_response=payload, status=new_status)

        return Response({"received": True}, status=status.HTTP_200_OK)


class DashboardStatsAPIView(APIView):
    """
    GET /api/ghost-detector/dashboard/
    Returns aggregated stats for the ghost detector dashboard.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.db.models import Avg, Count

        verifications = WorkerVerification.objects.filter(is_active=True)
        agg = verifications.aggregate(avg_score=Avg("trust_score"), total=Count("id"))

        risk_breakdown = {
            risk: verifications.filter(risk_level=risk).count()
            for risk in ("LOW", "MEDIUM", "HIGH", "GHOST")
        }

        recent_logs = (
            GhostDetectionLog.objects.select_related("worker_verification__employee_id")
            .order_by("-created_at")[:10]
        )

        return Response(
            {
                "overview": {
                    "total_enrolled": agg["total"],
                    "average_trust_score": round(agg["avg_score"] or 0, 3),
                    "risk_breakdown": risk_breakdown,
                    "blocked_payroll_count": PayrollDisbursement.objects.filter(
                        status="blocked"
                    ).count(),
                },
                "recent_verifications": [
                    {
                        "employee": log.worker_verification.employee_id.get_full_name(),
                        "verdict": log.verdict,
                        "trust_score": log.trust_score,
                        "risk_level": log.risk_level,
                        "source": log.source,
                        "device_id": log.device_id,
                        "timestamp": log.created_at.isoformat(),
                    }
                    for log in recent_logs
                ],
            }
        )


class SquadWalletBalanceView(APIView):
    """
    GET /api/ghost-detector/wallet-balance/
    Returns the Squad merchant wallet balance.
    This is the source of funds for all payroll disbursements.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            client = SquadClient()
            result = client.get_wallet_balance()
            balance_kobo = result.get("data", {}).get("balance", 0)
            balance_ngn = balance_kobo / 100 if balance_kobo else 0
            return Response(
                {
                    "wallet_balance_ngn": balance_ngn,
                    "wallet_balance_kobo": balance_kobo,
                    "currency": "NGN",
                    "source": "Squad merchant wallet",
                    "note": "All payroll disbursements are debited from this wallet. Fund it via Squad dashboard.",
                }
            )
        except SquadAPIError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class RefundGhostPaymentAPIView(APIView):
    """
    POST /api/ghost-detector/refund/
    Reverses a confirmed ghost worker payment via Squad refund API.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        disbursement_id = request.data.get("disbursement_id")
        reason = request.data.get("reason", "Ghost worker detected")

        try:
            disbursement = PayrollDisbursement.objects.get(id=disbursement_id)
        except PayrollDisbursement.DoesNotExist:
            return Response({"error": "Disbursement not found"}, status=404)

        if not disbursement.squad_transaction_ref:
            return Response(
                {"error": "No Squad transaction reference on this disbursement"}, status=400
            )

        try:
            client = SquadClient()
            result = client.refund_ghost_payment(
                disbursement.squad_transaction_ref, reason
            )
            disbursement.status = "refunded"
            disbursement.refund_reason = reason
            disbursement.squad_response = result
            disbursement.save()
            return Response({"status": "refunded", "result": result})
        except SquadAPIError as exc:
            return Response(
                {"status": "failed", "error": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )


@login_required
def face_clock_in(request):
    """
    Web view called by the attendance Check-In webcam modal.
    Verifies the employee's face, logs the attempt, then either:
    - Returns the blocked partial (HIGH/GHOST + enrolled photo exists)
    - Delegates to Horilla's clock_in view (all other cases)
    """
    try:
        employee = request.user.employee_get
    except Exception:
        from django.http import HttpResponse
        return HttpResponse(
            '<p style="color:red;">No employee profile linked to this user.</p>'
        )

    b64_image = request.POST.get("image", "")
    face_score, debug = 0.0, {"note": "no enrolled photo"}
    enrolled = employee.face_detection.first()

    if enrolled and b64_image:
        try:
            face_score, debug = face_svc.verify(enrolled.image.path, b64_image)
        except Exception as exc:
            debug = {"error": str(exc)}
            logger.warning(f"face_clock_in verify failed for {employee}: {exc}")

    trust_score, risk_level = trust_calc.calculate(face_score, False)

    verification, _ = WorkerVerification.objects.get_or_create(employee_id=employee)
    GhostDetectionLog.objects.create(
        worker_verification=verification,
        source="iot_face",
        face_match_score=face_score,
        trust_score=trust_score,
        risk_level=risk_level,
        verdict="verified" if risk_level in ("LOW", "MEDIUM") else "ghost",
        device_id="HORILLA-WEB",
        raw_payload=debug,
    )
    verification.face_match_score = face_score
    verification.trust_score = trust_score
    verification.risk_level = risk_level
    verification.last_verified = timezone.now()
    verification.save()

    if risk_level in ("HIGH", "GHOST") and enrolled:
        return render(
            request,
            "ghost_detector/face_clock_in_blocked.html",
            {"trust_score": trust_score, "face_score": face_score, "risk_level": risk_level},
        )

    # Create real attendance record directly — bypasses horilla_clock_in's
    # work_info requirement so it works even without shift assigned.
    try:
        _create_attendance_record(employee)
    except Exception as exc:
        logger.warning(f"face_clock_in attendance record failed for {employee}: {exc}")

    from django.http import HttpResponse
    from django.utils.translation import gettext as _t
    # Return the same Check-Out button fragment that horilla's clock_in returns,
    # so the HTMX swap in #attendance-activity-container shows Check-Out.
    return HttpResponse(
        f'<button class="oh-btn oh-btn--warning-outline check-in mr-2"'
        f' hx-get="/attendance/clock-out"'
        f' hx-target="#attendance-activity-container"'
        f' hx-swap="innerHTML">'
        f'<ion-icon name="exit-outline"></ion-icon>'
        f'<span>{_t("Check-Out")}</span>'
        f"</button>"
    )


class KioskCheckInAPIView(APIView):
    """
    POST /api/ghost-detector/kiosk-checkin/   (also aliased as demo-checkin/)

    Primary check-in endpoint for both the physical ESP32 kiosk and demo testing.
    Employees identify themselves by phone number; face scan is optional in demo mode.

    Demo mode (no image needed):
      {"phone": "08012345678", "mode": "demo"}

    Production mode (face image required for verification):
      {"phone": "08012345678", "mode": "production", "image": "<base64-jpeg>"}

    Backward-compat: also accepts "employee_id" (numeric ID or name prefix).
    """

    permission_classes = [AllowAny]

    def _resolve_employee(self, ref):
        """Look up an active employee by phone, name prefix, or numeric ID."""
        if not ref:
            return None
        ref_str = str(ref).strip()

        # 1. Phone number lookup (primary — digits only or starts with +)
        if ref_str.lstrip("+").isdigit():
            emp = Employee.objects.filter(phone=ref_str, is_active=True).first()
            if not emp and len(ref_str) >= 9:
                # Fuzzy match: last 9 digits handles 0-prefix vs +234 prefix
                emp = Employee.objects.filter(
                    phone__endswith=ref_str[-9:], is_active=True
                ).first()
            if emp:
                return emp
            # Also try as numeric ID (for old demo-checkin callers)
            try:
                return Employee.objects.filter(id=int(ref_str), is_active=True).first()
            except (ValueError, TypeError):
                pass

        # 2. Name prefix lookup (for demo convenience)
        return (
            Employee.objects.filter(employee_first_name__icontains=ref_str, is_active=True).first()
            or Employee.objects.filter(employee_last_name__icontains=ref_str, is_active=True).first()
        )

    def post(self, request):
        ref = request.data.get("phone") or request.data.get("employee_id")
        if not ref:
            return Response({"error": "phone (or employee_id) is required"}, status=400)

        mode = request.data.get("mode", "production").lower()
        employee = self._resolve_employee(ref)
        if not employee:
            return Response({"error": f"No active employee found for: {ref}"}, status=404)

        if mode == "demo":
            # Demo mode: skip image comparison, assign high mock AI score
            face_score  = 0.87
            trust_score = 0.92
            risk_level  = "LOW"
            verdict     = "verified"
            verified    = True
        else:
            # Production mode: real face verification against enrolled photo
            b64_image = request.data.get("image", "")
            face_score, face_debug = 0.0, {"note": "no enrolled photo"}
            enrolled = employee.face_detection.first()
            if enrolled and b64_image:
                try:
                    face_score, face_debug = face_svc.verify(enrolled.image.path, b64_image)
                except Exception as exc:
                    face_debug = {"error": str(exc)}
                    logger.warning(f"Kiosk face verify failed for {employee}: {exc}")
            trust_score, risk_level = trust_calc.calculate(face_score, False)
            verified = risk_level in ("LOW", "MEDIUM")
            verdict  = "verified" if verified else "ghost"

        # Persist ghost detector records
        verification, _ = WorkerVerification.objects.get_or_create(employee_id=employee)
        GhostDetectionLog.objects.create(
            worker_verification=verification,
            source="iot_face",
            face_match_score=face_score,
            trust_score=trust_score,
            risk_level=risk_level,
            verdict=verdict,
            device_id="DEMO-KIOSK" if mode == "demo" else "ESP32-KIOSK",
            raw_payload={"mode": mode},
        )
        verification.trust_score      = trust_score
        verification.risk_level       = risk_level
        verification.face_match_score = face_score
        verification.last_verified    = timezone.now()
        verification.save()

        attendance_recorded = False
        if verified:
            try:
                _create_attendance_record(employee)
                attendance_recorded = True
            except Exception as exc:
                logger.warning(f"Kiosk attendance record failed for {employee}: {exc}")

        threshold = float(getattr(settings, "GHOST_TRUST_SCORE_THRESHOLD", 0.65))
        return Response({
            "employee":             employee.get_full_name(),
            "employee_id":          employee.id,
            "phone":                employee.phone,
            "checked_in":           verified,
            "attendance_recorded":  attendance_recorded,
            "trust_score":          trust_score,
            "face_match_score":     round(face_score, 4),
            "risk_level":           risk_level,
            "verdict":              verdict,
            "squad_payment_status": "approved" if trust_score >= threshold else "blocked",
            "mode":                 mode,
        })


# Backward-compatible alias — old callers using demo-checkin/ still work
DemoCheckInAPIView = KioskCheckInAPIView


class DisbursePayslipViaSquadView(APIView):
    """
    POST /api/ghost-detector/disburse-payslip/

    Disburse a confirmed Horilla payslip via Squad bank transfer.

    Body: {"payslip_id": 5}
    or:   {"group_name": "MAY2026"}  — disbursed all confirmed payslips in that group
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        from payroll.models import Payslip

        payslip_id = request.data.get("payslip_id")
        group_name = request.data.get("group_name")

        if payslip_id:
            try:
                payslips = [Payslip.objects.get(id=payslip_id)]
            except Payslip.DoesNotExist:
                return Response({"error": "Payslip not found"}, status=404)
        elif group_name:
            payslips = list(
                Payslip.objects.filter(
                    group_name=group_name, status="confirmed"
                ).select_related("employee_id")
            )
            if not payslips:
                return Response(
                    {"error": f"No confirmed payslips found for group '{group_name}'"},
                    status=404,
                )
        else:
            return Response(
                {"error": "Provide payslip_id or group_name"}, status=400
            )

        results = []
        client = SquadClient()

        for payslip in payslips:
            employee = payslip.employee_id
            amount = float(payslip.net_pay or 0)

            bank_details = getattr(employee, "employee_bank_details", None)
            if not bank_details:
                results.append({
                    "employee": employee.get_full_name(),
                    "status": "skipped",
                    "reason": "No bank details on file",
                })
                continue

            bank_code = bank_details.any_other_code1 or ""
            account_number = bank_details.account_number or ""

            if not bank_code or not account_number:
                results.append({
                    "employee": employee.get_full_name(),
                    "status": "skipped",
                    "reason": "Incomplete bank details (need account number + bank code)",
                })
                continue

            verification, _ = WorkerVerification.objects.get_or_create(employee_id=employee)

            if verification.payroll_blocked or verification.trust_score < getattr(
                settings, "GHOST_TRUST_SCORE_THRESHOLD", 0.65
            ):
                disbursement = PayrollDisbursement.objects.create(
                    worker_verification=verification,
                    payslip=payslip,
                    payslip_reference=str(payslip.id),
                    amount=amount,
                    trust_score_at_disbursement=verification.trust_score,
                    status="blocked",
                )
                results.append({
                    "employee": employee.get_full_name(),
                    "status": "blocked",
                    "trust_score": verification.trust_score,
                    "disbursement_id": disbursement.id,
                })
                continue

            squad_ref = f"SBKA4KHTDJ_PS{payslip.id}_{uuid.uuid4().hex[:8].upper()}"
            disbursement = PayrollDisbursement.objects.create(
                worker_verification=verification,
                payslip=payslip,
                payslip_reference=str(payslip.id),
                amount=amount,
                trust_score_at_disbursement=verification.trust_score,
                status="pending",
            )

            try:
                result = client.disburse_payroll(
                    employee, amount, squad_ref, bank_code, account_number
                )
                disbursement.squad_transaction_ref = squad_ref
                disbursement.squad_response = result
                disbursement.status = "approved"
                disbursement.disbursed_at = timezone.now()
                disbursement.save()

                payslip.status = "paid"
                payslip.save()

                results.append({
                    "employee": employee.get_full_name(),
                    "status": "approved",
                    "squad_ref": squad_ref,
                    "amount": amount,
                    "disbursement_id": disbursement.id,
                })
            except SquadAPIError as exc:
                disbursement.status = "failed"
                disbursement.squad_response = {"error": str(exc)}
                disbursement.save()
                results.append({
                    "employee": employee.get_full_name(),
                    "status": "failed",
                    "error": str(exc),
                    "disbursement_id": disbursement.id,
                })

        approved = sum(1 for r in results if r["status"] == "approved")
        return Response(
            {
                "total": len(results),
                "approved": approved,
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


class AccountLookupAPIView(APIView):
    """POST /api/ghost-detector/account-lookup/ — verify a bank account via Squad."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        bank_code = request.data.get("bank_code", "").strip()
        account_number = request.data.get("account_number", "").strip()
        if not bank_code or not account_number:
            return Response(
                {"error": "bank_code and account_number required"}, status=400
            )
        try:
            result = SquadClient().lookup_account(bank_code, account_number)
            data = result.get("data", {})
            return Response(
                {
                    "account_name": data.get("account_name") or data.get("AccountName", ""),
                    "account_number": account_number,
                }
            )
        except SquadAPIError as exc:
            return Response({"error": str(exc)}, status=502)


class PayContractorViaSquadView(APIView):
    """POST /api/ghost-detector/pay-contractor/ — pay one or many contractors directly."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        from payroll.models import Contract

        contract_id = request.data.get("contract_id")
        contract_ids = list(request.data.get("contract_ids", []))
        if contract_id:
            contract_ids = [contract_id]

        if not contract_ids:
            return Response({"error": "contract_id or contract_ids required"}, status=400)

        client = SquadClient()
        results = []

        for cid in contract_ids:
            try:
                contract = Contract.objects.get(id=cid)
            except Contract.DoesNotExist:
                results.append({"contract_id": cid, "status": "error", "error": "Not found"})
                continue

            employee = contract.employee_id
            try:
                bank = employee.employee_bank_details
                account_number = bank.account_number
                bank_code = bank.any_other_code1
                if not bank_code or not account_number:
                    raise ValueError("Incomplete bank details")
            except Exception:
                results.append(
                    {
                        "contract_id": cid,
                        "employee": employee.get_full_name(),
                        "status": "error",
                        "error": "No bank details on file. Ask employee to complete onboarding.",
                    }
                )
                continue

            amount = float(contract.wage)
            squad_ref = f"SBKA4KHTDJ_CTR{contract.id}_{uuid.uuid4().hex[:8].upper()}"

            try:
                result = client.disburse_payroll(
                    employee, amount, squad_ref, bank_code, account_number
                )
                PayrollDisbursement.objects.create(
                    employee_id=employee,
                    amount=amount,
                    status="approved",
                    squad_transaction_ref=squad_ref,
                    squad_response=result,
                )
                results.append(
                    {
                        "contract_id": cid,
                        "employee": employee.get_full_name(),
                        "amount": amount,
                        "squad_ref": squad_ref,
                        "status": "success",
                    }
                )
            except SquadAPIError as exc:
                PayrollDisbursement.objects.create(
                    employee_id=employee,
                    amount=amount,
                    status="failed",
                    squad_transaction_ref=squad_ref,
                    squad_response={"error": str(exc)},
                )
                results.append(
                    {
                        "contract_id": cid,
                        "employee": employee.get_full_name(),
                        "status": "error",
                        "error": str(exc),
                    }
                )

        overall = "success" if results and all(r["status"] == "success" for r in results) else "partial"
        return Response({"status": overall, "results": results})
