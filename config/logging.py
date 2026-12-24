from datetime import datetime
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings

KST = ZoneInfo('Asia/Seoul')


class ExactLevelFilter(logging.Filter):
    """Allow only log records matching a single exact level."""

    def __init__(self, level: int):
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno == self.level


class KSTLevelLineFormatter(logging.Formatter):
    """Format logs as `HH:mm:ss.ffff >> <function name> >> <English message>` in Asia/Seoul."""

    def format(self, record: logging.LogRecord) -> str:
        local_dt = datetime.fromtimestamp(record.created, tz=KST)
        timestamp = f'{local_dt:%H:%M:%S}.{local_dt.microsecond // 100:04d}'
        func_name = record.funcName or '<module>'
        message = record.getMessage()
        line = f'{timestamp} >> {func_name} >> {message}'
        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            line = f'{line}\n{exc_text}'
        if record.stack_info:
            line = f'{line}\n{self.formatStack(record.stack_info)}'
        return line


class DailyLevelFileHandler(logging.Handler):
    """Lazy daily file handler writing to `<LOG_DIR>/yyyy-MM-dd_<level>.log` in Asia/Seoul."""

    def __init__(self, level_name: str, log_dir: str | Path | None = None, level=logging.NOTSET):
        super().__init__(level=level)
        self.level_name = level_name
        self.log_dir = Path(log_dir) if log_dir is not None else None

    def _resolve_log_dir(self) -> Path:
        if self.log_dir is not None:
            return self.log_dir
        configured = getattr(settings, 'LOG_DIR', None)
        if configured:
            return Path(configured)
        return Path(settings.BASE_DIR) / 'logs'

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            local_dt = datetime.fromtimestamp(record.created, tz=KST)
            target_dir = self._resolve_log_dir()
            target_dir.mkdir(parents=True, exist_ok=True)
            log_path = target_dir / f'{local_dt:%Y-%m-%d}_{self.level_name}.log'
            with self.lock:
                with open(log_path, 'a', encoding='utf-8') as stream:
                    stream.write(msg + '\n')
        except Exception:
            self.handleError(record)
