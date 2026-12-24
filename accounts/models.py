from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models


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
