import logging

from django.db.models import Q
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User
from .permissions import IsAdminRole
from .serializers import (
    LoginSerializer,
    SignupSerializer,
    UserMentionSerializer,
    UserRoleUpdateSerializer,
    UserSerializer,
)

logger = logging.getLogger('accounts')


class SignupView(APIView):
    """Register a new GENERAL user and return JWT tokens."""

    permission_classes = (AllowAny,)
    serializer_class = SignupSerializer

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        user_data = UserSerializer(user).data
        logger.info('User signed up id=%s role=%s', user.id, user.role)
        return Response(
            {
                'id': user.id,
                'nickname': user.nickname,
                'email': user.email,
                'role': user.role,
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

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        logger.info('User logged in id=%s', serializer.validated_data['user']['id'])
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
    """Update a user's role (ADMIN only)."""

    permission_classes = (IsAdminRole,)
    serializer_class = UserRoleUpdateSerializer
    queryset = User.objects.all()
    http_method_names = ['patch']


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
