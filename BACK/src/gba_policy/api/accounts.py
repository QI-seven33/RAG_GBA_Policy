import asyncio
import io
import os
import secrets
import smtplib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from gba_policy.accounts import store
from gba_policy.accounts.dependencies import ADMIN_COOKIE, USER_COOKIE, User, require_admin
from gba_policy.accounts.mail import send_registration_code, smtp_settings
from gba_policy.accounts.security import email_address

class AccountRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "invalid_form") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(prefix="/api/accounts", tags=["accounts"], route_class=AccountRoute)
admin = APIRouter(prefix="/api/admin", tags=["admin"], route_class=AccountRoute)

Locale = Literal["zh-CN", "zh-HK", "en"]
Email = Annotated[str, StringConstraints(min_length=3, max_length=254)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Password = Annotated[SecretStr, Field(min_length=8, max_length=128)]


class AccountForm(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class EmailForm(AccountForm):
    email: Email


class LoginForm(EmailForm):
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class ProfileForm(AccountForm):
    name: Name
    locale: Locale


class RegistrationForm(EmailForm, ProfileForm):
    password: Password
    code: Annotated[SecretStr, Field(min_length=6, max_length=6)]


class AdminEditForm(EmailForm, ProfileForm):
    password: Password | None = None


class ApiKeyForm(AccountForm):
    key: Annotated[SecretStr, Field(min_length=8, max_length=512)]


def set_session(response: Response, request: Request, token: str, *, is_admin: bool = False) -> None:
    response.set_cookie(
        ADMIN_COOKIE if is_admin else USER_COOKIE,
        token,
        path="/api/admin" if is_admin else "/api",
        max_age=3600 * (store.ADMIN_SESSION_HOURS if is_admin else store.USER_SESSION_HOURS),
        secure=request.url.scheme == "https" or os.getenv("SESSION_COOKIE_SECURE") == "true",
        httponly=True,
        samesite="strict",
    )


async def sign_in(response: Response, request: Request, account_id: str) -> dict:
    token = await store.create_session(account_id, store.USER_SESSION_HOURS)
    set_session(response, request, token)
    return await store.get_profile(account_id)


@router.post("/registration-code")
async def registration_code(form: EmailForm, request: Request):
    email = email_address(form.email)
    settings = smtp_settings()
    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = await store.claim_code(email, code, request.client.host if request.client else "unknown")
    try:
        await asyncio.to_thread(send_registration_code, settings, email, code)
    except (OSError, smtplib.SMTPException):
        await store.discard_code(email, digest)
        raise HTTPException(503, "smtp_send_failed") from None
    return {"sent": True}


@router.post("/register", status_code=201)
async def register(form: RegistrationForm, request: Request, response: Response):
    account_id = await store.register(email_address(form.email), form.name, form.password.get_secret_value(),
                                      form.code.get_secret_value(), form.locale)
    return await sign_in(response, request, account_id)


@router.post("/login")
async def login(form: LoginForm, request: Request, response: Response):
    account_id = await store.authenticate(email_address(form.email), form.password.get_secret_value())
    await store.delete_session(request.cookies.get(USER_COOKIE), admin=False)
    return await sign_in(response, request, account_id)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    await store.delete_session(request.cookies.get(USER_COOKIE), admin=False)
    response.delete_cookie(USER_COOKIE, path="/api")


@router.get("/me")
async def me(user: User):
    return await store.get_profile(user["id"])


@router.patch("/me")
async def update_me(form: ProfileForm, user: User):
    return await store.update_profile(user["id"], form.name, form.locale)


def resize_avatar(raw: bytes) -> bytes:
    if len(raw) > 2_000_000:
        raise HTTPException(413, "avatar_too_large")
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
            if image.width * image.height > 20_000_000:
                raise HTTPException(413, "avatar_too_large")
            avatar = ImageOps.fit(ImageOps.exif_transpose(image), (128, 128)).convert("RGBA")
            output = io.BytesIO()
            avatar.save(output, format="WEBP", quality=85)
            return output.getvalue()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise HTTPException(400, "invalid_avatar") from None


async def save_avatar(account_id: str, file: UploadFile) -> dict:
    avatar = await asyncio.to_thread(resize_avatar, await file.read(2_000_001))
    return await store.set_avatar(account_id, avatar)


@router.put("/me/avatar")
async def update_avatar(file: UploadFile, user: User):
    return await save_avatar(user["id"], file)


@router.delete("/me/avatar")
async def remove_avatar(user: User):
    return await store.set_avatar(user["id"], None)


@router.put("/me/deepseek-key")
async def update_api_key(form: ApiKeyForm, user: User):
    key = form.key.get_secret_value().strip()
    if len(key) < 8 or not key.isascii() or not all(33 <= ord(char) <= 126 for char in key):
        raise HTTPException(400, "invalid_api_key")
    return await store.set_api_key(user["id"], key)


@router.delete("/me/deepseek-key")
async def remove_api_key(user: User):
    return await store.set_api_key(user["id"], None)


@admin.post("/login")
async def admin_login(form: LoginForm, request: Request, response: Response):
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not email or len(password) < 6:
        raise HTTPException(503, "admin_not_configured")
    address_matches = secrets.compare_digest(email_address(form.email), email)
    password_matches = secrets.compare_digest(form.password.get_secret_value().encode(), password.encode())
    if not (address_matches and password_matches):
        raise HTTPException(401, "invalid_login")
    await store.delete_session(request.cookies.get(ADMIN_COOKIE), admin=True)
    token = await store.create_session(None, store.ADMIN_SESSION_HOURS)
    set_session(response, request, token, is_admin=True)
    return {"signed_in": True}


@admin.post("/logout", status_code=204)
async def admin_logout(request: Request, response: Response):
    await store.delete_session(request.cookies.get(ADMIN_COOKIE), admin=True)
    response.delete_cookie(ADMIN_COOKIE, path="/api/admin")


@admin.get("/users", dependencies=[Depends(require_admin)])
async def users():
    return await store.list_accounts()


@admin.get("/users/{account_id}", dependencies=[Depends(require_admin)])
async def user_detail(account_id: str):
    return await store.get_profile(account_id)


@admin.patch("/users/{account_id}", dependencies=[Depends(require_admin)])
async def update_user(account_id: str, form: AdminEditForm):
    return await store.admin_update(account_id, email_address(form.email), form.name, form.locale,
                                    form.password.get_secret_value() if form.password else None)


@admin.put("/users/{account_id}/avatar", dependencies=[Depends(require_admin)])
async def update_user_avatar(account_id: str, file: UploadFile):
    return await save_avatar(account_id, file)


@admin.delete("/users/{account_id}/avatar", dependencies=[Depends(require_admin)])
async def delete_user_avatar(account_id: str):
    return await store.set_avatar(account_id, None)


@admin.delete("/users/{account_id}/deepseek-key", dependencies=[Depends(require_admin)])
async def clear_user_api_key(account_id: str):
    return await store.set_api_key(account_id, None)


@admin.delete("/users/{account_id}", status_code=204, dependencies=[Depends(require_admin)])
async def delete_user(account_id: str):
    await store.delete_account(account_id)
