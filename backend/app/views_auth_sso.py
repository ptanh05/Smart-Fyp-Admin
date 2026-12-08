import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.tokens import RefreshToken
from django.conf import settings
from django.db.models import Q
from .models import CustomUser, AuditLog
from .serializers import AdminUserSerializer
from .views import set_refresh_cookie

logger = logging.getLogger(__name__)


class AdminGoogleSSOLoginAPIView(APIView):
    """
    UTC Single Sign-On via Google OAuth2 for Admin and Academic Staff.
    Verifies Google ID Token, enforces @utc.edu.vn domain, verifies admin privileges,
    and returns JWT tokens + HttpOnly cookie.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        credential = request.data.get("credential") or request.data.get("token") or request.data.get("id_token")
        test_email = request.data.get("email")

        email = None
        first_name = ""
        last_name = ""

        if credential:
            client_id = (getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "") or "").strip() or None
            try:
                from google.oauth2 import id_token
                from google.auth.transport import requests as google_requests

                id_info = id_token.verify_oauth2_token(
                    credential,
                    google_requests.Request(),
                    client_id
                )
                if str(id_info.get("email_verified", "")).lower() != "true":
                    return Response(
                        {"detail": "Email Google chưa được xác minh (email_verified)."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if client_id and id_info.get("aud") != client_id:
                    return Response(
                        {"detail": "Google token không khớp ứng dụng hệ thống (aud mismatch)."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                email = (id_info.get("email") or "").strip().lower()
                first_name = id_info.get("given_name", "")
                last_name = id_info.get("family_name", "")
            except Exception as e:
                logger.warning("[ADMIN_SSO_GOOGLE] Token verification failed: %s, trying tokeninfo...", e)
                import urllib.request
                import urllib.parse
                import json
                try:
                    query = urllib.parse.urlencode({"id_token": str(credential)})
                    url = f"https://oauth2.googleapis.com/tokeninfo?{query}"
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        data = json.loads(resp.read().decode())
                        if str(data.get("email_verified", "")).lower() != "true":
                            return Response(
                                {"detail": "Email Google chưa được xác minh (email_verified)."},
                                status=status.HTTP_403_FORBIDDEN,
                            )
                        if client_id and data.get("aud") != client_id:
                            return Response(
                                {"detail": "Google token không khớp ứng dụng hệ thống (aud mismatch)."},
                                status=status.HTTP_403_FORBIDDEN,
                            )
                        email = (data.get("email") or "").strip().lower()
                        first_name = data.get("given_name", "")
                        last_name = data.get("family_name", "")
                except Exception as inner_e:
                    logger.error("[ADMIN_SSO_GOOGLE] Tokeninfo fallback failed: %s", inner_e)
                    return Response({
                        "detail": "Mã xác thực Google không hợp lệ hoặc đã hết hạn.",
                        "error": str(e)
                    }, status=status.HTTP_400_BAD_REQUEST)
        elif test_email and getattr(settings, "IS_TESTING", False):
            email = str(test_email).strip().lower()
        else:
            return Response({
                "detail": "Vui lòng cung cấp mã xác thực Google OAuth (credential)."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not email or "@" not in email:
            return Response({
                "detail": "Không thể lấy thông tin email từ tài khoản Google."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Domain verification
        domain = email.split("@")[1].lower()
        allowed_domains = getattr(settings, "ALLOWED_SSO_DOMAINS", ["utc.edu.vn"])
        if allowed_domains and domain not in allowed_domains and "*" not in allowed_domains:
            return Response({
                "detail": f"Email '{email}' không thuộc tên miền được phép của Trường Đại học Giao thông Vận tải (@utc.edu.vn)."
            }, status=status.HTTP_403_FORBIDDEN)

        user = CustomUser.objects.filter(email__iexact=email).first()

        if not user:
            return Response({
                "detail": f"Tài khoản cán bộ '{email}' chưa được cấp quyền quản trị trong hệ thống."
            }, status=status.HTTP_404_NOT_FOUND)

        if not user.is_active:
            return Response({
                "detail": "Tài khoản của bạn đã bị khóa hoặc ngừng kích hoạt."
            }, status=status.HTTP_403_FORBIDDEN)

        if not (user.is_staff or user.is_superuser or user.user_type in ["admin", "academic_staff", "giao_vu"]):
            return Response({
                "detail": "Tài khoản của bạn không có quyền Quản trị hoặc Giáo vụ Khoa."
            }, status=status.HTTP_403_FORBIDDEN)

        # Audit log
        try:
            AuditLog.objects.create(
                user=user,
                action_type="admin_user_update",
                description=f"Admin '{user.username}' logged in successfully via Google SSO ({email})."
            )
        except Exception:
            pass

        from .session_auth import issue_tracked_session_tokens
        refresh, access_token, _ = issue_tracked_session_tokens(user, request, portal="admin_sso")

        response = Response({
            "access": access_token,
            "user_type": user.user_type,
            "user": AdminUserSerializer(user).data,
            "message": f"Đăng nhập Admin thành công với tài khoản {email}."
        }, status=status.HTTP_200_OK)

        return set_refresh_cookie(response, refresh)
