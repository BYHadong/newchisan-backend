from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    AdminSignupCodeDetailView,
    AdminSignupCodeListCreateView,
    AdminUserListView,
    AdminUserRoleUpdateView,
    LoginView,
    MeView,
    SignupView,
    UserMentionListView,
)

urlpatterns = [
    path('auth/signup/', SignupView.as_view(), name='auth-signup'),
    path('auth/login/', LoginView.as_view(), name='auth-login'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='auth-refresh'),
    path('auth/me/', MeView.as_view(), name='auth-me'),
    path('users/mentions/', UserMentionListView.as_view(), name='user-mentions'),
    path('admin/users/', AdminUserListView.as_view(), name='admin-user-list'),
    path('admin/users/<int:pk>/role/', AdminUserRoleUpdateView.as_view(), name='admin-user-role'),
    path('admin/users/<int:pk>/', AdminUserRoleUpdateView.as_view(), name='admin-user-detail'),
    path('admin/signup-codes/', AdminSignupCodeListCreateView.as_view(), name='admin-signup-code-list'),
    path('admin/signup-codes/<int:pk>/', AdminSignupCodeDetailView.as_view(), name='admin-signup-code-detail'),
]
