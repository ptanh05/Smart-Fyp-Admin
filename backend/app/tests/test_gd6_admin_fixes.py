from rest_framework import status
from rest_framework.test import APITestCase, APIClient

from app.models import (
    AcademicBatch,
    CouncilLiveScore,
    CouncilMember,
    CourseClass,
    CustomUser,
    DefenseCouncil,
    EvaluationPolicy,
    GraduationProject,
    ProjectTopicArea,
    Student,
    Supervisor,
    SupervisorQuota,
    ThesisDeferralRequest,
)
from app.services.reviewer_engine import ReviewerAndCouncilAllocationEngine


class GD6AdminFixesTests(APITestCase):
    client: APIClient

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.batch = AcademicBatch.objects.create(
            batch_code="ADM_FIX_2026",
            batch_name="Đợt Admin Fix",
            current_stage="PHASE_6_DEFENSE",
            is_active=True,
        )
        EvaluationPolicy.objects.create(
            batch=self.batch,
            weight_supervisor=0.3,
            weight_reviewer=0.2,
            weight_council=0.5,
        )
        self.topic_area = ProjectTopicArea.objects.create(
            name="Web & Cloud", code="WEB_FIX", is_active=True
        )
        self.course_class = CourseClass.objects.create(
            batch=self.batch,
            class_code="CNTT.K63.01",
            class_name="CNTT K63",
            program_type="DAI_TRA",
        )
        self.admin = CustomUser.objects.create_user(
            username="admin_fix", email="admin_fix@utc.edu.vn", password="x",
            user_type="admin", is_staff=True, is_superuser=True
        )
        self.sup_hd = self._make_sup("hd", "Huấn", "Vũ")
        self.sup_rev = self._make_sup("rev", "Long", "Nguyễn Văn")
        self.sup_sec1 = self._make_sup("sec1", "Ngân", "Trần Thị")
        self.sup_sec2 = self._make_sup("sec2", "Dũng", "Bùi Ngọc")
        self.sup_mem1 = self._make_sup("mem1", "Luyến", "Cao Thị")
        self.sup_mem2 = self._make_sup("mem2", "Thông", "Hoàng Văn")

        for s in (self.sup_hd, self.sup_rev, self.sup_sec1, self.sup_sec2, self.sup_mem1, self.sup_mem2):
            SupervisorQuota.objects.create(supervisor=s, batch=self.batch, max_total_quota=10)

        self.st_user = CustomUser.objects.create_user(
            username="999100001", email="999100001@lms.utc.edu.vn", password="x",
            first_name="An", last_name="Nguyễn", user_type="student"
        )
        self.st = Student.objects.create(
            user=self.st_user, registration_no="999100001",
            academic_batch=self.batch, course_class=self.course_class
        )
        self.council = DefenseCouncil.objects.create(
            batch=self.batch, council_number=1, council_name="HĐ 1", defense_room="P301"
        )
        # Sup_hd sits outside council, sup_rev sits inside council as CHAIR
        self.m_chair = CouncilMember.objects.create(council=self.council, supervisor=self.sup_rev, user=self.sup_rev.user, role="CHAIR")
        self.m_sec1 = CouncilMember.objects.create(council=self.council, supervisor=self.sup_sec1, user=self.sup_sec1.user, role="SECRETARY")
        self.m_sec2 = CouncilMember.objects.create(council=self.council, supervisor=self.sup_sec2, user=self.sup_sec2.user, role="SECRETARY")
        self.m_mem1 = CouncilMember.objects.create(council=self.council, supervisor=self.sup_mem1, user=self.sup_mem1.user, role="MEMBER")
        self.m_mem2 = CouncilMember.objects.create(council=self.council, supervisor=self.sup_mem2, user=self.sup_mem2.user, role="MEMBER")

        self.proj = GraduationProject.objects.create(
            student=self.st,
            supervisor=self.sup_hd,
            reviewer=self.sup_rev,
            council=self.council,
            batch=self.batch,
            topic_category=self.topic_area,
            topic_title_vi="Đề tài test",
            status="DEFENDED",
            is_eligible_for_defense=True,
            supervisor_score=8.5,
            reviewer_score=8.0,
        )

    def _make_sup(self, username, first_name, last_name):
        user = CustomUser.objects.create_user(
            username=username, email=f"{username}@utc.edu.vn", password="x",
            first_name=first_name, last_name=last_name, user_type="supervisor"
        )
        return Supervisor.objects.create(
            user=user, supervisor_id=username.upper(), department_name="CNTT"
        )

    def test_finalize_council_scores_requires_all_5_members_and_splits_reviewer_score(self):
        # Bắt đầu với reviewer_score=None để kiểm tra backfill tự động từ phiếu chấm của GVPB trong Hội đồng
        self.proj.reviewer_score = None
        self.proj.save(update_fields=["reviewer_score"])

        # Mới có 4 thành viên không phải GVPB chấm -> thiếu GVPB (4/5) -> không cho chốt (400)
        for m in (self.m_sec1, self.m_sec2, self.m_mem1, self.m_mem2):
            CouncilLiveScore.objects.create(
                council=self.council, project=self.proj, member=m,
                score_presentation=2.5, score_content=2.5, score_qa=1.8, score_demo=1.7, total_score=8.5
            )
        self.client.force_authenticate(user=self.admin)
        res_incomplete = self.client.post(f"/admin/councils/{self.council.id}/finalize-scores/")
        self.assertEqual(res_incomplete.status_code, status.HTTP_400_BAD_REQUEST)

        # GVPB (m_chair - thành viên thứ 5 trong HĐ) chấm 7.0đ -> tự đồng bộ làm Điểm GVPB (20%),
        # TB Hội đồng (50%) tính trên 4 thành viên còn lại = 8.5đ -> Tổng = 0.3*8.5 + 0.2*7.0 + 0.5*8.5 = 8.2
        CouncilLiveScore.objects.create(
            council=self.council, project=self.proj, member=self.m_chair,
            score_presentation=2.0, score_content=2.0, score_qa=1.5, score_demo=1.5, total_score=7.0
        )
        res = self.client.post(f"/admin/councils/{self.council.id}/finalize-scores/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.council.refresh_from_db()
        self.proj.refresh_from_db()
        self.assertTrue(self.council.is_finalized)
        self.assertEqual(self.proj.reviewer_score, 7.0)
        summary = self.proj.final_grade_summary
        self.assertEqual(summary.reviewer_score, 7.0)
        self.assertEqual(summary.council_avg_score, 8.5)
        self.assertEqual(summary.final_score_10, 8.2)

    def test_reviewer_engine_prefers_member_inside_council(self):
        # Add an extra lecturer in batch who is NOT in self.council and NOT sup_hd
        ext_sup = self._make_sup("ext_gvpb", "Ngoại", "Phản Biện")
        SupervisorQuota.objects.create(supervisor=ext_sup, batch=self.batch, max_total_quota=10)
        self.proj.council = None
        self.proj.reviewer = None
        self.proj.save(update_fields=["council", "reviewer"])

        result = ReviewerAndCouncilAllocationEngine.assign_councils_and_reviewers(self.batch.id)
        self.assertTrue(result["success"])
        self.proj.refresh_from_db()
        self.assertEqual(self.proj.council_id, self.council.id)
        # Ưu tiên chọn GVPB nằm TRONG 5 thành viên Hội đồng (không trùng GVHD, ưu tiên không phải Chủ tịch)
        council_sup_ids = {self.sup_rev.id, self.sup_sec1.id, self.sup_sec2.id, self.sup_mem1.id, self.sup_mem2.id}
        self.assertIn(self.proj.reviewer_id, council_sup_ids)
        self.assertNotEqual(self.proj.reviewer_id, self.sup_hd.id)
        self.assertNotEqual(self.proj.reviewer_id, self.sup_rev.id)  # Không ưu tiên Chủ tịch khi còn 4 thành viên khác

    def test_deferral_decision_syncs_pending_request(self):
        req = ThesisDeferralRequest.objects.create(
            project=self.proj,
            student=self.st,
            reason="Lý do sức khỏe",
            status="PENDING",
        )
        self.client.force_authenticate(user=self.admin)
        res = self.client.patch(
            f"/admin/projects/{self.proj.id}/deferral-decision/",
            {"decision": "APPROVE_DEFERRAL", "reason": "Đủ điều kiện bảo lưu"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        req.refresh_from_db()
        self.assertEqual(req.status, "APPROVED")
        self.assertEqual(req.admin_notes, "Đủ điều kiện bảo lưu")
