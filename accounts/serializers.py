from datetime import timedelta
import logging
import math
import re
import secrets

from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from .models import SignupInviteCode, User

logger = logging.getLogger('accounts')

NICKNAME_RE = re.compile(r'^[가-힣a-zA-Z0-9_-]{2,20}$')
ZERO_WIDTH_RE = re.compile(r'[\u200b\u200c\u200d\ufeff]')
INTERNAL_WHITESPACE_RE = re.compile(r'\s')
RANDOM_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

DURATION_PRESETS = {
    '7d': 7,
    '30d': 30,
    '90d': 90,
    'unlimited': None,
}


def strip_zero_width(raw: str) -> str:
    return ZERO_WIDTH_RE.sub('', str(raw or '')).strip()


def generate_unique_invite_code(length: int = 8) -> str:
    """Generate a unique uppercase/digit code excluding ambiguous 0/O/1/I."""
    for _ in range(50):
        candidate = ''.join(secrets.choice(RANDOM_CODE_ALPHABET) for _ in range(length))
        if not SignupInviteCode.objects.filter(code__iexact=candidate).exists():
            return candidate
    return ''.join(secrets.choice(RANDOM_CODE_ALPHABET) for _ in range(10))


def _resolve_duration_days(duration_preset, duration_days) -> tuple[bool, int | None]:
    """
    Validate duration selection (days only, no hours/minutes).
    Returns (provided, days_or_none_for_unlimited).
    """
    if duration_days is not None and duration_days != '':
        if isinstance(duration_days, bool) or not isinstance(duration_days, int):
            raise serializers.ValidationError({'duration_days': '유효 기간은 1~3650 사이의 정수 일수로 입력해 주세요.'})
        if duration_days < 1 or duration_days > 3650:
            raise serializers.ValidationError({'duration_days': '유효 기간은 1일 이상 3650일 이하로 입력해 주세요.'})
        return True, duration_days

    if duration_preset is not None and str(duration_preset).strip() != '':
        key = str(duration_preset).strip().lower()
        if key not in DURATION_PRESETS:
            raise serializers.ValidationError(
                {'duration_preset': '유효 기간은 7d, 30d, 90d, unlimited 중 하나이거나 duration_days를 입력해 주세요.'}
            )
        return True, DURATION_PRESETS[key]

    return False, None


class UserSerializer(serializers.ModelSerializer):
    """Serializer for user profile."""

    class Meta:
        model = User
        fields = (
            'id',
            'email',
            'nickname',
            'role',
            'is_active',
            'signup_code_used',
            'created_at',
            'updated_at',
        )
        read_only_fields = (
            'id',
            'email',
            'role',
            'is_active',
            'signup_code_used',
            'created_at',
            'updated_at',
        )


class SignupInviteCodeSerializer(serializers.ModelSerializer):
    """Admin serializer for duration-based signup invite codes."""

    code = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=False,
    )
    target_role = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        trim_whitespace=False,
    )
    target_role_label = serializers.SerializerMethodField()
    memo = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=80,
    )
    auto_generate = serializers.BooleanField(write_only=True, required=False, default=False)
    duration_preset = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)
    duration_days = serializers.IntegerField(write_only=True, required=False, allow_null=True)

    is_expired = serializers.BooleanField(read_only=True)
    is_usable = serializers.BooleanField(read_only=True)
    remaining_days = serializers.SerializerMethodField()
    remaining_days_label = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = SignupInviteCode
        fields = (
            'id',
            'code',
            'target_role',
            'target_role_label',
            'memo',
            'expires_at',
            'is_active',
            'is_expired',
            'is_usable',
            'remaining_days',
            'remaining_days_label',
            'used_count',
            'created_by',
            'created_by_name',
            'created_at',
            'auto_generate',
            'duration_preset',
            'duration_days',
        )
        read_only_fields = (
            'id',
            'target_role_label',
            'expires_at',
            'is_expired',
            'is_usable',
            'remaining_days',
            'remaining_days_label',
            'used_count',
            'created_by',
            'created_by_name',
            'created_at',
        )

    def get_remaining_days(self, obj: SignupInviteCode) -> int | None:
        if obj.expires_at is None:
            return None
        diff = obj.expires_at - timezone.now()
        seconds = diff.total_seconds()
        if seconds <= 0:
            return 0
        return max(1, math.ceil(seconds / 86400))

    def get_remaining_days_label(self, obj: SignupInviteCode) -> str:
        if obj.expires_at is None:
            return '제한 없음'
        rem = self.get_remaining_days(obj)
        if rem == 0:
            return '만료됨'
        return f'{rem}일 남음'

    def get_created_by_name(self, obj: SignupInviteCode) -> str:
        if obj.created_by_id and obj.created_by and obj.created_by.nickname:
            return obj.created_by.nickname
        return '운영자'

    def get_target_role_label(self, obj: SignupInviteCode) -> str:
        return (
            '멤버십'
            if obj.target_role == SignupInviteCode.TargetRole.MEMBERSHIP
            else '일반'
        )

    def validate_target_role(self, value) -> str:
        cleaned = strip_zero_width(value or '').upper()
        if not cleaned:
            return SignupInviteCode.TargetRole.GENERAL
        if cleaned not in (
            SignupInviteCode.TargetRole.GENERAL,
            SignupInviteCode.TargetRole.MEMBERSHIP,
        ):
            raise serializers.ValidationError(
                '가입 코드로 부여할 수 있는 등급은 일반(GENERAL) 또는 멤버십(MEMBERSHIP)만 가능합니다.'
            )
        return cleaned

    def validate_code(self, value: str) -> str:
        cleaned = strip_zero_width(value)
        if not cleaned:
            return ''
        if INTERNAL_WHITESPACE_RE.search(cleaned):
            raise serializers.ValidationError('가입 코드에는 공백을 포함할 수 없습니다.')
        if len(cleaned) > 20:
            raise serializers.ValidationError('가입 코드는 최대 20자까지 입력할 수 있습니다.')
        qs = SignupInviteCode.objects.filter(code__iexact=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('이미 존재하는 가입 코드입니다.')
        return cleaned

    def validate_memo(self, value: str) -> str:
        return strip_zero_width(value)

    def validate(self, attrs):
        auto_generate = attrs.get('auto_generate', False)
        raw_preset = attrs.get('duration_preset')
        raw_days = attrs.get('duration_days')

        if 'duration_days' in self.initial_data and self.initial_data.get('duration_days') not in (None, ''):
            raw_val = self.initial_data.get('duration_days')
            if isinstance(raw_val, bool):
                raise serializers.ValidationError({'duration_days': '유효 기간은 1~3650 사이의 정수 일수로 입력해 주세요.'})
            if not isinstance(raw_val, int):
                raw_str = str(raw_val).strip()
                if not raw_str.isdigit():
                    raise serializers.ValidationError({'duration_days': '유효 기간은 1~3650 사이의 정수 일수로 입력해 주세요.'})
                raw_days = int(raw_str)
            else:
                raw_days = raw_val

        provided, resolved_days = _resolve_duration_days(raw_preset, raw_days)
        if self.instance is None:
            if not attrs.get('target_role'):
                attrs['target_role'] = SignupInviteCode.TargetRole.GENERAL
            code_val = attrs.get('code', '')
            if auto_generate and not code_val:
                attrs['code'] = generate_unique_invite_code()
            elif not code_val:
                raise serializers.ValidationError({'code': '가입 코드를 입력하거나 랜덤 생성 버튼을 눌러 주세요.'})

            if not provided:
                attrs['_resolved_days'] = 30
            else:
                attrs['_resolved_days'] = resolved_days
            attrs['_duration_provided'] = True
        else:
            if 'code' in attrs and not attrs['code']:
                raise serializers.ValidationError({'code': '가입 코드는 비워둘 수 없습니다.'})
            attrs['_duration_provided'] = provided
            attrs['_resolved_days'] = resolved_days

        return attrs

    def create(self, validated_data):
        validated_data.pop('auto_generate', None)
        validated_data.pop('duration_preset', None)
        validated_data.pop('duration_days', None)
        validated_data.pop('_duration_provided', None)
        resolved_days = validated_data.pop('_resolved_days', None)

        expires_at = None if resolved_days is None else timezone.now() + timedelta(days=resolved_days)
        return SignupInviteCode.objects.create(
            expires_at=expires_at,
            **validated_data,
        )

    def update(self, instance, validated_data):
        validated_data.pop('auto_generate', None)
        validated_data.pop('duration_preset', None)
        validated_data.pop('duration_days', None)
        duration_provided = validated_data.pop('_duration_provided', False)
        resolved_days = validated_data.pop('_resolved_days', None)

        if duration_provided:
            instance.expires_at = (
                None if resolved_days is None else timezone.now() + timedelta(days=resolved_days)
            )
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        return instance


class SignupSerializer(serializers.ModelSerializer):
    """Serializer for user registration requiring a valid SignupInviteCode."""

    password = serializers.CharField(write_only=True, min_length=6)
    invite_code = serializers.CharField(
        write_only=True,
        required=True,
        allow_blank=False,
        trim_whitespace=False,
    )

    class Meta:
        model = User
        fields = ('email', 'nickname', 'password', 'invite_code')

    def validate_nickname(self, value: str) -> str:
        cleaned = strip_zero_width(value).lstrip('@').strip()
        if not NICKNAME_RE.match(cleaned):
            raise serializers.ValidationError(
                '닉네임은 공백 없이 한글, 영문, 숫자, 밑줄(_), 하이픈(-) 2~20자로 입력해 주세요.'
            )
        if User.objects.filter(nickname__iexact=cleaned).exists():
            raise serializers.ValidationError('이미 사용 중인 닉네임입니다.')
        return cleaned

    def validate_invite_code(self, value: str) -> str:
        cleaned = strip_zero_width(value)
        if not cleaned or INTERNAL_WHITESPACE_RE.search(cleaned) or len(cleaned) > 20:
            logger.warning(
                'Signup rejected reason=malformed_code',
                extra={'function_name': 'SignupSerializer.validate_invite_code'},
            )
            raise serializers.ValidationError('유효하지 않거나 만료된 가입 코드입니다.')
        return cleaned

    def create(self, validated_data):
        raw_code = validated_data.pop('invite_code')
        with transaction.atomic():
            code_obj = (
                SignupInviteCode.objects.select_for_update()
                .filter(code__iexact=raw_code)
                .first()
            )
            if code_obj is None or not code_obj.is_usable:
                reason = (
                    'missing'
                    if code_obj is None
                    else ('inactive' if not code_obj.is_active else 'expired')
                )
                logger.warning(
                    'Signup rejected reason=%s',
                    reason,
                    extra={'function_name': 'SignupSerializer.create'},
                )
                raise serializers.ValidationError(
                    {'invite_code': '유효하지 않거나 만료된 가입 코드입니다.'}
                )

            SignupInviteCode.objects.filter(pk=code_obj.pk).update(
                used_count=F('used_count') + 1
            )
            granted_role = (
                User.Role.MEMBERSHIP
                if code_obj.target_role == SignupInviteCode.TargetRole.MEMBERSHIP
                else User.Role.GENERAL
            )
            return User.objects.create_user(
                email=validated_data['email'],
                nickname=validated_data['nickname'],
                password=validated_data['password'],
                role=granted_role,
                signup_code=code_obj,
                signup_code_used=code_obj.code,
            )


class UserMentionSerializer(serializers.ModelSerializer):
    """Safe user profile for Discord-style @mention autocomplete."""

    handle = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'nickname', 'handle', 'role')

    def get_handle(self, obj) -> str:
        return f'@{obj.nickname}'


class LoginSerializer(serializers.Serializer):
    """Serializer for email/password login."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        email = attrs.get('email')
        password = attrs.get('password')
        user = authenticate(email=email, password=password)
        if not user:
            candidate = User.objects.filter(email__iexact=email).first()
            if candidate is not None and not candidate.is_active and candidate.check_password(password):
                logger.warning(
                    'Login rejected reason=account_suspended user_id=%s',
                    candidate.id,
                    extra={'function_name': 'LoginSerializer.validate'},
                )
                raise serializers.ValidationError('정지된 계정입니다. 운영자에게 문의해 주세요.')
            raise serializers.ValidationError('이메일 또는 비밀번호가 올바르지 않습니다.')
        if not user.is_active:
            raise serializers.ValidationError('정지된 계정입니다. 운영자에게 문의해 주세요.')
        refresh = RefreshToken.for_user(user)
        return {
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': UserSerializer(user).data,
        }


class UserRoleUpdateSerializer(serializers.ModelSerializer):
    """Serializer for admin updating a user's role or active status."""

    class Meta:
        model = User
        fields = ('id', 'email', 'nickname', 'role', 'is_active', 'signup_code_used', 'created_at')
        read_only_fields = ('id', 'email', 'nickname', 'signup_code_used', 'created_at')

    def validate_is_active(self, value: bool) -> bool:
        request = self.context.get('request')
        actor = getattr(request, 'user', None)
        if (
            self.instance is not None
            and actor is not None
            and actor.id == self.instance.id
            and value is False
        ):
            logger.warning(
                'Admin self-suspension blocked actor_id=%s',
                actor.id,
                extra={'function_name': 'UserRoleUpdateSerializer.validate_is_active'},
            )
            raise serializers.ValidationError('본인 계정은 정지할 수 없습니다.')
        return value
