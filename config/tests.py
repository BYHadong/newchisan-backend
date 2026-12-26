from datetime import datetime, timedelta
import io
import logging
from pathlib import Path
import threading
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from .logging import (
    LOG_LINE_REGEX,
    DailyLevelFileHandler,
    StructuredFileLogger,
    normalize_log_stage,
)


class StructuredFileLoggerVerificationTests(SimpleTestCase):
    """Standard 6-case verification suite + guardrails for `/structured-file-logger`."""

    def test_1_exact_format_and_ffff_precision(self):
        fixed_now = datetime(2026, 12, 24, 9, 5, 3, 123400)
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(tmp_dir, clock=lambda: fixed_now)
            slogger.info('OrderService.create', 'Order payload validated')

            info_file = Path(tmp_dir) / '2026_12_24_info.log'
            self.assertTrue(info_file.exists())
            lines = info_file.read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(lines), 1)
            self.assertRegex(lines[0], LOG_LINE_REGEX)
            self.assertEqual(
                lines[0],
                '2026-12-24 09:05:03.1234 >> "OrderService.create" >> "Order payload validated"',
            )

    def test_2_strict_lazy_creation_info_only(self):
        fixed_now = datetime(2026, 12, 24, 10, 0, 0, 500)
        with TemporaryDirectory() as tmp_dir:
            log_root = Path(tmp_dir) / 'lazy_logs'
            slogger = StructuredFileLogger(log_root, clock=lambda: fixed_now)
            # Zero files or directories created on init
            self.assertFalse(log_root.exists())

            slogger.info('Boot.init', 'Step 1 started')
            slogger.info('Boot.ready', 'Step 2 finished elapsed_ms=4.20')

            self.assertTrue((log_root / '2026_12_24_info.log').exists())
            self.assertFalse((log_root / '2026_12_24_warning.log').exists())
            self.assertFalse((log_root / '2026_12_24_error.log').exists())

    def test_3_on_demand_warning_and_error_creation(self):
        fixed_now = datetime(2026, 12, 24, 11, 30, 0, 987600)
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(tmp_dir, clock=lambda: fixed_now)
            warn_path = Path(tmp_dir) / '2026_12_24_warning.log'
            err_path = Path(tmp_dir) / '2026_12_24_error.log'

            self.assertFalse(warn_path.exists())
            self.assertFalse(err_path.exists())

            slogger.warning('AuthView.login', 'Rejected invalid input')
            self.assertTrue(warn_path.exists())
            self.assertFalse(err_path.exists())
            self.assertRegex(warn_path.read_text(encoding='utf-8').strip(), LOG_LINE_REGEX)

            slogger.error('DbPool.connect', 'Connection failed', exc=RuntimeError('timeout'))
            self.assertTrue(err_path.exists())
            err_line = err_path.read_text(encoding='utf-8').strip()
            self.assertRegex(err_line, LOG_LINE_REGEX)
            self.assertIn('RuntimeError: timeout', err_line)

    def test_4_midnight_rollover_without_precreating_warning_error(self):
        current = [datetime(2026, 12, 24, 23, 59, 59, 999900)]
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(tmp_dir, clock=lambda: current[0])
            slogger.info('BatchJob.tick', 'Before midnight')
            slogger.warning('BatchJob.tick', 'Day 1 warning')

            current[0] = datetime(2026, 12, 25, 0, 0, 0, 100)
            slogger.info('BatchJob.tick', 'After midnight')

            d1_info = Path(tmp_dir) / '2026_12_24_info.log'
            d1_warn = Path(tmp_dir) / '2026_12_24_warning.log'
            d2_info = Path(tmp_dir) / '2026_12_25_info.log'
            d2_warn = Path(tmp_dir) / '2026_12_25_warning.log'
            d2_err = Path(tmp_dir) / '2026_12_25_error.log'

            self.assertTrue(d1_info.exists())
            self.assertTrue(d1_warn.exists())
            self.assertTrue(d2_info.exists())
            self.assertFalse(d2_warn.exists())
            self.assertFalse(d2_err.exists())
            self.assertIn('23:59:59.9999', d1_info.read_text(encoding='utf-8'))
            self.assertIn('00:00:00.0001', d2_info.read_text(encoding='utf-8'))

    def test_5_single_line_escaping(self):
        fixed_now = datetime(2026, 12, 24, 15, 0, 0, 0)
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(tmp_dir, clock=lambda: fixed_now)
            tricky_msg = 'line1\nline2 "quoted" \\path\rcarriage'
            slogger.info('Parser.parse\nfn', tricky_msg)
            slogger.error('Parser.fail', 'Crash', exc=ValueError('bad\nvalue "x"'))

            info_lines = (Path(tmp_dir) / '2026_12_24_info.log').read_text(
                encoding='utf-8'
            ).splitlines()
            err_lines = (Path(tmp_dir) / '2026_12_24_error.log').read_text(
                encoding='utf-8'
            ).splitlines()

            self.assertEqual(len(info_lines), 1)
            self.assertEqual(len(err_lines), 1)
            self.assertRegex(info_lines[0], LOG_LINE_REGEX)
            self.assertRegex(err_lines[0], LOG_LINE_REGEX)
            self.assertIn(r'line1\nline2 \"quoted\" \\path\rcarriage', info_lines[0])
            self.assertIn(r'ValueError: bad\nvalue \"x\"', err_lines[0])

    def test_6_concurrency_and_failure_isolation(self):
        fixed_now = datetime(2026, 12, 24, 18, 0, 0, 4200)
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(tmp_dir, clock=lambda: fixed_now)
            num_threads = 8
            writes_per_thread = 25

            def _worker(tid: int):
                for idx in range(writes_per_thread):
                    slogger.info(f'Worker.run_{tid}', f'item={idx} status=ok')

            threads = [
                threading.Thread(target=_worker, args=(t,)) for t in range(num_threads)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            slogger.flush()
            slogger.close()

            lines = (Path(tmp_dir) / '2026_12_24_info.log').read_text(
                encoding='utf-8'
            ).splitlines()
            self.assertEqual(len(lines), num_threads * writes_per_thread)
            for line in lines:
                self.assertRegex(line, LOG_LINE_REGEX)

            # Failure isolation: parent path is a regular file so mkdir/open fails on all OSes
            blocker_file = Path(tmp_dir) / 'regular_file_blocker'
            blocker_file.write_text('not a directory', encoding='utf-8')
            unwritable_dir = blocker_file / 'nested_logs'
            bad_logger = StructuredFileLogger(unwritable_dir, clock=lambda: fixed_now)

            stderr_buf = io.StringIO()
            with patch('sys.stderr', stderr_buf):
                bad_logger.info('App.start', 'Must not raise')
                bad_logger.error('App.crash', 'Still must not raise')

            self.assertIn('[StructuredFileLogger] write failed', stderr_buf.getvalue())

    def test_aliases_redaction_retention_and_size_rotation(self):
        self.assertEqual(normalize_log_stage('warn'), 'warning')
        self.assertEqual(normalize_log_stage('warring'), 'warning')
        self.assertEqual(normalize_log_stage(logging.CRITICAL), 'error')

        day_now = [datetime(2026, 12, 10, 12, 0, 0, 0)]
        with TemporaryDirectory() as tmp_dir:
            slogger = StructuredFileLogger(
                tmp_dir,
                clock=lambda: day_now[0],
                retention_days=7,
                max_bytes=160,
            )
            # Old log on Dec 10
            slogger.info('Old.job', 'seed old day')
            self.assertTrue((Path(tmp_dir) / '2026_12_10_info.log').exists())

            # Advance to Dec 24 (>7 days later): triggers retention pruning + alias + redaction + rotation
            day_now[0] = datetime(2026, 12, 24, 12, 0, 0, 0)
            slogger.log(
                'warring',
                'Auth.check',
                'password=SuperSecret123! pin=4321 Authorization: Bearer my.secret.tok',
            )
            self.assertFalse((Path(tmp_dir) / '2026_12_10_info.log').exists())

            warn_text = (Path(tmp_dir) / '2026_12_24_warning.log').read_text(encoding='utf-8')
            self.assertNotIn('SuperSecret123!', warn_text)
            self.assertNotIn('4321', warn_text)
            self.assertNotIn('my.secret.tok', warn_text)
            self.assertIn('password=[REDACTED]', warn_text)
            self.assertIn('pin=[REDACTED]', warn_text)
            self.assertIn('Bearer [REDACTED]', warn_text)

            # Exceed max_bytes=160 to trigger size-cap rotation (`_1.log`)
            for i in range(4):
                slogger.info('Bulk.trace', f'payload_chunk_{i}_' + ('x' * 60))
            self.assertTrue((Path(tmp_dir) / '2026_12_24_info.log').exists())
            self.assertTrue((Path(tmp_dir) / '2026_12_24_info_1.log').exists())

            # CRITICAL stdlib record routes to error stage
            handler = DailyLevelFileHandler(
                level_name='error', log_dir=tmp_dir, clock=lambda: day_now[0]
            )
            rec = logging.LogRecord(
                name='test',
                level=logging.CRITICAL,
                pathname=__file__,
                lineno=1,
                msg='Critical failure',
                args=(),
                exc_info=None,
            )
            rec.function_name = 'System.halt'
            handler.emit(rec)
            err_text = (Path(tmp_dir) / '2026_12_24_error.log').read_text(encoding='utf-8').strip()
            self.assertRegex(err_text, LOG_LINE_REGEX)
            self.assertIn('"System.halt"', err_text)

    def test_query_string_dict_pin_and_legacy_hyphen_pruning(self):
        day_now = [datetime(2026, 12, 24, 12, 0, 0, 0)]
        with TemporaryDirectory() as tmp_dir:
            # Seed legacy hyphenated log files older than retention window
            legacy_info = Path(tmp_dir) / '2026-12-10_info.log'
            legacy_warn = Path(tmp_dir) / '2026-12-10_warning.log'
            recent_legacy = Path(tmp_dir) / '2026-12-23_info.log'
            legacy_info.write_text('old\n', encoding='utf-8')
            legacy_warn.write_text('old warn\n', encoding='utf-8')
            recent_legacy.write_text('recent\n', encoding='utf-8')

            slogger = StructuredFileLogger(
                tmp_dir,
                clock=lambda: day_now[0],
                retention_days=7,
            )
            slogger.warning(
                'AuthAudit.inspect',
                'GET /invite?token=abc999&pin=5678&password=pw!1&secret=shh '
                'payload={"pin": 1234, "password": "hidden"} '
                "alt={'pin': '4321'} raw=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signatureXYZ",
            )

            self.assertFalse(legacy_info.exists())
            self.assertFalse(legacy_warn.exists())
            self.assertTrue(recent_legacy.exists())

            warn_text = (Path(tmp_dir) / '2026_12_24_warning.log').read_text(encoding='utf-8')
            for leaked in ('abc999', '5678', 'pw!1', 'shh', '1234', 'hidden', '4321', 'signatureXYZ'):
                self.assertNotIn(leaked, warn_text)
            self.assertIn('[REDACTED]', warn_text)
            self.assertIn('[REDACTED_JWT]', warn_text)
            self.assertRegex(warn_text.strip(), LOG_LINE_REGEX)


class CustomExceptionHandlerTests(SimpleTestCase):
    def test_handled_4xx_logs_warning_and_unhandled_logs_error(self):
        from types import SimpleNamespace
        from rest_framework.exceptions import PermissionDenied, ValidationError
        from .exceptions import custom_exception_handler

        class DummyView:
            pass

        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                req = SimpleNamespace(
                    method='POST',
                    path='/api/test/',
                    user=SimpleNamespace(id=7),
                )
                ctx = {'view': DummyView(), 'request': req}

                resp_400 = custom_exception_handler(ValidationError({'pin': 'bad pin'}), ctx)
                self.assertEqual(resp_400.status_code, 400)
                resp_403 = custom_exception_handler(PermissionDenied('nope'), ctx)
                self.assertEqual(resp_403.status_code, 403)
                resp_none = custom_exception_handler(RuntimeError('boom'), ctx)
                self.assertIsNone(resp_none)

                warn_files = list(Path(tmp_dir).glob('*_warning.log'))
                err_files = list(Path(tmp_dir).glob('*_error.log'))
                self.assertEqual(len(warn_files), 1)
                self.assertEqual(len(err_files), 1)

                warn_lines = warn_files[0].read_text(encoding='utf-8').splitlines()
                err_lines = err_files[0].read_text(encoding='utf-8').splitlines()
                self.assertTrue(any('"DummyView.post"' in l and 'status=400' in l for l in warn_lines))
                self.assertTrue(any('"DummyView.post"' in l and 'status=403' in l for l in warn_lines))
                self.assertTrue(any('"DummyView.post"' in l and 'RuntimeError' in l for l in err_lines))
                for line in warn_lines + err_lines:
                    self.assertRegex(line, LOG_LINE_REGEX)


class RequestLoggingMiddlewareTests(TestCase):
    def test_middleware_logs_explicit_function_name_and_elapsed_ms(self):
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                res = self.client.get('/api/health/')
                self.assertEqual(res.status_code, 200)
                payload = res.json()
                self.assertEqual(payload.get('status'), 'ok')
                self.assertEqual(payload.get('db'), 'ok')
                self.assertIn('server_time', payload)
                parsed_time = datetime.fromisoformat(payload['server_time'])
                self.assertIsNotNone(parsed_time.tzinfo)
                self.assertEqual(parsed_time.utcoffset(), timedelta(hours=9))

                info_files = list(Path(tmp_dir).glob('*_info.log'))
                self.assertEqual(len(info_files), 1)
                lines = info_files[0].read_text(encoding='utf-8').splitlines()
                self.assertTrue(len(lines) >= 2)
                for line in lines:
                    self.assertRegex(line, LOG_LINE_REGEX)
                self.assertTrue(
                    any(
                        '"RequestLoggingMiddleware.__call__"' in line and 'elapsed_ms=' in line
                        for line in lines
                    )
                )


class DrfThrottlingTests(TestCase):
    def test_auth_login_throttle_returns_429_and_logs_warning(self):
        from django.core.cache import cache

        cache.clear()
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                statuses = [
                    self.client.post(
                        '/api/auth/login/',
                        {'email': 'nobody@example.com', 'password': 'wrongpassword'},
                        format='json',
                    ).status_code
                    for _ in range(11)
                ]
                self.assertEqual(statuses[-1], 429)
                warn_files = list(Path(tmp_dir).glob('*_warning.log'))
                self.assertEqual(len(warn_files), 1)
                warn_lines = warn_files[0].read_text(encoding='utf-8').splitlines()
                self.assertTrue(any('status=429' in line for line in warn_lines))
                for line in warn_lines:
                    self.assertRegex(line, LOG_LINE_REGEX)
                    self.assertNotIn('wrongpassword', line)
        cache.clear()
