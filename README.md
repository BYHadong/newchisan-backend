# 뉴치산 백엔드 (Django 6.1 + DRF + PostgreSQL 16)

뉴치산 통합관리 프로그램의 REST API 백엔드입니다. Django 6.1.4, Django REST Framework, SimpleJWT, PostgreSQL 16, Pillow(WebP 변환)/GCS 업로드, `drf-spectacular`(OpenAPI/Swagger), `StructuredFileLogger`로 구성되어 있습니다.

- **라이브 API URL (Google Cloud Run)**: https://newchisan-backend-62brlvqeqq-du.a.run.app
- **Health Check**: https://newchisan-backend-62brlvqeqq-du.a.run.app/api/health/
- **Swagger UI**: https://newchisan-backend-62brlvqeqq-du.a.run.app/api/docs/
- **ReDoc**: https://newchisan-backend-62brlvqeqq-du.a.run.app/api/redoc/

## 기술 스택 및 앱 구조

- **Runtime / Framework**: Python `3.13`, `django==6.1.4`, `djangorestframework==3.18.3`
- **Auth**: `djangorestframework-simplejwt==5.5.1` (Access 60분 / Refresh 7일 JWT)
- **Database**: PostgreSQL 16 (`postgres:16-alpine`, `psycopg==3.3.9`)
- **Image / Storage**: `pillow==13.0.0` (WebP 변환·검증), `google-cloud-storage==3.18.2` (미설정 시 로컬 `MEDIA_ROOT`)
- **API Docs**: `drf-spectacular==0.30.0` (`/api/schema/`, `/api/docs/`, `/api/redoc/`)
- **WSGI / Static**: `gunicorn==27.0.1`, `whitenoise==6.12.0`

```text
backend/
├── accounts/          # 커스텀 User 모델 (ADMIN|MEMBERSHIP|GENERAL), JWT 인증, 멘션 검색, 관리자 등급 API
├── reservations/      # 예약 CRUD, select_for_update() 중복 차단, 모집 마감 토글, 게스트 초대/PIN 신청·취소
├── community/         # 물품 장부(GoodsItem), 임시 사용(TempUseItem), 이미지 업로드(WebP/GCS)
├── config/            # settings, urls, logging(StructuredFileLogger), exceptions, middleware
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
GCS_BUCKET_NAME=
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
| **Uploads** | `POST /api/uploads/image/` | 이미지 업로드 검증(최대 20MB) 및 WebP 변환/저장(GCS 또는 로컬) | `IsAuthenticated` |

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

## 테스트 및 검증 (`40/40 통과`)

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test --noinput --verbosity=2
```

- `accounts`, `reservations`, `community`, `config`(구조화 로거·마스킹·지연 생성·DRF 예외 핸들러) **40/40 테스트 통과**

## CI/CD 배포 (GitHub Actions → Google Cloud Run)

`main` 브랜치에 푸시하면 `.github/workflows/deploy.yml`이 다음 단계를 자동 수행합니다.
1. `postgres:16-alpine` 서비스 컨테이너에서 `manage.py check` 및 `manage.py test` 실행
2. Artifact Registry Docker 이미지 빌드/푸시 → Cloud Run (`newchisan-backend`, `asia-northeast3`) 배포
3. `/api/health/` HTTP 스모크 체크
