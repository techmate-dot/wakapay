from django.db.models.signals import post_save
from django.dispatch import receiver


def sync_face_detection_image(sender, instance, **kwargs):
    """
    When an employee's profile photo is saved, automatically sync it to
    EmployeeFaceDetection so the AI face verification uses the same image.
    This means HR only needs to upload the profile photo once.
    """
    if not instance.employee_profile:
        return
    try:
        from facedetection.models import EmployeeFaceDetection
        face_det, _ = EmployeeFaceDetection.objects.get_or_create(employee_id=instance)
        if face_det.image.name != instance.employee_profile.name:
            EmployeeFaceDetection.objects.filter(pk=face_det.pk).update(
                image=instance.employee_profile.name
            )
    except Exception:
        pass
