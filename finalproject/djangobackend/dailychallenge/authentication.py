"""Trust a Supabase Auth access token and map it to a Django user."""

import re
from functools import lru_cache

import jwt
from django.conf import settings
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from jwt import PyJWKClient
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import Profile


def _jwks_url():
    if not settings.SUPABASE_URL:
        return ""
    return f"{settings.SUPABASE_URL}/auth/v1/.well-known/jwks.json"


@lru_cache(maxsize=1)
def _jwks_client(url):
    return PyJWKClient(url)


def verify_supabase_token(token):
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as error:
        raise AuthenticationFailed("That Supabase token could not be read.") from error

    algorithm = header.get("alg")
    try:
        if algorithm == "HS256":
            if not settings.SUPABASE_JWT_SECRET:
                raise AuthenticationFailed("Set SUPABASE_JWT_SECRET to check this Supabase token.")
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                audience="authenticated",
                leeway=30,
            )
        url = _jwks_url()
        if not url:
            raise AuthenticationFailed("Set SUPABASE_URL so Django can check Supabase tokens.")
        signing_key = _jwks_client(url).get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            leeway=30,
        )
    except AuthenticationFailed:
        raise
    except jwt.PyJWTError as error:
        raise AuthenticationFailed("That Supabase session is not valid.") from error


def _username(preferred, supabase_id):
    cleaned = re.sub(r"[^\w.@+-]", "", preferred)[:140]
    base = cleaned or f"user_{supabase_id.replace('-', '')[:12]}"
    candidate = base
    suffix = 2
    while User.objects.filter(username__iexact=candidate).exists():
        candidate = f"{base[:140]}_{suffix}"
        suffix += 1
    return candidate


def _display_name(claims, email):
    meta = claims.get("user_metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    name = str(meta.get("display_name") or "").strip()[:80]
    if name:
        return name, meta
    local = email.split("@")[0].strip()[:80] if email else ""
    return local or "Member", meta


def user_from_claims(claims):
    supabase_id = str(claims.get("sub") or "").strip()
    if not supabase_id:
        raise AuthenticationFailed("Supabase token has no user id.")
    if claims.get("role") not in (None, "authenticated"):
        raise AuthenticationFailed("Supabase token is not a signed-in user.")

    email = str(claims.get("email") or "").strip()
    display_name, meta = _display_name(claims, email)
    requested_username = str(meta.get("username") or "").strip()

    linked = Profile.objects.select_related("user").filter(supabase_id=supabase_id).first()
    if linked:
        return linked.user

    if email:
        by_email = User.objects.filter(email__iexact=email).first()
        if by_email:
            profile = getattr(by_email, "profile", None)
            if profile and profile.supabase_id and profile.supabase_id != supabase_id:
                raise AuthenticationFailed("That email is already linked to another account.")
            if profile is None:
                Profile.objects.create(
                    user=by_email,
                    display_name=display_name,
                    supabase_id=supabase_id,
                )
            else:
                profile.supabase_id = supabase_id
                profile.save(update_fields=["supabase_id"])
            return by_email

    try:
        with transaction.atomic():
            user = User(username=_username(requested_username, supabase_id), email=email)
            user.set_unusable_password()
            user.save()
            Profile.objects.create(
                user=user,
                display_name=display_name,
                supabase_id=supabase_id,
            )
            return user
    except IntegrityError:
        linked = Profile.objects.select_related("user").filter(supabase_id=supabase_id).first()
        if linked:
            return linked.user
        raise


class SupabaseJWTAuthentication(BaseAuthentication):
    """Accept Authorization: Bearer <supabase access token>. Leave other schemes alone."""

    def authenticate_header(self, request):
        return 'Bearer realm="api"'

    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        scheme, _, credentials = header.partition(" ")
        if scheme.lower() != "bearer" or not credentials.strip():
            return None
        claims = verify_supabase_token(credentials.strip())
        return (user_from_claims(claims), claims)
