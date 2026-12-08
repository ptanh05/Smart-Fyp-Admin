"""
Regression tests for Phase 6 & Phase 7 audit fixes in Smart-Fyp-Admin backend.
"""
import datetime
import os
import tempfile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from app.models import (
    AcademicBatch,
    BatchMilestone,
    CouncilLiveScore,
    CouncilMember,
    CustomUser,
    DefenseCouncil,
    DefenseMinutes,
    DefenseMinutesSignature,
    DefenseScheduleSlot,
    Department,
    FinalGradeSummary,
    GradeAppeal,
    GraduationProject,
    ProjectTopicArea,
    Student,
    Supervisor,
)
from app.services.defense_scheduler import DefenseSchedulerEngine
from app.session_auth import UserSessionLog


class AdminAuditPlanRegressionsTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = CustomUser.objects.create_user(
            username="reg_superadmin",
            email="reg_superadmin@utc.edu.vn",
            password="Password@123",
            user_type="admin",
            is_staff=True,
            is_superuser=True,
        )
        self.staff = CustomUser.objects.create_user(
            username="reg_staff",
            email="reg_staff@utc.edu.vn",
            password="Password@123",
            user_type="academic_staff",
            is_staff=False,
        )
        self.batch = AcademicBatch.objects.create(
            batch_code="REG_2026",
            batch_name="Đợt Hồi Quy 2026",
            current_stage="PHASE_6_DEFENSE",
            is_active=True,
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 2, 1),
        )
        self.topic = ProjectTopicArea.objects.create(name="CNPM", code="REG_CNPM", is_active=True)
        self.client.force_authenticate(user=self.admin)

    def _make_supervisor(self, idx, title="TS."):
        u = CustomUser.objects.create_user(
            username=f"reg_sup_{idx}",
            email=f"reg_sup_{idx}@utc.edu.vn",
            password="Password@123",
            first_name=f"GiangVien{idx}",
            last_name="Nguyen",
            user_type="supervisor",
        )
        return Supervisor.objects.create(
            user=u,
            supervisor_id=f"REG_GV{idx:03d}",
            academic_title=title,
            department_name="Bộ môn Công nghệ phần mềm",
        )

    def _make_student(self, idx, batch=None):
        u = CustomUser.objects.create_user(
            username=f"209900{idx:03d}",
            email=f"209900{idx:03d}@lms.utc.edu.vn",
            password="Password@123",
            first_name=f"SV{idx}",
            last_name="Tran",
            user_type="student",
        )
        return Student.objects.create(
            user=u,
            registration_no=f"209900{idx:03d}",
            academic_batch=batch or self.batch,
        )

    def test_department_create_and_update_preserves_name(self):
        create_res = self.client.post(
            "/admin/departments/",
            {"code": "ATTT", "name": "Bộ môn An toàn thông tin", "description": "Mô tả ATTT"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        dept_id = create_res.data["id"]
        dept = Department.objects.get(pk=dept_id)
        self.assertIn("An toàn thông tin", dept.name)

        patch_res = self.client.patch(
            f"/admin/departments/{dept_id}/",
            {"name": "An toàn thông tin & Mạng"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        dept.refresh_from_db()
        self.assertEqual(dept.name, "An toàn thông tin & Mạng")

    def test_defense_council_patch_preserves_scores_and_blocks_scored_member_removal(self):
        sups = [self._make_supervisor(i) for i in range(1, 7)]
        stu = self._make_student(1)
        council = DefenseCouncil.objects.create(
            batch=self.batch,
            council_number=1,
            council_name="HĐ 1",
            defense_room="P301",
            session_date=datetime.date(2026, 12, 20),
        )
        m_chair = CouncilMember.objects.create(council=council, supervisor=sups[0], user=sups[0].user, role="CHAIR")
        m_sec1 = CouncilMember.objects.create(council=council, supervisor=sups[1], user=sups[1].user, role="SECRETARY")
        m_sec2 = CouncilMember.objects.create(council=council, supervisor=sups[2], user=sups[2].user, role="SECRETARY")
        m_mem1 = CouncilMember.objects.create(council=council, supervisor=sups[3], user=sups[3].user, role="MEMBER")
        m_mem2 = CouncilMember.objects.create(council=council, supervisor=sups[4], user=sups[4].user, role="MEMBER")
        proj = GraduationProject.objects.create(
            student=stu,
            supervisor=sups[5],
            batch=self.batch,
            council=council,
            topic_title_vi="Đề tài kiểm thử HĐ",
            status="DEFENSE_READY",
            is_eligible_for_defense=True,
        )
        score = CouncilLiveScore.objects.create(
            council=council, project=proj, member=m_chair, total_score=8.5
        )
        sig = DefenseMinutesSignature.objects.create(
            council=council, project=proj, member=m_chair, signed_by=sups[0].user
        )

        # Updating room while keeping existing 5 members preserves score & signature
        res_keep = self.client.patch(
            f"/admin/councils/{council.id}/",
            {
                "defense_room": "P405",
                "members": [
                    {"user_id": m_chair.user_id, "role": "CHAIR"},
                    {"user_id": m_sec1.user_id, "role": "SECRETARY"},
                    {"user_id": m_sec2.user_id, "role": "SECRETARY"},
                    {"user_id": m_mem1.user_id, "role": "MEMBER"},
                    {"user_id": m_mem2.user_id, "role": "MEMBER"},
                ],
            },
            format="json",
        )
        self.assertEqual(res_keep.status_code, status.HTTP_200_OK)
        self.assertTrue(CouncilLiveScore.objects.filter(pk=score.pk).exists())
        self.assertTrue(DefenseMinutesSignature.objects.filter(pk=sig.pk).exists())

        # Removing member who has scores/signatures is rejected with 409
        sup_spare = self._make_supervisor(9)
        res_remove = self.client.patch(
            f"/admin/councils/{council.id}/",
            {
                "members": [
                    {"user_id": sup_spare.user_id, "role": "CHAIR"},
                    {"user_id": m_sec1.user_id, "role": "SECRETARY"},
                    {"user_id": m_sec2.user_id, "role": "SECRETARY"},
                    {"user_id": m_mem1.user_id, "role": "MEMBER"},
                    {"user_id": m_mem2.user_id, "role": "MEMBER"},
                ],
            },
            format="json",
        )
        self.assertEqual(res_remove.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(CouncilLiveScore.objects.filter(pk=score.pk).exists())

    def test_defense_scheduler_skips_defended_and_passed_without_crash(self):
        sups = [self._make_supervisor(i) for i in range(1, 7)]
        stu_ready = self._make_student(10)
        stu_passed = self._make_student(11)
        stu_defended = self._make_student(12)
        council = DefenseCouncil.objects.create(
            batch=self.batch,
            council_number=10,
            council_name="HĐ Scheduler",
            defense_room="P310",
            session_date=datetime.date(2026, 12, 22),
        )
        GraduationProject.objects.create(
            student=stu_ready,
            supervisor=sups[0],
            batch=self.batch,
            council=council,
            topic_title_vi="SV sẵn sàng",
            status="DEFENSE_READY",
            is_eligible_for_defense=True,
        )
        GraduationProject.objects.create(
            student=stu_passed,
            supervisor=sups[1],
            batch=self.batch,
            council=council,
            topic_title_vi="SV đã đạt",
            status="PASSED",
            is_eligible_for_defense=True,
        )
        GraduationProject.objects.create(
            student=stu_defended,
            supervisor=sups[2],
            batch=self.batch,
            council=council,
            topic_title_vi="SV đã bảo vệ",
            status="DEFENDED",
            is_eligible_for_defense=True,
        )

        result = DefenseSchedulerEngine.schedule_defense_for_batch(self.batch.id)
        self.assertTrue(result.get("success"))
        self.assertEqual(GraduationProject.objects.get(student=stu_passed).status, "PASSED")
        self.assertEqual(GraduationProject.objects.get(student=stu_defended).status, "DEFENDED")

    def test_finalize_council_scores_blocks_partial_scorers_tc033(self):
        sups = [self._make_supervisor(i) for i in range(1, 8)]
        stu = self._make_student(20)
        council = DefenseCouncil.objects.create(
            batch=self.batch,
            council_number=2,
            council_name="HĐ 2 TC033",
            defense_room="P302",
        )
        members = [
            CouncilMember.objects.create(council=council, supervisor=sups[0], user=sups[0].user, role="CHAIR"),
            CouncilMember.objects.create(council=council, supervisor=sups[1], user=sups[1].user, role="SECRETARY"),
            CouncilMember.objects.create(council=council, supervisor=sups[2], user=sups[2].user, role="SECRETARY"),
            CouncilMember.objects.create(council=council, supervisor=sups[3], user=sups[3].user, role="MEMBER"),
            CouncilMember.objects.create(council=council, supervisor=sups[4], user=sups[4].user, role="MEMBER"),
        ]
        proj = GraduationProject.objects.create(
            student=stu,
            supervisor=sups[5],
            reviewer=sups[6],
            batch=self.batch,
            council=council,
            topic_title_vi="TC033 Partial Score",
            status="DEFENDED",
            is_eligible_for_defense=True,
            supervisor_score=8.0,
            reviewer_score=8.0,
        )
        # Pre-existing summary.council_avg_score must NOT bypass missing 4/5 examiners
        FinalGradeSummary.objects.create(
            project=proj, supervisor_score=8.0, reviewer_score=8.0, council_avg_score=8.5
        )
        CouncilLiveScore.objects.create(council=council, project=proj, member=members[0], total_score=8.5)

        res = self.client.post(f"/admin/councils/{council.id}/finalize-scores/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        council.refresh_from_db()
        self.assertFalse(council.is_finalized)

    def test_council_reopen_resets_passed_failed_to_defended(self):
        sup = self._make_supervisor(30)
        stu = self._make_student(30)
        council = DefenseCouncil.objects.create(
            batch=self.batch,
            council_number=3,
            council_name="HĐ 3 Reopen",
            is_finalized=True,
        )
        proj = GraduationProject.objects.create(
            student=stu,
            supervisor=sup,
            batch=self.batch,
            council=council,
            topic_title_vi="Reopen project",
            status="PASSED",
            is_eligible_for_defense=True,
        )
        summary = FinalGradeSummary.objects.create(
            project=proj,
            supervisor_score=8.0,
            reviewer_score=8.0,
            council_avg_score=8.0,
            final_score_10=8.0,
            is_passed=True,
            is_finalized=True,
        )

        res = self.client.post(
            f"/admin/councils/{council.id}/reopen-and-notify/",
            {"reason": "Mở lại chấm phúc khảo"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        council.refresh_from_db()
        proj.refresh_from_db()
        summary.refresh_from_db()
        self.assertFalse(council.is_finalized)
        self.assertEqual(proj.status, "DEFENDED")
        self.assertFalse(summary.is_finalized)

    def test_grade_appeal_re_defense_detaches_finalized_council(self):
        sup = self._make_supervisor(40)
        stu = self._make_student(40)
        council = DefenseCouncil.objects.create(
            batch=self.batch,
            council_number=4,
            council_name="HĐ 4 Finalized",
            is_finalized=True,
        )
        proj = GraduationProject.objects.create(
            student=stu,
            supervisor=sup,
            batch=self.batch,
            council=council,
            topic_title_vi="Re-defense project",
            status="FAILED",
            is_eligible_for_defense=True,
        )
        slot = DefenseScheduleSlot.objects.create(
            council=council,
            project=proj,
            order_number=1,
            slot_date=datetime.date(2026, 12, 20),
            start_time=datetime.time(8, 0),
            end_time=datetime.time(8, 30),
            room="P401",
        )
        DefenseMinutes.objects.create(project=proj, council=council, conclusion="Old minutes")
        appeal = GradeAppeal.objects.create(
            project=proj,
            requested_by=stu.user,
            appeal_type="RE_DEFENSE",
            reason="Xin bảo vệ lại",
            status="PENDING",
        )

        res = self.client.post(
            f"/admin/appeals/{appeal.id}/decide/",
            {"decision": "APPROVED", "note": "Đồng ý bảo vệ lại"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        council.refresh_from_db()
        proj.refresh_from_db()
        self.assertTrue(council.is_finalized)
        self.assertIsNone(proj.council_id)
        self.assertEqual(proj.status, "DEFENSE_READY")
        self.assertFalse(DefenseScheduleSlot.objects.filter(pk=slot.pk).exists())

    def test_synthetic_negative_id_isolated_and_returns_supervisor_required(self):
        sup = self._make_supervisor(50)
        stu_assigned = self._make_student(50)
        stu_unassigned = self._make_student(51)
        other_proj = GraduationProject.objects.create(
            student=stu_assigned,
            supervisor=sup,
            batch=self.batch,
            topic_title_vi="SV đã có GVHD",
            gpa_score=3.5,
            debt_credits=0,
            status="IN_PROGRESS",
        )
        # Negative student ID must NOT mutate other_proj and must return 400 supervisor_required
        res = self.client.patch(
            f"/admin/projects/-{stu_unassigned.id}/academic-record/",
            {"gpa_score": 1.5, "debt_credits": 12},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("error"), "supervisor_required")
        other_proj.refresh_from_db()
        self.assertEqual(other_proj.gpa_score, 3.5)
        self.assertEqual(other_proj.debt_credits, 0)

    def test_batch_update_rolls_back_expulsion_on_409(self):
        batch3 = AcademicBatch.objects.create(
            batch_code="ROLLBACK_B3",
            batch_name="Đợt Rollback GĐ3",
            current_stage="PHASE_3_TOPIC",
            is_active=True,
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 2, 1),
        )
        # Expired GĐ2 milestone so enforcement would expel stu_no_sup
        BatchMilestone.objects.create(
            batch=batch3,
            name="GĐ2",
            stage_number=2,
            start_date=timezone.now() - datetime.timedelta(days=20),
            end_date=timezone.now() - datetime.timedelta(days=5),
            order_index=2,
            is_active=True,
        )
        sup = self._make_supervisor(60)
        stu_no_sup = self._make_student(60, batch=batch3)
        stu_unapproved = self._make_student(61, batch=batch3)
        GraduationProject.objects.create(
            student=stu_unapproved,
            supervisor=sup,
            batch=batch3,
            topic_title_vi="Chưa duyệt đề tài",
            topic_review_status="DRAFT",
            status="OUTLINE_PENDING",
        )

        # Advancing to GĐ4 fails with 409 because stu_unapproved is DRAFT -> expulsion MUST roll back
        res = self.client.patch(
            f"/admin/batches/{batch3.id}/",
            {"current_stage": "PHASE_4_ELIGIBILITY"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_409_CONFLICT)
        stu_no_sup.refresh_from_db()
        self.assertEqual(stu_no_sup.academic_batch_id, batch3.id)

    def test_supplementary_open_works_with_open_topic_student_none(self):
        import inspect
        from app import views_enhancements
        # Ensure OpenSupplementaryRegistrationAPIView filters student__isnull=False (prevents SQL NOT IN NULL bug)
        src = inspect.getsource(views_enhancements.OpenSupplementaryRegistrationAPIView)
        self.assertIn("student__isnull=False", src)

        batch_sup = AcademicBatch.objects.create(
            batch_code="SUP_OPEN_2026",
            batch_name="Đợt Mở Bổ Sung",
            current_stage="PHASE_3_TOPIC",
            is_active=True,
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2027, 2, 1),
        )
        sup = self._make_supervisor(70)
        assigned = self._make_student(71, batch=batch_sup)
        GraduationProject.objects.create(
            student=assigned,
            supervisor=sup,
            batch=batch_sup,
            topic_title_vi="Đề tài đã phân công",
            status="ALLOCATED",
        )
        unassigned = self._make_student(70, batch=batch_sup)
        res = self.client.post(f"/admin/batches/{batch_sup.id}/supplementary/open/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data.get("unassigned_count"), 1)
        self.assertEqual(unassigned.academic_batch_id, batch_sup.id)

    def test_demote_admin_clears_is_superuser_and_revokes_sessions(self):
        target_admin = CustomUser.objects.create_user(
            username="demote_target",
            email="demote_target@utc.edu.vn",
            password="Password@123",
            user_type="admin",
            is_staff=True,
            is_superuser=True,
        )
        session = UserSessionLog.objects.create(
            user=target_admin,
            token_jti="jti-demote-test-001",
            portal="admin",
            is_active=True,
        )
        res = self.client.patch(
            f"/admin/users/{target_admin.id}/",
            {"user_type": "student"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        target_admin.refresh_from_db()
        session.refresh_from_db()
        self.assertFalse(target_admin.is_staff)
        self.assertFalse(target_admin.is_superuser)
        self.assertFalse(session.is_active)

    def test_rbac_data_retention_apply_blocks_academic_staff(self):
        self.client.force_authenticate(user=self.staff)
        res = self.client.post("/admin/data-retention/apply/", {"batch_id": self.batch.id}, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_media_download_blocks_traversal_and_anonymous(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sample = os.path.join(tmpdir, "outlines", "1_signed.pdf")
            os.makedirs(os.path.dirname(sample), exist_ok=True)
            with open(sample, "wb") as f:
                f.write(b"%PDF-1.4 test")

            with override_settings(MEDIA_ROOT=tmpdir):
                self.client.force_authenticate(user=None)
                res_anon = self.client.get("/media/outlines/1_signed.pdf")
                self.assertEqual(res_anon.status_code, status.HTTP_401_UNAUTHORIZED)

                self.client.force_authenticate(user=self.admin)
                res_trav = self.client.get("/media/../../manage.py")
                self.assertEqual(res_trav.status_code, status.HTTP_400_BAD_REQUEST)

                res_ok = self.client.get("/media/outlines/1_signed.pdf")
                self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
                res_ok.close()
