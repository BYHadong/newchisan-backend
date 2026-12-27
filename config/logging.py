from __future__ import annotations

from datetime import date, datetime
import logging
from pathlib import Path
import re
import sys
import threading
import traceback
from typing import Callable, Literal
from zoneinfo import ZoneInfo

from django.conf import settings

KST = ZoneInfo('Asia/Seoul')
LogStage = Literal['info', 'warning', 'error']

LOG_LINE_REGEX = re.compile(
    r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{4} >> "[^"]+" >> ".*"$'
)
_LOG_FILENAME_DATE_RE = re.compile(
    r'^(\d{4})[_-](\d{2})[_-](\d{2})_(?:info|warning|error)(?:_\d+)?\.log$'
)

_BEARER_RE = re.compile(
    r'\b(Bearer|JWT)\s+[A-Za-z0-9._~+/-]+=*',
    flags=re.IGNORECASE,
)
_RAW_JWT_RE = re.compile(
    r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b'
)
_SENSITIVE_KEY_PATTERN = (
    r'(?:password|passwd|pwd|client[_-]?secret|secret|api[_-]?key|access[_-]?token|'
    r'refresh[_-]?token|auth[_-]?token|invite[_-]?token|token|authorization|'
    r'invite[_-]?code|signup[_-]?code|guest[_-]?pin[_-]?hash|guest[_-]?pin|pin)'
)
_QUOTED_KV_RE = re.compile(
    rf'(["\']?{_SENSITIVE_KEY_PATTERN}["\']?\s*[:=]\s*)(["\'])([^"\']*)\2',
    flags=re.IGNORECASE,
)
_COLON_UNQUOTED_KV_RE = re.compile(
    rf'(["\']?{_SENSITIVE_KEY_PATTERN}["\']?\s*:\s*)(?!\[REDACTED\]|Bearer\b|JWT\b|ErrorDetail\(|None\b|null\b|true\b|false\b|[\[\{{])([^\s,;&"\')\]}}]+)',
    flags=re.IGNORECASE,
)
_UNQUOTED_KV_RE = re.compile(
    rf'\b({_SENSITIVE_KEY_PATTERN})\s*=\s*([^\s,;&"\')\]}}]+)',
    flags=re.IGNORECASE,
)

_STAGE_ALIASES: dict[str, LogStage] = {
    'debug': 'info',
    'info': 'info',
    'warning': 'warning',
    'warn': 'warning',
    'warring': 'warning',
    'error': 'error',
    'critical': 'error',
    'fatal': 'error',
}


def normalize_log_stage(stage: str | int) -> LogStage:
    """Normalize log level/stage (including `warn`, `warring`, `CRITICAL`) to canonical stage."""
    if isinstance(stage, int):
        if stage >= logging.ERROR:
            return 'error'
        if stage >= logging.WARNING:
            return 'warning'
        return 'info'
    key = str(stage).strip().lower()
    if key in _STAGE_ALIASES:
        return _STAGE_ALIASES[key]
    raise ValueError(f'Unsupported log stage: {stage!r}')


def escape_log_field(value: str) -> str:
    """Escape backslashes, double quotes, CR, and LF so every entry stays on one single line."""
    return (
        str(value)
        .replace('\\', '\\\\')
        .replace('"', '\\"')
        .replace('\r', '\\r')
        .replace('\n', '\\n')
    )


def redact_sensitive_data(text: str) -> str:
    """Scrub tokens, JWTs, passwords, API keys, secrets, query params, and PINs before writing logs."""
    scrubbed = _BEARER_RE.sub(r'\1 [REDACTED]', str(text))
    scrubbed = _RAW_JWT_RE.sub('[REDACTED_JWT]', scrubbed)
    scrubbed = _QUOTED_KV_RE.sub(r'\1\2[REDACTED]\2', scrubbed)
    scrubbed = _COLON_UNQUOTED_KV_RE.sub(r'\1[REDACTED]', scrubbed)
    scrubbed = _UNQUOTED_KV_RE.sub(r'\1=[REDACTED]', scrubbed)
    return scrubbed


def _normalize_timestamp(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(KST)
    return dt


def format_structured_log_line(
    timestamp: datetime,
    function_name: str,
    message: str,
    *,
    redact: bool = True,
) -> str:
    """Format a single-line UTF-8 structured log entry (`YYYY-MM-dd HH:mm:ss.ffff >> "fn" >> "msg"`)."""
    local_dt = _normalize_timestamp(timestamp)
    ffff = f'{local_dt.microsecond // 100:04d}'
    ts = f'{local_dt:%Y-%m-%d %H:%M:%S}.{ffff}'
    raw_fn = (str(function_name) if function_name is not None else '').strip() or '<unknown>'
    safe_fn = escape_log_field(raw_fn)
    raw_msg = str(message) if message is not None else ''
    cleaned_msg = redact_sensitive_data(raw_msg) if redact else raw_msg
    safe_msg = escape_log_field(cleaned_msg)
    return f'{ts} >> "{safe_fn}" >> "{safe_msg}"'


class StructuredFileLogger:
    """
    Deterministic, thread-safe, 3-level (`info`, `warning`, `error`) daily structured file logger.

    - Format: `YYYY-MM-dd HH:mm:ss.ffff >> "<functionName>" >> "<message>"`
    - Files: `YYYY_MM_dd_info.log`, `YYYY_MM_dd_warning.log`, `YYYY_MM_dd_error.log`
    - Strict lazy creation: never pre-creates `warning` or `error` files on init, startup, or rollover.
    """

    def __init__(
        self,
        log_dir: str | Path,
        clock: Callable[[], datetime] | None = None,
        *,
        retention_days: int | None = None,
        max_bytes: int | None = None,
        redact: bool = True,
    ) -> None:
        self._log_dir = Path(log_dir)
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(KST))
        self._lock = threading.Lock()
        self._retention_days = retention_days
        self._max_bytes = max_bytes
        self._redact = redact
        self._last_pruned_date: str | None = None

    def info(self, function_name: str, message: str) -> None:
        self._write('info', function_name, message)

    def warning(self, function_name: str, message: str) -> None:
        self._write('warning', function_name, message)

    def warn(self, function_name: str, message: str) -> None:
        self._write('warning', function_name, message)

    def error(
        self,
        function_name: str,
        message: str,
        exc: BaseException | None = None,
    ) -> None:
        detail = f'{message} | {type(exc).__name__}: {exc}' if exc is not None else message
        self._write('error', function_name, detail)

    def log(
        self,
        stage: str | int,
        function_name: str,
        message: str,
        exc: BaseException | None = None,
    ) -> None:
        try:
            canonical = normalize_log_stage(stage)
        except Exception as err:
            print(f'[StructuredFileLogger] invalid stage ({stage!r}): {err}', file=sys.stderr)
            return
        detail = (
            f'{message} | {type(exc).__name__}: {exc}'
            if (exc is not None and canonical == 'error')
            else message
        )
        self._write(canonical, function_name, detail)

    def flush(self) -> None:
        with self._lock:
            return

    def close(self) -> None:
        self.flush()

    def _prune_expired_files(self, current_day: date) -> None:
        if not self._retention_days or self._retention_days <= 0:
            return
        for path in self._log_dir.glob('*.log'):
            match = _LOG_FILENAME_DATE_RE.match(path.name)
            if not match:
                continue
            try:
                file_day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                if (current_day - file_day).days > self._retention_days:
                    path.unlink(missing_ok=True)
            except OSError:
                continue

    def _resolve_target_file(self, date_prefix: str, stage: LogStage, incoming_bytes: int) -> Path:
        base = self._log_dir / f'{date_prefix}_{stage}.log'
        if not self._max_bytes or self._max_bytes <= 0:
            return base
        if not base.exists():
            return base
        base_size = base.stat().st_size
        if base_size == 0 or base_size + incoming_bytes <= self._max_bytes:
            return base
        idx = 1
        while True:
            candidate = self._log_dir / f'{date_prefix}_{stage}_{idx}.log'
            if not candidate.exists():
                return candidate
            cand_size = candidate.stat().st_size
            if cand_size == 0 or cand_size + incoming_bytes <= self._max_bytes:
                return candidate
            idx += 1

    def _write(
        self,
        level: LogStage,
        function_name: str,
        message: str,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        now = _normalize_timestamp(timestamp if timestamp is not None else self._clock())
        line = (
            format_structured_log_line(now, function_name, message, redact=self._redact) + '\n'
        )
        date_prefix = f'{now:%Y_%m_%d}'
        fallback_target = self._log_dir / f'{date_prefix}_{level}.log'
        encoded_len = len(line.encode('utf-8'))
        try:
            with self._lock:
                self._log_dir.mkdir(parents=True, exist_ok=True)
                if (
                    self._retention_days
                    and self._retention_days > 0
                    and date_prefix != self._last_pruned_date
                ):
                    self._last_pruned_date = date_prefix
                    self._prune_expired_files(now.date())
                target = self._resolve_target_file(date_prefix, level, encoded_len)
                with target.open('a', encoding='utf-8') as fp:
                    fp.write(line)
                    if level in ('warning', 'error'):
                        fp.flush()
        except Exception as io_err:
            print(
                f'[StructuredFileLogger] write failed ({fallback_target}): {io_err}',
                file=sys.stderr,
            )


def _extract_record_function_and_message(record: logging.LogRecord) -> tuple[str, str]:
    explicit_fn = getattr(record, 'function_name', None)
    if explicit_fn and str(explicit_fn).strip():
        func_name = str(explicit_fn).strip()
    elif record.module and record.funcName and record.funcName != '<module>':
        func_name = f'{record.module}.{record.funcName}'
    else:
        func_name = record.funcName or record.module or '<unknown>'

    message = record.getMessage()
    if record.exc_info and record.exc_info[0] is not None:
        exc_type, exc_val, exc_tb = record.exc_info
        frames = traceback.extract_tb(exc_tb) if exc_tb else []
        loc = (
            f' @ {Path(frames[-1].filename).name}:{frames[-1].lineno} in {frames[-1].name}'
            if frames
            else ''
        )
        message = f'{message} | {exc_type.__name__}: {exc_val}{loc}'
    if record.stack_info:
        compact_stack = ' -> '.join(
            part.strip() for part in str(record.stack_info).splitlines() if part.strip()
        )
        if compact_stack:
            message = f'{message} | stack={compact_stack}'
    return func_name, message


class ExactLevelFilter(logging.Filter):
    """Allow only log records matching a single exact level."""

    def __init__(self, level: int):
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno == self.level


class KSTLevelLineFormatter(logging.Formatter):
    """Format stdlib `LogRecord`s as `YYYY-MM-dd HH:mm:ss.ffff >> "<functionName>" >> "<message>"`."""

    def format(self, record: logging.LogRecord) -> str:
        local_dt = datetime.fromtimestamp(record.created, tz=KST)
        func_name, message = _extract_record_function_and_message(record)
        return format_structured_log_line(local_dt, func_name, message, redact=True)


class DailyLevelFileHandler(logging.Handler):
    """Lazy daily file handler writing to `<LOG_DIR>/YYYY_MM_dd_<stage>.log` in Asia/Seoul."""

    def __init__(
        self,
        level_name: str,
        log_dir: str | Path | None = None,
        clock: Callable[[], datetime] | None = None,
        retention_days: int | None = None,
        max_bytes: int | None = None,
        level: int | str = logging.NOTSET,
    ):
        super().__init__(level=level)
        self.level_name: LogStage = normalize_log_stage(level_name)
        self.log_dir = Path(log_dir) if log_dir is not None else None
        self.clock = clock
        self.retention_days = retention_days
        self.max_bytes = max_bytes
        self._write_lock = threading.Lock()
        self._loggers_by_dir: dict[Path, StructuredFileLogger] = {}

    def _resolve_log_dir(self) -> Path:
        if self.log_dir is not None:
            return self.log_dir
        configured = getattr(settings, 'LOG_DIR', None)
        if configured:
            return Path(configured)
        return Path(settings.BASE_DIR) / 'logs'

    def _resolve_retention_days(self) -> int | None:
        if self.retention_days is not None:
            return self.retention_days
        return getattr(settings, 'LOG_RETENTION_DAYS', None)

    def _resolve_max_bytes(self) -> int | None:
        if self.max_bytes is not None:
            return self.max_bytes
        return getattr(settings, 'LOG_MAX_BYTES', None)

    def _get_structured_logger(self, target_dir: Path) -> StructuredFileLogger:
        with self._write_lock:
            writer = self._loggers_by_dir.get(target_dir)
            retention = self._resolve_retention_days()
            max_bytes = self._resolve_max_bytes()
            if (
                writer is None
                or writer._retention_days != retention
                or writer._max_bytes != max_bytes
            ):
                writer = StructuredFileLogger(
                    target_dir,
                    clock=self.clock,
                    retention_days=retention,
                    max_bytes=max_bytes,
                )
                self._loggers_by_dir[target_dir] = writer
            return writer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            target_dir = self._resolve_log_dir()
            writer = self._get_structured_logger(target_dir)
            ts = (
                self.clock()
                if self.clock is not None
                else datetime.fromtimestamp(record.created, tz=KST)
            )
            func_name, message = _extract_record_function_and_message(record)
            writer._write(self.level_name, func_name, message, timestamp=ts)
        except Exception as err:
            print(f'[DailyLevelFileHandler] emit failed: {err}', file=sys.stderr)

    def flush(self) -> None:
        with self._write_lock:
            writers = list(self._loggers_by_dir.values())
        for writer in writers:
            writer.flush()

    def close(self) -> None:
        self.flush()
        super().close()
