import logging

from django.db.models import Q
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from .models import SignupInviteCode, User
from .permissions import IsAdminRole
from .serializers import (
    LoginSerializer,
    SignupInviteCodeSerializer,
    SignupSerializer,
    UserMentionSerializer,
    UserRoleUpdateSerializer,
    UserSerializer,
)

logger = logging.getLogger('accounts')


class SignupView(APIView):
    """Register a new GENERAL user using a valid invite code and return JWT tokens."""

    permission_classes = (AllowAny,)
    serializer_class = SignupSerializer
    throttle_scope = 'signup'

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        user_data = UserSerializer(user).data
        logger.info(
            'User signed up id=%s role=%s signup_code_id=%s',
            user.id,
            user.role,
            user.signup_code_id,
            extra={'function_name': 'SignupView.post'},
        )
        return Response(
            {
                'id': user.id,
                'nickname': user.nickname,
                'email': user.email,
                'role': user.role,
                'is_active': user.is_active,
                'signup_code_used': user.signup_code_used,
                'access': str(refresh.access_token),
                'refresh': str(refresh),
                'user': user_data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    """Authenticate user with email & password and return JWT tokens."""

    permission_classes = (AllowAny,)
    serializer_class = LoginSerializer
    throttle_scope = 'auth'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        logger.info(
            'User logged in id=%s',
            serializer.validated_data['user']['id'],
            extra={'function_name': 'LoginView.post'},
        )
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class MeView(APIView):
    """Return the authenticated user's profile."""

    permission_classes = (IsAuthenticated,)
    serializer_class = UserSerializer

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class AdminUserListView(generics.ListAPIView):
    """List users for ADMIN with optional ?search= filter."""

    permission_classes = (IsAdminRole,)
    serializer_class = UserSerializer

    def get_queryset(self):
        queryset = User.objects.all().order_by('id')
        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(nickname__icontains=search) | Q(email__icontains=search)
            )
        return queryset


class AdminUserRoleUpdateView(generics.UpdateAPIView):
    """Update a user's role or active status (ADMIN only)."""

    permission_classes = (IsAdminRole,)
    serializer_class = UserRoleUpdateSerializer
    queryset = User.objects.all()
    http_method_names = ['patch']

    def perform_update(self, serializer):
        old_role = serializer.instance.role
        old_active = serializer.instance.is_active
        user = serializer.save()
        logger.info(
            'User updated id=%s old_role=%s new_role=%s old_active=%s new_active=%s actor_id=%s',
            user.id,
            old_role,
            user.role,
            old_active,
            user.is_active,
            self.request.user.id,
            extra={'function_name': 'AdminUserRoleUpdateView.perform_update'},
        )


class AdminSignupCodeListCreateView(generics.ListCreateAPIView):
    """List or create signup invite codes (ADMIN only)."""

    permission_classes = (IsAdminRole,)
    serializer_class = SignupInviteCodeSerializer

    def get_queryset(self):
        return SignupInviteCode.objects.select_related('created_by').order_by('-created_at', '-id')

    def perform_create(self, serializer):
        item = serializer.save(created_by=self.request.user)
        logger.info(
            'Signup invite code created id=%s target_role=%s expires_at=%s actor_id=%s',
            item.id,
            item.target_role,
            item.expires_at.isoformat() if item.expires_at else 'unlimited',
            self.request.user.id,
            extra={'function_name': 'AdminSignupCodeListCreateView.perform_create'},
        )


class AdminSignupCodeDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete a signup invite code (ADMIN only)."""

    permission_classes = (IsAdminRole,)
    serializer_class = SignupInviteCodeSerializer
    queryset = SignupInviteCode.objects.select_related('created_by').all()
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']

    def perform_update(self, serializer):
        item = serializer.save()
        logger.info(
            'Signup invite code updated id=%s target_role=%s is_active=%s expires_at=%s actor_id=%s',
            item.id,
            item.target_role,
            item.is_active,
            item.expires_at.isoformat() if item.expires_at else 'unlimited',
            self.request.user.id,
            extra={'function_name': 'AdminSignupCodeDetailView.perform_update'},
        )

    def perform_destroy(self, instance):
        code_id = instance.id
        instance.delete()
        logger.info(
            'Signup invite code deleted id=%s actor_id=%s',
            code_id,
            self.request.user.id,
            extra={'function_name': 'AdminSignupCodeDetailView.perform_destroy'},
        )


class UserMentionListView(generics.ListAPIView):
    """Search active users by nickname for @mention tagging."""

    permission_classes = (IsAuthenticated,)
    serializer_class = UserMentionSerializer

    def get_queryset(self):
        queryset = User.objects.filter(is_active=True).order_by('nickname')
        raw_query = self.request.query_params.get('q', '').strip()
        if raw_query:
            cleaned = raw_query.lstrip('@').strip()
            q_filter = Q(nickname__icontains=cleaned)
            id_candidate = raw_query.lstrip('#').strip()
            if id_candidate.isdigit():
                q_filter |= Q(id=int(id_candidate))
            queryset = queryset.filter(q_filter)
        return queryset[:20]
