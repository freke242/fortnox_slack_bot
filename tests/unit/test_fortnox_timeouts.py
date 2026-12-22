"""Unit tests for bounded Fortnox data-request timeouts (ticket 018)."""
import os
import unittest
from unittest import mock

import requests

from src.fortnox_client import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_READ_TIMEOUT,
    FortnoxClient,
    FortnoxRateLimitError,
    FortnoxTimeoutError,
    timeout_from_env,
)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"Ok": True}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)


class FakeSession:
    def __init__(self, response=None, exc=None):
        self.response = response or FakeResponse()
        self.exc = exc
        self.calls = []

    def request(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.response


def make_client(session, timeout=(5.0, 20.0)):
    client = FortnoxClient("access", "secret", timeout=timeout)
    client.session = session
    return client


class TimeoutConfigurationTests(unittest.TestCase):
    def test_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                timeout_from_env(),
                (DEFAULT_CONNECT_TIMEOUT, DEFAULT_READ_TIMEOUT),
            )

    def test_env_override(self):
        with mock.patch.dict(
            os.environ,
            {"FORTNOX_HTTP_CONNECT_TIMEOUT": "3", "FORTNOX_HTTP_TIMEOUT": "7"},
            clear=True,
        ):
            self.assertEqual(timeout_from_env(), (3.0, 7.0))

    def test_invalid_env_falls_back(self):
        with mock.patch.dict(
            os.environ,
            {"FORTNOX_HTTP_CONNECT_TIMEOUT": "nope", "FORTNOX_HTTP_TIMEOUT": "-1"},
            clear=True,
        ):
            self.assertEqual(
                timeout_from_env(),
                (DEFAULT_CONNECT_TIMEOUT, DEFAULT_READ_TIMEOUT),
            )


class RequestTimeoutTests(unittest.TestCase):
    def test_timeout_is_passed_to_get(self):
        session = FakeSession()
        client = make_client(session)
        client._make_request("GET", "articles")
        self.assertEqual(session.calls[0]["timeout"], (5.0, 20.0))

    def test_timeout_is_passed_to_post(self):
        session = FakeSession()
        client = make_client(session)
        client._make_request("POST", "articles", data={"a": 1})
        self.assertEqual(session.calls[0]["timeout"], (5.0, 20.0))
        self.assertEqual(session.calls[0]["json"], {"a": 1})

    def test_price_list_init_inherits_the_timeout(self):
        session = FakeSession(response=FakeResponse(payload={"PriceLists": []}))
        client = make_client(session)
        client.initialize_price_lists()
        self.assertEqual(session.calls[0]["timeout"], (5.0, 20.0))

    def test_read_timeout_becomes_fortnox_timeout_error(self):
        session = FakeSession(exc=requests.exceptions.ReadTimeout("slow"))
        client = make_client(session)
        with self.assertRaises(FortnoxTimeoutError) as ctx:
            client._make_request("GET", "articles")
        self.assertEqual(ctx.exception.endpoint, "articles")
        self.assertEqual(ctx.exception.read_timeout, 20.0)
        self.assertIn("20s", str(ctx.exception))

    def test_connect_timeout_is_distinguishable(self):
        session = FakeSession(exc=requests.exceptions.ConnectTimeout("no route"))
        client = make_client(session, timeout=(2.0, 9.0))
        with self.assertRaises(FortnoxTimeoutError) as ctx:
            client._make_request("GET", "articles")
        self.assertEqual(ctx.exception.connect_timeout, 2.0)
        self.assertEqual(ctx.exception.read_timeout, 9.0)

    def test_rate_limit_still_has_its_own_error(self):
        session = FakeSession(response=FakeResponse(status_code=429))
        client = make_client(session)
        with self.assertRaises(FortnoxRateLimitError):
            client._make_request("GET", "articles")


if __name__ == "__main__":
    unittest.main()
