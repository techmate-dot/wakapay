from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from .models import GhostDetectionLog, PayrollDisbursement, WorkerVerification


@login_required
def test_verify(request):
    return render(request, "ghost_detector/test_verify.html")


@login_required
def ai_stat_card(request):
    stat = request.GET.get("stat", "verified")
    today = timezone.now().date()
    if stat == "verified":
        count = GhostDetectionLog.objects.filter(
            created_at__date=today, source="iot_face", verdict="verified"
        ).count()
    else:
        count = GhostDetectionLog.objects.filter(
            created_at__date=today, source="iot_face", verdict="ghost"
        ).count()
    return render(request, "ghost_detector/partials/ai_stat_card.html", {"stat": stat, "count": count})


@login_required
def ai_log_partial(request):
    logs = GhostDetectionLog.objects.select_related(
        "worker_verification__employee_id"
    ).filter(source="iot_face").order_by("-created_at")[:30]
    return render(request, "ghost_detector/partials/ai_log_table.html", {"logs": logs})


@login_required
def dashboard(request):
    risk_data = {
        risk: WorkerVerification.objects.filter(risk_level=risk, is_active=True).count()
        for risk in ("LOW", "MEDIUM", "HIGH", "GHOST")
    }
    today = timezone.now().date()
    context = {
        "total_enrolled": WorkerVerification.objects.filter(is_active=True).count(),
        "ghost_count": risk_data["GHOST"],
        "high_risk_count": risk_data["HIGH"],
        "blocked_payroll": PayrollDisbursement.objects.filter(status="blocked").count(),
        "approved_payroll": PayrollDisbursement.objects.filter(status="approved").count(),
        "recent_logs": GhostDetectionLog.objects.select_related(
            "worker_verification__employee_id"
        ).order_by("-created_at")[:20],
        "recent_disbursements": PayrollDisbursement.objects.select_related(
            "worker_verification__employee_id"
        ).order_by("-created_at")[:10],
        "risk_data": risk_data,
        "today_checkins": GhostDetectionLog.objects.filter(
            created_at__date=today, source="iot_face"
        ).count(),
        "today_blocked": GhostDetectionLog.objects.filter(
            created_at__date=today, source="iot_face", verdict="ghost"
        ).count(),
    }
    return render(request, "ghost_detector/dashboard.html", context)
