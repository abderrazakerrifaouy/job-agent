from pydantic import BaseModel

import os
import unittest
from unittest.mock import Mock, patch

from src import brain


class Result(BaseModel):
    ok: bool


class BrainRetryTests(unittest.TestCase):
    def setUp(self):
        self.old = {key: os.environ.get(key) for key in (
            "GEMINI_MAX_ATTEMPTS", "GEMINI_BACKOFF_SECONDS",
            "GEMINI_MAX_BACKOFF_SECONDS", "GEMINI_CACHE_TTL",
        )}
        os.environ.update({
            "GEMINI_MAX_ATTEMPTS": "3",
            "GEMINI_BACKOFF_SECONDS": "1",
            "GEMINI_MAX_BACKOFF_SECONDS": "5",
            "GEMINI_CACHE_TTL": "0",
        })

    def tearDown(self):
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_429_retry_after_is_honored(self):
        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 429
                self.message = "Quota exceeded: RESOURCE_EXHAUSTED (per minute)"
                self.response = Mock(headers={"Retry-After": "0"})

        client = Mock()
        client.models.generate_content.side_effect = [
            FakeAPIError(), Mock(text='{"ok": true}')
        ]
        original = brain.errors.APIError
        brain.errors.APIError = FakeAPIError
        try:
            with patch.object(brain, "_client", return_value=client), \
                 patch.object(brain.time, "sleep") as sleep, \
                 patch.object(brain.random, "uniform", return_value=0):
                result = brain._gen("same prompt", Result)
        finally:
            brain.errors.APIError = original
        self.assertEqual(result, {"ok": True})
        sleep.assert_called_once_with(0)
        self.assertEqual(client.models.generate_content.call_count, 2)

    def test_sdk_retry_info_takes_precedence_over_backoff(self):
        error = brain.errors.ClientError(429, {"error": {
            "message": "RESOURCE_EXHAUSTED: rate quota exceeded",
            "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "4.5s"}],
        }})
        client = Mock()
        client.models.generate_content.side_effect = [error, Mock(text='{"ok": true}')]
        with patch.object(brain, "_client", return_value=client), patch.object(brain.time, "sleep") as sleep:
            self.assertEqual(brain._gen("RetryInfo", Result), {"ok": True})
        sleep.assert_called_once_with(4.5)

    def test_sdk_zero_quota_stops_without_backoff(self):
        error = brain.errors.ClientError(429, {"error": {
            "message": "RESOURCE_EXHAUSTED",
            "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                         "violations": [{"quotaValue": "0", "quotaId": "GenerateRequestsPerMinute"}]}],
        }})
        client = Mock()
        client.models.generate_content.side_effect = error
        with patch.object(brain, "_client", return_value=client), patch.object(brain.time, "sleep") as sleep:
            with self.assertRaises(brain.BrainPermanentError):
                brain._gen("zero quota", Result)
        sleep.assert_not_called()

    def test_dns_error_stops_at_max_attempts(self):
        client = Mock()
        client.models.generate_content.side_effect = brain.httpx.ConnectError("DNS unavailable")
        with patch.object(brain, "_client", return_value=client), \
             patch.object(brain.time, "sleep"), \
             patch.object(brain.random, "uniform", return_value=0):
            with self.assertRaises(brain.BrainTransientError):
                brain._gen("dns prompt", Result)
        self.assertEqual(client.models.generate_content.call_count, 3)

    def test_exhausted_quota_is_not_retried(self):
        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 429
                self.message = "RESOURCE_EXHAUSTED: daily quota exceeded"
                self.response = Mock(headers={"Retry-After": "60"})

        client = Mock()
        client.models.generate_content.side_effect = FakeAPIError()
        original = brain.errors.APIError
        brain.errors.APIError = FakeAPIError
        try:
            with patch.object(brain, "_client", return_value=client), \
                 patch.object(brain.time, "sleep") as sleep:
                with self.assertRaises(brain.BrainPermanentError):
                    brain._gen("quota prompt", Result)
        finally:
            brain.errors.APIError = original
        sleep.assert_not_called()
        client.models.generate_content.assert_called_once()

    def test_server_error_stops_at_max_attempts(self):
        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 503
                self.message = "temporary service unavailable"
                self.response = Mock(headers={})

        client = Mock()
        client.models.generate_content.side_effect = FakeAPIError()
        original = brain.errors.APIError
        brain.errors.APIError = FakeAPIError
        try:
            with patch.object(brain, "_client", return_value=client), \
                 patch.object(brain.time, "sleep"), \
                 patch.object(brain.random, "uniform", return_value=0):
                with self.assertRaises(brain.BrainTransientError):
                    brain._gen("server prompt", Result)
        finally:
            brain.errors.APIError = original
        self.assertEqual(client.models.generate_content.call_count, 3)

    def test_success_does_not_retry(self):
        client = Mock()
        client.models.generate_content.return_value = Mock(text='{"ok": true}')
        with patch.object(brain, "_client", return_value=client), \
             patch.object(brain.time, "sleep") as sleep:
            result = brain._gen("success prompt", Result)
        self.assertEqual(result, {"ok": True})
        sleep.assert_not_called()
        client.models.generate_content.assert_called_once()
