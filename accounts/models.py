from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class SignupInviteCode(models.Model):
    """Admin-issued signup invite code with duration-based expiry and no usage limit."""

    class TargetRole(models.TextChoices):
        GENERAL = 'GENERAL', '일반'
        MEMBERSHIP = 'MEMBERSHIP', '멤버십'

    code = models.CharField(max_length=20, unique=True)
    target_role = models.CharField(
        max_length=20,
        choices=TargetRole.choices,
        default=TargetRole.GENERAL,
    )
    memo = models.CharField(max_length=80, blank=True, default='')
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    used_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_signup_codes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    @property
    def is_usable(self) -> bool:
        return bool(self.is_active and not self.is_expired)

    def __str__(self):
        status = 'usable' if self.is_usable else ('expired' if self.is_expired else 'inactive')
        return f'{self.code} ({self.target_role}, {status}, used={self.used_count})'


class UserManager(BaseUserManager):
    """Custom manager for email-based User model."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('이메일은 필수입니다.')
        email = self.normalize_email(email)
        extra_fields.setdefault('role', User.Role.GENERAL)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('role', User.Role.ADMIN)
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Custom user model with email login and role-based access."""

    class Role(models.TextChoices):
        ADMIN = 'ADMIN', '운영자'
        MEMBERSHIP = 'MEMBERSHIP', '멤버십'
        GENERAL = 'GENERAL', '일반'

    email = models.EmailField(unique=True)
    nickname = models.CharField(max_length=50, unique=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.GENERAL,
    )
    signup_code = models.ForeignKey(
        SignupInviteCode,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='registered_users',
    )
    signup_code_used = models.CharField(max_length=20, blank=True, default='')
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['nickname']

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.nickname} ({self.email})'
