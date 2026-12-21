import secrets
import smtplib
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException

from .models import EmailVerification


class VerificationEmailError(APIException):
    status_code = 503
    default_detail = "Le courriel de vérification n'a pas pu être envoyé. Réessayez plus tard."
    default_code = "verification_email_unavailable"


def issue_email_verification(user, verification_url):
    code = f"{secrets.randbelow(1_000_000):06d}"
    EmailVerification.objects.update_or_create(
        user=user,
        defaults={
            "code_hash": make_password(code),
            "expires_at": timezone.now() + timedelta(minutes=10),
            "attempts": 0,
        },
    )
    message = (
        f"Bonjour {user.full_name or user.email},\n\n"
        f"Votre code de vérification est : {code}\n"
        "Il est à usage unique et expire dans 10 minutes.\n\n"
        f"Pour saisir le code, ouvrez : {verification_url}\n"
    )
    try:
        sent = send_mail(
            "Confirmez votre adresse e-mail",
            message,
            None,
            [user.email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as exc:
        raise VerificationEmailError() from exc
    if sent != 1:
        raise VerificationEmailError()


def verify_email_code(email, code):
    error = False
    user = None

    with transaction.atomic():
        try:
            verification = (
                EmailVerification.objects.select_for_update()
                .select_related("user")
                .get(user__email__iexact=email)
            )
        except EmailVerification.DoesNotExist:
            error = True
        else:
            if verification.expires_at <= timezone.now():
                verification.delete()
                error = True
            elif not check_password(code, verification.code_hash):
                verification.attempts += 1
                if verification.attempts >= 5:
                    verification.delete()
                else:
                    verification.save(update_fields=("attempts",))
                error = True
            else:
                user = verification.user
                user.is_email_verified = True
                user.is_active = True
                user.save(update_fields=("is_email_verified", "is_active"))
                verification.delete()

    if error:
        raise serializers.ValidationError("Code invalide ou expiré. Demandez un nouveau code.")
    return user
