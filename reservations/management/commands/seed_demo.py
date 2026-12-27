from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import SignupInviteCode, User
from community.models import GoodsItem, Notice, TempUseItem
from reservations.models import GuestInviteLink, Reservation, ReservationParticipant

KST = ZoneInfo('Asia/Seoul')


class Command(BaseCommand):
    help = 'Seed idempotent demo data for Newchisan.'

    @transaction.atomic
    def handle(self, *args, **options):
        users_spec = [
            ('jimin@example.com', '지민', User.Role.ADMIN, True),
            ('haneul@example.com', '하늘', User.Role.MEMBERSHIP, False),
            ('seoyoon@example.com', '서윤', User.Role.MEMBERSHIP, False),
            ('eunbyeol@example.com', '은별', User.Role.MEMBERSHIP, False),
            ('jiho@example.com', '지호', User.Role.GENERAL, False),
        ]
        users = {}
        for email, nickname, role, is_staff in users_spec:
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    'nickname': nickname,
                    'role': role,
                    'is_staff': is_staff,
                    'is_superuser': is_staff,
                    'is_active': True,
                },
            )
            if created:
                user.set_password('newchisan1234!')
                user.save()
            users[email] = user

        reservations_spec = [
            {
                'id': 'autumn-book-1114',
                'title': '가을 독서 모임',
                'description': '좋아하는 책 한 권씩 들고 와서 가볍게 이야기 나눠요.',
                'notice': '음료는 1층에서 각자 챙겨오시면 됩니다.',
                'start_at': datetime(2026, 11, 14, 14, 0, tzinfo=KST),
                'end_at': datetime(2026, 11, 14, 16, 0, tzinfo=KST),
                'host': users['haneul@example.com'],
                'max_participants': 8,
                'image_asset': 'assets/images/event_book.png',
                'token': 'invite-autumn-book-1114',
            },
            {
                'id': 'evening-run-1114',
                'title': '저녁 러닝 & 치맥',
                'description': '가볍게 5km 뛰고 파티룸에서 간단히 뒤풀이해요.',
                'notice': '편한 운동화 착용 필수!',
                'start_at': datetime(2026, 11, 14, 19, 0, tzinfo=KST),
                'end_at': datetime(2026, 11, 14, 21, 30, tzinfo=KST),
                'host': users['seoyoon@example.com'],
                'max_participants': 10,
                'image_asset': 'assets/images/event_running.png',
                'token': 'invite-evening-run-1114',
            },
            {
                'id': 'wed-study-1118',
                'title': '수요일 저녁 코딩 스터디',
                'description': '각자 진행 중인 사이드 프로젝트 공유 및 모각코.',
                'notice': '멀티탭은 준비되어 있습니다.',
                'start_at': datetime(2026, 11, 18, 19, 30, tzinfo=KST),
                'end_at': datetime(2026, 11, 18, 22, 0, tzinfo=KST),
                'host': users['jimin@example.com'],
                'max_participants': 6,
                'image_asset': 'assets/images/event_study.png',
                'token': 'invite-wed-study-1118',
            },
            {
                'id': 'coffee-taste-1121',
                'title': '핸드드립 커피 테이스팅',
                'description': '원두 3종 비교 시음회.',
                'notice': '카페인에 민감하신 분은 디카페인 준비해 드려요.',
                'start_at': datetime(2026, 11, 21, 15, 0, tzinfo=KST),
                'end_at': datetime(2026, 11, 21, 17, 0, tzinfo=KST),
                'host': users['eunbyeol@example.com'],
                'max_participants': 8,
                'image_asset': 'assets/images/event_coffee.png',
                'token': 'invite-coffee-taste-1121',
            },
            {
                'id': 'movie-talk-1124',
                'title': '화요일 영화 감상회',
                'description': '빔프로젝터로 함께 영화 보고 감상평 나누기.',
                'notice': '간단한 스낵 지참 환영합니다.',
                'start_at': datetime(2026, 11, 24, 20, 0, tzinfo=KST),
                'end_at': datetime(2026, 11, 24, 22, 30, tzinfo=KST),
                'host': users['haneul@example.com'],
                'max_participants': 10,
                'image_asset': 'assets/images/event_movie.png',
                'token': 'invite-movie-talk-1124',
            },
            {
                'id': 'photo-walk-1127',
                'title': '야간 출사 & 보정 워크숍',
                'description': '근처 산책 후 사진 보정 팁 공유.',
                'notice': '삼각대 있으시면 챙겨오세요.',
                'start_at': datetime(2026, 11, 27, 19, 0, tzinfo=KST),
                'end_at': datetime(2026, 11, 27, 21, 0, tzinfo=KST),
                'host': users['seoyoon@example.com'],
                'max_participants': 6,
                'image_asset': 'assets/images/event_photo.png',
                'token': 'invite-photo-walk-1127',
            },
        ]

        for spec in reservations_spec:
            reservation, created = Reservation.objects.get_or_create(
                id=spec['id'],
                defaults={
                    'title': spec['title'],
                    'description': spec['description'],
                    'notice': spec['notice'],
                    'start_at': spec['start_at'],
                    'end_at': spec['end_at'],
                    'host': spec['host'],
                    'max_participants': spec['max_participants'],
                    'status': Reservation.Status.CONFIRMED,
                    'image_asset': spec['image_asset'],
                },
            )
            if not created and reservation.image_asset != spec['image_asset']:
                if not reservation.image_asset.startswith('http'):
                    reservation.image_asset = spec['image_asset']
                    reservation.save(update_fields=['image_asset'])
            ReservationParticipant.objects.get_or_create(
                reservation=reservation,
                user=spec['host'],
                defaults={
                    'participant_type': ReservationParticipant.ParticipantType.MEMBER,
                    'is_host': True,
                },
            )
            GuestInviteLink.objects.get_or_create(
                token=spec['token'],
                defaults={
                    'reservation': reservation,
                    'created_by': spec['host'],
                    'is_active': True,
                },
            )

        # Add a couple of member/guest participants to autumn-book-1114
        autumn = Reservation.objects.get(id='autumn-book-1114')
        ReservationParticipant.objects.get_or_create(
            reservation=autumn,
            user=users['jiho@example.com'],
            defaults={
                'participant_type': ReservationParticipant.ParticipantType.MEMBER,
                'is_host': False,
            },
        )
        ReservationParticipant.objects.get_or_create(
            reservation=autumn,
            participant_type=ReservationParticipant.ParticipantType.GUEST,
            guest_nickname='민수(게스트)',
            defaults={
                'invited_by': users['haneul@example.com'],
            },
        )

        # 1 GoodsItem
        goods_item, _ = GoodsItem.objects.get_or_create(
            name='캡슐 커피 리필 (디카페인)',
            defaults={
                'requester_name': '하늘',
                'meeting_tag': '가을 독서 모임 · 파티룸',
                'giver': '하늘',
                'given_date': '2026.11.14',
                'receiver': '지호',
                'receiver_user': users['jiho@example.com'],
                'received_date': '미수령',
                'description': '모임에서 함께 마실 디카페인 캡슐 커피입니다.',
                'photo_assets': ['assets/images/event_coffee.png'],
                'created_by': users['haneul@example.com'],
                'is_verified': False,
            },
        )
        if goods_item.receiver_user_id is None:
            goods_item.receiver_user = users['jiho@example.com']
            goods_item.save(update_fields=['receiver_user'])
        if not goods_item.receivers.exists():
            goods_item.receivers.add(users['jiho@example.com'])

        # 3 TempUseItems
        temp_uses = [
            ('빔프로젝터', '지민', '11/14 14:00–16:00', False, '가을 독서 모임 발표용 빔프로젝터 사용'),
            ('블루투스 스피커', '서윤', '11/14 19:00–21:30', False, '저녁 러닝 후 뒤풀이 음악 재생'),
            ('보드게임 세트', '지호', '11/18 19:30–22:00', True, '수요일 모임 후 보드게임 사용'),
        ]
        for title, user_name, time_label, is_completed, detail_purpose in temp_uses:
            TempUseItem.objects.get_or_create(
                title=title,
                user_name=user_name,
                defaults={
                    'time_label': time_label,
                    'detail_purpose': detail_purpose,
                    'is_completed': is_completed,
                    'created_by': users['jimin@example.com'],
                },
            )

        # 3 Sample Notices
        notices_spec = [
            {
                'title': '[필독] 파티룸 예약 및 취소 안내',
                'content': '예약은 현재 시각 이후 날짜만 생성할 수 있으며, 시간대가 겹치는 중복 예약은 자동으로 차단됩니다.\n\n모임 종료 전까지 게스트 초대 링크로 비회원 친구도 초대할 수 있습니다.',
                'category': Notice.Category.RESERVATION,
                'is_pinned': True,
                'photo_assets': [],
                'author': users['jimin@example.com'],
            },
            {
                'title': '파티룸 이용 수칙 및 퇴실 정리 안내',
                'content': '1. 이용 후 쓰레기는 분리수거함에 정리해주세요.\n2. 냉난방기 및 조명 전원을 반드시 꺼주세요.\n3. 실내 흡연 및 과도한 소음은 삼가주세요.',
                'category': Notice.Category.RULES,
                'is_pinned': False,
                'photo_assets': [],
                'author': users['jimin@example.com'],
            },
            {
                'title': '빔프로젝터 및 음향 장비 사용 안내',
                'content': '빔프로젝터 HDMI 케이블은 거실 서랍에 비치되어 있습니다.\n사용 후 리모컨과 케이블을 원위치에 보관해주세요.',
                'category': Notice.Category.FACILITY,
                'is_pinned': False,
                'photo_assets': [],
                'author': users['jimin@example.com'],
            },
        ]
        for nspec in notices_spec:
            Notice.objects.get_or_create(
                title=nspec['title'],
                defaults=nspec,
            )

        # Idempotent demo signup invite codes (duration-based, no usage-count limit)
        SignupInviteCode.objects.get_or_create(
            code='NEWCHISAN',
            defaults={
                'target_role': SignupInviteCode.TargetRole.GENERAL,
                'memo': '카톡방 공지용',
                'expires_at': None,
                'is_active': True,
                'created_by': users['jimin@example.com'],
            },
        )
        SignupInviteCode.objects.get_or_create(
            code='GUEST7DAY',
            defaults={
                'target_role': SignupInviteCode.TargetRole.GENERAL,
                'memo': '외부 지인 7일 초대용',
                'expires_at': timezone.now() + timedelta(days=7),
                'is_active': True,
                'created_by': users['jimin@example.com'],
            },
        )
        member_code, _ = SignupInviteCode.objects.get_or_create(
            code='MEMBER30D',
            defaults={
                'target_role': SignupInviteCode.TargetRole.MEMBERSHIP,
                'memo': '멤버십 전용 가입 코드',
                'expires_at': timezone.now() + timedelta(days=30),
                'is_active': True,
                'created_by': users['jimin@example.com'],
            },
        )
        if member_code.target_role != SignupInviteCode.TargetRole.MEMBERSHIP:
            member_code.target_role = SignupInviteCode.TargetRole.MEMBERSHIP
            member_code.save(update_fields=['target_role'])

        self.stdout.write(self.style.SUCCESS('Seeded demo data successfully.'))
