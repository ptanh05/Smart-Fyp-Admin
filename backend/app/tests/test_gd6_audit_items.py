"""
Tests for GĐ6 audit items:
  - council_generator refuses when scores/signatures exist
  - CouncilReopenAndNotifyAPIView requires reason and writes ScoreChangeLog
  - GradeAppealDecideAPIView RE_DEFENSE resets project
  - defense_scheduler only schedules non-finalized councils
"""
import json
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase, APIClient

from app.models import (
    AcademicBatch,
    CouncilLiveScore,
    CouncilMember,
    CourseClass,
    CustomUser,
    DefenseCouncil,
    DefenseMinutesSignature,
    DefenseScheduleSlot,
    EvaluationPolicy,
    FinalGradeSummary,
    GradeAppeal,
    GraduationProject,
    ProjectTopicArea,
    ScoreChangeLog,
    Student,
    Supervisor,
    SupervisorQuota,
)
from app.services.council_generator import CouncilGeneratorEngine
from app.services.defense_scheduler import DefenseSchedulerEngine


def _make_user(username, user_type="supervisor"):
    return CustomUser.objects.create_user(
        username=username,
        email=f"{username}@utc.edu.vn",
        password="x",
        user_type=user_type,
        first_name=username,
        last_name="Test",
    )


def _make_sup(username, title="ThS"):
    u = _make_user(username, "supervisor")
    return Supervisor.objects.create(
        user=u, supervisor_id=username.upper(),
        department_name="CNTT", academic_title=title,
    )


class CouncilGeneratorGuardTests(APITestCase):
    """Generator must refuse if scores/signatures exist or projects are DEFENDING/DEFENDED."""

    def setUp(self):
        self.admin = _make_user("admin_guard", "admin")
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()

        self.batch = AcademicBatch.objects.create(
            batch_code="GUARD_2026", batch_name="Guard Test", current_stage="PHASE_6_DEFENSE"
        )
        self.topic = ProjectTopicArea.objects.create(name="Guard", code="GRD", is_active=True)
        self.cc = CourseClass.objects.create(
            batch=self.batch, class_code="GRD.01", class_name="Guard Class", program_type="DAI_TRA"
        )
        # 6 supervisors (need >= 5)
        self.sups = [_make_sup(f"g_sup{i}", "TS") for i in range(6)]
        for s in self.sups:
            SupervisorQuota.objects.create(supervisor=s, batch=self.batch, max_total_quota=10)

        self.council = DefenseCouncil.objects.create(
            batch=self.batch, council_number=1, council_name="HĐ Guard", defense_room="P01"
        )
        roles = ["CHAIR", "SECRETARY", "SECRETARY", "MEMBER", "MEMBER"]
        for s, r in zip(self.sups[:5], roles):
            CouncilMember.objects.create(council=self.council, supervisor=s, user=s.user, role=r)

        # Create a student+project in this council
        u = _make_user("st_guard", "student")
        st = Student.objects.create(user=u, registration_no="ST_GRD_01", academic_batch=self.batch, course_class=self.cc)
        self.proj = GraduationProject.objects.create(
            student=st, supervisor=self.sups[5], council=self.council,
            batch=self.batch, topic_category=self.topic,
            topic_title_vi="Guard Project", status="DEFENSE_READY",
            is_eligible_for_defense=True,
        )

    def test_refuses_when_live_scores_exist(self):
        """Generator returns conflict error when CouncilLiveScore rows exist."""
        member = self.council.members.filter(role="CHAIR").first()
        CouncilLiveScore.objects.create(
            council=self.council, project=self.proj, member=member,
            score_presentation=2.5, score_content=2.5, score_qa=1.5, score_demo=1.5, total_score=8.0
        )
        res = CouncilGeneratorEngine.generate_councils_for_batch(batch_id=self.batch.id)
        self.assertFalse(res["success"])
        self.assertTrue(res.get("conflict"))
        self.assertIn("CouncilLiveScore", res.get("error", ""))

    def test_refuses_when_signatures_exist(self):
        """Generator returns conflict error when DefenseMinutesSignature rows exist."""
        member = self.council.members.filter(role="CHAIR").first()
        DefenseMinutesSignature.objects.create(
            council=self.council, project=self.proj, member=member,
            signed_by=self.admin,
        )
        res = CouncilGeneratorEngine.generate_councils_for_batch(batch_id=self.batch.id)
        self.assertFalse(res["success"])
        self.assertTrue(res.get("conflict"))

    def test_refuses_when_project_is_defending(self):
        """Generator returns conflict error when a project is DEFENDING."""
        self.proj.status = "DEFENDING"
        self.proj.save(update_fields=["status"])
        res = CouncilGeneratorEngine.generate_councils_for_batch(batch_id=self.batch.id)
        self.assertFalse(res["success"])
        self.assertTrue(res.get("conflict"))

    def test_ok_when_no_guard_conditions(self):
        """Generator proceeds normally when no guard conditions are met."""
        # Ensure there are enough supervisors for a new council
        # Already have 5 in council + 1 outside = sups[5] is GVHD, so we may need more
        for i in range(6, 10):
            s = _make_sup(f"extra_sup{i}", "TS")
            SupervisorQuota.objects.create(supervisor=s, batch=self.batch, max_total_quota=10)
        res = CouncilGeneratorEngine.generate_councils_for_batch(batch_id=self.batch.id)
        # Should not have conflict key
        self.assertFalse(res.get("conflict", False))


class CouncilReopenRequiresReasonTests(APITestCase):
    """CouncilReopenAndNotifyAPIView must require non-empty reason and write ScoreChangeLog."""

    client: APIClient

    def setUp(self):
        self.admin = _make_user("admin_reopen", "admin")
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client.force_authenticate(user=self.admin)

        self.batch = AcademicBatch.objects.create(
            batch_code="REOPEN_2026", batch_name="Reopen Test", current_stage="PHASE_6_DEFENSE"
        )
        self.topic = ProjectTopicArea.objects.create(name="Reopen", code="REOP", is_active=True)
        self.cc = CourseClass.objects.create(
            batch=self.batch, class_code="REOP.01", class_name="Reopen Class", program_type="DAI_TRA"
        )
        self.council = DefenseCouncil.objects.create(
            batch=self.batch, council_number=1, council_name="HĐ Reopen",
            is_finalized=True,
            locked_at=timezone.now(),
        )
        u = _make_user("st_reopen", "student")
        st = Student.objects.create(user=u, registration_no="ST_REOP_01", academic_batch=self.batch, course_class=self.cc)
        sup = _make_sup("sup_reopen", "TS")
        self.proj = GraduationProject.objects.create(
            student=st, supervisor=sup, council=self.council,
            batch=self.batch, topic_category=self.topic,
            topic_title_vi="Reopen Project", status="PASSED",
            is_eligible_for_defense=True,
        )
        FinalGradeSummary.objects.create(
            project=self.proj, council_avg_score=8.5, final_score_10=8.5, is_finalized=True
        )

    def test_reopen_requires_reason(self):
        """POST without reason returns 400."""
        res = self.client.post(
            f"/admin/councils/{self.council.id}/reopen-and-notify/",
            {"reopen": True, "notify": False},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("reason", res.data.get("detail", "").lower())

    def test_reopen_with_reason_writes_score_change_log(self):
        """POST with reason writes ScoreChangeLog entries."""
        before_count = ScoreChangeLog.objects.filter(council=self.council).count()
        res = self.client.post(
            f"/admin/councils/{self.council.id}/reopen-and-notify/",
            {"reopen": True, "notify": False, "reason": "Điều chỉnh điểm sai"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data.get("reopened"))
        after_count = ScoreChangeLog.objects.filter(council=self.council).count()
        self.assertGreater(after_count, before_count)
        log = ScoreChangeLog.objects.filter(council=self.council, change_type="COUNCIL_REOPEN").first()
        self.assertIsNotNone(log)
        self.assertEqual(log.reason, "Điều chỉnh điểm sai")

    def test_reopen_clears_locked_at(self):
        """After successful reopen, locked_at and locked_by are cleared."""
        self.client.post(
            f"/admin/councils/{self.council.id}/reopen-and-notify/",
            {"reopen": True, "notify": False, "reason": "Test clear lock"},
            format="json",
        )
        self.council.refresh_from_db()
        self.assertIsNone(self.council.locked_at)
        self.assertIsNone(self.council.locked_by)
        self.assertFalse(self.council.is_finalized)


class GradeAppealREDefenseTests(APITestCase):
    """Approving RE_DEFENSE appeal must reset project and delete scores."""

    client: APIClient

    def setUp(self):
        self.admin = _make_user("admin_appeal", "admin")
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client.force_authenticate(user=self.admin)

        self.batch = AcademicBatch.objects.create(
            batch_code="APPEAL_2026", batch_name="Appeal Test", current_stage="PHASE_6_DEFENSE"
        )
        self.topic = ProjectTopicArea.objects.create(name="Appeal", code="APPL", is_active=True)
        self.cc = CourseClass.objects.create(
            batch=self.batch, class_code="APPL.01", class_name="Appeal Class", program_type="DAI_TRA"
        )
        self.council = DefenseCouncil.objects.create(
            batch=self.batch, council_number=1, council_name="HĐ Appeal", is_finalized=True
        )
        u = _make_user("st_appeal", "student")
        st = Student.objects.create(user=u, registration_no="ST_APPL_01", academic_batch=self.batch, course_class=self.cc)
        sup = _make_sup("sup_appeal", "TS")
        self.proj = GraduationProject.objects.create(
            student=st, supervisor=sup, council=self.council,
            batch=self.batch, topic_category=self.topic,
            topic_title_vi="Appeal Project", status="FAILED",
            is_eligible_for_defense=True,
        )
        self.summary = FinalGradeSummary.objects.create(
            project=self.proj, council_avg_score=4.0, final_score_10=4.5, is_finalized=True
        )
        # Create a council member and live score
        chair_sup = _make_sup("chair_appeal", "TS")
        self.member = CouncilMember.objects.create(
            council=self.council, supervisor=chair_sup, user=chair_sup.user, role="CHAIR"
        )
        CouncilLiveScore.objects.create(
            council=self.council, project=self.proj, member=self.member,
            score_presentation=1.0, score_content=1.0, score_qa=1.0, score_demo=1.0, total_score=4.0
        )
        self.appeal = GradeAppeal.objects.create(
            project=self.proj,
            requested_by=st.user,
            appeal_type="RE_DEFENSE",
            reason="Yêu cầu bảo vệ lại",
            status="PENDING",
        )

    def test_approve_re_defense_resets_project(self):
        """Approving RE_DEFENSE clears scores and resets project to DEFENSE_READY."""
        res = self.client.post(
            f"/admin/appeals/{self.appeal.id}/decide/",
            {"decision": "APPROVED", "note": "OK"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.proj.refresh_from_db()
        self.assertEqual(self.proj.status, "DEFENSE_READY")
        self.assertIsNone(self.proj.defense_started_at)
        # Scores deleted
        self.assertEqual(CouncilLiveScore.objects.filter(project=self.proj).count(), 0)
        # Summary reset
        self.summary.refresh_from_db()
        self.assertIsNone(self.summary.council_avg_score)
        self.assertFalse(self.summary.is_finalized)
        # ScoreChangeLog created
        log = ScoreChangeLog.objects.filter(project=self.proj, change_type="RE_DEFENSE").first()
        self.assertIsNotNone(log)

    def test_approve_re_defense_409_if_not_pending(self):
        """Deciding an already-decided appeal returns 409."""
        self.appeal.status = "APPROVED"
        self.appeal.save()
        res = self.client.post(
            f"/admin/appeals/{self.appeal.id}/decide/",
            {"decision": "REJECTED", "note": "Late"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_409_CONFLICT)

    def test_reject_appeal(self):
        """Rejecting an appeal updates status and doesn't reset project."""
        res = self.client.post(
            f"/admin/appeals/{self.appeal.id}/decide/",
            {"decision": "REJECTED", "note": "Không có lý do chính đáng"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.appeal.refresh_from_db()
        self.assertEqual(self.appeal.status, "REJECTED")
        # Project still FAILED
        self.proj.refresh_from_db()
        self.assertEqual(self.proj.status, "FAILED")


class DefenseSchedulerIgnoresFinalizedTests(APITestCase):
    """Scheduler must only schedule non-finalized councils."""

    def setUp(self):
        self.admin = _make_user("admin_sched", "admin")
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()

        self.batch = AcademicBatch.objects.create(
            batch_code="SCHED_2026", batch_name="Scheduler Test", current_stage="PHASE_6_DEFENSE"
        )
        self.topic = ProjectTopicArea.objects.create(name="Sched", code="SCH", is_active=True)
        self.cc = CourseClass.objects.create(
            batch=self.batch, class_code="SCH.01", class_name="Sched Class", program_type="DAI_TRA"
        )
        # Finalized council
        self.c_finalized = DefenseCouncil.objects.create(
            batch=self.batch, council_number=1, council_name="HĐ Finalized",
            is_finalized=True, defense_room="P01"
        )
        # Non-finalized council
        self.c_open = DefenseCouncil.objects.create(
            batch=self.batch, council_number=2, council_name="HĐ Open",
            is_finalized=False, defense_room="P02"
        )
        # Create some members
        for cname, council in [("fin", self.c_finalized), ("opn", self.c_open)]:
            for i, r in enumerate(["CHAIR", "SECRETARY", "SECRETARY", "MEMBER", "MEMBER"]):
                s = _make_sup(f"{cname}_s{i}", "TS")
                CouncilMember.objects.create(council=council, supervisor=s, user=s.user, role=r)

        u1 = _make_user("st_sched1", "student")
        st1 = Student.objects.create(user=u1, registration_no="ST_SCH_01", academic_batch=self.batch, course_class=self.cc)
        sup1 = _make_sup("sup_sched1", "TS")
        self.proj_fin = GraduationProject.objects.create(
            student=st1, supervisor=sup1, council=self.c_finalized,
            batch=self.batch, topic_category=self.topic,
            topic_title_vi="Finalized Council Project", status="PASSED",
            is_eligible_for_defense=True,
        )

        u2 = _make_user("st_sched2", "student")
        st2 = Student.objects.create(user=u2, registration_no="ST_SCH_02", academic_batch=self.batch, course_class=self.cc)
        sup2 = _make_sup("sup_sched2", "TS")
        self.proj_open = GraduationProject.objects.create(
            student=st2, supervisor=sup2, council=self.c_open,
            batch=self.batch, topic_category=self.topic,
            topic_title_vi="Open Council Project", status="DEFENSE_READY",
            is_eligible_for_defense=True,
        )

    def test_scheduler_only_schedules_non_finalized_councils(self):
        """Scheduler creates slots only for non-finalized council."""
        result = DefenseSchedulerEngine.schedule_defense_for_batch(
            batch_id=self.batch.id,
            user=self.admin,
        )
        self.assertTrue(result["success"])
        # Only the open council should be scheduled
        self.assertEqual(result["total_councils"], 1)
        # No slot for the finalized council project
        self.assertFalse(
            DefenseScheduleSlot.objects.filter(project=self.proj_fin).exists()
        )
        # Slot for the open council project
        self.assertTrue(
            DefenseScheduleSlot.objects.filter(project=self.proj_open).exists()
        )
