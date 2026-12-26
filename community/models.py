from django.conf import settings
from django.db import models


class GoodsItem(models.Model):
    """Shared goods item for the space."""

    name = models.CharField(max_length=120)
    requester_name = models.CharField(max_length=50, blank=True, default='')
    meeting_tag = models.CharField(max_length=120, blank=True, default='파티룸 · 굿즈대장')
    giver = models.CharField(max_length=50, blank=True, default='')
    given_date = models.CharField(max_length=30, blank=True, default='')
    receiver = models.CharField(max_length=300, blank=True, default='')
    receiver_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='received_goods_items',
    )
    receivers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='goods_to_receive',
    )
    received_date = models.CharField(max_length=30, blank=True, default='미수령')
    description = models.TextField(blank=True, default='')
    photo_assets = models.JSONField(default=list, blank=True)
    verification_photo_asset = models.CharField(
        max_length=1000,
        blank=True,
        null=True,
        default=None,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='goods_items',
    )
    is_verified = models.BooleanField(default=False)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='verified_goods_items',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class TempUseItem(models.Model):
    """Temporary space/equipment usage record."""

    title = models.CharField(max_length=120)
    user_name = models.CharField(max_length=50, blank=True, default='')
    time_label = models.CharField(max_length=80, blank=True, default='')
    use_date = models.DateField(null=True, blank=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    detail_purpose = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='temp_use_items',
    )
    is_completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['use_date', 'start_time', 'id']

    def __str__(self):
        return f'{self.title} ({self.user_name})'


class Notice(models.Model):
    """Party room notice managed by ADMIN users."""

    class Category(models.TextChoices):
        RESERVATION = 'RESERVATION', '예약 안내'
        RULES = 'RULES', '이용 수칙'
        FACILITY = 'FACILITY', '시설/장비'
        GENERAL = 'GENERAL', '일반 공지'

    title = models.CharField(max_length=160)
    content = models.TextField()
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.GENERAL,
    )
    is_pinned = models.BooleanField(default=False)
    photo_assets = models.JSONField(default=list, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='authored_notices',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_pinned', '-created_at', '-id']

    def __str__(self):
        return self.title
