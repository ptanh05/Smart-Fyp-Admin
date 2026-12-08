import logging
from typing import Any
from django.utils import timezone
from django.db import transaction
from django.db.models import Q, Count, Prefetch
from django.shortcuts import get_object_or_404
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView, RetrieveDestroyAPIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework_simplejwt.tokens import RefreshToken
from django.core.cache import cache

from django.conf import settings

BATCHES_CACHE_KEY = "admin_academic_batches_list"
USER_SUMMARY_CACHE_KEY = "admin_users_summary_cache"
SECURITY_METRICS_CACHE_KEY = "admin_security_metrics_cache"

def invalidate_user_summary_cache():
    cache.delete(USER_SUMMARY_CACHE_KEY)
    cache.delete(SECURITY_METRICS_CACHE_KEY)
from .models import (
    CustomUser,
    AcademicStaff,
    AuditLog,
    AcademicBatch,
    CourseClass,
    CouncilLiveScore,
    DefenseMinutesSignature,
    Department,
    Student,
    Supervisor,
    SupervisorQuota,
    SupervisorTopicArea,
    ProjectTopicArea,
    StudentPreference,
    InternshipInfo,
    GraduationProject,
    DefenseCouncil,
    CouncilMember,
    DefenseScheduleSlot,
    FinalGradeSummary,
    EvaluationPolicy,
    GradeAppeal,
    Notification,
    ScoreChangeLog,
)
from .permissions import (
    IsAdminUserRole,
    IsSuperAdminOnly,
    IsSuperAdminOnlyForWrite,
    IsSuperAdminOnlyOrStaffStudentWrite,
)
from .serializers import (
    AdminUserSerializer,
    AdminRegisterSerializer,
    AdminCreateUserSerializer,
    AdminResetPasswordSerializer,
    AuditLogSerializer,
    AcademicBatchSerializer,
    CourseClassSerializer,
    DepartmentSerializer,
    ProjectTopicAreaSerializer,
    SupervisorQuotaSerializer,
    SupervisorDetailSerializer,
    DefenseCouncilSerializer,
    DefenseScheduleSlotSerializer,
    GraduationProjectAdminSerializer
)
from .services.excel_importer import ExcelImportService, generate_random_password
from .services.workflow_stages import compute_project_progress
from .services.allocation_engine import MinCostMaxFlowAllocationEngine
from .services.reviewer_engine import ReviewerAndCouncilAllocationEngine
from .services.document_generator import DocumentGenerationService
from .services.defense_scheduler import DefenseSchedulerEngine
from .feature_models import SubmissionVersion

logger = logging.getLogger(__name__)

def set_refresh_cookie(response, refresh_token):
    is_production = not getattr(settings, "DEBUG", True)
    is_secure = is_production and getattr(settings, "SESSION_COOKIE_SECURE", True)
    response.set_cookie(
        key="refresh_token",
        value=str(refresh_token),
        httponly=True,
        secure=is_secure,
        samesite="None" if is_secure else "Lax",
        path="/",
        max_age=7 * 24 * 3600,
    )
    return response


def delete_refresh_cookie(response):
    is_production = not getattr(settings, "DEBUG", True)
    is_secure = is_production and getattr(settings, "SESSION_COOKIE_SECURE", True)
    response.delete_cookie(
        key="refresh_token",
        path="/",
        samesite="None" if is_secure else "Lax",
    )
    return response


from .utils.db_helpers import safe_create_user, fix_all_postgres_sequences


class AdminRegisterAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = AdminRegisterSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        admin_secret = serializer.validated_data["admin_secret"]
        configured_secret = getattr(settings, "ADMIN_REGISTRATION_SECRET", "")
        if not configured_secret or admin_secret != configured_secret:
            return Response(
                {"detail": "Forbidden: Invalid Admin Registration Secret Key."},
                status=status.HTTP_403_FORBIDDEN
            )

        username = serializer.validated_data["username"].strip()
        email = serializer.validated_data["email"].strip().lower()

        if CustomUser.objects.filter(username=username).exists():
            return Response({"username": ["A user with that username already exists."]}, status=status.HTTP_400_BAD_REQUEST)
        if CustomUser.objects.filter(email=email).exists():
            return Response({"email": ["A user with that email already exists."]}, status=status.HTTP_400_BAD_REQUEST)

        try:
            user = safe_create_user(
                username=username,
                email=email,
                password=serializer.validated_data["password"],
                first_name="",
                last_name="",
                user_type="admin",
                is_staff=True,
                is_superuser=True,
                is_active=True
            )

            try:
                AuditLog.objects.create(
                    user=user,
                    action_type="admin_user_update",
                    description=f"Admin registered user '{username}'."
                )
            except Exception as log_err:
                logger.warning(f"Could not create audit log on registration: {log_err}")

            refresh = RefreshToken.for_user(user)
            access_token = str(refresh.access_token)

            response = Response({
                "access": access_token,
                "user": AdminUserSerializer(user).data,
                "message": "Admin registration successful."
            }, status=status.HTTP_201_CREATED)

            return set_refresh_cookie(response, refresh)
        except Exception as ex:
            logger.exception("Admin registration failed")
            return Response({
                "detail": f"Đăng ký tài khoản Admin thất bại: {str(ex)}",
                "error": str(ex)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class AdminLoginAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        from django.core.cache import cache
        from .session_auth import get_security_policy_int, issue_tracked_session_tokens

        identifier = (request.data.get("username") or request.data.get("email") or "").strip()
        password = request.data.get("password", "")

        if not identifier or not password:
            return Response({"detail": "Username/email and password are required."}, status=status.HTTP_400_BAD_REQUEST)

        max_attempts = max(1, get_security_policy_int("max_login_attempts", 3))
        lockout_minutes = max(1, get_security_policy_int("lockout_minutes", 15))
        lock_ttl = lockout_minutes * 60

        norm_id = identifier.strip().lower()
        client_ip = (
            (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
            or request.META.get("REMOTE_ADDR", "")
            or "unknown"
        )
        lock_key_id = f"login_lock_id_{norm_id}"
        lock_key_ip = f"login_lock_ip_{client_ip}_{norm_id}"
        user = CustomUser.objects.filter(Q(username__iexact=norm_id) | Q(email__iexact=norm_id)).first()
        lock_key_user = f"login_lock_user_{user.id}_{user.username.lower()}" if user else None

        if cache.get(lock_key_id) or cache.get(lock_key_ip) or (lock_key_user and cache.get(lock_key_user)):
            return Response({"detail": f"Tài khoản tạm khóa {lockout_minutes} phút do nhập sai mật khẩu quá {max_attempts} lần."}, status=status.HTTP_429_TOO_MANY_REQUESTS)

        fail_key_id = f"login_fail_id_{norm_id}"
        fail_key_user = f"login_fail_user_{user.id}_{user.username.lower()}" if user else None
        fail_count = max(
            cache.get(fail_key_id, 0),
            cache.get(fail_key_user, 0) if fail_key_user else 0,
        )

        is_valid = False
        if user:
            if user.check_password(password):
                is_valid = True

        if not user or not is_valid:
            fail_count += 1
            if fail_count >= max_attempts:
                cache.set(lock_key_id, True, lock_ttl)
                cache.set(lock_key_ip, True, lock_ttl)
                cache.delete(fail_key_id)
                if lock_key_user:
                    cache.set(lock_key_user, True, lock_ttl)
                if fail_key_user:
                    cache.delete(fail_key_user)
                if user:
                    AuditLog.objects.create(
                        user=user,
                        action_type="SECURITY_ALERT",
                        description=f"Tài khoản bị khóa {lockout_minutes} phút do nhập sai mật khẩu {max_attempts} lần."
                    )
                return Response({"detail": f"Tài khoản tạm khóa {lockout_minutes} phút do nhập sai mật khẩu quá {max_attempts} lần."}, status=status.HTTP_429_TOO_MANY_REQUESTS)

            cache.set(fail_key_id, fail_count, lock_ttl)
            if fail_key_user:
                cache.set(fail_key_user, fail_count, lock_ttl)
            return Response({"detail": f"Sai thông tin đăng nhập. Bạn còn {max_attempts - fail_count} lần thử trước khi bị khóa."}, status=status.HTTP_401_UNAUTHORIZED)

        # Successful login, reset fail count
        cache.delete(fail_key_id)
        if fail_key_user:
            cache.delete(fail_key_user)

        # Upgrade legacy MD5 hash to standard PBKDF2 on successful login
        if user.password.startswith('md5$'):
            user.set_password(password)
            user.save(update_fields=['password'])

        if not user.is_active:
            return Response({"detail": "Account is disabled."}, status=status.HTTP_403_FORBIDDEN)

        if not (user.is_staff or user.is_superuser or user.user_type in ["admin", "academic_staff", "giao_vu"]):
            return Response({"detail": "Forbidden: You do not have admin or academic staff access privileges."}, status=status.HTTP_403_FORBIDDEN)

        if user.user_type not in ["admin", "academic_staff", "giao_vu"] and (user.is_staff or user.is_superuser):
            user.user_type = "admin"
            user.save(update_fields=["user_type"])

        refresh, access_token, _ = issue_tracked_session_tokens(user, request, portal="admin")

        AuditLog.objects.create(
            user=user,
            action_type="admin_user_update",
            description=f"Admin '{user.username}' logged in successfully."
        )

        response = Response({
            "access": access_token,
            "user_type": user.user_type,
            "user": AdminUserSerializer(user).data
        }, status=status.HTTP_200_OK)

        return set_refresh_cookie(response, refresh)



class AdminCookieTokenRefreshAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        from .session_auth import UserSessionLog
        refresh_token = request.COOKIES.get("refresh_token")
        if not refresh_token:
            return Response({"detail": "No refresh token cookie found."}, status=status.HTTP_401_UNAUTHORIZED)

        try:
            refresh = RefreshToken(refresh_token)
            sid = refresh.payload.get("sid")
            if sid and UserSessionLog.objects.filter(token_jti=sid, is_active=False).exists():
                response = Response({"detail": "Phiên đăng nhập đã bị thu hồi."}, status=status.HTTP_401_UNAUTHORIZED)
                return delete_refresh_cookie(response)
            user_id = refresh.payload.get("user_id")
            user = CustomUser.objects.filter(id=user_id).first()

            if not user or not user.is_active or not (user.is_staff or user.is_superuser or user.user_type in ["admin", "academic_staff"]):
                response = Response({"detail": "Invalid session or unauthorized."}, status=status.HTTP_403_FORBIDDEN)
                return delete_refresh_cookie(response)

            access_token = str(refresh.access_token)
            return Response({
                "access": access_token,
                "user_type": user.user_type,
                "user": AdminUserSerializer(user).data
            }, status=status.HTTP_200_OK)
        except Exception:
            response = Response({"detail": "Token expired or invalid."}, status=status.HTTP_401_UNAUTHORIZED)
            return delete_refresh_cookie(response)


class AdminCookieLogoutAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        from .session_auth import revoke_session_by_jti
        refresh_token = request.COOKIES.get("refresh_token")
        if refresh_token:
            try:
                tok = RefreshToken(refresh_token)
                revoke_session_by_jti(str(tok.payload.get("sid") or tok.payload.get("jti") or ""), revoked_by=request.user if request.user.is_authenticated else None, reason="User logout")
            except Exception:
                pass
        response = Response({"message": "Logged out successfully."}, status=status.HTTP_200_OK)
        return delete_refresh_cookie(response)


class AdminUserManagementAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnlyOrStaffStudentWrite]

    def get(self, request):
        summary_only = str(request.query_params.get("summary_only", "")).lower() in ["true", "1"]
        if summary_only:
            cached_summary = cache.get(USER_SUMMARY_CACHE_KEY)
            if cached_summary is not None:
                res = Response(cached_summary, status=status.HTTP_200_OK)
                res["Cache-Control"] = "private, max-age=60"
                return res

        # Fast aggregated counts in a single query (10x faster over network)
        user_counts = CustomUser.objects.aggregate(
            total_students=Count('id', filter=Q(user_type="student")),
            total_supervisors=Count('id', filter=Q(user_type="supervisor")),
            total_committee=Count('id', filter=Q(user_type="committee_member")),
            total_external=Count('id', filter=Q(user_type="external_examiner")),
            total_admins=Count('id', filter=Q(user_type="admin")),
            total_academic_staff=Count('id', filter=Q(user_type="academic_staff")),
            total_active=Count('id', filter=Q(is_active=True)),
            total_deactivated=Count('id', filter=Q(is_active=False)),
        )
        total_students = user_counts["total_students"] or 0
        total_supervisors = user_counts["total_supervisors"] or 0
        total_committee = user_counts["total_committee"] or 0
        total_external = user_counts["total_external"] or 0
        total_admins = user_counts["total_admins"] or 0
        total_academic_staff = user_counts["total_academic_staff"] or 0
        total_active = user_counts["total_active"] or 0
        total_deactivated = user_counts["total_deactivated"] or 0

        # Major counts
        khmt_students_count = Student.objects.filter(
            Q(course_class__program_type="KHMT") | Q(department__icontains="Khoa học máy tính") | Q(department__icontains="KHMT")
        ).count()
        cntt_students_count = max(0, total_students - khmt_students_count)

        all_total = total_students + total_supervisors + total_committee + total_external + total_admins + total_academic_staff

        if summary_only:
            summary_data = {
                "users": [],
                "total": all_total,
                "counts": {
                    "total": all_total,
                    "active": total_active,
                    "deactivated": total_deactivated,
                    "students": total_students,
                    "supervisors": total_supervisors,
                    "committee": total_committee,
                    "external": total_external,
                    "admins": total_admins,
                    "academic_staff": total_academic_staff,
                    "cntt_students": cntt_students_count,
                    "khmt_students": khmt_students_count,
                }
            }
            cache.set(USER_SUMMARY_CACHE_KEY, summary_data, 60)
            res = Response(summary_data, status=status.HTTP_200_OK)
            res["Cache-Control"] = "private, max-age=60"
            return res

        users = CustomUser.objects.all().select_related(
            "student_profile",
            "student_profile__course_class",
            "student_profile__academic_batch",
            "student_profile__graduation_project",
            "student_profile__graduation_project__supervisor",
            "student_profile__graduation_project__supervisor__user",
            "supervisor_profile",
            "academic_staff_profile",
            "academic_staff_profile__department"
        ).prefetch_related(
            "council_roles",
            "supervisor_profile__quotas"
        ).order_by("-id")

        # Filters
        user_type = request.query_params.get("user_type") or request.query_params.get("role")
        major = request.query_params.get("major")
        program_type = request.query_params.get("program_type")
        class_id = request.query_params.get("class_id")
        batch_id = request.query_params.get("batch_id")
        supervisor_id = request.query_params.get("supervisor_id")
        has_supervisor = request.query_params.get("has_supervisor")
        is_active = request.query_params.get("is_active")
        search = (request.query_params.get("search") or request.query_params.get("q") or "").strip()

        if user_type:
            users = users.filter(user_type=user_type)

        if major:
            if major.upper() == "KHMT":
                users = users.filter(
                    Q(student_profile__course_class__program_type="KHMT") |
                    Q(student_profile__department__icontains="Khoa học máy tính") |
                    Q(student_profile__department__icontains="KHMT")
                )
            elif major.upper() == "CNTT":
                users = users.exclude(
                    Q(student_profile__course_class__program_type="KHMT") |
                    Q(student_profile__department__icontains="Khoa học máy tính") |
                    Q(student_profile__department__icontains="KHMT")
                )

        if program_type:
            users = users.filter(student_profile__course_class__program_type=program_type)

        if class_id:
            users = users.filter(student_profile__course_class_id=class_id)

        if batch_id:
            users = users.filter(
                Q(student_profile__academic_batch_id=batch_id) |
                Q(supervisor_profile__quotas__batch_id=batch_id)
            ).distinct()

        if supervisor_id:
            if supervisor_id == "unassigned":
                users = users.filter(student_profile__graduation_project__supervisor__isnull=True)
            else:
                users = users.filter(student_profile__graduation_project__supervisor_id=supervisor_id)

        if has_supervisor is not None and has_supervisor != "":
            if str(has_supervisor).lower() in ["true", "1"]:
                users = users.filter(student_profile__graduation_project__supervisor__isnull=False)
            elif str(has_supervisor).lower() in ["false", "0"]:
                users = users.filter(student_profile__graduation_project__supervisor__isnull=True)

        if is_active is not None and is_active != "":
            if str(is_active).lower() in ["true", "1"]:
                users = users.filter(is_active=True)
            elif str(is_active).lower() in ["false", "0"]:
                users = users.filter(is_active=False)

        if search:
            users = users.filter(
                Q(username__icontains=search) |
                Q(email__icontains=search) |
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(student_profile__registration_no__icontains=search) |
                Q(student_profile__department__icontains=search) |
                Q(student_profile__phone_number__icontains=search) |
                Q(supervisor_profile__supervisor_id__icontains=search) |
                Q(supervisor_profile__department_name__icontains=search) |
                Q(supervisor_profile__academic_title__icontains=search) |
                Q(council_roles__external_institution__icontains=search) |
                Q(council_roles__council__council_name__icontains=search)
            ).distinct()

        sort_by = request.query_params.get("sort_by") or request.query_params.get("sort")
        order = request.query_params.get("order") or request.query_params.get("dir", "asc")

        users_list = list(users)
        if sort_by in ["name", "vietnamese_name", "full_name"]:
            from .utils.vietnamese_sort import sort_by_vietnamese_name
            def extract_sort_name(u):
                if u.last_name and u.first_name:
                    return f"{u.last_name} {u.first_name}".strip()
                return u.get_full_name() or u.username or ""
            users_list = sort_by_vietnamese_name(users_list, key_extractor=extract_sort_name)
            if order.lower() == "desc":
                users_list.reverse()

        total_matched = len(users_list)
        from .paginators import paginate_data_or_list
        counts_payload = {
            "counts": {
                "total": all_total,
                "active": total_active,
                "deactivated": total_deactivated,
                "students": total_students,
                "supervisors": total_supervisors,
                "committee": total_committee,
                "external": total_external,
                "admins": total_admins,
                "academic_staff": total_academic_staff,
                "cntt_students": cntt_students_count,
                "khmt_students": khmt_students_count,
            }
        }
        res_payload = paginate_data_or_list(
            data_list=users_list,
            request=request,
            serializer_class=AdminUserSerializer,
            extra_data=counts_payload,
            data_key="users"
        )
        return Response(res_payload, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = AdminCreateUserSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        user_type = data["user_type"]
        username = data["username"].strip()
        first_name = data.get("first_name", "").strip()
        last_name = data.get("last_name", "").strip()
        phone_number = data.get("phone_number", "").strip()
        is_active = data.get("is_active", True)
        password_strategy = data.get("password_strategy", "MSSV")
        custom_password = data.get("custom_password", "").strip()

        # Check duplicate username & role-specific identifier before creating user
        if CustomUser.objects.filter(username=username).exists():
            return Response({"username": ["Tên đăng nhập này đã tồn tại."]}, status=status.HTTP_400_BAD_REQUEST)
        if user_type == "student":
            reg_no = (data.get("registration_no") or username).strip()
            if Student.objects.filter(registration_no=reg_no).exists():
                return Response(
                    {"registration_no": ["Mã sinh viên (MSSV) này đã tồn tại."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif user_type in ("supervisor", "committee"):
            spv_id = (data.get("supervisor_id") or username).strip()
            if Supervisor.objects.filter(supervisor_id=spv_id).exists():
                return Response(
                    {"supervisor_id": ["Mã giảng viên này đã tồn tại."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif user_type == "academic_staff":
            staff_id = (data.get("staff_id") or username).strip()
            if AcademicStaff.objects.filter(staff_id=staff_id).exists():
                return Response(
                    {"staff_id": ["Mã giáo vụ này đã tồn tại."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Determine password
        if password_strategy == "FIXED" and custom_password:
            plain_password = custom_password
        elif password_strategy == "CUSTOM" and custom_password:
            plain_password = custom_password
        elif password_strategy == "RANDOM":
            plain_password = generate_random_password(8)
        elif data.get("password"):
            plain_password = data["password"]
        else:
            # Default MSSV or username
            plain_password = data.get("registration_no") or username

        # Determine email
        email = data.get("email", "").strip().lower()
        if not email:
            if user_type == "student":
                reg_no = data.get("registration_no") or username
                email = f"{reg_no.lower()}@lms.utc.edu.vn"
            else:
                email = f"{username.lower()}@utc.edu.vn"

        if CustomUser.objects.filter(email=email).exists():
            return Response({"email": ["Email này đã được sử dụng bởi tài khoản khác."]}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            user = safe_create_user(
                username=username,
                email=email,
                password=plain_password,
                first_name=first_name,
                last_name=last_name,
                user_type=user_type,
                is_active=is_active,
                is_staff=True if user_type == "admin" else False,
                is_superuser=True if user_type == "admin" else False
            )

            # Handle Student Profile
            if user_type == "student":
                reg_no = (data.get("registration_no") or username).strip()
                class_name = data.get("class_name", "").strip()
                program_type = data.get("program_type", "DAI_TRA")
                course_class_id = data.get("course_class_id")
                academic_batch_id = data.get("academic_batch_id")

                course_class = None
                if course_class_id:
                    course_class = CourseClass.objects.filter(id=course_class_id).first()

                batch = None
                if academic_batch_id:
                    batch = AcademicBatch.objects.filter(id=academic_batch_id).first()
                elif course_class:
                    batch = course_class.batch
                else:
                    batch = AcademicBatch.get_active_batch()

                edu_prog = data.get("education_program")
                if not edu_prog:
                    if course_class and course_class.education_program:
                        edu_prog = course_class.education_program
                    elif batch and batch.program_type in ["BACHELOR", "ENGINEER"]:
                        edu_prog = batch.program_type
                    else:
                        edu_prog = "BACHELOR"

                if batch and batch.program_type in ("BACHELOR", "ENGINEER") and edu_prog != batch.program_type:
                    transaction.set_rollback(True)
                    expected_label = "Cử nhân" if batch.program_type == "BACHELOR" else "Kỹ sư"
                    actual_label = "Kỹ sư" if edu_prog == "ENGINEER" else "Cử nhân"
                    return Response(
                        {
                            "detail": (
                                f"Không thể thêm sinh viên hệ {actual_label} vào đợt '{batch.batch_name}' "
                                f"(chỉ dành cho hệ {expected_label})."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                student = Student.objects.create(
                    user=user,
                    registration_no=reg_no,
                    department=class_name or (course_class.class_name if course_class else ""),
                    education_program=edu_prog,
                    course_class=course_class,
                    academic_batch=batch,
                    batch_no=class_name,
                    phone_number=phone_number
                )

            # Handle Supervisor Profile
            elif user_type == "supervisor":
                from .utils.department_formatter import normalize_department_name
                spv_id = (data.get("supervisor_id") or username).strip()
                academic_title = data.get("academic_title", "").strip()
                department_obj = None
                if data.get("department_id"):
                    department_obj = Department.objects.filter(id=data.get("department_id")).first()
                department_name = normalize_department_name(
                    department_obj.name if department_obj else data.get("department_name", "Khoa CNTT - ĐHGTVT"),
                    department_obj.code if department_obj else "",
                )
                is_external = data.get("is_external", False)

                spv = Supervisor.objects.create(
                    user=user,
                    supervisor_id=spv_id,
                    academic_title=academic_title,
                    department_obj=department_obj,
                    department_name=department_name,
                    phone_number=phone_number,
                    is_external=is_external
                )

                # Initialize Quota for active batch
                active_batch = AcademicBatch.get_active_batch()
                if active_batch:
                    SupervisorQuota.objects.get_or_create(
                        supervisor=spv,
                        batch=active_batch,
                        defaults={
                            "department": department_name,
                            "viet_anh_quota": data.get("viet_anh_quota", 2),
                            "general_cntt_quota": data.get("general_cntt_quota", 3),
                            "max_total_quota": data.get("max_total_quota", 5),
                            "current_assigned": 0,
                        },
                    )

            elif user_type == "academic_staff":
                staff_id = (data.get("staff_id") or username).strip()
                dept_obj = None
                if data.get("department_id"):
                    dept_obj = Department.objects.filter(id=data.get("department_id")).first()
                AcademicStaff.objects.create(
                    user=user,
                    staff_id=staff_id,
                    phone_number=phone_number,
                    department=dept_obj,
                )

            AuditLog.objects.create(
                user=request.user,
                action_type="admin_user_update",
                description=f"Admin created {user_type} account '{username}' ({last_name} {first_name})."
            )

        serialized_user = AdminUserSerializer(user).data
        invalidate_user_summary_cache()
        return Response({
            "message": f"Tạo người dùng '{user.username}' thành công.",
            "user": AdminUserSerializer(user).data,
            "plain_password": plain_password
        }, status=status.HTTP_201_CREATED)

    def patch(self, request, pk=None):
        if not pk:
            return Response({"detail": "User ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        user = get_object_or_404(CustomUser, pk=pk)

        is_active = request.data.get("is_active")
        user_type = request.data.get("user_type")
        first_name = request.data.get("first_name")
        last_name = request.data.get("last_name")
        email = request.data.get("email")

        was_admin = bool(user.is_superuser or user.is_staff or user.user_type == "admin")
        valid_user_types = {choice[0] for choice in CustomUser.USER_TYPE_CHOICES}
        role_demoted = False

        if is_active is not None:
            user.is_active = bool(is_active)
        if user_type:
            if user_type not in valid_user_types:
                return Response(
                    {"detail": f"Vai trò người dùng '{user_type}' không hợp lệ."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.user_type = user_type
            if user_type == "admin":
                user.is_staff = True
            elif user.id != request.user.id:
                user.is_staff = False
                user.is_superuser = False
                if was_admin:
                    role_demoted = True
        if first_name is not None:
            user.first_name = first_name.strip()
        if last_name is not None:
            user.last_name = last_name.strip()
        if email:
            user.email = email.strip().lower()

        user.save()
        if role_demoted or (is_active is not None and not bool(is_active)):
            from .session_auth import UserSessionLog
            UserSessionLog.objects.filter(user=user, is_active=True).update(
                is_active=False,
                revoked_at=timezone.now(),
                revoked_by=request.user,
                revoke_reason="Role demoted by admin" if role_demoted else "Account disabled by admin",
            )

        # Update associated Student profile if any
        std = getattr(user, "student_profile", None)
        if std:
            phone_number = request.data.get("phone_number")
            class_name = request.data.get("class_name")
            course_class_id = request.data.get("course_class_id")
            academic_batch_id = request.data.get("academic_batch_id")

            if phone_number is not None:
                std.phone_number = phone_number.strip()
            if class_name is not None:
                std.department = class_name.strip()
                std.batch_no = class_name.strip()
            if course_class_id:
                std.course_class_id = course_class_id
            if academic_batch_id:
                std.academic_batch_id = academic_batch_id
            std.save()

        # Update associated Supervisor profile if any
        spv = getattr(user, "supervisor_profile", None)
        if spv:
            academic_title = request.data.get("academic_title")
            department_name = request.data.get("department_name")
            phone_number = request.data.get("phone_number")
            is_external = request.data.get("is_external")

            if academic_title is not None:
                spv.academic_title = academic_title.strip()
            if department_name is not None:
                from .utils.department_formatter import normalize_department_name
                spv.department_name = normalize_department_name(department_name)
            if phone_number is not None:
                spv.phone_number = phone_number.strip()
            if is_external is not None:
                spv.is_external = bool(is_external)
            spv.save()

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Admin updated user '{user.username}' status/profile."
        )
        invalidate_user_summary_cache()
        return Response({
            "message": "Cập nhật người dùng thành công.",
            "user": AdminUserSerializer(user).data
        }, status=status.HTTP_200_OK)

    def delete(self, request, pk=None):
        if not pk:
            return Response({"detail": "User ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        user = get_object_or_404(CustomUser, pk=pk)

        if user.id == request.user.id:
            return Response({"detail": "Không thể xóa tài khoản Admin đang đăng nhập."}, status=status.HTTP_400_BAD_REQUEST)

        username = user.username
        user.delete()

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Admin deleted user '{username}'."
        )
        invalidate_user_summary_cache()
        return Response({"message": f"Đã xóa người dùng {username}."}, status=status.HTTP_200_OK)


class AdminImportExcelAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnlyForWrite]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file_obj = request.FILES.get("file")
        batch_id = request.data.get("batch_id")
        password_strategy = request.data.get("password_strategy", "MSSV")
        custom_fixed_password = request.data.get("custom_fixed_password", "")
        default_major = request.data.get("default_major", "CNTT")

        if not file_obj:
            return Response({"detail": "Vui lòng chọn file Excel để import."}, status=status.HTTP_400_BAD_REQUEST)
        if not batch_id:
            active_batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.order_by("-id").first()
            if not active_batch:
                active_batch = AcademicBatch.objects.create(
                    batch_code=f"K{timezone.now().year}",
                    batch_name=f"Đợt Đồ Án {timezone.now().year}",
                    is_active=True
                )
                from .services.batch_progress import seed_default_milestones_for_batch
                seed_default_milestones_for_batch(active_batch, replace=False)
            batch_id = active_batch.id

        res = ExcelImportService.import_students_from_excel(
            file_obj=file_obj,
            batch_id=batch_id,
            password_strategy=password_strategy,
            custom_fixed_password=custom_fixed_password,
            default_major=default_major
        )

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Imported Excel students for Batch #{batch_id}: Total={res.get('total')}, Created={res.get('created')}, Strategy={password_strategy}"
        )
        invalidate_user_summary_cache()
        cache.delete(BATCHES_CACHE_KEY)
        cache.delete(SECURITY_METRICS_CACHE_KEY)

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class AdminDownloadTemplateAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    def get(self, request):
        template_type = (request.query_params.get("type") or "student").strip().lower()
        if template_type == "supervisor":
            buffer = ExcelImportService.generate_supervisor_template()
            filename = "Mau_Import_Giang_Vien_UTC.xlsx"
        else:
            buffer = ExcelImportService.generate_student_template()
            filename = "Mau_Import_Sinh_Vien_UTC.xlsx"
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class AdminDownloadSampleRosterAPIView(APIView):
    """
    Tải file Excel danh sách sinh viên MẪU (nhiều lớp, 216 SV, có dữ liệu đầy đủ)
    để Admin test ngay chức năng Import mà không cần chuẩn bị file thủ công.
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        buffer = ExcelImportService.generate_sample_roster()
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = (
            'attachment; filename="Danh_Sach_Sinh_Vien_Mau_Import_UTC_K62.xlsx"'
        )
        return response


class AdminExportUsersExcelAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        users = CustomUser.objects.all().select_related(
            "student_profile",
            "student_profile__course_class",
            "student_profile__academic_batch",
            "student_profile__graduation_project",
            "student_profile__graduation_project__supervisor",
            "student_profile__graduation_project__supervisor__user",
            "supervisor_profile"
        ).order_by("-id")

        user_type = request.query_params.get("user_type") or request.query_params.get("role")
        major = request.query_params.get("major")
        program_type = request.query_params.get("program_type")
        class_id = request.query_params.get("class_id")
        batch_id = request.query_params.get("batch_id")
        supervisor_id = request.query_params.get("supervisor_id")
        has_supervisor = request.query_params.get("has_supervisor")
        is_active = request.query_params.get("is_active")
        search = (request.query_params.get("search") or request.query_params.get("q") or "").strip()

        if user_type:
            users = users.filter(user_type=user_type)
        if major:
            if major.upper() == "KHMT":
                users = users.filter(
                    Q(student_profile__course_class__program_type="KHMT") |
                    Q(student_profile__department__icontains="Khoa học máy tính") |
                    Q(student_profile__department__icontains="KHMT")
                )
            elif major.upper() == "CNTT":
                users = users.exclude(
                    Q(student_profile__course_class__program_type="KHMT") |
                    Q(student_profile__department__icontains="Khoa học máy tính") |
                    Q(student_profile__department__icontains="KHMT")
                )
        if program_type:
            users = users.filter(student_profile__course_class__program_type=program_type)
        if class_id:
            try:
                class_id_int = int(class_id)
            except (TypeError, ValueError):
                return Response({"detail": "class_id không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            users = users.filter(student_profile__course_class_id=class_id_int)
        if batch_id:
            try:
                batch_id_int = int(batch_id)
            except (TypeError, ValueError):
                return Response({"detail": "batch_id không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            users = users.filter(
                Q(student_profile__academic_batch_id=batch_id_int) |
                Q(supervisor_profile__quotas__batch_id=batch_id_int)
            ).distinct()
        if supervisor_id:
            if supervisor_id == "unassigned":
                users = users.filter(student_profile__graduation_project__supervisor__isnull=True)
            else:
                try:
                    sup_id_int = int(supervisor_id)
                except (TypeError, ValueError):
                    return Response({"detail": "supervisor_id không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
                users = users.filter(student_profile__graduation_project__supervisor_id=sup_id_int)
        if has_supervisor is not None and has_supervisor != "":
            if str(has_supervisor).lower() in ["true", "1"]:
                users = users.filter(student_profile__graduation_project__supervisor__isnull=False)
            elif str(has_supervisor).lower() in ["false", "0"]:
                users = users.filter(student_profile__graduation_project__supervisor__isnull=True)
        if is_active is not None and is_active != "":
            if str(is_active).lower() in ["true", "1"]:
                users = users.filter(is_active=True)
            elif str(is_active).lower() in ["false", "0"]:
                users = users.filter(is_active=False)
        if search:
            users = users.filter(
                Q(username__icontains=search) |
                Q(email__icontains=search) |
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(student_profile__registration_no__icontains=search) |
                Q(student_profile__department__icontains=search) |
                Q(supervisor_profile__supervisor_id__icontains=search)
            ).distinct()

        buffer = ExcelImportService.export_users_to_excel(users, role=user_type or "all")
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="Danh_Sach_Nguoi_Dung_UTC.xlsx"'
        return response


class AdminResetUserPasswordAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnly]

    def post(self, request, pk=None):
        if not pk:
            return Response({"detail": "User ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        user = get_object_or_404(CustomUser, pk=pk)

        serializer = AdminResetPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        strategy = serializer.validated_data.get("password_strategy", "MSSV")
        custom_pwd = serializer.validated_data.get("custom_password", "").strip()

        if strategy == "MSSV":
            if hasattr(user, "admin_student_profile") and user.admin_student_profile.registration_no:
                new_pwd = user.admin_student_profile.registration_no
            elif hasattr(user, "admin_supervisor_profile") and user.admin_supervisor_profile.supervisor_id:
                new_pwd = user.admin_supervisor_profile.supervisor_id
            else:
                new_pwd = user.username
        elif strategy in ["FIXED", "CUSTOM"] and custom_pwd:
            new_pwd = custom_pwd
        elif strategy == "RANDOM":
            new_pwd = generate_random_password(8)
        else:
            new_pwd = user.username

        user.set_password(new_pwd)
        user.save()

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Admin reset password for user '{user.username}' (Strategy: {strategy})."
        )
        invalidate_user_summary_cache()

        return Response({
            "message": f"Đặt lại mật khẩu thành công cho tài khoản '{user.username}'.",
            "username": user.username,
            "new_password": new_pwd
        }, status=status.HTTP_200_OK)


class AdminSecurityCenterAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnly]

    def get(self, request):
        from .session_auth import UserSessionLog, ensure_default_security_policies

        total_users = CustomUser.objects.count()
        active_users = CustomUser.objects.filter(is_active=True).count()
        deactivated_users = CustomUser.objects.filter(is_active=False).count()
        admin_count = CustomUser.objects.filter(user_type="admin").count()
        student_count = Student.objects.count()
        supervisor_count = Supervisor.objects.count()
        batches_count = AcademicBatch.objects.count()
        projects_count = GraduationProject.objects.count()
        councils_count = DefenseCouncil.objects.count()
        recent_audits = AuditLogSerializer(AuditLog.objects.all().order_by("-created_at")[:15], many=True).data

        policies_qs = ensure_default_security_policies()
        sessions_qs = UserSessionLog.objects.select_related("user", "revoked_by").order_by("-is_active", "-last_seen_at", "-created_at")[:50]

        middleware_list = list(getattr(settings, "MIDDLEWARE", []))
        rf_settings = getattr(settings, "REST_FRAMEWORK", {})
        simple_jwt = getattr(settings, "SIMPLE_JWT", {})
        access_lt = simple_jwt.get("ACCESS_TOKEN_LIFETIME")
        access_mins = int(access_lt.total_seconds() // 60) if access_lt else 15

        sec_data = {
            "metrics": {
                "total_users": total_users,
                "active_users": active_users,
                "deactivated_users": deactivated_users,
                "admin_count": admin_count,
                "student_count": student_count,
                "supervisor_count": supervisor_count,
                "batches_count": batches_count,
                "projects_count": projects_count,
                "councils_count": councils_count,
                "active_sessions_count": UserSessionLog.objects.filter(is_active=True).count(),
            },
            "security_headers": {
                "httponly_cookies": bool(getattr(settings, "SESSION_COOKIE_HTTPONLY", False)),
                "content_security_policy": bool(getattr(settings, "CONTENT_SECURITY_POLICY", None) or any("csp" in m.lower() for m in middleware_list)),
                "hsts_production": bool(getattr(settings, "SECURE_HSTS_SECONDS", 0) > 0),
                "hsts_seconds": int(getattr(settings, "SECURE_HSTS_SECONDS", 0) or 0),
                "cors_credentials": bool(getattr(settings, "CORS_ALLOW_CREDENTIALS", False)),
                "x_frame_options": getattr(settings, "X_FRAME_OPTIONS", "SAMEORIGIN"),
                "nosniff_enabled": bool(getattr(settings, "SECURE_CONTENT_TYPE_NOSNIFF", False)),
                "debug_mode": bool(getattr(settings, "DEBUG", False)),
                "magic_bytes_file_inspection": True,
                "websocket_one_time_tickets": True,
                "jwt_access_expiry_minutes": access_mins,
                "rate_limiting_active": bool(rf_settings.get("DEFAULT_THROTTLE_CLASSES")),
                "bot_protection_active": any("BotProtectionMiddleware" in m for m in middleware_list),
            },
            "policies": [
                {
                    "id": p.id,
                    "policy_key": p.policy_key,
                    "label": p.label,
                    "policy_value": p.policy_value,
                    "description": p.description,
                    "updated_at": p.updated_at,
                }
                for p in policies_qs
            ],
            "active_sessions": [
                {
                    "id": s.id,
                    "user_id": s.user_id,
                    "username": s.user.username,
                    "full_name": s.user.get_full_name() or s.user.username,
                    "user_type": s.user.user_type,
                    "portal": s.portal,
                    "ip_address": s.ip_address,
                    "user_agent": s.user_agent,
                    "is_active": s.is_active,
                    "last_seen_at": s.last_seen_at,
                    "created_at": s.created_at,
                    "revoked_at": s.revoked_at,
                    "revoke_reason": s.revoke_reason,
                }
                for s in sessions_qs
            ],
            "rbac_matrix": [
                {"role": "admin", "label": "Quản trị viên Hệ thống (SuperAdmin)", "scopes": ["Quản lý Đợt & Timeline", "Phân công GVHD", "Bảo mật & Thu hồi phiên", "Đóng / Mở đợt"]},
                {"role": "academic_staff", "label": "Giáo vụ Khoa", "scopes": ["Import SV & Điểm học vụ", "Xét ĐK / Bảo lưu", "Hội đồng & Xuất biểu mẫu"]},
                {"role": "supervisor", "label": "Giảng viên Hướng dẫn", "scopes": ["Xác nhận đề tài & Duyệt đề cương", "Task Board & Nhật ký HD", "Góp ý bảo lưu & Chấm điểm"]},
                {"role": "council", "label": "Thành viên Hội đồng", "scopes": ["Chấm điểm trực tiếp (1CT-2TK-2UV)", "Ký biên bản bảo vệ điện tử"]},
                {"role": "student", "label": "Sinh viên", "scopes": ["Đăng ký NV1-NV3 & ĐK bổ sung", "Nộp đề cương / Báo cáo tuần / Bảo lưu"]},
            ],
            "recent_audits": recent_audits,
        }
        res = Response(sec_data, status=status.HTTP_200_OK)
        res["Cache-Control"] = "no-store"
        return res


class AdminAuditLogListAPIView(ListAPIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnly]
    serializer_class = AuditLogSerializer
    from .paginators import FlexibleAdminPagination
    pagination_class = FlexibleAdminPagination

    def get_queryset(self):
        qs = AuditLog.objects.select_related("user").order_by("-created_at")
        evaluation_type = (self.request.query_params.get("evaluation_type") or "").strip()
        if evaluation_type:
            qs = qs.filter(evaluation_type=evaluation_type)
        action_type = (self.request.query_params.get("action_type") or "").strip()
        if action_type:
            qs = qs.filter(action_type=action_type)
        group_id = (self.request.query_params.get("group") or "").strip()
        if group_id:
            try:
                qs = qs.filter(supervisor_group_id=int(group_id))
            except (TypeError, ValueError):
                return AuditLog.objects.none()
        user_id = (self.request.query_params.get("user") or "").strip()
        if user_id:
            try:
                qs = qs.filter(user_id=int(user_id))
            except (TypeError, ValueError):
                return AuditLog.objects.none()
        search = (self.request.query_params.get("search") or self.request.query_params.get("q") or "").strip()
        if search:
            qs = qs.filter(Q(description__icontains=search) | Q(user__username__icontains=search))
        return qs


class AdminAuditLogStatsAPIView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdminOnly]

    def get(self, request):
        from django.db.models import Count
        total = AuditLog.objects.count()
        admin_actions = AuditLog.objects.filter(action_type="admin_user_update").count()
        eval_actions = AuditLog.objects.filter(action_type="evaluation_update").count()
        by_action_type = {
            row["action_type"]: row["count"]
            for row in AuditLog.objects.values("action_type").annotate(count=Count("id"))
            if row["action_type"]
        }
        by_evaluation_type = {
            row["evaluation_type"]: row["count"]
            for row in AuditLog.objects.exclude(evaluation_type__isnull=True)
            .exclude(evaluation_type="")
            .values("evaluation_type")
            .annotate(count=Count("id"))
        }
        evaluation_logs = AuditLog.objects.exclude(evaluation_type__isnull=True).exclude(evaluation_type="").count()
        return Response({
            "total_logs": total,
            "evaluation_logs": evaluation_logs,
            "action_logs": admin_actions,
            "by_evaluation_type": by_evaluation_type,
            "by_action_type": by_action_type,
            "total_audit_logs": total,
            "admin_actions_count": admin_actions,
            "evaluation_actions_count": eval_actions,
        }, status=status.HTTP_200_OK)


# ==============================================================================
# ACADEMIC BATCH & EXCEL IMPORT VIEWS
# ==============================================================================

class AcademicBatchListCreateAPIView(ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = AcademicBatchSerializer
    queryset = AcademicBatch.objects.all().order_by("-created_at")
    from .paginators import FlexibleAdminPagination
    pagination_class = FlexibleAdminPagination
    opt_in_pagination = True

    def get_queryset(self):
        classes_qs = CourseClass.objects.annotate(
            student_count=Count("students", distinct=True)
        ).exclude(
            Q(student_count=0) & (
                Q(class_code__icontains="sheet") |
                Q(class_code__icontains="dssv") |
                Q(class_code__icontains="danh_sach") |
                Q(class_code__icontains="danhsach") |
                Q(class_code__icontains="sinh_vien") |
                Q(class_code__icontains="sinhvien") |
                Q(class_code__icontains="student")
            )
        ).order_by("class_code")

        return AcademicBatch.objects.annotate(
            student_count=Count("students", distinct=True),
            project_count=Count("graduation_projects", distinct=True)
        ).prefetch_related(
            Prefetch("course_classes", queryset=classes_qs)
        ).order_by("-created_at")

    def list(self, request, *args, **kwargs):
        filter_keys = set(request.query_params.keys()) - {"_t", "nocache"}
        use_default_cache = not filter_keys
        if request.query_params.get("_t") or request.query_params.get("nocache"):
            cache.delete(BATCHES_CACHE_KEY)
        if use_default_cache:
            cached_data = cache.get(BATCHES_CACHE_KEY)
            if cached_data is not None:
                res = Response(cached_data, status=status.HTTP_200_OK)
                res["Cache-Control"] = "private, max-age=120"
                return res

        response = super().list(request, *args, **kwargs)
        if response.status_code == 200 and use_default_cache:
            cache.set(BATCHES_CACHE_KEY, response.data, 600)
            response["Cache-Control"] = "private, max-age=120"
        return response

    def create(self, request, *args, **kwargs):
        data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
        # Normalize fields for flexible callers
        if "name" in data and not data.get("batch_name"):
            data["batch_name"] = data["name"]
        if "time" in data and not data.get("start_date"):
            data["start_date"] = data["time"]
        if "start_time" in data and not data.get("start_date"):
            data["start_date"] = data["start_time"]
        if "end_time" in data and not data.get("end_date"):
            data["end_date"] = data["end_time"]
        if not data.get("batch_code"):
            name = str(data.get("batch_name", "BATCH"))
            clean = "".join(ch for ch in name if ch.isalnum())
            prefix = clean[:8].upper() if clean else "BATCH"
            timestamp = timezone.now().strftime("%y%m%d%H%M%S")
            data["batch_code"] = f"{prefix}_{timestamp}"

        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        from .services.batch_progress import seed_default_milestones_for_batch
        seed_default_milestones_for_batch(serializer.instance, replace=False)
        headers = self.get_success_headers(serializer.data)
        cache.delete(BATCHES_CACHE_KEY)
        invalidate_user_summary_cache()
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)


class AcademicBatchDetailAPIView(RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = AcademicBatchSerializer
    queryset = AcademicBatch.objects.all()

    def get_queryset(self):
        classes_qs = CourseClass.objects.annotate(
            student_count=Count("students", distinct=True)
        ).exclude(
            Q(student_count=0) & (
                Q(class_code__icontains="sheet") |
                Q(class_code__icontains="dssv") |
                Q(class_code__icontains="danh_sach") |
                Q(class_code__icontains="danhsach") |
                Q(class_code__icontains="sinh_vien") |
                Q(class_code__icontains="sinhvien") |
                Q(class_code__icontains="student")
            )
        ).order_by("class_code")

        return AcademicBatch.objects.annotate(
            student_count=Count("students", distinct=True),
            project_count=Count("graduation_projects", distinct=True)
        ).prefetch_related(
            Prefetch("course_classes", queryset=classes_qs)
        )

    def update(self, request, *args, **kwargs):
        from .services.batch_progress import DB_STAGE_TO_NUMBER
        from .services.stage_deadline_enforcement import enforce_batch_stage_deadlines

        requested_stage = request.data.get("current_stage")
        with transaction.atomic():
            batch = AcademicBatch.objects.select_for_update().filter(pk=kwargs.get("pk")).first()
            if not batch:
                return Response({"detail": "Không tìm thấy đợt đồ án."}, status=status.HTTP_404_NOT_FOUND)
            if batch.is_closed or batch.current_stage == "COMPLETED":
                return Response(
                    {"detail": "Đợt đồ án đã đóng sổ. Vui lòng mở lại đợt trước khi chỉnh sửa."},
                    status=status.HTTP_409_CONFLICT,
                )
            if requested_stage == "COMPLETED":
                return Response(
                    {"detail": "Không thể chuyển sang COMPLETED qua PATCH; vui lòng dùng API kết thúc đợt (/close/)."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            old_stage_num = DB_STAGE_TO_NUMBER.get(batch.current_stage, 1)
            new_stage_num = DB_STAGE_TO_NUMBER.get(requested_stage, old_stage_num) if requested_stage else old_stage_num

            if requested_stage and new_stage_num > old_stage_num:
                enforce_batch_stage_deadlines(
                    batch,
                    actor_user=request.user,
                    max_stage=new_stage_num - 1,
                )

            if requested_stage and new_stage_num >= 4 and old_stage_num < 4:
                active_projects = list(
                    GraduationProject.objects.filter(batch=batch, student__isnull=False)
                    .exclude(status__in=["DEFERRED", "DISQUALIFIED", "PASSED", "FAILED"])
                    .select_related("student")
                )
                if not active_projects:
                    transaction.set_rollback(True)
                    return Response(
                        {"detail": "Đợt chưa có đồ án nào để chuyển sang GĐ4 (Xét điều kiện)."},
                        status=status.HTTP_409_CONFLICT,
                    )
                missing = [p for p in active_projects if p.topic_review_status != "APPROVED"]
                if missing:
                    sample = ", ".join(p.student.registration_no for p in missing[:10] if p.student_id)
                    suffix = f" ({sample})" if sample else ""
                    transaction.set_rollback(True)
                    return Response(
                        {
                            "detail": f"Chưa thể mở GĐ4: còn {len(missing)} đồ án chưa được Khoa phê duyệt đề tài{suffix}.",
                            "missing_approved_topics": len(missing),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

            if requested_stage and new_stage_num >= 5 and old_stage_num < 5:
                if getattr(batch, "supplementary_open", False):
                    transaction.set_rollback(True)
                    return Response(
                        {"detail": "Đợt đồ án đang mở đăng ký bổ sung. Vui lòng chốt đăng ký bổ sung trước khi chuyển sang GĐ5."},
                        status=status.HTTP_409_CONFLICT,
                    )
                active_projects = list(
                    GraduationProject.objects.filter(batch=batch, student__isnull=False)
                    .exclude(status__in=["DEFERRED", "DISQUALIFIED", "PASSED", "FAILED"])
                    .select_related("student")
                )
                approved_project_ids = set(
                    SubmissionVersion.objects.filter(
                        project__batch=batch,
                        project__student__isnull=False,
                        kind="REPORT",
                        supervisor_review_status="APPROVED",
                    ).values_list("project_id", flat=True)
                )
                missing = [project for project in active_projects if project.id not in approved_project_ids]
                if not active_projects:
                    transaction.set_rollback(True)
                    return Response(
                        {"detail": "Đợt chưa có đồ án để chuyển sang GĐ5."},
                        status=status.HTTP_409_CONFLICT,
                    )
                if missing:
                    sample = ", ".join(
                        project.student.registration_no for project in missing[:10] if project.student_id
                    )
                    suffix = f" ({sample})" if sample else ""
                    transaction.set_rollback(True)
                    return Response(
                        {
                            "detail": (
                                f"Chưa thể mở GĐ5: còn {len(missing)} đồ án chưa có bản nháp được GVHD duyệt"
                                f"{suffix}."
                            ),
                            "missing_approved_drafts": len(missing),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

            response = super().update(request, *args, **kwargs)
            try:
                batch_obj = AcademicBatch.objects.get(pk=batch.pk)
                AuditLog.objects.create(
                    user=request.user,
                    action_type="group_status_change",
                    description=f"Khoa cập nhật thông tin Đợt đồ án {batch_obj.batch_code}.",
                )
            except Exception:
                pass
            transaction.on_commit(lambda: (cache.delete(BATCHES_CACHE_KEY), invalidate_user_summary_cache()))
        return response

    def destroy(self, request, *args, **kwargs):
        batch = self.get_object()
        force = str(request.query_params.get("force", "")).lower() in ("1", "true", "yes")
        student_cnt = batch.students.count()
        project_cnt = batch.graduation_projects.count()
        if (student_cnt > 0 or project_cnt > 0) and not force:
            return Response(
                {
                    "detail": (
                        f"Đợt {batch.batch_code} đang có {student_cnt} sinh viên và {project_cnt} đồ án. "
                        "Chỉ cho phép xóa đợt trống hoặc sử dụng xác nhận xóa cưỡng bức."
                    ),
                    "error": "batch_not_empty",
                },
                status=status.HTTP_409_CONFLICT,
            )
        b_code = batch.batch_code
        response = super().destroy(request, *args, **kwargs)
        try:
            AuditLog.objects.create(
                user=request.user,
                action_type="group_status_change",
                description=f"Khoa đã xóa Đợt đồ án {b_code}.",
            )
        except Exception:
            pass
        cache.delete(BATCHES_CACHE_KEY)
        invalidate_user_summary_cache()
        return response


class CourseClassDetailAPIView(RetrieveDestroyAPIView):
    """
    Cho phép xem chi tiết hoặc xóa lớp học phần (chỉ khi lớp có 0 sinh viên).
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = CourseClassSerializer
    queryset = CourseClass.objects.all()

    def perform_destroy(self, instance):
        if instance.students.exists():
            from rest_framework.exceptions import ValidationError
            raise ValidationError("Không thể xóa lớp học phần đang có sinh viên.")
        super().perform_destroy(instance)
        cache.delete(BATCHES_CACHE_KEY)
        invalidate_user_summary_cache()


class OpenBatchAPIView(APIView):
    """Khoa mở đợt (OPEN) cho sinh viên bắt đầu đăng ký nguyện vọng (GĐ1 -> GĐ2)."""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk):
        batch = get_object_or_404(AcademicBatch, pk=pk)

        if batch.is_closed or batch.current_stage == "COMPLETED":
            return Response(
                {"detail": "Đợt đã kết thúc. Hãy mở lại từ kho lưu trữ trước khi tiếp tục."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student_count = batch.students.count()
        if student_count == 0:
            return Response(
                {"detail": "Không thể mở đợt khi chưa có sinh viên. Hãy thêm thủ công hoặc import sinh viên vào đợt trước."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        supervisor_count = batch.supervisor_quotas.count()
        if supervisor_count == 0:
            return Response(
                {"detail": "Không thể mở đợt khi chưa chọn giảng viên tham gia. Hãy chọn ít nhất một giảng viên cho đợt trước."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch.is_active = True
        batch.is_closed = False
        if batch.current_stage == "PHASE_1_SETUP":
            batch.current_stage = "PHASE_2_ALLOCATING"
        batch.save(update_fields=["is_active", "is_closed", "current_stage"])

        from .services.batch_progress import ensure_stage_milestone_exists
        ensure_stage_milestone_exists(batch, 2)

        try:
            cache.delete(BATCHES_CACHE_KEY)
            invalidate_user_summary_cache()
            cache.delete(SECURITY_METRICS_CACHE_KEY)
        except Exception:
            pass

        AuditLog.objects.create(
            user=request.user,
            action_type="group_status_change",
            description=f"Khoa đã mở đợt đồ án {batch.batch_code} cho sinh viên đăng ký nguyện vọng.",
        )

        from .services.batch_progress import compute_batch_progress

        return Response(
            {
                "message": f"Đợt {batch.batch_code} đã được MỞ. Sinh viên có thể đăng ký nguyện vọng.",
                "batch_id": batch.id,
                "is_active": True,
                "is_closed": False,
                "current_stage": batch.current_stage,
                "progress": compute_batch_progress(batch),
            },
            status=status.HTTP_200_OK,
        )


class BatchProgressAPIView(APIView):
    """Tiến trình 6 giai đoạn của một đợt đồ án (dùng cho thanh tiến trình trên đầu trang)."""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request, pk=None):
        from .services.batch_progress import compute_batch_progress

        if pk:
            batch = get_object_or_404(AcademicBatch, pk=pk)
            return Response(compute_batch_progress(batch), status=status.HTTP_200_OK)

        batch_id = request.query_params.get("batch_id")
        if batch_id:
            batch = get_object_or_404(AcademicBatch, pk=batch_id)
            return Response(compute_batch_progress(batch), status=status.HTTP_200_OK)

        batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.order_by("-id").first()
        if not batch:
            return Response(
                {
                    "is_open": False,
                    "current_stage_number": 1,
                    "overall_percent": 0,
                    "stages": [],
                    "next_actions": ["Chưa có đợt đồ án nào. Hãy tạo đợt mới ở GĐ1."],
                },
                status=status.HTTP_200_OK,
            )
        return Response(compute_batch_progress(batch), status=status.HTTP_200_OK)


class ExcelStudentImportAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        try:
            file_obj = (
                request.FILES.get("file")
                or request.FILES.get("excel")
                or request.FILES.get("excel_file")
                or request.FILES.get("student_file")
                or (next(iter(request.FILES.values())) if request.FILES else None)
            )
            batch_id = request.data.get("batch_id")

            if not file_obj:
                return Response({"success": False, "detail": "Vui lòng chọn file Excel để import."}, status=status.HTTP_400_BAD_REQUEST)
            if not batch_id:
                active_batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.order_by("-id").first()
                if not active_batch:
                    active_batch = AcademicBatch.objects.create(
                        batch_code=f"K{timezone.now().year}",
                        batch_name=f"Đợt Đồ Án {timezone.now().year}",
                        is_active=True
                    )
                    from .services.batch_progress import seed_default_milestones_for_batch
                    seed_default_milestones_for_batch(active_batch, replace=False)
                batch_id = active_batch.id
            else:
                try:
                    batch_id = int(batch_id)
                except (ValueError, TypeError):
                    pass

            res = ExcelImportService.import_students_from_excel(
                file_obj,
                batch_id,
                password_strategy=request.data.get("password_strategy", "FIXED"),
                custom_fixed_password=request.data.get("custom_fixed_password", "Password@123"),
            )

            try:
                AuditLog.objects.create(
                    user=request.user if getattr(request.user, "is_authenticated", False) else None,
                    action_type="admin_user_update",
                    description=f"Imported Excel students for Batch #{batch_id}: Total={res.get('total')}, Created={res.get('created')}"
                )
            except Exception as log_ex:
                logger.warning(f"Failed to create audit log for Excel import: {log_ex}")

            try:
                invalidate_user_summary_cache()
                cache.delete(BATCHES_CACHE_KEY)
                cache.delete(SECURITY_METRICS_CACHE_KEY)
            except Exception as cache_ex:
                logger.warning(f"Cache deletion error after Excel import: {cache_ex}")

            http_status = status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST
            return Response(res, status=http_status)

        except Exception as ex:
            logger.exception("Critical error during Excel student import")
            return Response(
                {
                    "success": False,
                    "detail": f"Lỗi hệ thống khi xử lý file Excel: {str(ex)}",
                    "error": str(ex),
                    "total": 0,
                    "created": 0,
                    "updated": 0,
                    "skipped": 0,
                    "errors": [str(ex)]
                },
                status=status.HTTP_400_BAD_REQUEST
            )


class ExcelStudentExportAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request, pk=None, batch_id=None):
        # batch_id có thể đến từ query string (/admin/students/export-excel/?batch_id=)
        # hoặc từ URL path (/admin/batches/<int:batch_id>/export-students/)
        resolved_batch_id = batch_id or pk or request.query_params.get("batch_id")
        if resolved_batch_id:
            try:
                batch = AcademicBatch.objects.get(id=resolved_batch_id)
            except AcademicBatch.DoesNotExist:
                batch = AcademicBatch.get_active_batch()
        else:
            batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.order_by("-id").first()

        if not batch:
            return Response({"detail": "Chưa có đợt đồ án nào để xuất danh sách sinh viên."}, status=status.HTTP_404_NOT_FOUND)

        buffer = ExcelImportService.export_students_import_format(batch.id)
        filename = f"Danh_Sach_Sinh_Vien_Dot_{batch.batch_code}.xlsx"

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


# ==============================================================================
# SUPERVISOR QUOTA & ALLOCATION VIEWS
# ==============================================================================

class SupervisorQuotaListUpdateAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        quotas = SupervisorQuota.objects.all().select_related("supervisor__user")
        if batch_id:
            quotas = quotas.filter(batch_id=batch_id)
        serializer = SupervisorQuotaSerializer(quotas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        batch_id = request.data.get("batch_id")
        supervisor_ids = request.data.get("supervisor_ids")
        if not batch_id or not isinstance(supervisor_ids, list):
            return Response(
                {"detail": "batch_id và supervisor_ids (danh sách) là bắt buộc."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch = get_object_or_404(AcademicBatch, pk=batch_id)
        requested_ids = {int(value) for value in supervisor_ids}
        supervisors = list(
            Supervisor.objects.filter(id__in=requested_ids, user__is_active=True).select_related("user")
        )
        found_ids = {supervisor.id for supervisor in supervisors}
        missing_ids = sorted(requested_ids - found_ids)
        if missing_ids:
            return Response(
                {"detail": f"Giảng viên không tồn tại hoặc đã bị khóa: {missing_ids}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing = SupervisorQuota.objects.filter(batch=batch)
        removable = existing.exclude(supervisor_id__in=requested_ids)
        if removable.filter(current_assigned__gt=0).exists():
            return Response(
                {"detail": "Không thể bỏ giảng viên đã được phân công sinh viên trong đợt."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        removable.delete()

        for supervisor in supervisors:
            multiplier = supervisor.academic_rank_multiplier or 1.0
            base_quota = 5
            max_quota = int(round(base_quota * multiplier))
            SupervisorQuota.objects.get_or_create(
                supervisor=supervisor,
                batch=batch,
                defaults={
                    "department": supervisor.department_name or "",
                    "base_quota": base_quota,
                    "rank_multiplier": multiplier,
                    "max_total_quota": max_quota,
                    "general_cntt_quota": max_quota,
                    "viet_anh_quota": 2 if supervisor.is_eligible_for_engineer() else 0,
                    "current_assigned": 0,
                },
            )

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Selected {len(supervisors)} supervisors for batch {batch.batch_code}.",
        )
        quotas = SupervisorQuota.objects.filter(batch=batch).select_related("supervisor__user")
        return Response(SupervisorQuotaSerializer(quotas, many=True).data, status=status.HTTP_200_OK)

    def put(self, request):
        quotas_data = request.data
        if not isinstance(quotas_data, list):
            return Response({"detail": "Dữ liệu phải là danh sách quota cập nhật."}, status=status.HTTP_400_BAD_REQUEST)

        updated_count = 0
        for item in quotas_data:
            quota_id = item.get("id")
            if quota_id:
                q = SupervisorQuota.objects.filter(id=quota_id).first()
                if q:
                    q.viet_anh_quota = item.get("viet_anh_quota", q.viet_anh_quota)
                    q.general_cntt_quota = item.get("general_cntt_quota", q.general_cntt_quota)
                    q.max_total_quota = item.get("max_total_quota", q.max_total_quota)
                    q.save()
                    updated_count += 1

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Updated quotas for {updated_count} supervisors."
        )

        return Response({"message": f"Cập nhật thành công {updated_count} giảng viên."}, status=status.HTTP_200_OK)


class AutoSupervisorAllocationAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required.", "error": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        res = MinCostMaxFlowAllocationEngine.allocate_supervisors_for_batch(batch_id)

        AuditLog.objects.create(
            user=request.user,
            action_type="supervisor_request_update",
            description=f"Ran MCMF auto-allocation for Batch #{batch_id}: Matched={res.get('matched_count')}, Unassigned={res.get('unassigned_count')}"
        )

        if not res.get("success") and "detail" not in res:
            error_msg = res.get("error")
            if error_msg is not None:
                res["detail"] = error_msg

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class ManualSupervisorAllocationAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request):
        student_id = request.data.get("student_id")
        supervisor_id = request.data.get("supervisor_id")
        batch_id = request.data.get("batch_id")

        if not student_id or not supervisor_id:
            return Response({"detail": "student_id and supervisor_id are required."}, status=status.HTTP_400_BAD_REQUEST)

        student = get_object_or_404(Student, id=student_id)
        supervisor = get_object_or_404(Supervisor, id=supervisor_id)
        batch = AcademicBatch.objects.filter(id=batch_id).first() or student.academic_batch

        if not batch:
            return Response({"detail": "Sinh viên chưa thuộc đợt đào tạo nào."}, status=status.HTTP_400_BAD_REQUEST)
        if batch.is_closed or batch.current_stage == "COMPLETED":
            return Response({"detail": f"Đợt đồ án {batch.batch_code} đã đóng, không thể điều chỉnh phân công GVHD."}, status=status.HTTP_409_CONFLICT)

        # Validate ENGINEER doctoral requirement
        is_engineer = (student.education_program == "ENGINEER") or (batch.program_type == "ENGINEER")
        if is_engineer and not supervisor.is_eligible_for_engineer():
            return Response(
                {
                    "detail": "Sinh viên hệ Kỹ sư bắt buộc phải được hướng dẫn bởi Giảng viên có học vị Tiến sĩ (TS) trở lên.",
                    "error": "Sinh viên hệ Kỹ sư bắt buộc phải được hướng dẫn bởi Giảng viên có học vị Tiến sĩ (TS) trở lên.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_proj = GraduationProject.objects.filter(student=student).first()
        old_supervisor = existing_proj.supervisor if existing_proj else None
        old_batch = existing_proj.batch if existing_proj else None
        is_same_supervisor = (
            old_supervisor is not None
            and old_supervisor.id == supervisor.id
            and old_batch is not None
            and old_batch.id == batch.id
        )

        # Validate target supervisor quota (unless reassigning same supervisor; chỉ tính SV thực, loại trừ DISQUALIFIED/DEFERRED)
        quota = SupervisorQuota.objects.filter(supervisor=supervisor, batch=batch).first()
        if quota and not is_same_supervisor:
            actual_assigned = (
                GraduationProject.objects.filter(
                    batch=batch, supervisor=supervisor, student__isnull=False
                )
                .exclude(status__in=["DISQUALIFIED", "DEFERRED"])
                .count()
            )
            max_q = quota.max_total_quota or 0
            if actual_assigned >= max_q:
                sup_name = supervisor.user.get_full_name() or supervisor.user.username
                return Response(
                    {
                        "detail": f"Giảng viên {sup_name} đã đạt định mức tối đa ({actual_assigned}/{max_q} sinh viên).",
                        "error": f"Giảng viên {sup_name} đã đạt định mức tối đa ({actual_assigned}/{max_q} sinh viên).",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Preserve project status if already beyond ALLOCATED
        preserved_statuses = {
            "TOPIC_APPROVED",
            "OUTLINE_APPROVED",
            "IN_PROGRESS",
            "DEFENSE_READY",
            "WAITING",
            "DEFENDING",
            "DEFENDED",
            "DEFENSE_COMPLETED",
            "PASSED",
            "FAILED",
            "DEFERRED",
            "DISQUALIFIED",
            "COMPLETED",
        }
        next_status = (
            existing_proj.status
            if (existing_proj and existing_proj.status in preserved_statuses)
            else "ALLOCATED"
        )

        with transaction.atomic():
            proj, created = GraduationProject.objects.update_or_create(
                student=student,
                defaults={
                    "supervisor": supervisor,
                    "batch": batch,
                    "topic_title_vi": existing_proj.topic_title_vi if existing_proj else "",
                    "status": next_status,
                }
            )

            # Update quota count for new supervisor
            if quota:
                quota.current_assigned = (
                    GraduationProject.objects.filter(
                        batch=batch, supervisor=supervisor, student__isnull=False
                    )
                    .exclude(status__in=["DISQUALIFIED", "DEFERRED"])
                    .count()
                )
                quota.save(update_fields=["current_assigned"])

            # Decrement / refresh quota count for previous supervisor when changing supervisor
            if old_supervisor and (old_supervisor.id != supervisor.id or (old_batch and old_batch.id != batch.id)):
                prev_batch = old_batch or batch
                old_quota = SupervisorQuota.objects.filter(supervisor=old_supervisor, batch=prev_batch).first()
                if old_quota:
                    old_quota.current_assigned = (
                        GraduationProject.objects.filter(
                            batch=prev_batch, supervisor=old_supervisor, student__isnull=False
                        )
                        .exclude(status__in=["DISQUALIFIED", "DEFERRED"])
                        .count()
                    )
                    old_quota.save(update_fields=["current_assigned"])

        AuditLog.objects.create(
            user=request.user,
            action_type="supervisor_request_update",
            description=f"Manual assign student {student.registration_no} to supervisor {supervisor.user.get_full_name()}."
        )

        return Response({
            "message": "Phân công thủ công thành công.",
            "project": GraduationProjectAdminSerializer(proj).data
        }, status=status.HTTP_200_OK)


# ==============================================================================
# DEFENSE COUNCIL & REVIEWER VIEWS
# ==============================================================================

class DefenseCouncilListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        councils = DefenseCouncil.objects.all().prefetch_related("members__user", "members__supervisor")
        if batch_id:
            councils = councils.filter(batch_id=batch_id)
        serializer = DefenseCouncilSerializer(councils, many=True)
        from .paginators import paginate_data_or_list
        res_payload = paginate_data_or_list(
            data_list=serializer.data,
            request=request,
            data_key="results"
        )
        return Response(res_payload, status=status.HTTP_200_OK)

    def post(self, request):
        data = request.data
        batch_id = data.get("batch_id")
        council_number = data.get("council_number", 1)
        council_name = data.get("council_name", f"Hội đồng {council_number}")
        defense_room = data.get("defense_room", "")
        session_date = data.get("session_date")
        session_time = data.get("session_time", "MORNING")
        members_data = data.get("members", [])

        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        # Validate UTC 1CT-2TK-2UV composition if members are provided on manual creation
        if members_data:
            valid_members = [m for m in members_data if m.get("user_id")]
            user_ids = [m.get("user_id") for m in valid_members]
            if len(set(user_ids)) != len(user_ids):
                return Response(
                    {
                        "detail": "Danh sách thành viên Hội đồng có giảng viên bị trùng lặp.",
                        "error": "Danh sách thành viên Hội đồng có giảng viên bị trùng lặp.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            chair_cnt = sum(1 for m in valid_members if m.get("role") == "CHAIR")
            sec_cnt = sum(1 for m in valid_members if m.get("role") == "SECRETARY")
            member_cnt = sum(1 for m in valid_members if m.get("role", "MEMBER") in ("MEMBER", "EXTERNAL_MEMBER"))
            if not (chair_cnt == 1 and sec_cnt == 2 and member_cnt == 2 and len(valid_members) == 5):
                err_msg = (
                    "Cơ cấu Hội đồng không đúng chuẩn UTC (1 Chủ tịch - 2 Thư ký - 2 Ủy viên, tổng 5 thành viên). "
                    f"Hiện có: {chair_cnt} Chủ tịch, {sec_cnt} Thư ký, {member_cnt} Ủy viên (tổng {len(valid_members)})."
                )
                return Response({"detail": err_msg, "error": err_msg}, status=status.HTTP_400_BAD_REQUEST)

        batch = get_object_or_404(AcademicBatch, id=batch_id)
        council = DefenseCouncil.objects.create(
            batch=batch,
            council_number=council_number,
            council_name=council_name,
            defense_room=defense_room,
            session_date=session_date if session_date else None,
            session_time=session_time
        )

        for m in members_data:
            user_id = m.get("user_id")
            role = m.get("role", "MEMBER")
            ext = m.get("external_institution", "")
            if user_id:
                user = CustomUser.objects.filter(id=user_id).first()
                if user:
                    sup = getattr(user, "admin_supervisor_profile", None) or getattr(user, "supervisor_profile", None)
                    CouncilMember.objects.create(
                        council=council,
                        user=user,
                        supervisor=sup,
                        role=role,
                        external_institution=ext
                    )

        return Response(DefenseCouncilSerializer(council).data, status=status.HTTP_201_CREATED)


class DefenseCouncilDetailAPIView(APIView):
    """Cập nhật thành viên / thông tin Hội đồng hoặc xóa Hội đồng chưa chốt điểm (Điều chỉnh thủ công GĐ6)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        council = get_object_or_404(DefenseCouncil, pk=pk)
        if council.is_finalized:
            msg = f"{council.council_name} đã chốt điểm nên không thể chỉnh sửa."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

        data = request.data
        members_data = data.get("members")

        if members_data is not None:
            valid_members = [m for m in members_data if m.get("user_id")]
            user_ids = [int(m.get("user_id")) for m in valid_members]
            if len(set(user_ids)) != len(user_ids):
                msg = "Danh sách thành viên Hội đồng có giảng viên bị trùng lặp."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

            chair_cnt = sum(1 for m in valid_members if m.get("role") == "CHAIR")
            sec_cnt = sum(1 for m in valid_members if m.get("role") == "SECRETARY")
            member_cnt = sum(1 for m in valid_members if m.get("role", "MEMBER") in ("MEMBER", "EXTERNAL_MEMBER"))
            if not (chair_cnt == 1 and sec_cnt == 2 and member_cnt == 2 and len(valid_members) == 5):
                err_msg = (
                    "Cơ cấu Hội đồng không đúng chuẩn UTC (1 Chủ tịch - 2 Thư ký - 2 Ủy viên, tổng 5 thành viên). "
                    f"Hiện có: {chair_cnt} Chủ tịch, {sec_cnt} Thư ký, {member_cnt} Ủy viên (tổng {len(valid_members)})."
                )
                return Response({"detail": err_msg, "error": err_msg}, status=status.HTTP_400_BAD_REQUEST)

            # Kiểm tra xung đột GVHD với các sinh viên đang thuộc Hội đồng này
            assigned_sup_user_ids = set(
                council.projects.filter(supervisor__isnull=False)
                .values_list("supervisor__user_id", flat=True)
            )
            conflict_user_ids = set(user_ids) & assigned_sup_user_ids
            if conflict_user_ids:
                conflict_user = CustomUser.objects.filter(id__in=conflict_user_ids).first()
                cname = conflict_user.get_full_name() if conflict_user else "Giảng viên"
                err_msg = (
                    f"Xung đột lợi ích (COI): {cname} đang là Giảng viên hướng dẫn của sinh viên thuộc {council.council_name}. "
                    "Vui lòng chuyển sinh viên sang Hội đồng khác trước khi thêm giảng viên này vào Hội đồng."
                )
                return Response({"detail": err_msg, "error": err_msg}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            council = DefenseCouncil.objects.select_for_update().select_related("batch").get(pk=council.pk)
            if council.is_finalized:
                msg = f"{council.council_name} đã chốt điểm nên không thể chỉnh sửa."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)
            if council.batch and council.batch.is_closed:
                msg = f"Đợt đồ án {council.batch.batch_code} đã đóng, không thể chỉnh sửa Hội đồng."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)

            if "council_number" in data and data.get("council_number"):
                try:
                    council.council_number = int(data.get("council_number"))
                except (TypeError, ValueError):
                    return Response({"detail": "council_number không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            if "council_name" in data and data.get("council_name"):
                council.council_name = str(data.get("council_name")).strip()
            if "defense_room" in data:
                council.defense_room = str(data.get("defense_room") or "").strip()
            if "session_date" in data:
                council.session_date = data.get("session_date") or None
            if "session_time" in data and data.get("session_time"):
                council.session_time = data.get("session_time")
            council.save()

            if members_data is not None:
                valid_members = [m for m in members_data if m.get("user_id")]
                existing_members = {m.user_id: m for m in council.members.all() if m.user_id}
                try:
                    new_user_ids = {int(m.get("user_id")) for m in valid_members}
                except (TypeError, ValueError):
                    transaction.set_rollback(True)
                    return Response({"detail": "user_id thành viên không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)

                removed_members = [m for uid, m in existing_members.items() if uid not in new_user_ids]
                if removed_members:
                    removed_ids = [m.id for m in removed_members]
                    if (
                        CouncilLiveScore.objects.filter(council=council, member_id__in=removed_ids).exists()
                        or DefenseMinutesSignature.objects.filter(council=council, member_id__in=removed_ids).exists()
                    ):
                        transaction.set_rollback(True)
                        err_msg = "Không thể loại bỏ thành viên đã chấm điểm hoặc ký biên bản trong Hội đồng này."
                        return Response(
                            {"detail": err_msg, "error": err_msg},
                            status=status.HTTP_409_CONFLICT,
                        )
                    CouncilMember.objects.filter(id__in=removed_ids).delete()

                for m in valid_members:
                    uid = int(m.get("user_id"))
                    role = m.get("role", "MEMBER")
                    ext = m.get("external_institution", "")
                    if uid in existing_members:
                        cm = existing_members[uid]
                        if cm.role != role or (cm.external_institution or "") != (ext or ""):
                            cm.role = role
                            cm.external_institution = ext
                            cm.save(update_fields=["role", "external_institution"])
                    else:
                        u = CustomUser.objects.filter(id=uid).first()
                        if u:
                            sup = getattr(u, "admin_supervisor_profile", None) or getattr(u, "supervisor_profile", None)
                            CouncilMember.objects.create(
                                council=council,
                                user=u,
                                supervisor=sup,
                                role=role,
                                external_institution=ext,
                            )

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Khoa đã điều chỉnh thủ công thành viên/thông tin {council.council_name}.",
        )
        return Response(DefenseCouncilSerializer(council).data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        council = get_object_or_404(DefenseCouncil.objects.select_related("batch"), pk=pk)
        if council.is_finalized:
            msg = f"{council.council_name} đã chốt điểm nên không thể xóa."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)
        if council.batch and council.batch.is_closed:
            msg = f"Đợt đồ án {council.batch.batch_code} đã đóng, không thể xóa Hội đồng."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)
        if (
            CouncilLiveScore.objects.filter(council=council).exists()
            or DefenseMinutesSignature.objects.filter(council=council).exists()
            or council.projects.filter(status__in=["DEFENDING", "DEFENDED", "PASSED", "FAILED"]).exists()
        ):
            msg = f"Không thể xóa {council.council_name} vì đã có điểm chấm, chữ ký biên bản hoặc sinh viên đang/đã bảo vệ."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)

        cname = council.council_name
        with transaction.atomic():
            GraduationProject.objects.filter(council=council).update(council=None, reviewer=None)
            DefenseScheduleSlot.objects.filter(council=council).delete()
            council.delete()

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Khoa đã xóa {cname}.",
        )
        return Response({"message": f"Đã xóa {cname}."}, status=status.HTTP_200_OK)


class LockCouncilAllocationAPIView(APIView):
    """
    Khoa chốt phân chia Hội đồng & Giảng viên phản biện (sau khi đã rà soát / điều chỉnh thủ công).
    Khi chốt:
    - Kiểm tra đã thành lập ít nhất 1 Hội đồng chuẩn 1CT-2TK-2UV.
    - Kiểm tra tất cả sinh viên đủ điều kiện bảo vệ đã được gán Hội đồng & GVPB hợp lệ (không trùng GVHD).
    - Tự động chuyển batch.current_stage = 'PHASE_6_DEFENSE' để mở bước Tự động xếp lịch bảo vệ và mở GĐ6 trên cổng GV/SV/HĐ.
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        from .services.batch_progress import DB_STAGE_TO_NUMBER
        from .services.stage_deadline_enforcement import enforce_batch_stage_deadlines

        batch_id = request.data.get("batch_id")
        lock = request.data.get("lock", True)
        if isinstance(lock, str):
            lock = lock.lower() not in ("false", "0", "no")

        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        batch = get_object_or_404(AcademicBatch, id=batch_id)

        if not lock:
            if batch.current_stage == "COMPLETED" or batch.is_closed:
                msg = "Đợt đồ án đã kết thúc nên không thể mở khóa phân chia Hội đồng."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)
            if DB_STAGE_TO_NUMBER.get(batch.current_stage, 1) < 6:
                msg = "Đợt đồ án chưa ở Giai đoạn 6 (chưa chốt phân chia Hội đồng)."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)
            if DefenseCouncil.objects.filter(batch=batch, is_finalized=True).exists():
                msg = "Đã có Hội đồng chốt điểm trong đợt, không thể mở khóa phân chia Hội đồng."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)
            batch.current_stage = "PHASE_5_IN_PROGRESS"
            batch.save(update_fields=["current_stage"])
            return Response(
                {
                    "success": True,
                    "is_council_allocation_locked": False,
                    "current_stage": batch.current_stage,
                    "message": "Đã mở khóa phân chia Hội đồng & Phản biện để tiếp tục điều chỉnh thủ công.",
                },
                status=status.HTTP_200_OK,
            )

        if batch.current_stage == "COMPLETED" or batch.is_closed:
            msg = "Đợt đồ án đã kết thúc nên không thể chốt phân chia Hội đồng."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)

        councils = list(DefenseCouncil.objects.filter(batch=batch).prefetch_related("members"))
        if not councils:
            msg = "Chưa có Hội đồng bảo vệ nào trong đợt này. Vui lòng thành lập Hội đồng trước khi chốt."
            return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

        for c in councils:
            val = c.check_utc_model_validity()
            if not val.get("is_valid"):
                msg = (
                    f"{c.council_name} chưa đạt chuẩn 1 Chủ tịch - 2 Thư ký - 2 Ủy viên "
                    f"(hiện có {val.get('total_count')}/5 thành viên). Vui lòng điều chỉnh trước khi chốt."
                )
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            if not batch.is_closed and batch.current_stage != "COMPLETED":
                enforce_batch_stage_deadlines(batch, actor_user=request.user, max_stage=5)

            eligible_q = (
                Q(is_eligible_for_defense=True)
                | Q(supervisor_defense_confirmed=True)
                | Q(status__in=["DEFENSE_READY", "WAITING", "DEFENDING", "DEFENDED", "PASSED", "FAILED"])
            )
            eligible_projects = list(
                GraduationProject.objects.select_for_update().filter(batch=batch, student__isnull=False)
                .filter(eligible_q)
                .exclude(final_academic_eligibility="INELIGIBLE")
                .exclude(deferral_status="APPROVED")
                .exclude(status__in=["DEFERRED", "DISQUALIFIED"])
                .select_related("student__user", "supervisor__user", "council")
            )
            if not eligible_projects:
                transaction.set_rollback(True)
                msg = "Chưa có sinh viên nào đủ điều kiện bảo vệ được phân vào Hội đồng."
                return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

            unassigned = [
                f"{p.student.user.get_full_name()} ({p.student.registration_no})"
                for p in eligible_projects
                if not p.council_id or not p.reviewer_id
            ]
            if unassigned:
                transaction.set_rollback(True)
                sample = ", ".join(unassigned[:5])
                msg = (
                    f"Còn {len(unassigned)} sinh viên đủ điều kiện bảo vệ chưa được gán đủ Hội đồng hoặc Giảng viên phản biện "
                    f"({sample}). Vui lòng điều chỉnh thủ công hoặc chạy tự động gán trước khi chốt."
                )
                return Response({"detail": msg, "error": msg, "unassigned_students": unassigned}, status=status.HTTP_400_BAD_REQUEST)

            council_sup_map = {
                c.id: (
                    {m.supervisor_id for m in c.members.all() if m.supervisor_id},
                    {m.user_id for m in c.members.all() if m.user_id},
                )
                for c in councils
            }
            for p in eligible_projects:
                reg_no = p.student.registration_no if p.student_id else f"#{p.id}"
                if p.supervisor_id and p.reviewer_id and p.supervisor_id == p.reviewer_id:
                    transaction.set_rollback(True)
                    msg = f"Xung đột lợi ích (COI): Giảng viên phản biện của SV {reg_no} trùng với GVHD."
                    return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)
                c_sups, c_uids = council_sup_map.get(p.council_id, (set(), set()))
                sup_uid = p.supervisor.user_id if p.supervisor_id and p.supervisor else None
                if (p.supervisor_id and p.supervisor_id in c_sups) or (sup_uid and sup_uid in c_uids):
                    transaction.set_rollback(True)
                    msg = f"Xung đột lợi ích (COI): GVHD của SV {reg_no} đang ngồi trong chính Hội đồng {p.council.council_name}."
                    return Response({"detail": msg, "error": msg}, status=status.HTTP_400_BAD_REQUEST)

            if batch.current_stage != "COMPLETED":
                batch.current_stage = "PHASE_6_DEFENSE"
                batch.save(update_fields=["current_stage"])

            for p in eligible_projects:
                updates = []
                if not p.is_eligible_for_defense:
                    p.is_eligible_for_defense = True
                    updates.append("is_eligible_for_defense")
                if p.status not in ("DEFENSE_READY", "WAITING", "DEFENDING", "DEFENDED", "PASSED", "FAILED"):
                    p.status = "DEFENSE_READY"
                    updates.append("status")
                if updates:
                    p.save(update_fields=updates)

        AuditLog.objects.create(
            user=request.user,
            action_type="group_status_change",
            description=f"Khoa đã chốt phân chia Hội đồng & Phản biện cho Đợt #{batch.id} ({len(councils)} HĐ, {len(eligible_projects)} SV).",
        )
        return Response(
            {
                "success": True,
                "is_council_allocation_locked": True,
                "current_stage": batch.current_stage,
                "message": (
                    f"Đã chốt phân chia {len(councils)} Hội đồng & Phản biện cho {len(eligible_projects)} sinh viên! "
                    "Đợt đồ án đã chuyển sang Giai đoạn 6 và mở khóa bước Xếp lịch bảo vệ."
                ),
            },
            status=status.HTTP_200_OK,
        )


class ProjectDefenseEligibilityToggleAPIView(APIView):
    """Khoa xác nhận / thu hồi điều kiện bảo vệ (GĐ6 - DEFENSE_READY) cho từng sinh viên hoặc hàng loạt"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk=None):
        return self._handle(request, pk)

    def patch(self, request, pk=None):
        return self._handle(request, pk)

    def _handle(self, request, pk=None):
        is_eligible = request.data.get("is_eligible_for_defense", True)
        if isinstance(is_eligible, str):
            is_eligible = is_eligible.lower() not in ("false", "0", "no")

        if pk is not None:
            proj = get_object_or_404(GraduationProject, pk=pk)
            projects = [proj]
        else:
            batch_id = request.data.get("batch_id")
            project_ids = request.data.get("project_ids")
            qs = GraduationProject.objects.filter(student__isnull=False).exclude(
                deferral_status="APPROVED"
            ).exclude(status__in=["DEFERRED", "DISQUALIFIED"])
            if project_ids:
                qs = qs.filter(id__in=project_ids)
            elif batch_id:
                qs = qs.filter(batch_id=batch_id)
            else:
                return Response({"detail": "Cần cung cấp project id hoặc batch_id."}, status=status.HTTP_400_BAD_REQUEST)
            projects = list(qs)

        _ACTIVE_STATUSES = {"DEFENDING", "DEFENDED", "PASSED", "FAILED"}
        updated_count = 0
        skipped = []
        with transaction.atomic():
            for p in projects:
                # Skip projects already in an active/completed defense state
                if p.status in _ACTIVE_STATUSES:
                    skipped.append({
                        "id": p.id,
                        "student_name": (p.student.user.get_full_name()
                                         if (p.student and p.student.user) else str(p.id)),
                        "status": p.status,
                    })
                    continue
                if is_eligible:
                    p.is_eligible_for_defense = True
                    p.supervisor_defense_confirmed = True
                    if p.final_academic_eligibility == "PENDING":
                        p.final_academic_eligibility = "ELIGIBLE"
                    if p.status not in ("DEFENSE_READY",):
                        p.status = "DEFENSE_READY"
                    p.save(update_fields=[
                        "is_eligible_for_defense",
                        "supervisor_defense_confirmed",
                        "final_academic_eligibility",
                        "status",
                    ])
                else:
                    if p.council and p.council.is_finalized:
                        continue
                    p.is_eligible_for_defense = False
                    p.supervisor_defense_confirmed = False
                    p.council = None
                    p.reviewer = None
                    if p.status == "DEFENSE_READY":
                        p.status = "IN_PROGRESS" if p.topic_review_status == "APPROVED" else "ALLOCATED"
                    p.save(update_fields=[
                        "is_eligible_for_defense",
                        "supervisor_defense_confirmed",
                        "council",
                        "reviewer",
                        "status",
                    ])
                    DefenseScheduleSlot.objects.filter(project=p).delete()
                updated_count += 1

        return Response(
            {
                "success": True,
                "updated_count": updated_count,
                "skipped_count": len(skipped),
                "skipped": skipped,
                "is_eligible_for_defense": is_eligible,
                "message": (
                    f"Đã xác nhận đủ điều kiện bảo vệ (GĐ6) cho {updated_count} sinh viên."
                    if is_eligible
                    else f"Đã hủy xác nhận điều kiện bảo vệ và gỡ khỏi Hội đồng cho {updated_count} sinh viên."
                ),
            },
            status=status.HTTP_200_OK,
        )


class AutoReviewerAllocationAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        res = ReviewerAndCouncilAllocationEngine.assign_councils_and_reviewers(batch_id)

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Ran No-Conflict Reviewer Allocation for Batch #{batch_id}: Assigned={res.get('assigned_count')}"
        )

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class AutoGenerateCouncilAPIView(APIView):
    """
    ⚡ Sinh Hội đồng tự động (GĐ6 - Bước 40)
    Mỗi hội đồng gồm 5 giảng viên: 1 Chủ tịch, 2 Thư ký, 2 Ủy viên.
    Hệ thống tự loại trừ GVHD của sinh viên khỏi hội đồng chấm đề tài đó
    và tự gán Giảng viên phản biện (GVPB ≠ GVHD).
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id") or request.query_params.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        projects_per_council = request.data.get("projects_per_council", 8)
        try:
            projects_per_council = int(projects_per_council)
        except (TypeError, ValueError):
            projects_per_council = 8

        from .services.council_generator import CouncilGeneratorEngine

        res = CouncilGeneratorEngine.generate_councils_for_batch(
            batch_id=batch_id,
            projects_per_council=projects_per_council,
            defense_room_prefix=request.data.get("defense_room_prefix", "P"),
            session_date=request.data.get("session_date") or None,
            session_time=request.data.get("session_time", "MORNING"),
            user=request.user,
        )

        if res.get("success"):
            resp_status = status.HTTP_200_OK
        elif res.get("conflict"):
            resp_status = status.HTTP_409_CONFLICT
        else:
            resp_status = status.HTTP_400_BAD_REQUEST
        return Response(res, status=resp_status)


class GraduationProjectsAdminListAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        council_id = request.query_params.get("council_id")
        status_filter = request.query_params.get("status")

        projects = GraduationProject.objects.all().select_related(
            "student__user",
            "student__course_class",
            "supervisor__user",
            "reviewer__user",
            "council",
            "topic_category",
            "final_grade_summary",
            "schedule_slot",
            "batch",
        )

        if batch_id:
            projects = projects.filter(batch_id=batch_id)
        if council_id:
            projects = projects.filter(council_id=council_id)
        if status_filter:
            projects = projects.filter(status=status_filter)

        from .utils.vietnamese_sort import sort_by_vietnamese_name
        projects_list = list(projects)
        def get_student_sort_name(p):
            if p.student and p.student.user:
                return p.student.user.get_full_name() or p.student.user.username or ""
            return p.topic_title_vi or ""

        projects_list = sort_by_vietnamese_name(
            projects_list,
            key_extractor=get_student_sort_name
        )

        serializer = GraduationProjectAdminSerializer(projects_list, many=True, context={"request": request})
        data = list(serializer.data)
        # Giai đoạn chuẩn hóa (contract workflow_stages dùng chung với Cổng SV/GV):
        # Admin thấy đúng số giai đoạn mà Sinh viên và GVHD thấy cho cùng đồ án.
        for project_obj, item in zip(projects_list, data):
            workflow = compute_project_progress(project_obj)
            item["workflow"] = workflow
            item["workflow_stage_number"] = workflow["current_stage_number"]

        # Synchronize GĐ2 (Phân công GVHD) with GĐ1 (Đợt & Sinh viên):
        # Include all students enrolled in this batch who do not yet have an active GraduationProject.
        if batch_id and not council_id and not status_filter:
            assigned_student_ids = [p.student_id for p in projects_list if p.student_id]
            unassigned_students = Student.objects.filter(
                academic_batch_id=batch_id
            ).exclude(id__in=assigned_student_ids).select_related(
                "user", "course_class", "academic_batch"
            ).order_by("user__last_name", "user__first_name")

            unassigned_list = list(unassigned_students)
            if unassigned_list:
                st_ids = [st.id for st in unassigned_list]

                prefs = StudentPreference.objects.filter(
                    student_id__in=st_ids
                ).select_related(
                    "topic_direction",
                    "preference_1__user",
                    "preference_2__user",
                    "preference_3__user"
                )
                prefs_map = {p.student_id: p for p in prefs}

                surveys = InternshipInfo.objects.filter(
                    student_id__in=st_ids
                ).only("student_id", "tentative_title")
                surveys_map = {s.student_id: s for s in surveys}

                for st in unassigned_list:
                    pref = prefs_map.get(st.id)
                    survey = surveys_map.get(st.id)

                    c_class = getattr(st.course_class, "class_name", "") if hasattr(st, "course_class") and st.course_class else (st.department or "")
                    su = st.user
                    full_name = (
                        f"{su.last_name} {su.first_name}".strip()
                        if (su.last_name or su.first_name)
                        else (su.get_full_name() or su.username)
                    )

                    p1_name = f"{pref.preference_1.academic_title or ''} {pref.preference_1.user.get_full_name()}".strip() if (pref and pref.preference_1 and pref.preference_1.user) else ""
                    p2_name = f"{pref.preference_2.academic_title or ''} {pref.preference_2.user.get_full_name()}".strip() if (pref and pref.preference_2 and pref.preference_2.user) else ""
                    p3_name = f"{pref.preference_3.academic_title or ''} {pref.preference_3.user.get_full_name()}".strip() if (pref and pref.preference_3 and pref.preference_3.user) else ""

                    topic_title = ""
                    if survey and survey.tentative_title:
                        topic_title = survey.tentative_title

                    unassigned_workflow = compute_project_progress(None, st.academic_batch)
                    unassigned_item: dict[str, Any] = {
                        "id": -st.id,
                        "student": st.id,
                        "student_name": full_name,
                        "student_reg_no": st.registration_no,
                        "student_class": c_class,
                        "education_program": st.education_program or "",
                        "supervisor": None,
                        "supervisor_name": "Chưa phân công",
                        "batch": int(batch_id),
                        "topic_category": pref.topic_direction_id if (pref and pref.topic_direction) else None,
                        "topic_category_name": pref.topic_direction.name if (pref and pref.topic_direction) else "",
                        "topic_title_vi": topic_title,
                        "topic_title_en": "",
                        "status": "UNASSIGNED",
                        "topic_review_status": "DRAFT",
                        "topic_revision_notes": "",
                        "outline_pdf_path": None,
                        "initial_eligibility": "PENDING",
                        "ineligibility_reason": None,
                        "gpa_score": None,
                        "debt_credits": 0,
                        "supervisor_defense_confirmed": False,
                        "final_academic_eligibility": "PENDING",
                        "final_academic_notes": None,
                        "deferral_status": "NONE",
                        "deferral_reason": None,
                        "reviewer": None,
                        "reviewer_name": "",
                        "council": None,
                        "council_name": "",
                        "schedule_slot_info": None,
                        "supervisor_score": None,
                        "reviewer_score": None,
                        "is_eligible_for_defense": False,
                        "final_score_10": None,
                        "final_score_4": None,
                        "final_letter_grade": None,
                        "is_passed": None,
                        "created_at": None,
                        "updated_at": None,
                        "is_unassigned": True,
                        "preference_1_name": p1_name,
                        "preference_2_name": p2_name,
                        "preference_3_name": p3_name,
                        "workflow": unassigned_workflow,
                        "workflow_stage_number": unassigned_workflow["current_stage_number"],
                    }
                    data.append(unassigned_item)

        from .paginators import paginate_data_or_list
        res_payload = paginate_data_or_list(
            data_list=data,
            request=request,
            data_key="results"
        )
        return Response(res_payload, status=status.HTTP_200_OK)


# ==============================================================================
# DOCUMENT EXPORT API VIEWS (Word .docx & Excel .xlsx)
# ==============================================================================

class ExportToTrinhWordAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        council_id = request.query_params.get("council_id")
        if not council_id:
            return Response({"detail": "council_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            buffer = DocumentGenerationService.generate_to_trinh_docx(council_id)
            response = HttpResponse(
                buffer.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            response["Content-Disposition"] = f'attachment; filename="To_trinh_Hoi_dong_{council_id}.docx"'
            return response
        except Exception as ex:
            return Response({"detail": f"Error generating document: {str(ex)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ExportBienBanExcelAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        council_id = request.query_params.get("council_id")
        if not council_id:
            return Response({"detail": "council_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            buffer = DocumentGenerationService.generate_bien_ban_excel(council_id)
            response = HttpResponse(
                buffer.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            response["Content-Disposition"] = f'attachment; filename="Bien_ban_cham_diem_HD_{council_id}.xlsx"'
            return response
        except Exception as ex:
            return Response({"detail": f"Error generating document: {str(ex)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class HealthCheckAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"status": "ok", "service": "Smart-Fyp-Admin API"}, status=status.HTTP_200_OK)


class FinalizeAndNotifyAllocationAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from .services.email_service import EmailNotificationService
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"error": "Missing batch_id"}, status=status.HTTP_400_BAD_REQUEST)

        result = EmailNotificationService.send_assignment_finalized_emails(batch_id)
        if result.get("success"):
            return Response(result, status=status.HTTP_200_OK)
        else:
            return Response(result, status=status.HTTP_400_BAD_REQUEST)

# ==============================================================================
# OUTLINE MANAGEMENT API VIEWS
# ==============================================================================

class OutlineGroupListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        from app.models import OutlineReviewGroup
        from app.serializers import OutlineReviewGroupSerializer
        qs = OutlineReviewGroup.objects.all().prefetch_related("members__user")
        if batch_id:
            qs = qs.filter(batch_id=batch_id)
        serializer = OutlineReviewGroupSerializer(qs, many=True)
        from .paginators import paginate_data_or_list
        res_payload = paginate_data_or_list(
            data_list=serializer.data,
            request=request,
            data_key="results"
        )
        return Response(res_payload, status=status.HTTP_200_OK)

    def post(self, request):
        data = request.data
        batch_id = data.get("batch_id")
        name = str(data.get("name") or "").strip()
        department = str(data.get("department") or "").strip()
        members = data.get("members", [])

        if not batch_id or not name or not department:
            return Response(
                {"error": "batch_id, name và department là bắt buộc."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from app.models import OutlineReviewGroup, AcademicBatch
        batch = get_object_or_404(AcademicBatch, id=batch_id)
        if batch.is_closed:
            return Response(
                {"detail": f"Đợt đồ án {batch.batch_code} đã đóng, không thể tạo tổ duyệt đề cương."},
                status=status.HTTP_409_CONFLICT,
            )
        group = OutlineReviewGroup.objects.create(batch=batch, name=name, department=department)
        
        if members:
            group.members.set(members)
        
        from app.serializers import OutlineReviewGroupSerializer
        return Response(OutlineReviewGroupSerializer(group).data, status=status.HTTP_201_CREATED)


class OutlineGroupDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def put(self, request, pk):
        from app.models import OutlineReviewGroup
        from app.serializers import OutlineReviewGroupSerializer
        group = get_object_or_404(OutlineReviewGroup, pk=pk)
        data = request.data
        if "name" in data:
            group.name = data["name"]
        if "department" in data:
            group.department = data["department"]
        group.save()
        if "members" in data:
            group.members.set(data["members"])
            
        return Response(OutlineReviewGroupSerializer(group).data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        from app.models import OutlineReviewGroup
        group = get_object_or_404(OutlineReviewGroup, pk=pk)
        group.delete()
        return Response({"success": True}, status=status.HTTP_204_NO_CONTENT)


class OutlineReviewListAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        verdict_filter = request.query_params.get("verdict")
        group_id = request.query_params.get("group_id")
        search = (request.query_params.get("search") or request.query_params.get("q") or "").strip()

        from app.models import OutlineReview, GraduationProject, AcademicBatch
        from app.serializers import OutlineReviewSerializer
        from app.utils.vietnamese_sort import sort_by_vietnamese_name

        if not batch_id:
            first_batch = AcademicBatch.objects.first()
            batch_id = first_batch.id if first_batch else None

        if not batch_id:
            return Response([], status=status.HTTP_200_OK)

        projects = GraduationProject.objects.filter(batch_id=batch_id, student__isnull=False).select_related("student__user")

        # Ensure OutlineReview exists for all student projects (bulk create to avoid N+1 queries)
        existing_pids = set(OutlineReview.objects.filter(project__batch_id=batch_id).values_list("project_id", flat=True))
        missing_projects = [p for p in projects if p.id not in existing_pids]
        if missing_projects:
            OutlineReview.objects.bulk_create([OutlineReview(project=p) for p in missing_projects], ignore_conflicts=True)

        reviews = OutlineReview.objects.filter(
            project__batch_id=batch_id,
            project__student__isnull=False,
        ).select_related(
            "project__student__user",
            "project__student__course_class",
            "project__supervisor__user",
            "review_group",
            "reviewer__user"
        )

        if verdict_filter and verdict_filter != "ALL":
            reviews = reviews.filter(verdict=verdict_filter)

        if group_id:
            if group_id == "unassigned":
                reviews = reviews.filter(review_group__isnull=True)
            else:
                reviews = reviews.filter(review_group_id=group_id)

        if search:
            reviews = reviews.filter(
                Q(project__student__user__first_name__icontains=search) |
                Q(project__student__user__last_name__icontains=search) |
                Q(project__student__registration_no__icontains=search) |
                Q(project__topic_title_vi__icontains=search) |
                Q(project__topic_title_en__icontains=search)
            )

        # Sort by Vietnamese name collation
        reviews_list = list(reviews)
        def get_outline_sort_name(r):
            if r.project and r.project.student and r.project.student.user:
                u = r.project.student.user
                full = f"{u.last_name} {u.first_name}".strip()
                return full or u.get_full_name() or u.username
            return (r.project.topic_title_vi if r.project else "") or ""

        reviews_list = sort_by_vietnamese_name(
            reviews_list,
            key_extractor=get_outline_sort_name
        )

        serializer = OutlineReviewSerializer(reviews_list, many=True)
        from .paginators import paginate_data_or_list
        res_payload = paginate_data_or_list(
            data_list=serializer.data,
            request=request,
            data_key="results"
        )
        return Response(res_payload, status=status.HTTP_200_OK)


class OutlineReviewDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        from app.models import OutlineReview, Supervisor
        from app.serializers import OutlineReviewSerializer
        from django.utils import timezone

        with transaction.atomic():
            review = get_object_or_404(
                OutlineReview.objects.select_for_update().select_related("project__batch"),
                pk=pk,
            )
            project = GraduationProject.objects.select_for_update().select_related("batch").get(pk=review.project_id)
            if project.batch and project.batch.is_closed:
                return Response(
                    {"detail": f"Đợt {project.batch.batch_code} đã đóng, không thể thay đổi xét duyệt đề cương."},
                    status=status.HTTP_409_CONFLICT,
                )
            protected_statuses = (
                "IN_PROGRESS", "DEFENSE_READY", "WAITING",
                "DEFENDING", "DEFENDED", "PASSED", "FAILED", "DEFERRED", "DISQUALIFIED",
            )
            if project.status in protected_statuses:
                return Response(
                    {"detail": f"Đồ án đang ở trạng thái {project.status}, không thể sửa kết quả duyệt đề cương."},
                    status=status.HTTP_409_CONFLICT,
                )

            data = request.data

            if "verdict" in data:
                verdict = str(data["verdict"] or "").strip().upper()
                valid_verdicts = ("PENDING", "APPROVED", "REVISION_REQUIRED", "REJECTED")
                if verdict not in valid_verdicts:
                    return Response(
                        {"detail": f"verdict không hợp lệ. Chỉ chấp nhận: {', '.join(valid_verdicts)}."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if verdict == "APPROVED" and project.student_id and project.topic_review_status not in ("GV_CONFIRMED", "APPROVED"):
                    return Response(
                        {
                            "detail": "GVHD chưa xác nhận đề tài (GV_CONFIRMED), Khoa chưa thể phê duyệt đề cương.",
                            "error": "gv_confirmation_required",
                        },
                        status=status.HTTP_409_CONFLICT,
                    )
                review.verdict = verdict
                review.reviewed_at = timezone.now()
                # Sync project status
                if review.verdict == "APPROVED":
                    project.status = "OUTLINE_APPROVED"
                    project.topic_review_status = "APPROVED"
                elif review.verdict == "REVISION_REQUIRED":
                    project.status = "OUTLINE_REVISION"
                    project.topic_review_status = "REVISION_REQUIRED"
                elif review.verdict == "REJECTED":
                    project.status = "FAILED"
                    project.topic_review_status = "REJECTED"
                elif review.verdict == "PENDING":
                    project.status = "OUTLINE_PENDING"
                    project.topic_review_status = "DRAFT"
                project.save()

            if "comments" in data:
                review.comments = str(data["comments"] or "")

            if "review_group_id" in data:
                review.review_group_id = data["review_group_id"] or None

            if "reviewer_id" in data:
                review.reviewer_id = data["reviewer_id"] or None

            review.save()
        return Response(OutlineReviewSerializer(review, context={"request": request}).data, status=status.HTTP_200_OK)


class OutlineReviewAssignAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        from app.models import OutlineReview, OutlineReviewGroup, GraduationProject
        from django.utils import timezone

        action = request.data.get("action", "assign_group")
        batch_id = request.data.get("batch_id")

        if action == "auto_assign":
            # Distribute unassigned projects across groups in the batch
            groups = list(OutlineReviewGroup.objects.filter(batch_id=batch_id)) if batch_id else list(OutlineReviewGroup.objects.all())
            if not groups:
                return Response({"error": "Cần tạo ít nhất một nhóm xét duyệt đề cương trước khi phân nhóm tự động."}, status=status.HTTP_400_BAD_REQUEST)

            projects = (
                GraduationProject.objects.filter(batch_id=batch_id, student__isnull=False)
                if batch_id
                else GraduationProject.objects.filter(student__isnull=False)
            )
            assigned_count = 0
            for idx, p in enumerate(projects):
                review, _ = OutlineReview.objects.get_or_create(project=p)
                review.review_group = groups[idx % len(groups)]
                review.save()
                assigned_count += 1

            return Response({
                "success": True,
                "assigned_count": assigned_count,
                "message": f"Đã tự động phân bổ {assigned_count} đề cương vào {len(groups)} nhóm thẩm định."
            }, status=status.HTTP_200_OK)

        elif action == "bulk_approve":
            project_ids = request.data.get("project_ids") or []
            if not project_ids and not batch_id:
                return Response(
                    {"detail": "Vui lòng truyền batch_id hoặc danh sách project_ids để duyệt hàng loạt."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            protected_statuses = (
                "IN_PROGRESS", "DEFENSE_READY", "WAITING",
                "DEFENDING", "DEFENDED", "PASSED", "FAILED", "DEFERRED", "DISQUALIFIED",
            )
            query = (
                OutlineReview.objects.select_related("project__batch")
                .filter(
                    project__student__isnull=False,
                    project__batch__is_closed=False,
                    project__topic_review_status="GV_CONFIRMED",
                )
                .exclude(project__status__in=protected_statuses)
            )
            if project_ids:
                query = query.filter(project_id__in=project_ids)
            elif batch_id:
                query = query.filter(project__batch_id=batch_id)

            updated = 0
            now = timezone.now()
            with transaction.atomic():
                for r in query.select_for_update():
                    r.verdict = "APPROVED"
                    r.reviewed_at = now
                    if not r.comments:
                        r.comments = "Khoa phê duyệt đề cương chi tiết đạt yêu cầu."
                    r.save()
                    r.project.status = "OUTLINE_APPROVED"
                    r.project.topic_review_status = "APPROVED"
                    r.project.save()
                    updated += 1

            return Response({
                "success": True,
                "updated_count": updated,
                "message": f"Đã duyệt đạt yêu cầu cho {updated} đề cương."
            }, status=status.HTTP_200_OK)

        else:
            project_ids = request.data.get("project_ids", [])
            group_id = request.data.get("group_id")
            
            if not project_ids or not group_id:
                return Response({"error": "project_ids and group_id are required"}, status=status.HTTP_400_BAD_REQUEST)
                
            group = get_object_or_404(OutlineReviewGroup, id=group_id)
            updated_count = 0
            for pid in project_ids:
                review, created = OutlineReview.objects.get_or_create(project_id=pid)
                review.review_group = group
                review.save()
                updated_count += 1
                
            return Response({"success": True, "updated_count": updated_count}, status=status.HTTP_200_OK)



class DatabaseHealthCheckAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            # Ping the DB without leaking counts to unauthenticated callers (F20).
            CustomUser.objects.exists()
            return Response({"status": "healthy", "database": "connected"}, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({"status": "unhealthy", "database": "error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ==============================================================================
# DEPARTMENT MANAGEMENT (BỘ MÔN CHUYÊN MÔN - GIAI ĐOẠN 1)
# ==============================================================================

class DepartmentListCreateAPIView(ListCreateAPIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = DepartmentSerializer
    queryset = Department.objects.all().prefetch_related(
        "supervisors__user",
        "supervisors__topic_area_links__topic_area"
    ).order_by("code")
    from .paginators import FlexibleAdminPagination
    pagination_class = FlexibleAdminPagination
    opt_in_pagination = True

    def get(self, request, *args, **kwargs):
        from .utils.department_formatter import auto_heal_unaccented_departments
        auto_heal_unaccented_departments()
        return super().get(request, *args, **kwargs)


class DepartmentDetailAPIView(RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = DepartmentSerializer
    queryset = Department.objects.all().prefetch_related(
        "supervisors__user",
        "supervisors__topic_area_links__topic_area"
    )


class TopicAreaListAPIView(ListAPIView):
    """Danh sách chuyên ngành / hướng nghiên cứu (dùng để gán cho Giảng viên)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = ProjectTopicAreaSerializer
    queryset = ProjectTopicArea.objects.filter(is_active=True).order_by("code")
    pagination_class = None


class SupervisorProfileUpdateAPIView(APIView):
    """Cập nhật thông tin học vị, bộ môn, hệ số, hướng nghiên cứu của GV (Bước 7)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        supervisor = get_object_or_404(Supervisor, pk=pk)
        academic_title = request.data.get("academic_title")
        rank_multiplier = request.data.get("academic_rank_multiplier")
        research_interest = request.data.get("research_interest")
        topic_area_ids = request.data.get("topic_area_ids")

        if academic_title is not None:
            supervisor.academic_title = academic_title
        if "phone_number" in request.data:
            supervisor.phone_number = str(request.data.get("phone_number") or "").strip()
        if "department_id" in request.data:
            department_id = request.data.get("department_id")
            if department_id in (None, "", 0, "0"):
                supervisor.department_obj = None
            else:
                supervisor.department_obj = Department.objects.filter(id=department_id).first()
                if supervisor.department_obj:
                    from .utils.department_formatter import normalize_department_name
                    supervisor.department_name = normalize_department_name(
                        supervisor.department_obj.name, supervisor.department_obj.code
                    )
        if rank_multiplier is not None:
            try:
                supervisor.academic_rank_multiplier = float(rank_multiplier)
            except (TypeError, ValueError):
                pass
        if research_interest is not None:
            supervisor.research_interest = research_interest

        supervisor.save()

        # Gán / cập nhật chuyên ngành (hướng nghiên cứu) của giảng viên
        if topic_area_ids is not None:
            if isinstance(topic_area_ids, str):
                topic_area_ids = [x for x in topic_area_ids.split(",") if x.strip()]
            valid_ids = [int(x) for x in topic_area_ids if str(x).strip().isdigit()]
            valid_topics = list(ProjectTopicArea.objects.filter(id__in=valid_ids))
            supervisor.topic_area_links.exclude(topic_area__in=valid_topics).delete()
            for topic in valid_topics:
                SupervisorTopicArea.objects.get_or_create(
                    supervisor=supervisor,
                    topic_area=topic,
                )
            if "research_interest" not in request.data and not (supervisor.research_interest or "").strip():
                supervisor.research_interest = ", ".join(t.name for t in valid_topics)
                supervisor.save(update_fields=["research_interest"])

            # Xóa cache danh sách giảng viên phía client (bảng lọc theo chuyên ngành)
            try:
                from django.core.cache import cache
                cache.delete("utc_active_supervisors_brief_data")
                cache.delete("utc_active_topic_areas_data")
            except Exception:
                pass

        # Tự động cập nhật hệ số sang SupervisorQuota trong các đợt hiện có
        for q in supervisor.quotas.all():
            q.rank_multiplier = supervisor.academic_rank_multiplier
            q.calculate_capacity()
            q.save()

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Cập nhật hồ sơ học vị/bộ môn của GV {supervisor.user.get_full_name()} (Hệ số={supervisor.academic_rank_multiplier})."
        )

        return Response(SupervisorDetailSerializer(supervisor).data, status=status.HTTP_200_OK)


# ==============================================================================
# ALLOCATION WORKFLOW (CHỐT PHÂN CÔNG & CÔNG BỐ - GIAI ĐOẠN 2 & 3)
# ==============================================================================

class FinalizeAllocationAPIView(APIView):
    """Khoa chốt phân công đề tài (Bước 17)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        res = MinCostMaxFlowAllocationEngine.finalize_allocation(batch_id, user=request.user)
        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class PublishAllocationAPIView(APIView):
    """Công bố và gửi email kết quả phân công (Bước 18 & 19)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        res = MinCostMaxFlowAllocationEngine.publish_and_notify_allocation(batch_id, user=request.user)
        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# TOPIC APPROVAL & OUTLINE DOWNLOAD (DUYỆT ĐỀ TÀI - GIAI ĐOẠN 3)
# ==============================================================================

class TopicApprovalAPIView(APIView):
    """Khoa/Ban duyệt đề tài (Bước 22): APPROVE hoặc REQUEST_REVISION"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        from .models import OutlineReview

        with transaction.atomic():
            project = get_object_or_404(
                GraduationProject.objects.select_for_update().select_related("batch", "student"),
                pk=pk,
            )
            if project.batch and project.batch.is_closed:
                return Response(
                    {"detail": f"Đợt đồ án {project.batch.batch_code} đã đóng, không thể thay đổi duyệt đề tài."},
                    status=status.HTTP_409_CONFLICT,
                )
            protected_statuses = (
                "IN_PROGRESS", "DEFENSE_READY", "WAITING",
                "DEFENDING", "DEFENDED", "PASSED", "FAILED", "DEFERRED", "DISQUALIFIED",
            )
            if project.status in protected_statuses:
                return Response(
                    {"detail": f"Đồ án đang ở trạng thái {project.status}, không thể thay đổi kết quả duyệt đề tài."},
                    status=status.HTTP_409_CONFLICT,
                )

            decision = str(request.data.get("decision") or "").strip().upper()  # "APPROVE" hoặc "REQUEST_REVISION"
            notes = str(request.data.get("notes") or "").strip()

            student_label = project.student.registration_no if (project.student and hasattr(project.student, 'registration_no')) else f"Đề tài mở #{project.id}"

            if decision == "APPROVE":
                # Đề tài của sinh viên phải được GVHD duyệt và gửi lên Khoa (GV_CONFIRMED)
                # trước khi Khoa phê duyệt. Đề tài mở (chưa có SV) do GV đề xuất thì bỏ qua.
                if project.student_id and project.topic_review_status != "GV_CONFIRMED":
                    msg = "GVHD chưa duyệt và gửi đề tài này lên Khoa nên Khoa chưa thể phê duyệt."
                    return Response({"detail": msg, "error": msg}, status=status.HTTP_409_CONFLICT)
                project.topic_review_status = "APPROVED"
                project.status = "OUTLINE_APPROVED"
                project.topic_revision_notes = notes or ""
                project.save()

                AuditLog.objects.create(
                    user=request.user,
                    action_type="document_status_change",
                    description=f"Khoa phê duyệt đề tài cho {student_label} ({project.topic_title_vi})."
                )
                return Response({"message": "Phê duyệt đề tài thành công.", "status": "APPROVED"}, status=status.HTTP_200_OK)

            elif decision in ["REQUEST_REVISION", "REJECT"]:
                project.topic_review_status = "REVISION_REQUIRED"
                project.status = "OUTLINE_REVISION"
                project.topic_revision_notes = notes
                project.save()
                OutlineReview.objects.filter(project=project).update(verdict="PENDING")

                action_desc = "từ chối" if decision == "REJECT" else "yêu cầu sửa"
                AuditLog.objects.create(
                    user=request.user,
                    action_type="document_status_change",
                    description=f"Khoa {action_desc} đề tài của {student_label}: {notes}"
                )
                return Response({"message": "Đã gửi phản hồi thẩm định đề tài.", "status": "REVISION_REQUIRED"}, status=status.HTTP_200_OK)

        return Response({"detail": "Quyết định không hợp lệ (APPROVE hoặc REQUEST_REVISION)."}, status=status.HTTP_400_BAD_REQUEST)


class DownloadProjectOutlineAPIView(APIView):
    """Giai đoạn 3 (Bước 23): Tải Phiếu giao đề tài & Đề cương đồ án tốt nghiệp"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request, pk):
        try:
            buffer = DocumentGenerationService.generate_outline_docx(pk)
            project = GraduationProject.objects.get(id=pk)
            response = HttpResponse(
                buffer.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            reg_no = project.student.registration_no if (project.student and hasattr(project.student, 'registration_no')) else f"open_{project.id}"
            filename = f"Phieu_giao_de_tai_{reg_no}.docx"
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            return response
        except Exception as ex:
            return Response({"detail": f"Error generating document: {str(ex)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ==============================================================================
# ELIGIBILITY & FORCE APPROVE (GIAI ĐOẠN 4)
# ==============================================================================

class ExcelEligibilityImportAPIView(APIView):
    """Import điểm / danh sách xét điều kiện làm đồ án (Bước 25 & 26)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file_obj = request.FILES.get("file")
        batch_id = request.data.get("batch_id")

        if not file_obj or not batch_id:
            return Response({"detail": "File Excel và batch_id là bắt buộc."}, status=status.HTTP_400_BAD_REQUEST)

        res = ExcelImportService.import_eligibility_from_excel(file_obj, batch_id)

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Imported eligibility for Batch #{batch_id}: Processed={res.get('total_processed')}, Eligible={res.get('eligible_count')}"
        )

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class EligibilityDecisionAPIView(APIView):
    """Quyết định Force Approve hoặc Loại khỏi đợt (Bước 27)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        return self.handle_decision(request, pk)

    def post(self, request, pk):
        return self.handle_decision(request, pk)

    def handle_decision(self, request, pk):
        student_id_param = request.data.get("student_id")
        try:
            raw_pk = int(pk)
        except (ValueError, TypeError):
            return Response({"detail": "Mã hồ sơ / sinh viên không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)

        is_student_lookup = (
            raw_pk < 0
            or student_id_param is not None
            or "/students/" in (getattr(request, "path", "") or "")
        )

        if is_student_lookup:
            try:
                lookup_sid = abs(int(student_id_param)) if student_id_param is not None else abs(raw_pk)
            except (ValueError, TypeError):
                return Response({"detail": "student_id không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            student = Student.objects.filter(Q(pk=lookup_sid) | Q(user_id=lookup_sid)).first()
            if not student:
                return Response({"detail": "Không tìm thấy sinh viên tương ứng."}, status=status.HTTP_404_NOT_FOUND)
            project = GraduationProject.objects.filter(student=student).first()
            if not project:
                return Response(
                    {
                        "detail": "Sinh viên chưa được phân công Giảng viên hướng dẫn (chưa có hồ sơ đồ án). Vui lòng phân công GVHD trước khi xét điều kiện.",
                        "error": "supervisor_required",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            project = GraduationProject.objects.filter(pk=raw_pk, student__isnull=False).first()
            if not project:
                return Response({"detail": "Không tìm thấy hồ sơ đồ án tương ứng."}, status=status.HTTP_404_NOT_FOUND)

        if project.batch and project.batch.is_closed:
            return Response(
                {"detail": f"Đợt {project.batch.batch_code} đã đóng, không thể thay đổi xét điều kiện."},
                status=status.HTTP_409_CONFLICT,
            )
        decision = (request.data.get("decision") or "FORCE_APPROVE").strip().upper()
        reason = request.data.get("reason", "")

        if decision in ("FORCE_APPROVE", "FORCE_APPROVED", "APPROVE", "APPROVED"):
            project.initial_eligibility = "FORCE_APPROVED"
            project.status = "IN_PROGRESS"
            project.force_approved_by = request.user
            project.force_approved_at = timezone.now()
            project.ineligibility_reason = f"Đặc cách: {reason}" if reason else (project.ineligibility_reason or "Khoa phê duyệt đặc cách theo đơn giải trình")
            project.save()

            st_reg = project.student.registration_no if (project.student and hasattr(project.student, 'registration_no')) else f"#{project.id}"
            AuditLog.objects.create(
                user=request.user,
                action_type="evaluation_update",
                description=f"Khoa Force Approve cho SV {st_reg}: {reason}"
            )
            return Response({"message": "Khoa đã đặc cách cho phép làm đồ án (Force Approve).", "status": "FORCE_APPROVED"}, status=status.HTTP_200_OK)

        elif decision in ("DISQUALIFY", "DISQUALIFIED", "REJECT", "REJECTED"):
            project.initial_eligibility = "DISQUALIFIED"
            project.status = "DISQUALIFIED"
            project.ineligibility_reason = reason or "Không đủ điều kiện làm đồ án tốt nghiệp"
            project.save()

            st_reg = project.student.registration_no if (project.student and hasattr(project.student, 'registration_no')) else f"#{project.id}"
            AuditLog.objects.create(
                user=request.user,
                action_type="evaluation_update",
                description=f"Khoa loại SV {st_reg} khỏi đợt đồ án: {reason}"
            )
            return Response({"message": "Đã loại sinh viên khỏi đợt đồ án.", "status": "DISQUALIFIED"}, status=status.HTTP_200_OK)

        return Response({"detail": "Quyết định không hợp lệ (FORCE_APPROVE hoặc DISQUALIFY)."}, status=status.HTTP_400_BAD_REQUEST)


class SupervisorListAPIView(ListAPIView):
    """Danh sách giảng viên nâng cao đầy đủ học vị, hướng nghiên cứu, quota"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    serializer_class = SupervisorDetailSerializer
    queryset = Supervisor.objects.all().select_related("user", "department_obj").prefetch_related("quotas")
    from .paginators import FlexibleAdminPagination
    pagination_class = FlexibleAdminPagination
    opt_in_pagination = True


# ==============================================================================
# DEFENSE READINESS, DEFERRAL & SCHEDULING (GIAI ĐOẠN 6 & BẢO LƯU)
# ==============================================================================

class ExcelFinalAcademicImportAPIView(APIView):
    """Import kiểm tra điều kiện học vụ cuối (Bước 36 & 37)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file_obj = request.FILES.get("file")
        batch_id = request.data.get("batch_id")

        if not file_obj or not batch_id:
            return Response({"detail": "File Excel và batch_id là bắt buộc."}, status=status.HTTP_400_BAD_REQUEST)

        res = ExcelImportService.import_final_academic_status(file_obj, batch_id)

        AuditLog.objects.create(
            user=request.user,
            action_type="admin_user_update",
            description=f"Imported final academic status for Batch #{batch_id}: Eligible={res.get('eligible_count')}, Ineligible={res.get('ineligible_count')}"
        )

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class DeferralDecisionAPIView(APIView):
    """Xử lý Nhánh Bảo lưu (Bước 43): Khoa duyệt bảo lưu hoặc loại khỏi đợt"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request, pk):
        from .models import ThesisDeferralRequest

        project = get_object_or_404(GraduationProject, pk=pk)
        decision = request.data.get("decision")  # "APPROVE_DEFERRAL" hoặc "REJECT_DEFERRAL"
        reason = (request.data.get("reason") or request.data.get("admin_notes") or "").strip()

        if decision == "APPROVE_DEFERRAL":
            final_reason = reason or project.deferral_reason or "Bảo lưu theo quy định học vụ"
            now = timezone.now()
            with transaction.atomic():
                project.deferral_status = "APPROVED"
                project.status = "DEFERRED"
                project.deferral_reason = final_reason
                project.deferral_decided_at = now
                project.is_eligible_for_defense = False
                project.save()

                ThesisDeferralRequest.objects.filter(
                    project=project, status="PENDING"
                ).update(
                    status="APPROVED",
                    admin_notes=reason or "Đạt điều kiện bảo lưu theo quy định học vụ",
                    reviewed_by=request.user,
                    reviewed_at=now,
                )

            AuditLog.objects.create(
                user=request.user,
                action_type="group_status_change",
                description=f"Khoa phê duyệt đơn bảo lưu đồ án cho SV {project.student.registration_no}."
            )
            return Response({"message": "Khoa đã duyệt bảo lưu thành công.", "status": "DEFERRED"}, status=status.HTTP_200_OK)

        elif decision == "REJECT_DEFERRAL":
            from .models import DefenseScheduleSlot, SupervisorQuota
            final_reason = reason or "Khoa từ chối đơn bảo lưu -> Loại khỏi đợt"
            now = timezone.now()
            with transaction.atomic():
                project.deferral_status = "REJECTED"
                project.status = "DISQUALIFIED"
                project.initial_eligibility = "DISQUALIFIED"
                project.is_eligible_for_defense = False
                project.ineligibility_reason = final_reason
                project.deferral_reason = final_reason
                project.deferral_decided_at = now
                project.council = None
                project.reviewer = None
                project.save()
                DefenseScheduleSlot.objects.filter(project=project).delete()
                if project.supervisor_id and project.batch_id:
                    active_count = (
                        GraduationProject.objects.filter(
                            batch_id=project.batch_id,
                            supervisor_id=project.supervisor_id,
                            student__isnull=False,
                        )
                        .exclude(status__in=["DISQUALIFIED", "DEFERRED"])
                        .count()
                    )
                    SupervisorQuota.objects.filter(
                        supervisor_id=project.supervisor_id,
                        batch_id=project.batch_id,
                    ).update(current_assigned=active_count)

                ThesisDeferralRequest.objects.filter(
                    project=project, status="PENDING"
                ).update(
                    status="REJECTED",
                    admin_notes=final_reason,
                    reviewed_by=request.user,
                    reviewed_at=now,
                )

            AuditLog.objects.create(
                user=request.user,
                action_type="group_status_change",
                description=f"Khoa từ chối đơn bảo lưu của SV {project.student.registration_no} -> Loại khỏi đợt."
            )
            return Response({"message": "Đã từ chối đơn bảo lưu và loại khỏi đợt đồ án.", "status": "DISQUALIFIED"}, status=status.HTTP_200_OK)

        return Response({"detail": "Quyết định không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)


class AutoDefenseScheduleAPIView(APIView):
    """Xếp lịch bảo vệ tự động (Bước 41)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        slot_duration = int(request.data.get("slot_duration", 40))
        morning_start = request.data.get("morning_start", "08:00")
        afternoon_start = request.data.get("afternoon_start", "13:30")
        start_date = request.data.get("start_date") or None

        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        # --- Guard: đợt phải có ít nhất 1 Hội đồng và mỗi Hội đồng phải có ít nhất 1 đề tài ---
        batch_councils = list(DefenseCouncil.objects.filter(batch_id=batch_id, is_finalized=False))
        if not batch_councils:
            return Response(
                {"detail": "Chưa có Hội đồng bảo vệ nào trong đợt. Vui lòng thành lập Hội đồng (phân bổ) trước khi xếp lịch."},
                status=status.HTTP_409_CONFLICT,
            )
        empty_councils = [
            c for c in batch_councils
            if not GraduationProject.objects.filter(council=c).exists()
        ]
        if empty_councils:
            names = ", ".join(c.council_name for c in empty_councils)
            return Response(
                {"detail": f"Một số Hội đồng chưa được phân bổ đề tài: {names}. Vui lòng chạy phân bổ (Bước 40) trước khi xếp lịch."},
                status=status.HTTP_409_CONFLICT,
            )

        res = DefenseSchedulerEngine.schedule_defense_for_batch(
            batch_id=batch_id,
            slot_duration_minutes=slot_duration,
            morning_start_str=morning_start,
            afternoon_start_str=afternoon_start,
            start_date=start_date,
            user=request.user
        )

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class ManualReviewerOverrideAPIView(APIView):
    """Khoa điều chỉnh thủ công Hội đồng & Giảng viên phản biện (Bước 40)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def patch(self, request):
        project_id = request.data.get("project_id")
        council_id = request.data.get("council_id")
        reviewer_id = request.data.get("reviewer_id")

        if not project_id:
            return Response({"detail": "project_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        res = ReviewerAndCouncilAllocationEngine.manual_override_reviewer(
            project_id=project_id,
            council_id=council_id,
            reviewer_id=reviewer_id,
            user=request.user
        )

        return Response(res, status=status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST)


class FinalizeCouncilScoresAPIView(APIView):
    """Hội đồng xác nhận chốt điểm (Bước 43)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk):
        council = get_object_or_404(DefenseCouncil.objects.select_related("batch"), pk=pk)

        with transaction.atomic():
            council = DefenseCouncil.objects.select_for_update().select_related("batch").get(pk=council.pk)
            if council.is_finalized:
                msg = f"{council.council_name} đã được chốt điểm trước đó."
                return Response({"error": msg, "detail": msg}, status=status.HTTP_409_CONFLICT)
            if council.batch and council.batch.is_closed:
                msg = f"Đợt đồ án {council.batch.batch_code} đã đóng, không thể chốt điểm Hội đồng."
                return Response({"error": msg, "detail": msg}, status=status.HTTP_409_CONFLICT)

            non_deferred_projects = list(
                council.projects.select_for_update().exclude(deferral_status="APPROVED")
                .exclude(status__in=("DEFERRED", "DISQUALIFIED"))
                .filter(student__isnull=False)
                .select_related("student__user", "supervisor__user", "reviewer__user", "final_grade_summary")
                .order_by("student__registration_no")
            )
            if not non_deferred_projects:
                msg = f"Không thể chốt điểm {council.council_name} vì hội đồng chưa có sinh viên nào đủ điều kiện chốt điểm."
                return Response(
                    {"error": msg, "detail": msg, "missing_students": []},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            defending_projects = [p for p in non_deferred_projects if p.status == "DEFENDING"]
            if defending_projects:
                names = ", ".join(p.student.registration_no for p in defending_projects if p.student_id)
                msg = f"Không thể chốt điểm {council.council_name} khi vẫn còn sinh viên đang bảo vệ (DEFENDING): {names}."
                return Response(
                    {"error": msg, "detail": msg, "error_code": "project_still_defending"},
                    status=status.HTTP_409_CONFLICT,
                )

            council_members = list(council.members.select_related("supervisor", "user").all())
            chairs = [m for m in council_members if m.role == "CHAIR"]
            if not chairs:
                msg = f"Không thể chốt điểm {council.council_name}: Hội đồng chưa có Chủ tịch (vai trò CHAIR)."
                return Response({"error": msg, "detail": msg}, status=status.HTTP_400_BAD_REQUEST)

            missing_students = []
            project_score_cache = {}

            for proj in non_deferred_projects:
                summary = getattr(proj, "final_grade_summary", None)
                sup_score = proj.supervisor_score if proj.supervisor_score is not None else (
                    summary.supervisor_score if summary else None
                )
                rev_score = proj.reviewer_score if proj.reviewer_score is not None else (
                    summary.reviewer_score if summary else None
                )

                excluded_sup_ids = {
                    sid for sid in (proj.supervisor_id, proj.reviewer_id) if sid is not None
                }
                excluded_user_ids = {
                    uid for uid in (
                        proj.supervisor.user_id if proj.supervisor_id and proj.supervisor else None,
                        proj.reviewer.user_id if proj.reviewer_id and proj.reviewer else None,
                    ) if uid is not None
                }
                eligible_members = [
                    m for m in council_members
                    if (m.supervisor_id is None or m.supervisor_id not in excluded_sup_ids)
                    and (m.user_id is None or m.user_id not in excluded_user_ids)
                ]
                eligible_member_ids = [m.id for m in eligible_members]
                live_scores = list(
                    CouncilLiveScore.objects.filter(
                        project=proj, council=council, member_id__in=eligible_member_ids
                    )
                )
                scored_member_ids = {s.member_id for s in live_scores}

                missing_reasons = []
                if sup_score is None:
                    missing_reasons.append("thiếu điểm GVHD")
                if rev_score is None:
                    missing_reasons.append("thiếu điểm GVPB")

                has_summary_council_avg = (summary is not None and summary.council_avg_score is not None)
                if eligible_members:
                    missing_members = [m for m in eligible_members if m.id not in scored_member_ids]
                    if missing_members and (live_scores or not has_summary_council_avg):
                        scored_cnt = len(eligible_members) - len(missing_members)
                        missing_reasons.append(
                            f"thiếu điểm chấm Hội đồng ({scored_cnt}/{len(eligible_members)} thành viên)"
                        )
                else:
                    if not live_scores and not has_summary_council_avg:
                        missing_reasons.append("thiếu điểm chấm Hội đồng")

                if missing_reasons:
                    std_name = proj.student.user.get_full_name() if (proj.student and proj.student.user) else ""
                    reg_no = proj.student.registration_no if proj.student else ""
                    missing_students.append({
                        "project_id": proj.id,
                        "registration_no": reg_no,
                        "student_name": std_name,
                        "missing": missing_reasons,
                        "reason": ", ".join(missing_reasons),
                    })
                else:
                    if live_scores:
                        council_avg = round(sum(s.total_score for s in live_scores) / len(live_scores), 2)
                    else:
                        council_avg = summary.council_avg_score
                    project_score_cache[proj.id] = (sup_score, rev_score, council_avg)

            if missing_students:
                err_msg = (
                    f"Không thể chốt điểm {council.council_name} vì còn "
                    f"{len(missing_students)} sinh viên chưa hoàn tất nhập điểm."
                )
                return Response(
                    {
                        "error": err_msg,
                        "detail": err_msg,
                        "missing_students": missing_students,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # --- Warning: chair should be TS+ ---
            finalize_warnings = []
            from .services.council_generator import CouncilGeneratorEngine as _CGE
            chair_sup = chairs[0].supervisor
            if chair_sup and _CGE._title_rank(chair_sup) < 3:
                finalize_warnings.append(
                    f"Chủ tịch Hội đồng ({chair_sup.user.get_full_name()} - {chair_sup.academic_title or 'không có học vị'}) "
                    "chưa đạt học vị TS trở lên theo quy định UTC."
                )

            policy = EvaluationPolicy.objects.filter(batch=council.batch).first()
            now_ts = timezone.now()
            notifs_to_create = []

            for proj in non_deferred_projects:
                sup_score, rev_score, council_avg = project_score_cache[proj.id]
                old_summary_snap = {
                    "council_avg": None,
                    "final_score_10": None,
                    "status": proj.status,
                }
                summary, _ = FinalGradeSummary.objects.select_for_update().get_or_create(project=proj)
                old_summary_snap["council_avg"] = summary.council_avg_score
                old_summary_snap["final_score_10"] = summary.final_score_10
                summary.supervisor_score = sup_score
                summary.reviewer_score = rev_score
                summary.council_avg_score = council_avg
                summary.calculate_and_save(policy=policy)
                summary.is_finalized = True
                summary.save(update_fields=["is_finalized"])

                # Promote DEFENDED → PASSED/FAILED based on is_passed
                new_proj_status = proj.status
                if proj.status in ("DEFENSE_READY", "WAITING", "DEFENDED", "PASSED", "FAILED") and summary.final_score_10 is not None:
                    new_proj_status = "PASSED" if summary.is_passed else "FAILED"
                    proj.status = new_proj_status
                    update_fields = ["status"]
                    if not proj.defense_ended_at:
                        proj.defense_ended_at = now_ts
                        update_fields.append("defense_ended_at")
                    proj.save(update_fields=update_fields)
                    if proj.student and proj.student.user_id:
                        res_label = "ĐẠT" if summary.is_passed else "KHÔNG ĐẠT"
                        notifs_to_create.append(
                            Notification(
                                user_id=proj.student.user_id,
                                title=f"Kết quả bảo vệ đồ án: {res_label}",
                                message=(
                                    f"Hội đồng {council.council_name} đã chốt điểm bảo vệ đồ án "
                                    f"'{proj.topic_title_vi}'. Điểm tổng kết: {summary.final_score_10} ({summary.final_letter_grade})."
                                ),
                                notification_type="general",
                                action_url="/student/dashboard?tab=utc_graduation&subtab=grade",
                            )
                        )

                ScoreChangeLog.record(
                    "FINAL_GRADE",
                    project=proj,
                    council=council,
                    changed_by=request.user,
                    old=old_summary_snap,
                    new={
                        "council_avg": council_avg,
                        "final_score_10": summary.final_score_10,
                        "final_letter_grade": summary.final_letter_grade,
                        "is_passed": summary.is_passed,
                        "status": new_proj_status,
                    },
                    reason="Chốt điểm Hội đồng",
                )

            if notifs_to_create:
                Notification.objects.bulk_create(notifs_to_create)

            council.is_finalized = True
            council.locked_at = now_ts
            council.locked_by = request.user
            council.save(update_fields=["is_finalized", "locked_at", "locked_by"])

            AuditLog.objects.create(
                user=request.user,
                action_type="evaluation_update",
                description=f"Hội đồng {council.council_name} đã xác nhận chốt toàn bộ điểm bảo vệ."
            )

        resp = {"message": f"Đã chốt điểm thành công cho {council.council_name}."}
        if finalize_warnings:
            resp["warnings"] = finalize_warnings
        return Response(resp, status=status.HTTP_200_OK)


class CloseBatchAPIView(APIView):
    """Khoa kết thúc đợt đồ án (Bước 46)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk):
        batch = get_object_or_404(AcademicBatch, pk=pk)

        if getattr(batch, "supplementary_open", False):
            msg = "Đợt đồ án đang mở đăng ký bổ sung. Vui lòng chốt phân công bổ sung trước khi kết thúc đợt."
            return Response({"error": msg, "detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        councils = list(DefenseCouncil.objects.filter(batch=batch).order_by("council_number"))
        if not councils:
            msg = "Không thể kết thúc đợt vì chưa có Hội đồng bảo vệ nào được thành lập."
            return Response({"error": msg, "detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        unfinalized = [c for c in councils if not c.is_finalized]
        if unfinalized:
            names = ", ".join(c.council_name for c in unfinalized)
            msg = f"Không thể kết thúc đợt vì còn {len(unfinalized)} hội đồng chưa được xác nhận chốt điểm: {names}."
            return Response(
                {
                    "error": msg,
                    "detail": msg,
                    "unfinalized_councils": [{"id": c.id, "council_name": c.council_name} for c in unfinalized],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch.current_stage = "COMPLETED"
        batch.is_closed = True
        batch.is_active = False
        batch.save(update_fields=["current_stage", "is_closed", "is_active"])

        try:
            cache.delete(BATCHES_CACHE_KEY)
            invalidate_user_summary_cache()
            cache.delete(SECURITY_METRICS_CACHE_KEY)
        except Exception:
            pass

        AuditLog.objects.create(
            user=request.user,
            action_type="group_status_change",
            description=f"Khoa đã chính thức kết thúc Đợt đồ án {batch.batch_code}."
        )

        return Response({
            "message": f"Đợt {batch.batch_code} đã hoàn tất và kết thúc thành công.",
            "batch_id": batch.id,
            "is_closed": True,
            "is_active": False,
            "current_stage": "COMPLETED"
        }, status=status.HTTP_200_OK)


class ReopenBatchAPIView(APIView):
    """Khoa mở lại đợt đồ án đã kết thúc từ kho lưu trữ"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk):
        batch = get_object_or_404(AcademicBatch, pk=pk)
        batch.is_closed = False
        batch.is_active = True
        if batch.current_stage == "COMPLETED":
            batch.current_stage = "PHASE_6_DEFENSE"
        batch.save(update_fields=["current_stage", "is_closed", "is_active"])

        try:
            cache.delete(BATCHES_CACHE_KEY)
            invalidate_user_summary_cache()
            cache.delete(SECURITY_METRICS_CACHE_KEY)
        except Exception:
            pass

        AuditLog.objects.create(
            user=request.user,
            action_type="group_status_change",
            description=f"Khoa đã mở lại Đợt đồ án {batch.batch_code} từ kho lưu trữ."
        )

        return Response({
            "message": f"Đợt {batch.batch_code} đã được mở lại thành công.",
            "batch_id": batch.id,
            "is_closed": False,
            "is_active": True,
            "current_stage": batch.current_stage
        }, status=status.HTTP_200_OK)


class ExportFinalSummaryExcelAPIView(APIView):
    """Xuất dữ liệu cuối kỳ - ký (Bước 45)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            buffer = DocumentGenerationService.generate_final_summary_excel(batch_id)
            response = HttpResponse(
                buffer.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            response["Content-Disposition"] = f'attachment; filename="Du_lieu_cuoi_ky_Dot_{batch_id}.xlsx"'
            return response
        except Exception as ex:
            return Response({"detail": f"Error generating document: {str(ex)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ==============================================================================
# PHÂN HỆ GIÁO VỤ (ACADEMIC STAFF MODULE) - TỔNG HỢP & XUẤT ĐIỂM THEO LỚP
# ==============================================================================

class AcademicStaffFinalGradesAPIView(APIView):
    """
    Chức năng cuối kỳ cho Giáo vụ:
    - Nhận dữ liệu tổng hợp điểm cuối kỳ theo từng lớp hoặc toàn đợt.
    - Trả về thống kê số lượng đạt, trượt, bảo lưu, điểm trung bình.
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        class_id = request.query_params.get("class_id")
        search = (request.query_params.get("search") or "").strip().lower()

        if not batch_id:
            batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.first()
            if not batch:
                return Response({"detail": "Chưa có đợt đồ án nào trong hệ thống."}, status=status.HTTP_404_NOT_FOUND)
            batch_id = batch.id
        else:
            batch = get_object_or_404(AcademicBatch, id=batch_id)

        # Lấy danh sách các lớp học phần trong đợt
        classes_qs = CourseClass.objects.filter(batch=batch).order_by("class_code")
        classes_data = []
        for c in classes_qs:
            st_count = Student.objects.filter(course_class=c).count()
            classes_data.append({
                "id": c.id,
                "class_code": c.class_code,
                "class_name": c.class_name,
                "program_type": c.program_type,
                "program_display": c.get_program_type_display(),
                "student_count": st_count,
            })

        # Lấy danh sách đồ án tốt nghiệp
        policy = EvaluationPolicy.objects.filter(batch=batch).first()
        projects_qs = GraduationProject.objects.filter(batch=batch, student__isnull=False).select_related(
            "student__user",
            "student__course_class",
            "supervisor__user",
            "reviewer__user",
            "council",
            "final_grade_summary"
        ).order_by("student__course_class__class_code", "student__registration_no")

        if class_id:
            try:
                projects_qs = projects_qs.filter(student__course_class_id=int(class_id))
            except (TypeError, ValueError):
                return Response({"detail": "class_id không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)

        if search:
            projects_qs = projects_qs.filter(
                Q(student__registration_no__icontains=search) |
                Q(student__user__first_name__icontains=search) |
                Q(student__user__last_name__icontains=search) |
                Q(topic_title_vi__icontains=search)
            )

        grades_list = []
        passed_count = 0
        failed_count = 0
        deferred_count = 0
        ungraded_count = 0
        scores_10 = []

        for p in projects_qs:
            std = p.student
            usr = std.user
            summary = DocumentGenerationService._compute_in_memory_summary(p, policy=policy)
            is_deferred = (p.deferral_status == "APPROVED" or p.status == "DEFERRED")

            if is_deferred:
                deferred_count += 1
                verdict = "Bảo lưu"
            elif summary is None or summary.final_score_10 is None:
                ungraded_count += 1
                verdict = "Chưa chấm"
            elif summary.is_passed:
                passed_count += 1
                verdict = "Đạt"
                scores_10.append(summary.final_score_10)
            else:
                failed_count += 1
                verdict = "Không đạt"
                scores_10.append(summary.final_score_10)

            c_code = std.course_class.class_code if std.course_class else ""
            c_name = std.course_class.class_name if std.course_class else (std.department or "CNTT")

            grades_list.append({
                "project_id": p.id,
                "student_id": std.id,
                "registration_no": std.registration_no,
                "student_name": usr.get_full_name() or usr.username,
                "course_class_id": std.course_class_id,
                "class_code": c_code,
                "class_name": c_name,
                "education_program": std.education_program,
                "education_program_display": std.get_education_program_display(),
                "topic_title_vi": p.topic_title_vi,
                "supervisor_name": f"{p.supervisor.academic_title or ''} {p.supervisor.user.get_full_name()}".strip() if p.supervisor else "",
                "reviewer_name": f"{p.reviewer.academic_title or ''} {p.reviewer.user.get_full_name()}".strip() if p.reviewer else "",
                "council_name": p.council.council_name if p.council else "",
                "supervisor_score": summary.supervisor_score if summary else p.supervisor_score,
                "reviewer_score": summary.reviewer_score if summary else p.reviewer_score,
                "council_avg_score": summary.council_avg_score if summary else None,
                "final_score_10": summary.final_score_10 if (summary and not is_deferred) else None,
                "final_score_4": summary.final_score_4 if (summary and not is_deferred) else None,
                "final_letter_grade": summary.final_letter_grade if (summary and not is_deferred) else "",
                "classification": summary.classification if (summary and not is_deferred) else "",
                "is_passed": summary.is_passed if (summary and not is_deferred) else False,
                "is_deferred": is_deferred,
                "deferral_reason": p.deferral_reason or "",
                "verdict": verdict,
                "debt_credits": p.debt_credits,
                "status": p.status,
            })

        total_st = len(grades_list)
        avg_score = round(sum(scores_10) / len(scores_10), 2) if scores_10 else 0.0
        pass_rate = round((passed_count / total_st) * 100, 1) if total_st > 0 else 0.0

        return Response({
            "batch": {
                "id": batch.id,
                "batch_code": batch.batch_code,
                "batch_name": batch.batch_name,
                "program_type": batch.program_type,
                "current_stage": batch.current_stage,
                "is_closed": batch.is_closed,
            },
            "classes": classes_data,
            "selected_class_id": int(class_id) if class_id else None,
            "grades": grades_list,
            "stats": {
                "total_students": total_st,
                "passed_count": passed_count,
                "failed_count": failed_count,
                "deferred_count": deferred_count,
                "ungraded_count": ungraded_count,
                "pass_rate": pass_rate,
                "average_score": avg_score,
            }
        }, status=status.HTTP_200_OK)


class AcademicStaffExportClassGradesExcelAPIView(APIView):
    """
    Xuất danh sách điểm đồ án tốt nghiệp theo từng lớp (hoặc toàn đợt) ra file Excel.
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        batch_id = request.query_params.get("batch_id")
        class_id = request.query_params.get("class_id")

        if not batch_id:
            batch = AcademicBatch.get_active_batch() or AcademicBatch.objects.first()
            if not batch:
                return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            batch_id = batch.id

        try:
            buffer = DocumentGenerationService.generate_class_grades_excel(batch_id, class_id)
            batch = AcademicBatch.objects.get(id=batch_id)
            c_tag = f"_Lop_{class_id}" if class_id else "_Toan_Dot"
            filename = f"Bang_Diem_Do_An_{batch.batch_code}{c_tag}.xlsx"

            response = HttpResponse(
                buffer.getvalue(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            return response
        except Exception as ex:
            return Response({"detail": f"Lỗi tạo file bảng điểm: {str(ex)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class AcademicStaffCompleteBatchAPIView(APIView):
    """
    Giáo vụ / Ban Chủ nhiệm Khoa hoàn tất và đóng đợt đồ án tốt nghiệp.
    """
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request):
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response({"detail": "batch_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        batch = get_object_or_404(AcademicBatch, id=batch_id)

        councils = list(DefenseCouncil.objects.filter(batch=batch).order_by("council_number"))
        if not councils:
            msg = "Không thể kết thúc đợt vì chưa có Hội đồng bảo vệ nào được thành lập."
            return Response({"error": msg, "detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        unfinalized = [c for c in councils if not c.is_finalized]
        if unfinalized:
            names = ", ".join(c.council_name for c in unfinalized)
            msg = f"Không thể kết thúc đợt vì còn {len(unfinalized)} hội đồng chưa được xác nhận chốt điểm: {names}."
            return Response(
                {
                    "error": msg,
                    "detail": msg,
                    "unfinalized_councils": [{"id": c.id, "council_name": c.council_name} for c in unfinalized],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch.current_stage = "COMPLETED"
        batch.is_closed = True
        batch.is_active = False
        batch.save(update_fields=["current_stage", "is_closed", "is_active"])

        try:
            cache.delete(BATCHES_CACHE_KEY)
            invalidate_user_summary_cache()
            cache.delete(SECURITY_METRICS_CACHE_KEY)
        except Exception:
            pass

        AuditLog.objects.create(
            user=request.user,
            action_type="group_status_change",
            description=f"Giáo vụ Khoa hoàn tất và đóng đợt đồ án {batch.batch_code}."
        )

        return Response({
            "message": f"Đợt đồ án '{batch.batch_name}' ({batch.batch_code}) đã được Giáo vụ hoàn tất và khóa sổ thành công.",
            "batch_id": batch.id,
            "current_stage": "COMPLETED",
            "is_closed": True
        }, status=status.HTTP_200_OK)


class AdminSeedDataAPIView(APIView):
    """
    Khôi phục và nạp bộ dữ liệu mẫu UTC cho Admin Portal
    (Bao gồm Admin, Giảng viên, Sinh viên, Đợt đồ án, Bộ môn, Hội đồng)
    """
    permission_classes = [IsAuthenticated, IsSuperAdminOnly]

    def post(self, request):
        from django.core.management import call_command
        reset = str(request.data.get("reset", "")).lower() in ["true", "1"]
        try:
            if reset:
                call_command("seed_admin_data", reset=True)
            else:
                call_command("seed_admin_data")

            invalidate_user_summary_cache()
            cache.delete(BATCHES_CACHE_KEY)

            user_counts = CustomUser.objects.aggregate(
                total_students=Count('id', filter=Q(user_type="student")),
                total_supervisors=Count('id', filter=Q(user_type="supervisor")),
                total_committee=Count('id', filter=Q(user_type="committee_member")),
                total_external=Count('id', filter=Q(user_type="external_examiner")),
                total_admins=Count('id', filter=Q(user_type="admin")),
            )

            return Response({
                "success": True,
                "message": "Nạp bộ dữ liệu mẫu UTC thành công!",
                "stats": {
                    "total_students": user_counts["total_students"] or 0,
                    "total_supervisors": user_counts["total_supervisors"] or 0,
                    "total_committee": user_counts["total_committee"] or 0,
                    "total_external": user_counts["total_external"] or 0,
                    "total_admins": user_counts["total_admins"] or 0,
                    "total_batches": AcademicBatch.objects.count(),
                    "total_projects": GraduationProject.objects.count(),
                    "total_councils": DefenseCouncil.objects.count(),
                }
            }, status=status.HTTP_200_OK)
        except Exception as ex:
            logger.exception("Error running seed_admin_data")
            return Response({
                "success": False,
                "error": f"Lỗi khi nạp dữ liệu mẫu: {str(ex)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ==============================================================================
# GĐ6 MỞ RỘNG: PHÚC KHẢO / BẢO VỆ LẠI & LỊCH SỬ ĐIỂM
# ==============================================================================

class GradeAppealListAPIView(APIView):
    """Danh sách đơn phúc khảo / bảo vệ lại (GET appeals/?status=&batch_id=)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request):
        qs = GradeAppeal.objects.select_related(
            "project__student__user",
            "project__council",
            "requested_by",
            "decided_by",
        ).order_by("-created_at")

        status_filter = request.query_params.get("status")
        batch_id = request.query_params.get("batch_id")
        if status_filter:
            qs = qs.filter(status=status_filter)
        if batch_id:
            qs = qs.filter(project__batch_id=batch_id)

        data = []
        for appeal in qs:
            proj = appeal.project
            student = proj.student if proj else None
            student_user = student.user if student else None
            data.append({
                "id": appeal.id,
                "appeal_type": appeal.appeal_type,
                "appeal_type_label": appeal.get_appeal_type_display(),
                "status": appeal.status,
                "status_label": appeal.get_status_display(),
                "reason": appeal.reason,
                "decision_note": appeal.decision_note,
                "created_at": appeal.created_at.isoformat() if appeal.created_at else None,
                "decided_at": appeal.decided_at.isoformat() if appeal.decided_at else None,
                "student_name": student_user.get_full_name() if student_user else "",
                "student_mssv": student.registration_no if student else "",
                "project_id": proj.id if proj else None,
                "project_title": proj.topic_title_vi if proj else "",
                "council_name": proj.council.council_name if (proj and proj.council) else "",
                "decided_by_name": appeal.decided_by.get_full_name() if appeal.decided_by else "",
            })
        return Response(data, status=status.HTTP_200_OK)


class GradeAppealDecideAPIView(APIView):
    """Admin quyết định đơn phúc khảo / bảo vệ lại (POST appeals/<id>/decide/)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def post(self, request, pk):
        from .models import CouncilMember, DefenseMinutes, DefenseScheduleSlot

        decision = (request.data.get("decision") or "").strip().upper()
        note = (request.data.get("note") or "").strip()
        if decision not in ("APPROVED", "REJECTED"):
            return Response(
                {"detail": "decision phải là APPROVED hoặc REJECTED."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            appeal = get_object_or_404(
                GradeAppeal.objects.select_for_update().select_related(
                    "project__batch", "project__council__batch", "project__student__user"
                ),
                pk=pk,
            )
            if appeal.status != "PENDING":
                return Response(
                    {"detail": "Đơn này đã được xử lý (không còn ở trạng thái PENDING)."},
                    status=status.HTTP_409_CONFLICT,
                )

            proj = (
                GraduationProject.objects.select_for_update()
                .select_related("batch", "council", "student__user")
                .get(pk=appeal.project_id)
            )
            if proj.batch and proj.batch.is_closed:
                return Response(
                    {"detail": f"Đợt {proj.batch.batch_code} đã đóng, không thể xử lý đơn phúc khảo."},
                    status=status.HTTP_409_CONFLICT,
                )

            appeal.status = decision
            appeal.decision_note = note
            appeal.decided_by = request.user
            appeal.decided_at = timezone.now()
            appeal.save(update_fields=["status", "decision_note", "decided_by", "decided_at"])

            if decision == "APPROVED" and appeal.appeal_type == "RE_DEFENSE":
                old_council = proj.council
                # Snapshot điểm cũ & biên bản trước khi reset
                live_scores = list(CouncilLiveScore.objects.filter(project=proj).select_related("member__user"))
                score_snapshot = [
                    {
                        "member": s.member.user.get_full_name() if (s.member and s.member.user) else str(s.member_id),
                        "total_score": s.total_score,
                    }
                    for s in live_scores
                ]
                minutes_obj = DefenseMinutes.objects.filter(project=proj).first()
                minutes_snap = (
                    {
                        "questions": minutes_obj.questions,
                        "answers": minutes_obj.answers,
                        "conclusion": minutes_obj.conclusion,
                    }
                    if minutes_obj else None
                )
                summary = None
                try:
                    summary = proj.final_grade_summary
                except Exception:
                    pass
                old_snap = {
                    "council_avg": summary.council_avg_score if summary else None,
                    "final_score_10": summary.final_score_10 if summary else None,
                    "status": proj.status,
                    "member_scores": score_snapshot,
                    "minutes": minutes_snap,
                }
                ScoreChangeLog.record(
                    "RE_DEFENSE",
                    project=proj,
                    council=old_council,
                    changed_by=request.user,
                    old=old_snap,
                    new=None,
                    reason=f"Chấp thuận đơn bảo vệ lại #{appeal.id}: {note}",
                )

                # Xóa điểm hội đồng và chữ ký biên bản; reset nội dung biên bản
                CouncilLiveScore.objects.filter(project=proj).delete()
                DefenseMinutesSignature.objects.filter(project=proj).delete()
                if minutes_obj:
                    minutes_obj.questions = ""
                    minutes_obj.answers = ""
                    minutes_obj.conclusion = ""
                    minutes_obj.updated_by = request.user
                    minutes_obj.save(update_fields=["questions", "answers", "conclusion", "updated_by", "updated_at"])

                # Reset FinalGradeSummary council_avg
                if summary:
                    summary.council_avg_score = None
                    summary.final_score_10 = None
                    summary.final_score_4 = None
                    summary.final_letter_grade = None
                    summary.classification = None
                    summary.is_passed = False
                    summary.is_finalized = False
                    summary.save(update_fields=[
                        "council_avg_score", "final_score_10", "final_score_4",
                        "final_letter_grade", "classification", "is_passed", "is_finalized",
                    ])

                # Reset project status & revision fields; detach nếu hội đồng cũ đã chốt điểm
                update_fields = [
                    "status", "defense_started_at", "defense_ended_at", "defense_outcome",
                    "revision_requirements", "revision_deadline", "revision_submitted_at",
                    "revision_note", "revision_approved_at",
                ]
                if old_council and getattr(old_council, "is_finalized", False):
                    proj.council = None
                    update_fields.append("council")
                    DefenseScheduleSlot.objects.filter(project=proj).delete()
                proj.status = "DEFENSE_READY"
                proj.defense_started_at = None
                proj.defense_ended_at = None
                proj.defense_outcome = ""
                proj.revision_requirements = ""
                proj.revision_deadline = None
                proj.revision_submitted_at = None
                proj.revision_note = ""
                proj.revision_approved_at = None
                proj.save(update_fields=update_fields)

            elif decision == "APPROVED" and appeal.appeal_type == "REVIEW":
                ScoreChangeLog.record(
                    "APPEAL_REVIEW_APPROVED",
                    project=proj,
                    council=proj.council,
                    changed_by=request.user,
                    old={"status": proj.status},
                    new={"appeal_id": appeal.id, "appeal_type": "REVIEW"},
                    reason=f"Chấp thuận đơn phúc khảo điểm #{appeal.id}: {note}",
                )
                if proj.council_id:
                    leader_uids = list(
                        CouncilMember.objects.filter(
                            council_id=proj.council_id, role__in=["CHAIR", "SECRETARY"], user_id__isnull=False
                        ).values_list("user_id", flat=True)
                    )
                    st_reg = proj.student.registration_no if proj.student_id else f"#{proj.id}"
                    for uid in set(leader_uids):
                        try:
                            Notification.objects.create(
                                user_id=uid,
                                title=f"[Phúc khảo điểm] Đề nghị rà soát điểm SV {st_reg}",
                                message=(
                                    f"Admin đã chấp thuận đơn phúc khảo #{appeal.id} cho SV {st_reg}. "
                                    f"{('Ghi chú: ' + note) if note else ''}"
                                ).strip(),
                                notification_type="general",
                                action_url="/supervisor/dashboard",
                            )
                        except Exception:
                            pass

            st_reg = proj.student.registration_no if (proj and proj.student_id) else f"#{proj.id}"
            AuditLog.objects.create(
                user=request.user,
                action_type="evaluation_update",
                description=(
                    f"Khoa {('chấp thuận' if decision == 'APPROVED' else 'từ chối')} đơn {appeal.appeal_type} "
                    f"#{appeal.id} của SV {st_reg}. {note}"
                ).strip(),
            )

            # Thông báo cho sinh viên
            if proj and proj.student and proj.student.user_id:
                type_label = "Phúc khảo điểm" if appeal.appeal_type == "REVIEW" else "Bảo vệ lại"
                decision_label = "chấp thuận" if decision == "APPROVED" else "từ chối"
                try:
                    Notification.objects.create(
                        user_id=proj.student.user_id,
                        title=f"[{type_label}] Kết quả xử lý đơn #{appeal.id}",
                        message=(
                            f"Đơn {type_label} của bạn đã được {decision_label}. "
                            f"{('Ghi chú: ' + note) if note else ''}"
                        ).strip(),
                        notification_type="general",
                        action_url="/student/dashboard?tab=utc_graduation&subtab=grade",
                    )
                except Exception:
                    pass

        return Response(
            {
                "success": True,
                "appeal_id": appeal.id,
                "status": appeal.status,
                "message": f"Đơn #{appeal.id} đã được {'chấp thuận' if decision == 'APPROVED' else 'từ chối'}.",
            },
            status=status.HTTP_200_OK,
        )


class ProjectScoreHistoryAPIView(APIView):
    """Lịch sử thay đổi điểm của một đề tài (GET projects/<id>/score-history/)"""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request, pk):
        proj = get_object_or_404(GraduationProject, pk=pk)
        logs = ScoreChangeLog.objects.filter(project=proj)
        if proj.council_id:
            logs = ScoreChangeLog.objects.filter(
                Q(project=proj) | Q(project__isnull=True, council_id=proj.council_id)
            )
        logs = logs.select_related("changed_by", "member__user").order_by("-created_at")
        data = [
            {
                "id": log.id,
                "change_type": log.change_type,
                "change_type_label": log.get_change_type_display(),
                "old_value": log.old_value,
                "new_value": log.new_value,
                "reason": log.reason,
                "changed_by_name": log.changed_by.get_full_name() if log.changed_by else "",
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ]
        return Response(data, status=status.HTTP_200_OK)


class AdminMediaDownloadAPIView(APIView):
    """Tải tệp media có xác thực cho Quản trị viên & Giáo vụ Khoa (chặn path traversal)."""
    permission_classes = [IsAuthenticated, IsAdminUserRole]

    def get(self, request, file_path=""):
        import os
        import mimetypes
        from django.core.files.storage import default_storage
        from django.http import FileResponse

        raw_path = (file_path or "").strip().lstrip("/")
        if not raw_path or "\x00" in raw_path:
            return Response({"detail": "Đường dẫn tệp không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)

        safe_rel = os.path.normpath(raw_path).replace("\\", "/")
        if safe_rel.startswith("..") or os.path.isabs(safe_rel) or ".." in safe_rel.split("/"):
            return Response({"detail": "Đường dẫn tệp không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
        while safe_rel.startswith("media/"):
            safe_rel = safe_rel[len("media/"):]
        if not safe_rel:
            return Response({"detail": "Đường dẫn tệp không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)

        fh = None
        for key in (safe_rel, f"media/{safe_rel}"):
            try:
                if default_storage.exists(key):
                    fh = default_storage.open(key, "rb")
                    break
            except Exception:
                pass

        if fh is None:
            media_root = os.path.abspath(str(settings.MEDIA_ROOT))
            cand = os.path.abspath(os.path.join(media_root, safe_rel))
            try:
                in_root = os.path.commonpath([cand, media_root]) == media_root
            except ValueError:
                in_root = False
            if in_root and os.path.exists(cand) and os.path.isfile(cand):
                fh = open(cand, "rb")

        if fh is None:
            return Response({"detail": "Tệp tin không tồn tại hoặc đã bị xóa."}, status=status.HTTP_404_NOT_FOUND)

        content_type, _ = mimetypes.guess_type(safe_rel)
        resp = FileResponse(fh, content_type=content_type or "application/octet-stream")
        resp["Cache-Control"] = "no-store, no-cache, must-revalidate"
        resp["X-Content-Type-Options"] = "nosniff"
        return resp



