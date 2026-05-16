from rest_framework import serializers

from .models import GhostDetectionLog, PayrollDisbursement, WorkerVerification


class WorkerVerificationSerializer(serializers.ModelSerializer):
    employee_name = serializers.SerializerMethodField()

    def get_employee_name(self, obj):
        return obj.employee_id.get_full_name()

    class Meta:
        model = WorkerVerification
        fields = "__all__"


class GhostDetectionLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = GhostDetectionLog
        fields = "__all__"


class PayrollDisbursementSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollDisbursement
        fields = "__all__"
