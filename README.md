# 뉴치산 백엔드 (Django 6.1 + DRF + PostgreSQL 16)

뉴치산 통합관리 프로그램의 REST API 백엔드입니다. Django 6.1, Django REST Framework, SimpleJWT, PostgreSQL 16, `drf-spectacular`(OpenAPI/Swagger)로 구성되어 있습니다.

## 기술 스택 및 앱 구조
- **Framework**: Django 6.1, Django REST Framework
- **Auth**: `djangorestframework-simplejwt` (Access / Refresh JWT)
- **Database**: PostgreSQL 16 (`postgres:16-alpine`)
- **API Docs**: `drf-spectacular` (`/api/schema/`, `/api/docs/`, `/api/redoc/`)

```text
backend/
├── accounts/          # 커스텀 User 모델 (ADMIN|MEMBERSHIP|GENERAL), JWT 인증, 관리자 회원 등급 API
├── reservations/      # 예약 CRUD, select_for_update() 중복 방지, 참여/나가기, 게스트 초대 링크
├── community/         # 물품 장부(GoodsItem), 임시 사용(TempUseItem) API
├── config/            # Django settings, root urls
├── docker-compose.yml # PostgreSQL 16 컨테이너 설정
├── .env.example       # 환경 변수 템플릿
└── manage.py
```

## 환경 변수 (`.env`)
`.env.example`을 복사하여 `.env`를 생성합니다.
```ini
SECRET_KEY=django-insecure-change-me-in-production
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1

DB_NAME=newchisan
DB_USER=newchisan
DB_PASSWORD=newchisan_dev_pw
DB_HOST=localhost
DB_PORT=5432

CORS_ALLOWED_ORIGINS=http://localhost:3000,http://localhost:8080
```

## 설치 및 실행 가이드
### 1. PostgreSQL 컨테이너 실행
```powershell
docker compose up -d
```

### 2. 마이그레이션 및 데모 데이터 시드
```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
```

`seed_demo` 실행 시 생성되는 데모 계정(공통 비밀번호: `newchisan1234!`):
- `jimin@example.com` (`ADMIN`)
- `haneul@example.com` (`MEMBERSHIP`)
- `seoyoon@example.com` (`MEMBERSHIP`)
- `eunbyeol@example.com` (`MEMBERSHIP`)
- `jiho@example.com` (`GENERAL`)

### 3. 개발 서버 실행 및 API 문서 확인
```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```
- **Swagger UI**: `http://127.0.0.1:8000/api/docs/`
- **ReDoc**: `http://127.0.0.1:8000/api/redoc/`
- **OpenAPI Schema**: `http://127.0.0.1:8000/api/schema/`

---

## 주요 API 엔드포인트 및 권한

| 도메인 | 메서드 & 경로 | 설명 | 권한 |
| :--- | :--- | :--- | :--- |
| **Auth** | `POST /api/auth/signup/` | 회원가입 (`GENERAL` 기본 부여) | `AllowAny` |
| **Auth** | `POST /api/auth/login/` | JWT Access/Refresh 토큰 발급 | `AllowAny` |
| **Auth** | `POST /api/auth/refresh/` | Access 토큰 재발급 | `AllowAny` |
| **Auth** | `GET /api/auth/me/` | 내 프로필 및 역할 조회 | `IsAuthenticated` |
| **Admin** | `GET /api/admin/users/` | 전체 회원 목록 조회 | `ADMIN` |
| **Admin** | `PATCH /api/admin/users/{id}/role/` | 회원 등급 변경 | `ADMIN` |
| **Reservations** | `GET /api/reservations/` | 예약 목록 조회 | `IsAuthenticated` |
| **Reservations** | `POST /api/reservations/` | 예약 생성 (중복 시간 차단) | `MEMBERSHIP`, `ADMIN` |
| **Reservations** | `PATCH / DELETE /api/reservations/{id}/` | 예약 수정 / 삭제 | 주최자 또는 `ADMIN` |
| **Reservations** | `POST /api/reservations/{id}/join/` | 예약 참여 | `IsAuthenticated` |
| **Reservations** | `POST /api/reservations/{id}/leave/` | 예약 나가기 | `IsAuthenticated` |
| **Invites** | `POST /api/reservations/{id}/invites/` | 게스트 초대 링크 생성 | 해당 예약 참여자 또는 `ADMIN` |
| **Invites** | `GET /api/invites/{token}/` | 초대 링크 상세 조회 | `AllowAny` |
| **Invites** | `POST /api/invites/{token}/join/` | 비회원 게스트 참여 (`GUEST`) | `AllowAny` |
| **Community** | `GET / POST /api/goods/` | 물품 장부 목록 / 등록 | `IsAuthenticated` |
| **Community** | `POST /api/goods/{id}/verify/` | 물품 확인 처리 | `IsAuthenticated` |
| **Community** | `POST /api/goods/{id}/complete/` | 물품 완료 처리 | `IsAuthenticated` |
| **Community** | `GET / POST /api/temp-uses/` | 임시 사용 목록 / 등록 | `IsAuthenticated` |
| **Community** | `POST /api/temp-uses/{id}/complete/` | 임시 사용 완료 처리 | `IsAuthenticated` |

---

## 핵심 도메인 로직: 예약 시간 중복 차단
`reservations` 앱은 동일 시간대(`start_at < existing.end_at` 및 `end_at > existing.start_at`)에 확정된 예약이 겹치는 것을 방지하기 위해 트랜잭션 내에서 `select_for_update()` 행 잠금을 사용하여 동시성 환경에서도 중복 예약을 차단합니다. 중복 시 `400 Bad Request`(`해당 시간대에 이미 확정된 예약이 존재합니다.`)를 반환합니다.

## 테스트 실행
```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
```
(`accounts`, `reservations`, `community` 총 7개 테스트 통과 확인)
