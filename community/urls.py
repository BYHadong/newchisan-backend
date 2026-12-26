from django.urls import path

from .upload_views import ImageUploadView
from .views import (
    GoodsDetailView,
    GoodsListCreateView,
    GoodsVerifyView,
    NoticeDetailView,
    NoticeListCreateView,
    TempUseCompleteView,
    TempUseDetailView,
    TempUseListCreateView,
)

urlpatterns = [
    path('goods/', GoodsListCreateView.as_view(), name='goods-list-create'),
    path('goods/<int:pk>/', GoodsDetailView.as_view(), name='goods-detail'),
    path('goods/<int:pk>/verify/', GoodsVerifyView.as_view(), name='goods-verify'),
    path('temp-uses/', TempUseListCreateView.as_view(), name='temp-use-list-create'),
    path('temp-uses/<int:pk>/', TempUseDetailView.as_view(), name='temp-use-detail'),
    path('temp-uses/<int:pk>/complete/', TempUseCompleteView.as_view(), name='temp-use-complete'),
    path('notices/', NoticeListCreateView.as_view(), name='notice-list-create'),
    path('notices/<int:pk>/', NoticeDetailView.as_view(), name='notice-detail'),
    path('uploads/image/', ImageUploadView.as_view(), name='upload-image'),
]
