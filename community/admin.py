from django.contrib import admin

from .models import GoodsItem, Notice, TempUseItem


@admin.register(GoodsItem)
class GoodsItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'requester_name', 'is_verified', 'created_at')
    list_filter = ('is_verified',)
    search_fields = ('name', 'requester_name')


@admin.register(TempUseItem)
class TempUseItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'user_name', 'time_label', 'is_completed', 'created_at')
    list_filter = ('is_completed',)
    search_fields = ('title', 'user_name')


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'category', 'is_pinned', 'author', 'created_at')
    list_filter = ('category', 'is_pinned')
    search_fields = ('title', 'content', 'author__nickname')
