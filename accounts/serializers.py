import re

from django.contrib.auth import authenticate
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User

NICKNAME_RE = re.compile(r'^[가-힣a-zA-Z0-9_-]{2,20}$')


class UserSerializer(serializers.ModelSerializer):
    """Serializer for user profile."""

    class Meta:
        model = User
        fields = ('id', 'email', 'nickname', 'role', 'created_at', 'updated_at')
        read_only_fields = ('id', 'email', 'role', 'created_at', 'updated_at')


class SignupSerializer(serializers.ModelSerializer):
    """Serializer for user registration."""

    password = serializers.CharField(write_only=True, min_length=6)

    class Meta:
        model = User
        fields = ('email', 'nickname', 'password')

    def validate_nickname(self, value: str) -> str:
        cleaned = value.strip().lstrip('@').strip()
        if not NICKNAME_RE.match(cleaned):
            raise serializers.ValidationError(
                '닉네임은 공백 없이 한글, 영문, 숫자, 밑줄(_), 하이픈(-) 2~20자로 입력해 주세요.'
            )
        if User.objects.filter(nickname__iexact=cleaned).exists():
            raise serializers.ValidationError('이미 사용 중인 닉네임입니다.')
        return cleaned

    def create(self, validated_data):
        return User.objects.create_user(
            email=validated_data['email'],
            nickname=validated_data['nickname'],
            password=validated_data['password'],
            role=User.Role.GENERAL,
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
            raise serializers.ValidationError('이메일 또는 비밀번호가 올바르지 않습니다.')
        if not user.is_active:
            raise serializers.ValidationError('비활성화된 계정입니다.')
        refresh = RefreshToken.for_user(user)
        return {
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': UserSerializer(user).data,
        }


class UserRoleUpdateSerializer(serializers.ModelSerializer):
    """Serializer for admin updating a user's role."""

    class Meta:
        model = User
        fields = ('id', 'email', 'nickname', 'role')
        read_only_fields = ('id', 'email', 'nickname')
