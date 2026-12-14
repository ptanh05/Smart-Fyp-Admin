from rest_framework import serializers
from .models import (
    CustomUser,
    AuditLog,
    AcademicBatch,
    CourseClass,
    Department,
    Student,
    Supervisor,
    SupervisorQuota,
    ProjectTopicArea,
    StudentPreference,
    GraduationProject,
    DefenseCouncil,
    CouncilMember,
    DefenseScheduleSlot,
    FinalGradeSummary,
    EvaluationPolicy,
    OutlineReviewGroup,
    OutlineReview,
    AcademicStaff,
    BatchMilestone,
    ThesisDeferralRequest,
)
from .utils.department_formatter import normalize_department_name

class DepartmentSupervisorSerializer(serializers.ModelSerializer):
    user_full_name = serializers.SerializerMethodField()
    username = serializers.CharField(source="user.username", read_only=True, default="")
    email = serializers.CharField(source="user.email", read_only=True, default="")
    topic_areas = serializers.SerializerMethodField()
    department_name = serializers.SerializerMethodField()
    department_code = serializers.CharField(source="department_obj.code", read_only=True, default="")

    class Meta:
        model = Supervisor
        fields = [
            "id",
            "supervisor_id",
            "user_full_name",
            "username",
            "email",
            "academic_title",
            "department_name",
            "department_code",
            "phone_number",
            "research_interest",
            "academic_rank_multiplier",
            "is_active",
            "topic_areas",
        ]

    def get_department_name(self, obj):
        raw = getattr(obj, "department_name", None) or (obj.department_obj.name if getattr(obj, "department_obj", None) else "")
        code = obj.department_obj.code if getattr(obj, "department_obj", None) else None
        return normalize_department_name(raw, code)

    def get_user_full_name(self, obj):
        if obj.user:
            return obj.user.get_full_name() or obj.user.username
        return ""

    def get_topic_areas(self, obj):
        try:
            return [
                {"id": link.topic_area.id, "code": link.topic_area.code, "name": link.topic_area.name}
                for link in obj.topic_area_links.select_related("topic_area").all()
            ]
        except Exception:
            return []


class DepartmentSerializer(serializers.ModelSerializer):
    supervisor_count = serializers.IntegerField(source="supervisors.count", read_only=True)
    supervisors = DepartmentSupervisorSerializer(many=True, read_only=True)
    name = serializers.SerializerMethodField()

    class Meta:
        model = Department
        fields = ["id", "code", "name", "description", "supervisor_count", "supervisors"]

    def get_name(self, obj):
        return normalize_department_name(obj.name, obj.code)


class ProjectTopicAreaSerializer(serializers.ModelSerializer):
    supervisor_count = serializers.IntegerField(source="supervisor_links.count", read_only=True)

    class Meta:
        model = ProjectTopicArea
        fields = ["id", "code", "name", "description", "is_active", "supervisor_count"]


class OutlineReviewGroupSerializer(serializers.ModelSerializer):
    members_detail = serializers.SerializerMethodField()
    total_projects = serializers.IntegerField(source="reviewed_outlines.count", read_only=True)

    class Meta:
        model = OutlineReviewGroup
        fields = [
            "id", "batch", "name", "department", "members",
            "members_detail", "total_projects",
        ]

    def get_members_detail(self, obj):
        return [
            {
                "id": member.id,
                "name": member.user.get_full_name() or member.user.username,
                "title": member.academic_title or "",
            }
            for member in obj.members.all()
        ]


class OutlineReviewSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    student_reg_no = serializers.SerializerMethodField()
    student_class = serializers.SerializerMethodField()
    supervisor_name = serializers.SerializerMethodField()
    topic_title = serializers.CharField(source="project.topic_title_vi", read_only=True, default="")
    group_name = serializers.CharField(source="review_group.name", read_only=True, default="")
    reviewer_name = serializers.SerializerMethodField()
    outline_file_url = serializers.SerializerMethodField()
    verdict_display = serializers.CharField(source="get_verdict_display", read_only=True)
    project_status = serializers.CharField(source="project.status", read_only=True)
    topic_review_status = serializers.CharField(source="project.topic_review_status", read_only=True, default="DRAFT")

    class Meta:
        model = OutlineReview
        fields = [
            "id", "project", "student_name", "student_reg_no", "student_class",
            "supervisor_name", "topic_title", "review_group", "group_name",
            "reviewer", "reviewer_name", "outline_file", "outline_file_url",
            "verdict", "verdict_display", "project_status", "topic_review_status", "comments", "submitted_at", "reviewed_at",
        ]

    def get_student_name(self, obj):
        student = getattr(obj.project, "student", None)
        if not student or not student.user:
            return ""
        return student.user.get_full_name() or student.user.username

    def get_student_reg_no(self, obj):
        student = getattr(obj.project, "student", None)
        return student.registration_no if student else ""

    def get_student_class(self, obj):
        student = getattr(obj.project, "student", None)
        if not student:
            return ""
        if student.course_class:
            return student.course_class.class_name
        return student.department or ""

    def get_supervisor_name(self, obj):
        supervisor = obj.project.supervisor
        if not supervisor:
            return ""
        prefix = f"{supervisor.academic_title} " if supervisor.academic_title else ""
        return f"{prefix}{supervisor.user.get_full_name() or supervisor.user.username}".strip()

    def get_reviewer_name(self, obj):
        if not obj.reviewer:
            return ""
        prefix = f"{obj.reviewer.academic_title} " if obj.reviewer.academic_title else ""
        return f"{prefix}{obj.reviewer.user.get_full_name() or obj.reviewer.user.username}".strip()

    def get_outline_file_url(self, obj):
        if not obj.outline_file:
            return ""
        url = obj.outline_file.url
        request = self.context.get("request")
        if request and not (url.startswith("http://") or url.startswith("https://")):
            return request.build_absolute_uri(url)
        return url


class StudentDetailSerializer(serializers.ModelSerializer):
    batch_name = serializers.CharField(source="academic_batch.batch_name", read_only=True, default="")
    class_code = serializers.CharField(source="course_class.class_code", read_only=True, default="")
    class_name = serializers.CharField(source="course_class.class_name", read_only=True, default="")
    program_type = serializers.CharField(source="course_class.program_type", read_only=True, default="")
    supervisor_name = serializers.SerializerMethodField()
    supervisor_id = serializers.SerializerMethodField()
    topic_title = serializers.SerializerMethodField()
    major = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = [
            "id",
            "registration_no",
            "department",
            "semester",
            "batch_no",
            "phone_number",
            "education_program",
            "course_class",
            "class_code",
            "class_name",
            "program_type",
            "academic_batch",
            "batch_name",
            "supervisor_id",
            "supervisor_name",
            "topic_title",
            "major",
        ]

    def get_student_name(self, obj):
        if obj.student and obj.student.user:
            return obj.student.user.get_full_name() or obj.student.user.username
        return ""

    def get_student_reg_no(self, obj):
        if obj.student:
            return obj.student.registration_no or ""
        return ""

    def get_student_class(self, obj):
        if obj.student:
            return getattr(obj.student, "department", None) or (obj.student.course_class.class_name if hasattr(obj.student, "course_class") and obj.student.course_class else "") or ""
        return ""

    def get_education_program(self, obj):
        if obj.student:
            return obj.student.education_program or ""
        return ""

    def get_supervisor_name(self, obj):
        proj = getattr(obj, "graduation_project", None)
        if proj and proj.supervisor:
            prefix = f"{proj.supervisor.academic_title} " if proj.supervisor.academic_title else ""
            return f"{prefix}{proj.supervisor.user.get_full_name() or proj.supervisor.user.username}".strip()
        return ""

    def get_supervisor_id(self, obj):
        proj = getattr(obj, "graduation_project", None)
        return proj.supervisor.id if proj and proj.supervisor else None

    def get_topic_title(self, obj):
        proj = getattr(obj, "graduation_project", None)
        return proj.topic_title_vi if proj else ""

    def get_major(self, obj):
        if obj.course_class and obj.course_class.program_type == "KHMT":
            return "KHMT"
        dept = (obj.department or "").lower()
        if "khoa học máy tính" in dept or "khmt" in dept:
            return "KHMT"
        return "CNTT"


class SupervisorDetailSerializer(serializers.ModelSerializer):
    quota_info = serializers.SerializerMethodField()
    department_code = serializers.CharField(source="department_obj.code", read_only=True, default="")
    user_full_name = serializers.SerializerMethodField()
    username = serializers.CharField(source="user.username", read_only=True, default="")
    email = serializers.CharField(source="user.email", read_only=True, default="")
    topic_area_ids = serializers.SerializerMethodField()
    topic_areas = serializers.SerializerMethodField()
    department_name = serializers.SerializerMethodField()

    class Meta:
        model = Supervisor
        fields = [
            "id",
            "supervisor_id",
            "user_full_name",
            "username",
            "email",
            "academic_title",
            "department_name",
            "department_obj",
            "department_code",
            "academic_rank_multiplier",
            "phone_number",
            "research_interest",
            "academic_background",
            "is_external",
            "is_active",
            "topic_area_ids",
            "topic_areas",
            "quota_info"
        ]

    def get_department_name(self, obj):
        raw = getattr(obj, "department_name", None) or (obj.department_obj.name if getattr(obj, "department_obj", None) else "")
        code = obj.department_obj.code if getattr(obj, "department_obj", None) else None
        return normalize_department_name(raw, code)

    def get_user_full_name(self, obj):
        if not obj.user:
            return ""
        if obj.user.last_name and obj.user.first_name:
            return f"{obj.user.last_name} {obj.user.first_name}".strip()
        return obj.user.get_full_name() or obj.user.username

    def get_topic_area_ids(self, obj):
        return [link.topic_area_id for link in obj.topic_area_links.all()]

    def get_topic_areas(self, obj):
        return [link.topic_area.name for link in obj.topic_area_links.all()]

    def get_quota_info(self, obj):
        quota = obj.quotas.first()
        if quota:
            return {
                "base_quota": quota.base_quota,
                "rank_multiplier": quota.rank_multiplier,
                "viet_anh_quota": quota.viet_anh_quota,
                "general_cntt_quota": quota.general_cntt_quota,
                "max_total_quota": quota.max_total_quota,
                "current_assigned": quota.current_assigned,
            }
        return {
            "base_quota": 5,
            "rank_multiplier": obj.academic_rank_multiplier or 1.0,
            "viet_anh_quota": 0,
            "general_cntt_quota": 0,
            "max_total_quota": 0,
            "current_assigned": obj.supervised_graduation_projects.count(),
        }


class CouncilRoleDetailSerializer(serializers.ModelSerializer):
    council_name = serializers.CharField(source="council.council_name", read_only=True)
    council_number = serializers.IntegerField(source="council.council_number", read_only=True)

    class Meta:
        model = CouncilMember
        fields = ["id", "council", "council_name", "council_number", "role", "external_institution"]


class AcademicStaffDetailSerializer(serializers.ModelSerializer):
    department_name = serializers.SerializerMethodField()
    department_code = serializers.CharField(source="department.code", read_only=True)

    class Meta:
        model = AcademicStaff
        fields = [
            "id",
            "staff_id",
            "phone_number",
            "office_location",
            "department",
            "department_name",
            "department_code",
            "created_at",
        ]

    def get_department_name(self, obj):
        if obj.department:
            return normalize_department_name(obj.department.name, obj.department.code)
        return "Khoa CNTT"


class AdminUserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    student_profile = serializers.SerializerMethodField()
    supervisor_profile = serializers.SerializerMethodField()
    academic_staff_profile = serializers.SerializerMethodField()
    council_roles = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "user_type",
            "is_active",
            "is_staff",
            "last_login",
            "date_joined",
            "student_profile",
            "supervisor_profile",
            "academic_staff_profile",
            "council_roles",
        ]

    def get_full_name(self, obj):
        if obj.last_name and obj.first_name:
            return f"{obj.last_name} {obj.first_name}".strip()
        return obj.get_full_name() or obj.username

    def get_student_profile(self, obj):
        try:
            std = getattr(obj, "admin_student_profile", None)
            if std:
                return StudentDetailSerializer(std).data
        except Exception:
            return None
        return None

    def get_supervisor_profile(self, obj):
        try:
            spv = getattr(obj, "admin_supervisor_profile", None)
            if spv:
                return SupervisorDetailSerializer(spv).data
        except Exception:
            return None
        return None

    def get_academic_staff_profile(self, obj):
        try:
            asp = getattr(obj, "admin_academic_staff_profile", None)
            if asp:
                return AcademicStaffDetailSerializer(asp).data
        except Exception:
            return None
        return None

    def get_council_roles(self, obj):
        try:
            roles = obj.council_roles.all()
            if roles.exists():
                return CouncilRoleDetailSerializer(roles, many=True).data
        except Exception:
            return []
        return []


class AdminRegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(min_length=8, write_only=True)
    admin_secret = serializers.CharField(write_only=True)


class AdminCreateUserSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(min_length=4, required=False, allow_blank=True)
    user_type = serializers.ChoiceField(choices=CustomUser.USER_TYPE_CHOICES)
    is_active = serializers.BooleanField(default=True, required=False)

    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    phone_number = serializers.CharField(max_length=30, required=False, allow_blank=True)

    registration_no = serializers.CharField(max_length=50, required=False, allow_blank=True)
    education_program = serializers.ChoiceField(choices=["BACHELOR", "ENGINEER"], default="BACHELOR", required=False)
    major = serializers.ChoiceField(choices=["CNTT", "KHMT"], default="CNTT", required=False)
    program_type = serializers.ChoiceField(
        choices=["VIET_ANH", "DAI_TRA", "KHMT", "KHOA_CU"],
        default="DAI_TRA",
        required=False
    )
    class_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    course_class_id = serializers.IntegerField(required=False, allow_null=True)
    academic_batch_id = serializers.IntegerField(required=False, allow_null=True)
    password_strategy = serializers.ChoiceField(
        choices=["MSSV", "FIXED", "RANDOM", "CUSTOM"],
        default="MSSV",
        required=False
    )
    custom_password = serializers.CharField(max_length=128, required=False, allow_blank=True)

    supervisor_id = serializers.CharField(max_length=100, required=False, allow_blank=True)
    academic_title = serializers.CharField(max_length=50, required=False, allow_blank=True)
    department_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    academic_rank_multiplier = serializers.FloatField(default=1.0, required=False)
    is_external = serializers.BooleanField(default=False, required=False)
    max_total_quota = serializers.IntegerField(default=5, required=False)
    viet_anh_quota = serializers.IntegerField(default=2, required=False)
    general_cntt_quota = serializers.IntegerField(default=3, required=False)

    external_institution = serializers.CharField(max_length=255, required=False, allow_blank=True)


class AdminResetPasswordSerializer(serializers.Serializer):
    password_strategy = serializers.ChoiceField(
        choices=["MSSV", "FIXED", "RANDOM", "CUSTOM"],
        default="MSSV"
    )
    custom_password = serializers.CharField(max_length=128, required=False, allow_blank=True)


class AuditLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.username", read_only=True, default="System")
    user_role = serializers.CharField(source="user.user_type", read_only=True, default="system")

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "user",
            "user_name",
            "user_role",
            "action_type",
            "description",
            "field_name",
            "old_value",
            "new_value",
            "created_at",
        ]


class CourseClassSerializer(serializers.ModelSerializer):
    student_count = serializers.SerializerMethodField()

    class Meta:
        model = CourseClass
        fields = ["id", "batch", "class_code", "class_name", "program_type", "education_program", "class_group", "student_count"]

    def get_student_count(self, obj):
        annotated = getattr(obj, "student_count", None)
        if annotated is not None:
            return annotated
        return obj.students.count()


class AcademicBatchSerializer(serializers.ModelSerializer):
    classes = CourseClassSerializer(source="course_classes", many=True, read_only=True)
    student_count = serializers.SerializerMethodField()
    project_count = serializers.SerializerMethodField()

    class Meta:
        model = AcademicBatch
        fields = [
            "id",
            "batch_code",
            "batch_name",
            "program_type",
            "current_stage",
            "start_date",
            "end_date",
            "is_active",
            "is_allocation_published",
            "allocation_published_at",
            "is_closed",
            "supplementary_open",
            "created_at",
            "classes",
            "student_count",
            "project_count"
        ]

    def validate(self, attrs):
        """Enforce a schedulable window whenever a batch is created or its dates change."""
        from django.utils import timezone

        is_create = self.instance is None
        dates_touched = "start_date" in attrs or "end_date" in attrs
        if not (is_create or dates_touched):
            return attrs

        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        errors = {}
        if not start:
            errors["start_date"] = "Ngày bắt đầu là bắt buộc."
        if not end:
            errors["end_date"] = "Ngày kết thúc dự kiến là bắt buộc."
        if errors:
            raise serializers.ValidationError(errors)

        start_changed = is_create or start != getattr(self.instance, "start_date", None)
        if start_changed and start < timezone.localdate():
            errors["start_date"] = "Ngày bắt đầu không được nằm trong quá khứ."
        if (end - start).days < 50:
            errors["end_date"] = "Ngày kết thúc phải cách ngày bắt đầu ít nhất 50 ngày."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def get_student_count(self, obj):
        annotated = getattr(obj, "student_count", None)
        if annotated is not None:
            return annotated
        return Student.objects.filter(academic_batch=obj).count()

    def get_project_count(self, obj):
        annotated = getattr(obj, "project_count", None)
        if annotated is not None:
            return annotated
        return GraduationProject.objects.filter(batch=obj).count()


class SupervisorQuotaSerializer(serializers.ModelSerializer):
    supervisor_name = serializers.SerializerMethodField()
    supervisor_id_code = serializers.CharField(source="supervisor.supervisor_id", read_only=True)
    academic_title = serializers.CharField(source="supervisor.academic_title", read_only=True)
    phone_number = serializers.CharField(source="supervisor.phone_number", read_only=True)
    current_assigned = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()

    class Meta:
        model = SupervisorQuota
        fields = [
            "id",
            "supervisor",
            "supervisor_id_code",
            "supervisor_name",
            "academic_title",
            "phone_number",
            "batch",
            "department",
            "base_quota",
            "rank_multiplier",
            "viet_anh_quota",
            "general_cntt_quota",
            "max_total_quota",
            "current_assigned"
        ]

    def get_department(self, obj):
        return normalize_department_name(obj.department)

    def get_student_name(self, obj):
        if obj.student and obj.student.user:
            return obj.student.user.get_full_name() or obj.student.user.username
        return ""

    def get_student_reg_no(self, obj):
        if obj.student:
            return obj.student.registration_no or ""
        return ""

    def get_student_class(self, obj):
        if obj.student:
            return getattr(obj.student, "department", None) or (obj.student.course_class.class_name if hasattr(obj.student, "course_class") and obj.student.course_class else "") or ""
        return ""

    def get_education_program(self, obj):
        if obj.student:
            return obj.student.education_program or ""
        return ""

    def get_supervisor_name(self, obj):
        user = obj.supervisor.user
        prefix = f"{obj.supervisor.academic_title} " if obj.supervisor.academic_title else ""
        return f"{prefix}{user.get_full_name() or user.username}".strip()

    def get_current_assigned(self, obj):
        return GraduationProject.objects.filter(
            batch=obj.batch, supervisor=obj.supervisor, student__isnull=False
        ).count()


class CouncilMemberSerializer(serializers.ModelSerializer):
    lecturer_name = serializers.SerializerMethodField()
    academic_title = serializers.SerializerMethodField()

    class Meta:
        model = CouncilMember
        fields = ["id", "council", "supervisor", "user", "role", "external_institution", "lecturer_name", "academic_title"]

    def get_lecturer_name(self, obj):
        prefix = ""
        if obj.supervisor and obj.supervisor.academic_title:
            prefix = f"{obj.supervisor.academic_title} "
        return f"{prefix}{obj.user.get_full_name() or obj.user.username}".strip()

    def get_academic_title(self, obj):
        return obj.supervisor.academic_title if obj.supervisor else ""


class DefenseCouncilSerializer(serializers.ModelSerializer):
    members = CouncilMemberSerializer(many=True, read_only=True)
    project_count = serializers.SerializerMethodField()
    validity_info = serializers.SerializerMethodField()

    class Meta:
        model = DefenseCouncil
        fields = [
            "id",
            "batch",
            "council_number",
            "council_name",
            "session_date",
            "session_time",
            "defense_room",
            "is_finalized",
            "created_at",
            "members",
            "project_count",
            "validity_info"
        ]

    def get_project_count(self, obj):
        return obj.projects.count()

    def get_validity_info(self, obj):
        return obj.check_utc_model_validity()


class DefenseScheduleSlotSerializer(serializers.ModelSerializer):
    council_name = serializers.CharField(source="council.council_name", read_only=True)
    student_name = serializers.CharField(source="project.student.user.get_full_name", read_only=True)
    registration_no = serializers.CharField(source="project.student.registration_no", read_only=True)
    topic_title = serializers.CharField(source="project.topic_title_vi", read_only=True)

    class Meta:
        model = DefenseScheduleSlot
        fields = [
            "id",
            "council",
            "council_name",
            "project",
            "student_name",
            "registration_no",
            "topic_title",
            "order_number",
            "slot_date",
            "start_time",
            "end_time",
            "room"
        ]


class GraduationProjectAdminSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    student_reg_no = serializers.SerializerMethodField()
    student_class = serializers.SerializerMethodField()
    education_program = serializers.SerializerMethodField()
    supervisor_name = serializers.SerializerMethodField()
    reviewer_name = serializers.SerializerMethodField()
    council_name = serializers.CharField(source="council.council_name", read_only=True, default="")
    topic_category_name = serializers.CharField(source="topic_category.name", read_only=True, default="")
    schedule_slot_info = serializers.SerializerMethodField()
    outline_file_url = serializers.SerializerMethodField()

    final_score_10 = serializers.FloatField(source="final_grade_summary.final_score_10", read_only=True, default=None)
    final_score_4 = serializers.FloatField(source="final_grade_summary.final_score_4", read_only=True, default=None)
    final_letter_grade = serializers.CharField(source="final_grade_summary.final_letter_grade", read_only=True, default="")
    is_passed = serializers.BooleanField(source="final_grade_summary.is_passed", read_only=True, default=False)

    class Meta:
        model = GraduationProject
        fields = [
            "id",
            "student",
            "student_name",
            "student_reg_no",
            "student_class",
            "education_program",
            "supervisor",
            "supervisor_name",
            "batch",
            "topic_category",
            "topic_category_name",
            "topic_title_vi",
            "topic_title_en",
            "status",
            "topic_review_status",
            "topic_revision_notes",
            "outline_pdf_path",
            "outline_file_url",
            "initial_eligibility",
            "ineligibility_reason",
            "gpa_score",
            "debt_credits",
            "supervisor_defense_confirmed",
            "final_academic_eligibility",
            "final_academic_notes",
            "deferral_status",
            "deferral_reason",
            "reviewer",
            "reviewer_name",
            "council",
            "council_name",
            "schedule_slot_info",
            "supervisor_score",
            "reviewer_score",
            "is_eligible_for_defense",
            "final_score_10",
            "final_score_4",
            "final_letter_grade",
            "is_passed",
            "created_at",
            "updated_at"
        ]

    def get_student_name(self, obj):
        if obj.student and obj.student.user:
            user = obj.student.user
            # Dữ liệu import UTC lưu họ + tên đệm trong ``last_name`` và tên
            # gọi trong ``first_name``. Django get_full_name() ghép theo thứ tự
            # phương Tây (first_name + last_name), làm tên sinh viên bị đảo.
            vietnamese_name = f"{user.last_name or ''} {user.first_name or ''}".strip()
            return vietnamese_name or user.username
        return ""

    def get_student_reg_no(self, obj):
        if obj.student:
            return obj.student.registration_no or ""
        return ""

    def get_student_class(self, obj):
        if obj.student:
            return getattr(obj.student, "department", None) or (obj.student.course_class.class_name if hasattr(obj.student, "course_class") and obj.student.course_class else "") or ""
        return ""

    def get_education_program(self, obj):
        if obj.student:
            return obj.student.education_program or ""
        return ""

    def get_supervisor_name(self, obj):
        if not obj.supervisor:
            return ""
        prefix = f"{obj.supervisor.academic_title} " if obj.supervisor.academic_title else ""
        return f"{prefix}{obj.supervisor.user.get_full_name()}".strip()

    def get_reviewer_name(self, obj):
        if not obj.reviewer:
            return ""
        prefix = f"{obj.reviewer.academic_title} " if obj.reviewer.academic_title else ""
        return f"{prefix}{obj.reviewer.user.get_full_name()}".strip()

    def get_schedule_slot_info(self, obj):
        slot = getattr(obj, "schedule_slot", None)
        if slot:
            return {
                "id": slot.id,
                "council": slot.council_id,
                "order": slot.order_number,
                "date": str(slot.slot_date) if slot.slot_date else "",
                "start": slot.start_time.strftime("%H:%M") if slot.start_time else "",
                "end": slot.end_time.strftime("%H:%M") if slot.end_time else "",
                "room": slot.room
            }
        return None

    def get_outline_file_url(self, obj):
        # The student portal stores the initial submission on OutlineReview.
        # A later signed submission is stored on GraduationProject. Support
        # both locations so Admin does not report an uploaded outline as
        # missing while it is waiting for review.
        outline_file = obj.outline_pdf_path
        if not outline_file:
            outline_review = getattr(obj, "outline_review", None)
            outline_file = getattr(outline_review, "outline_file", None)

        if not outline_file:
            return None

        url = outline_file.url if hasattr(outline_file, "url") else str(outline_file)
        request = self.context.get("request")
        if request and not url.startswith(("http://", "https://")):
            return request.build_absolute_uri(url)
        return url

    def to_representation(self, instance):
        data = super().to_representation(instance)
        title = (data.get("topic_title_vi") or "").strip()
        if title.startswith("Đồ án tốt nghiệp của") or title.startswith("Đề tài tốt nghiệp của"):
            data["topic_title_vi"] = ""
        return data


class BatchMilestoneSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    days_left = serializers.SerializerMethodField()

    class Meta:
        model = BatchMilestone
        fields = [
            "id",
            "batch",
            "name",
            "stage_number",
            "start_date",
            "end_date",
            "description",
            "order_index",
            "is_active",
            "status",
            "days_left",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate_stage_number(self, value):
        if value < 1 or value > 6:
            raise serializers.ValidationError("Giai đoạn phải nằm trong khoảng 1 đến 6.")
        return value

    def validate(self, attrs):
        stage_num = attrs.get("stage_number", getattr(self.instance, "stage_number", None))
        if stage_num is not None and not (1 <= int(stage_num) <= 6):
            raise serializers.ValidationError({"stage_number": "Giai đoạn phải nằm trong khoảng từ 1 đến 6."})
        start = attrs["start_date"] if "start_date" in attrs else getattr(self.instance, "start_date", None)
        end = attrs["end_date"] if "end_date" in attrs else getattr(self.instance, "end_date", None)
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "Thời gian kết thúc không được nhỏ hơn thời gian bắt đầu."})
        return attrs

    def get_status(self, obj):
        from app.services.batch_progress import compute_milestone_status
        return compute_milestone_status(obj)

    def get_days_left(self, obj):
        from app.services.batch_progress import compute_milestone_days_left
        return compute_milestone_days_left(obj.end_date)


class ThesisDeferralRequestSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    student_reg_no = serializers.CharField(source="student.registration_no", read_only=True, default="")
    student_class = serializers.SerializerMethodField()
    topic_title_vi = serializers.SerializerMethodField()
    supervisor_name = serializers.SerializerMethodField()
    supervisor_defense_confirmed = serializers.BooleanField(
        source="project.supervisor_defense_confirmed", read_only=True, default=False
    )
    final_academic_eligibility = serializers.CharField(
        source="project.final_academic_eligibility", read_only=True, default="PENDING"
    )
    final_academic_notes = serializers.CharField(
        source="project.final_academic_notes", read_only=True, default=""
    )
    project_deferral_status = serializers.CharField(
        source="project.deferral_status", read_only=True, default="NONE"
    )
    project_status = serializers.CharField(source="project.status", read_only=True, default="")
    has_evidence_file = serializers.SerializerMethodField()
    evidence_file_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    reviewed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = ThesisDeferralRequest
        fields = [
            "id",
            "project",
            "student",
            "student_name",
            "student_reg_no",
            "student_class",
            "topic_title_vi",
            "supervisor_name",
            "supervisor_defense_confirmed",
            "final_academic_eligibility",
            "final_academic_notes",
            "project_deferral_status",
            "project_status",
            "reason",
            "evidence_file",
            "has_evidence_file",
            "evidence_file_name",
            "status",
            "status_display",
            "admin_notes",
            "supervisor_feedback",
            "supervisor_reviewed_at",
            "created_by_admin",
            "submitted_at",
            "reviewed_at",
            "reviewed_by",
            "reviewed_by_name",
        ]
        read_only_fields = ["id", "submitted_at", "reviewed_at", "reviewed_by", "supervisor_reviewed_at"]

    def get_student_name(self, obj):
        if obj.student and obj.student.user:
            return obj.student.user.get_full_name() or obj.student.user.username
        return ""

    def get_student_class(self, obj):
        st = getattr(obj, "student", None)
        if not st:
            return ""
        if getattr(st, "course_class", None):
            return st.course_class.class_name or st.course_class.class_code or ""
        return st.department or ""

    def get_topic_title_vi(self, obj):
        proj = getattr(obj, "project", None)
        return (getattr(proj, "topic_title_vi", "") or "").strip() if proj else ""

    def get_supervisor_name(self, obj):
        proj = getattr(obj, "project", None)
        sup = getattr(proj, "supervisor", None) if proj else None
        if not sup or not getattr(sup, "user", None):
            return ""
        prefix = f"{sup.academic_title} " if sup.academic_title else ""
        return f"{prefix}{sup.user.get_full_name() or sup.user.username}".strip()

    def get_has_evidence_file(self, obj):
        return bool(obj.evidence_file and getattr(obj.evidence_file, "name", ""))

    def get_evidence_file_name(self, obj):
        if not obj.evidence_file or not getattr(obj.evidence_file, "name", ""):
            return ""
        return str(obj.evidence_file.name).replace("\\", "/").split("/")[-1]

    def get_reviewed_by_name(self, obj):
        if obj.reviewed_by:
            return obj.reviewed_by.get_full_name() or obj.reviewed_by.username
        return ""
