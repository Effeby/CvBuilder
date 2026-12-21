from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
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
    VerifiedTokenObtainPairSerializer,
    VerifyEmailSerializer,
    VerificationResponseSerializer,
)
from .services import issue_email_verification, verify_email_code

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


class RefreshView(AuthThrottleMixin, TokenRefreshView):
    pass


class LogoutView(AuthThrottleMixin, TokenBlacklistView):
    """Révoque le refresh token envoyé dans {"refresh": "..."}."""


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user
