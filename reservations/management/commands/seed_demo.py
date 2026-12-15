from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User
from community.models import GoodsItem, TempUseItem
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
                'image_asset': 'assets/images/book.png',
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
                'image_asset': 'assets/images/run.png',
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
                'image_asset': 'assets/images/study.png',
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
                'image_asset': 'assets/images/coffee.png',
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
                'image_asset': 'assets/images/movie.png',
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
                'image_asset': 'assets/images/photo.png',
                'token': 'invite-photo-walk-1127',
            },
        ]

        for spec in reservations_spec:
            reservation, _ = Reservation.objects.get_or_create(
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
        GoodsItem.objects.get_or_create(
            name='캡슐 커피 리필 (디카페인)',
            defaults={
                'requester_name': '하늘',
                'created_by': users['haneul@example.com'],
                'is_verified': False,
            },
        )

        # 3 TempUseItems
        temp_uses = [
            ('빔프로젝터', '지민', '11/14 14:00–16:00', False),
            ('블루투스 스피커', '서윤', '11/14 19:00–21:30', False),
            ('보드게임 세트', '지호', '11/18 19:30–22:00', True),
        ]
        for title, user_name, time_label, is_completed in temp_uses:
            TempUseItem.objects.get_or_create(
                title=title,
                user_name=user_name,
                defaults={
                    'time_label': time_label,
                    'is_completed': is_completed,
                    'created_by': users['jimin@example.com'],
                },
            )

        self.stdout.write(self.style.SUCCESS('Seeded demo data successfully.'))
