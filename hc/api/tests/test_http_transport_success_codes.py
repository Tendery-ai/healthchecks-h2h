from __future__ import annotations

from django.utils.module_loading import import_string

from hc.api.models import TRANSPORTS
from hc.api.transports import HttpTransport
from hc.integrations.webhook.transport import Webhook
from hc.test import BaseTestCase


def _all_subclasses(cls: type[HttpTransport]) -> set[type[HttpTransport]]:
    result: set[type[HttpTransport]] = set()
    for sub in cls.__subclasses__():
        result.add(sub)
        result |= _all_subclasses(sub)
    return result


class HttpTransportSuccessCodesTestCase(BaseTestCase):
    def test_only_webhook_accepts_any_2xx(self) -> None:
        # Transport classes are imported lazily, load all of them first
        for _, cls_or_path in TRANSPORTS.values():
            if isinstance(cls_or_path, str):
                import_string(cls_or_path)

        subclasses = _all_subclasses(HttpTransport)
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
