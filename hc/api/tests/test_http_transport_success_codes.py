from __future__ import annotations

from django.utils.module_loading import import_string

from hc.api.models import TRANSPORTS
from hc.api.transports import HttpTransport, TransportError
from hc.integrations.webhook.transport import Webhook
from hc.lib.curl import Response
from hc.test import BaseTestCase


def _all_subclasses(cls: type[HttpTransport]) -> set[type[HttpTransport]]:
    result: set[type[HttpTransport]] = set()
    for sub in cls.__subclasses__():
        result.add(sub)
        result |= _all_subclasses(sub)
    return result


def _load_http_transports() -> set[type[HttpTransport]]:
    # Transport classes are imported lazily, load all of them first
    for _, cls_or_path in TRANSPORTS.values():
        if isinstance(cls_or_path, str):
            import_string(cls_or_path)

    return _all_subclasses(HttpTransport)


class HttpTransportSuccessCodesTestCase(BaseTestCase):
    def test_only_webhook_accepts_any_2xx(self) -> None:
        subclasses = _load_http_transports()
        self.assertIn(Webhook, subclasses)
        self.assertGreater(len(subclasses), 10)
        for cls in subclasses:
            with self.subTest(transport=cls.__name__):
                if cls is Webhook:
                    self.assertEqual(
                        list(cls.success_status_codes), list(range(200, 300))
                    )
                else:
                    self.assertEqual(cls.success_status_codes, (200, 201, 202, 204))

    def test_only_webhook_prefixes_status_code_errors(self) -> None:
        subclasses = _load_http_transports()
        self.assertIn(Webhook, subclasses)
        for cls in subclasses:
            for code in (404, 500):
                with self.subTest(transport=cls.__name__, code=code):
                    with self.assertRaises(TransportError) as cm:
                        cls.raise_for_response(Response(code, b""))

                    if cls is Webhook:
                        expected = f"Webhook received status code {code}"
                    else:
                        expected = f"Received status code {code}"
                    self.assertEqual(cm.exception.message, expected)
