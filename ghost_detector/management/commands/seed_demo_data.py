from datetime import time

from django.core.management.base import BaseCommand


def _get_or_create_horilla(model, defaults=None, **kwargs):
    """
    Horilla models have a broken save() that forwards kwargs to clean(),
    breaking Django's standard get_or_create(). Use explicit get/save instead.
    """
    try:
        return model.objects.get(**kwargs), False
    except model.DoesNotExist:
        obj = model(**kwargs, **(defaults or {}))
        obj.save()
        return obj, True


class Command(BaseCommand):
    help = "Seed Waka Pay demo base data (shifts, work types, job positions)"

    def handle(self, *args, **options):
        self._seed_work_types()
        self._seed_shift()
        self._seed_jobs()
        self._seed_attendance_setting()
        self.stdout.write(self.style.SUCCESS("Waka Pay demo data seeded successfully."))

    def _seed_work_types(self):
        from attendance.models import WorkType

        for name in ["Office", "Remote", "Field"]:
            _, created = _get_or_create_horilla(WorkType, work_type=name)
            if created:
                self.stdout.write(f"  Created WorkType: {name}")

    def _seed_shift(self):
        from base.models import EmployeeShift, EmployeeShiftDay, EmployeeShiftSchedule

        shift, created = _get_or_create_horilla(
            EmployeeShift,
            employee_shift="Standard 9-5",
            defaults={"weekly_full_time": "40:00", "full_time": "200:00"},
        )
        if created:
            self.stdout.write("  Created shift: Standard 9-5")

        for day_name in ["monday", "tuesday", "wednesday", "thursday", "friday"]:
            day = EmployeeShiftDay.objects.filter(day=day_name).first()
            if not day:
                self.stdout.write(f"  WARNING: EmployeeShiftDay '{day_name}' not found — skipping")
                continue
            _, created = _get_or_create_horilla(
                EmployeeShiftSchedule,
                shift_id=shift,
                day=day,
                defaults={
                    "minimum_working_hour": "08:00",
                    "start_time": time(9, 0),
                    "end_time": time(17, 0),
                },
            )
            if created:
                self.stdout.write(f"  Created schedule for {day_name}")

    def _seed_jobs(self):
        from base.models import Department
        from recruitment.models import JobPosition

        tech_dept, _ = _get_or_create_horilla(Department, department="Technology")
        hr_dept, _ = _get_or_create_horilla(Department, department="Human Resources")
        fin_dept, _ = _get_or_create_horilla(Department, department="Finance")

        positions = [
            ("Software Engineer", tech_dept),
            ("HR Manager", hr_dept),
            ("Accountant", fin_dept),
            ("Operations Lead", tech_dept),
        ]
        for title, dept in positions:
            _, created = _get_or_create_horilla(
                JobPosition, job_position=title, defaults={"department_id": dept}
            )
            if created:
                self.stdout.write(f"  Created JobPosition: {title}")

    def _seed_attendance_setting(self):
        from attendance.models import AttendanceGeneralSetting

        obj, created = _get_or_create_horilla(
            AttendanceGeneralSetting,
            company_id=None,
            defaults={"enable_check_in": True, "time_runner": True},
        )
        if not created and not obj.enable_check_in:
            obj.enable_check_in = True
            obj.save()
            self.stdout.write("  Enabled check-in on existing AttendanceGeneralSetting")
        elif created:
            self.stdout.write("  Created AttendanceGeneralSetting with check-in enabled")
