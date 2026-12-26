# 뉴치산 백엔드 (Django 6.1 + DRF + PostgreSQL 16)

뉴치산 통합관리 프로그램의 REST API 백엔드입니다. Django 6.1.4, Django REST Framework, SimpleJWT, PostgreSQL 16, Pillow(WebP 변환)/GCS 업로드, `drf-spectacular`(OpenAPI/Swagger), `StructuredFileLogger`로 구성되어 있습니다.

- **라이브 API URL (Google Cloud Run Tokyo · `asia-northeast1`)**: https://newchisan-backend-62brlvqeqq-an.a.run.app
- **Health Check**: https://newchisan-backend-62brlvqeqq-an.a.run.app/api/health/
- **Swagger UI**: https://newchisan-backend-62brlvqeqq-an.a.run.app/api/docs/
- **ReDoc**: https://newchisan-backend-62brlvqeqq-an.a.run.app/api/redoc/
- **Media CDN (Cloudflare R2)**: https://pub-583d94bc3c2748d09d47c25eb0c285f2.r2.dev

> 기존 서울 리전(`asia-northeast3`, `*-du.a.run.app`) Cloud Run 서비스·Artifact Registry·GCS 버킷은 모두 폐기(삭제)되었습니다.

## 기술 스택 및 앱 구조

- **Runtime / Framework**: Python `3.13`, `django==6.1.4`, `djangorestframework==3.18.3`
- **Auth & Throttling**: `djangorestframework-simplejwt==5.5.1` (Access 60분 / Refresh 7일 JWT), DRF Throttling (`anon`/`user`/`auth`/`invite`/`upload`)
- **Database**: Supabase Free Tier PostgreSQL 16 (로컬: `postgres:16-alpine`, `psycopg==3.3.9`)
- **Image / Storage**: `pillow==13.0.0` (WebP 변환·검증), `boto3==1.45.8` (Cloudflare R2 S3 호환, `community/storage.py`에서 R2 → GCS → 로컬 `MEDIA_ROOT` 폴백)
- **API Docs**: `drf-spectacular==0.30.0` (`/api/schema/`, `/api/docs/`, `/api/redoc/`)
- **WSGI / Static**: `gunicorn==27.0.1` (`--workers 2 --threads 4`), `whitenoise==6.12.0`

```text
backend/
├── accounts/          # 커스텀 User 모델 (ADMIN|MEMBERSHIP|GENERAL), JWT 인증, 멘션 검색, 관리자 등급 API
├── reservations/      # 예약 CRUD, select_for_update() 중복 차단, 모집 마감 토글, 게스트 초대/PIN 신청·취소
├── community/         # 물품 장부(GoodsItem), 임시 사용(TempUseItem), 이미지 업로드/스토리지(storage.py)
│   └── management/commands/cleanup_media.py  # R2 고아 미디어 정리 커맨드
├── config/            # settings, urls, logging(StructuredFileLogger), exceptions, middleware
├── infra/
│   ├── ar_cleanup_policy.json   # Artifact Registry 이미지 keepCount: 2 정리 정책
│   └── billing_kill_switch/     # 월 ₩3,000 초과 시 Cloud Run allUsers invoker 회수 Gen2 함수
├── .github/workflows/
│   ├── deploy.yml         # 테스트 + Tokyo Cloud Run 자동 배포
│   ├── keepalive.yml      # Supabase Free Tier 절전 방지
│   └── cleanup-media.yml  # R2 고아 미디어 주기 정리
├── docker-compose.yml # PostgreSQL 16 컨테이너 설정
├── Dockerfile         # python:3.13-slim + collectstatic + migrate + gunicorn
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
CORS_ALLOW_CLOUDFLARE_PAGES=true

# Cloudflare R2 (Layer 5 · 미설정 시 GCS -> 로컬 MEDIA_ROOT 폴백)
R2_ACCOUNT_ID=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET_NAME=newchisan-media
R2_PUBLIC_BASE_URL=https://pub-583d94bc3c2748d09d47c25eb0c285f2.r2.dev

LOG_DIR=logs
LOG_RETENTION_DAYS=30
```

## 설치 및 실행 가이드

```powershell
# 1) PostgreSQL 16 컨테이너 실행
docker compose up -d

# 2) 마이그레이션 및 데모 데이터 시드
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo

# 3) 개발 서버 실행
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

`seed_demo` 데모 계정 (공통 비밀번호: `newchisan1234!`):
- `jimin@example.com` (`ADMIN`)
- `haneul@example.com` (`MEMBERSHIP`)
- `seoyoon@example.com` (`MEMBERSHIP`)
- `eunbyeol@example.com` (`MEMBERSHIP`)
- `jiho@example.com` (`GENERAL`)

---

## 주요 API 엔드포인트 및 권한

| 도메인 | 메서드 & 경로 | 설명 | 권한 |
| :--- | :--- | :--- | :--- |
| **Health** | `GET /api/health/` | DB 연결 상태 확인 (`{"status": "ok", "db": "ok"}`) | `AllowAny` |
| **Auth** | `POST /api/auth/signup/` | 회원가입 (`GENERAL` 기본 부여) | `AllowAny` |
| **Auth** | `POST /api/auth/login/` | JWT Access/Refresh 토큰 발급 | `AllowAny` |
| **Auth** | `POST /api/auth/refresh/` | Access 토큰 재발급 | `AllowAny` |
| **Auth** | `GET /api/auth/me/` | 내 프로필 및 역할 조회 | `IsAuthenticated` |
| **Users** | `GET /api/users/mentions/` | 물품 장부 `@멘션` 자동완성 사용자 목록 | `IsAuthenticated` |
| **Admin** | `GET /api/admin/users/` | 전체 회원 목록 조회 | `ADMIN` |
| **Admin** | `PATCH /api/admin/users/{id}/role/` (및 `/api/admin/users/{id}/`) | 회원 등급 변경 | `ADMIN` |
| **Reservations** | `GET /api/reservations/` | 예약 목록 조회 | `IsAuthenticated` |
| **Reservations** | `POST /api/reservations/` | 예약 생성 (중복 시간 차단) | `MEMBERSHIP`, `ADMIN` |
| **Reservations** | `GET / PATCH / DELETE /api/reservations/{id}/` | 예약 상세/수정(모집 마감 토글 포함)/삭제 | 주최자 또는 `ADMIN` |
| **Reservations** | `POST /api/reservations/{id}/join/` | 예약 참여 | `IsAuthenticated` |
| **Reservations** | `POST /api/reservations/{id}/leave/` | 예약 나가기 | `IsAuthenticated` |
| **Reservations** | `DELETE /api/reservations/{id}/participants/{participant_id}/` | 참가자 제외 | 주최자 또는 `ADMIN` |
| **Invites** | `POST /api/reservations/{id}/invites/` | 게스트 초대 링크 생성 | 해당 예약 참여자 또는 `ADMIN` |
| **Invites** | `GET /api/invites/{token}/` | 초대 링크 상세 조회 | `AllowAny` |
| **Invites** | `POST /api/invites/{token}/join/` | 비회원 게스트 참여 (닉네임 + 4자리 PIN) | `AllowAny` |
| **Invites** | `POST /api/invites/{token}/cancel/` | 비회원 게스트 신청 취소 (닉네임 + 4자리 PIN) | `AllowAny` |
| **Community** | `GET / POST /api/goods/` | 물품 장부 목록 / 등록 | `IsAuthenticated` |
| **Community** | `GET / PATCH / DELETE /api/goods/{id}/` | 물품 장부 상세 / 수정 / 삭제 | `IsAuthenticated` |
| **Community** | `POST /api/goods/{id}/verify/` | 물품 수령 인증 처리 | `IsAuthenticated` |
| **Community** | `GET / POST /api/temp-uses/` | 임시 사용 목록 / 등록 | `IsAuthenticated` |
| **Community** | `GET / PATCH / DELETE /api/temp-uses/{id}/` | 임시 사용 상세 / 수정(완료 건 일정 변경 시 상태 리셋) / 삭제 | `IsAuthenticated` |
| **Community** | `POST /api/temp-uses/{id}/complete/` | 임시 사용 완료 처리 | `IsAuthenticated` |
| **Uploads** | `POST /api/uploads/image/` | 이미지 업로드 검증(최대 20MB) 및 WebP 변환/저장(R2 → GCS → 로컬) | `IsAuthenticated` |

---

## 구조화 로깅 (`StructuredFileLogger`) 및 예외 처리

- **모듈**: `config/logging.py`, `config/exceptions.py`, `config/middleware.py`
- **파일 규칙**: KST 기준 일별 `logs/YYYY_MM_dd_[info|warning|error].log`
- **지연 생성(Lazy Creation)**: `warning` 및 `error` 로그 파일은 해당 레벨 이벤트가 실제 발생하기 전까지 생성하지 않습니다.
- **포맷**: `YYYY-MM-dd HH:mm:ss.ffff >> "<functionName>" >> "<message>"` (단일 라인 UTF-8, `info_only`/`warning_only` 정확한 레벨 분리)
- **민감정보 마스킹**: `Bearer`/`JWT` 토큰, 비밀번호, `api_key`, `invite_token`, `guest_pin` 등 자동 `[REDACTED]` 처리
- **DRF 예외 핸들러 (`config.exceptions.custom_exception_handler`)**: 처리된 `4xx`는 `warning`, 미처리/`5xx` 예외는 `error` 레벨로 뷰/메서드명과 함께 기록합니다.

## 핵심 도메인 로직

- **예약 시간 중복 차단**: 트랜잭션 내 `select_for_update()` 행 잠금을 사용하여 동시성 환경에서도 겹치는 시간대 예약을 차단(`400 Bad Request`)합니다.
- **TempUse 자동 상태 전환**: KST 분 단위로 예정/사용 중/사용 완료 상태를 계산하며, 완료 처리된 항목의 일정을 미래로 재조정하면 상태를 자동으로 리셋합니다.

## 5계층 방어 설정 (Throttling · R2 · Kill-Switch)

- **DRF Throttling (`config/settings.py`)**:
  - `AnonRateThrottle`: `20/minute`
  - `UserRateThrottle`: `120/minute`
  - `ScopedRateThrottle`: `auth: 10/minute` (`LoginView`/`SignupView`), `invite: 15/minute` (`InviteJoinView`/`InviteCancelView`), `upload: 15/minute` (`ImageUploadView`)
  - 초과 시 `429 Too Many Requests` 반환 (Gunicorn `--workers 2 --threads 4` + 기본 `LocMemCache` 환경에서는 워커별 독립 버킷으로 적용됨)
- **Cloudflare R2 미디어 스토리지 (`community/storage.py`)**:
  - 우선순위: `R2` → `GCS` → 로컬 `MEDIA_ROOT`
  - `community/views.py`, `reservations/views.py` 삭제 시 `delete_media_by_url` 훅으로 R2 파일 자동 삭제
  - 고아 파일 일괄 정리: `python manage.py cleanup_media` (`.github/workflows/cleanup-media.yml`)
- **Cloud Run Tokyo 상한 및 Billing Kill-Switch (`infra/`)**:
  - Cloud Run (`asia-northeast1`): `--cpu=1 --memory=512Mi --concurrency=80 --min-instances=0 --max-instances=1`
  - Artifact Registry 정리 정책: `infra/ar_cleanup_policy.json` (`keepCount: 2`)
  - 과금 킬스위치: `infra/billing_kill_switch/` (Gen2 Cloud Function, 월 예산 `₩3,000` 50%/80%/100% 알림, Pub/Sub `billing-alerts` 연동 시 `newchisan-backend`의 `allUsers` invoker 회수)

## 테스트 및 검증 (`43/43 통과`)

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test --noinput --verbosity=2
```

- `accounts`, `reservations`, `community`, `config`(구조화 로거·마스킹·지연 생성·DRF 예외 핸들러·DRF Throttling) **43/43 테스트 통과**

## CI/CD 배포 및 운영 (GitHub Actions → Google Cloud Run Tokyo)

`main` 브랜치에 푸시하면 `.github/workflows/deploy.yml`이 다음 단계를 자동 수행합니다.
1. `postgres:16-alpine` 서비스 컨테이너에서 `manage.py check` 및 `manage.py test` 실행
2. Artifact Registry(`asia-northeast1`, `keepCount: 2`) Docker 이미지 빌드/푸시 → Cloud Run (`newchisan-backend`, `asia-northeast1`, `max-instances=1`) 배포
3. `/api/health/` HTTP 스모크 체크

추가 운영 워크플로우:
- `.github/workflows/keepalive.yml`: Supabase Free Tier 절전 방지 주기적 헬스 체크
- `.github/workflows/cleanup-media.yml`: `cleanup_media` 커맨드로 R2 고아 미디어 정리
