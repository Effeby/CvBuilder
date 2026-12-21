from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
import smtplib
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.db import transaction
from django.urls import reverse
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenBlacklistView, TokenObtainPairView, TokenRefreshView

from .serializers import (
    MeSerializer,
    RegisterSerializer,
    ResendVerificationSerializer,
    ResendVerificationResponseSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetResponseSerializer,
    VerifiedTokenObtainPairSerializer,
    VerifyEmailSerializer,
    VerificationResponseSerializer,
)
from .services import VerificationEmailError, issue_email_verification, verify_email_code

User = get_user_model()


class AuthThrottleMixin:
    """Limite stricte (10/min) sur les endpoints sensibles, voir DEFAULT_THROTTLE_RATES["auth"]."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class RegisterView(AuthThrottleMixin, generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []


class LoginView(AuthThrottleMixin, TokenObtainPairView):
    serializer_class = VerifiedTokenObtainPairSerializer


class VerifyEmailView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=VerifyEmailSerializer, responses={200: VerificationResponseSerializer})
    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = verify_email_code(**serializer.validated_data)
        refresh = RefreshToken.for_user(user)
        return Response(
            {"detail": "Adresse e-mail confirmée.", "access": str(refresh.access_token), "refresh": str(refresh)},
            status=status.HTTP_200_OK,
        )


class ResendVerificationView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=ResendVerificationSerializer, responses={200: ResendVerificationResponseSerializer})
    def post(self, request):
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        user = User.objects.filter(email__iexact=email, is_email_verified=False).first()
        if user:
            verification_url = request.build_absolute_uri(reverse("verify-page"))
            with transaction.atomic():
                issue_email_verification(
                    user,
                    f"{verification_url}?{urlencode({'email': user.email})}",
                )
        return Response(
            {"detail": "Si cette adresse est en attente de vérification, un nouveau code a été envoyé."},
            status=status.HTTP_200_OK,
        )


class PasswordResetRequestView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: PasswordResetResponseSerializer})
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"],
            is_active=True,
        ).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            reset_url = request.build_absolute_uri(
                f"{reverse('password-reset-page')}?reset_uid={uid}&reset_token={token}"
            )
            try:
                send_mail(
                    "Réinitialisez votre mot de passe CV Studio",
                    (
                        f"Bonjour {user.full_name or user.email},\n\n"
                        "Une demande de réinitialisation de mot de passe a été effectuée.\n"
                        f"UID: {uid}\n"
                        f"Token: {token}\n"
                        f"Lien: {reset_url}\n\n"
                        "Ce lien est à usage unique."
                    ),
                    None,
                    [user.email],
                    fail_silently=False,
                )
            except (OSError, smtplib.SMTPException):
                raise VerificationEmailError()
        return Response(
            {"detail": "Si ce compte existe, un lien de réinitialisation a été envoyé."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: PasswordResetResponseSerializer})
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            uid = force_str(urlsafe_base64_decode(serializer.validated_data["uid"]))
            user = User.objects.get(pk=uid, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            raise serializers.ValidationError({"detail": "Lien de réinitialisation invalide ou expiré."})
        if not default_token_generator.check_token(user, serializer.validated_data["token"]):
            raise serializers.ValidationError({"detail": "Lien de réinitialisation invalide ou expiré."})
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=("password",))
        return Response(
            {"detail": "Votre mot de passe a été réinitialisé."},
            status=status.HTTP_200_OK,
        )


class RefreshView(AuthThrottleMixin, TokenRefreshView):
    pass


class LogoutView(AuthThrottleMixin, TokenBlacklistView):
    """Révoque le refresh token envoyé dans {"refresh": "..."}."""


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user
