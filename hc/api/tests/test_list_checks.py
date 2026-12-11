from __future__ import annotations

from datetime import timedelta as td

from django.conf import settings
from django.utils.timezone import now

from hc.api.models import Channel, Check
from hc.test import BaseTestCase, TestHttpResponse


class ListChecksTestCase(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()

        self.now = now().replace(microsecond=0)

        self.a1 = Check(project=self.project, name="Alice 1")
        self.a1.slug = "alice-1"
        self.a1.timeout = td(seconds=3600)
        self.a1.grace = td(seconds=900)
        self.a1.n_pings = 0
        self.a1.status = "new"
        self.a1.tags = "a1-tag a1-additional-tag"
        self.a1.desc = "This is description"
        self.a1.save()

        self.a2 = Check(project=self.project, name="Alice 2")
        self.a2.timeout = td(seconds=86400)
        self.a2.grace = td(seconds=3600)
        self.a2.last_ping = self.now
        self.a2.status = "up"
        self.a2.tags = "a2-tag"
        self.a2.save()

        self.c1 = Channel.objects.create(project=self.project)
        self.a1.channel_set.add(self.c1)

    def get(self, v: int = 1) -> TestHttpResponse:
        return self.client.get(f"/api/v{v}/checks/", HTTP_X_API_KEY="X" * 32)

    def test_it_works(self) -> None:
        # Expect 3 queries:
        # * check API key
        # * retrieve checks
        # * retrieve  channel codes
        with self.assertNumQueries(3):
            r = self.get()

        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Access-Control-Allow-Origin"], "*")

        doc = r.json()
        self.assertEqual(len(doc["checks"]), 2)

        by_name = {}
        for check in doc["checks"]:
            by_name[check["name"]] = check

        a1 = by_name["Alice 1"]
        self.assertEqual(a1["uuid"], str(self.a1.code))
        self.assertEqual(a1["timeout"], 3600)
        self.assertEqual(a1["grace"], 900)
        self.assertEqual(a1["ping_url"], self.a1.url())
        self.assertEqual(a1["last_ping"], None)
        self.assertEqual(a1["n_pings"], 0)
        self.assertEqual(a1["status"], "new")
        self.assertFalse(a1["started"])
        self.assertEqual(a1["channels"], str(self.c1.code))
        self.assertEqual(a1["desc"], "This is description")

        update_url = settings.SITE_ROOT + f"/api/v1/checks/{self.a1.code}"
        pause_url = update_url + "/pause"
        self.assertEqual(a1["update_url"], update_url)
        self.assertEqual(a1["pause_url"], pause_url)

        self.assertEqual(a1["next_ping"], None)

        a2 = by_name["Alice 2"]
        self.assertEqual(a2["uuid"], str(self.a2.code))
        self.assertEqual(a2["timeout"], 86400)
        self.assertEqual(a2["grace"], 3600)
        self.assertEqual(a2["ping_url"], self.a2.url())
        self.assertEqual(a2["status"], "up")
        next_ping = self.now + td(seconds=86400)
        self.assertEqual(a2["last_ping"], self.now.isoformat())
        self.assertEqual(a2["next_ping"], next_ping.isoformat())

    def test_it_handles_options(self) -> None:
        r = self.client.options("/api/v1/checks/")
        self.assertEqual(r.status_code, 204)
        self.assertIn("GET", r["Access-Control-Allow-Methods"])

    def test_it_shows_only_users_checks(self) -> None:
        Check.objects.create(project=self.bobs_project, name="Bob 1")

        r = self.get()
        data = r.json()
        self.assertEqual(len(data["checks"]), 2)
        for check in data["checks"]:
            self.assertNotEqual(check["name"], "Bob 1")

    def test_it_works_with_tags_param(self) -> None:
        r = self.client.get("/api/v1/checks/?tag=a2-tag", HTTP_X_API_KEY="X" * 32)
        self.assertEqual(r.status_code, 200)

        doc = r.json()
        self.assertTrue("checks" in doc)
        self.assertEqual(len(doc["checks"]), 1)

        check = doc["checks"][0]

        self.assertEqual(check["name"], "Alice 2")
        self.assertEqual(check["tags"], "a2-tag")

    def test_it_filters_with_multiple_tags_param(self) -> None:
        r = self.client.get(
            "/api/v1/checks/?tag=a1-tag&tag=a1-additional-tag", HTTP_X_API_KEY="X" * 32
        )
        self.assertEqual(r.status_code, 200)

        doc = r.json()
        self.assertTrue("checks" in doc)
        self.assertEqual(len(doc["checks"]), 1)

        check = doc["checks"][0]

        self.assertEqual(check["name"], "Alice 1")
        self.assertEqual(check["tags"], "a1-tag a1-additional-tag")

    def test_it_does_not_match_tag_partially(self) -> None:
        r = self.client.get("/api/v1/checks/?tag=tag", HTTP_X_API_KEY="X" * 32)
        self.assertEqual(r.status_code, 200)

        doc = r.json()
        self.assertTrue("checks" in doc)
        self.assertEqual(len(doc["checks"]), 0)

    def test_non_existing_tags_filter_returns_empty_result(self) -> None:
        r = self.client.get(
            "/api/v1/checks/?tag=non_existing_tag_with_no_checks",
            HTTP_X_API_KEY="X" * 32,
        )
        self.assertEqual(r.status_code, 200)

        doc = r.json()
        self.assertTrue("checks" in doc)
        self.assertEqual(len(doc["checks"]), 0)

    def test_readonly_key_works(self) -> None:
        self.project.api_key_readonly = "R" * 32
        self.project.save()

        # Expect a query to check the API key, and a query to retrieve checks
        with self.assertNumQueries(2):
            r = self.client.get("/api/v1/checks/", HTTP_X_API_KEY="R" * 32)

        self.assertEqual(r.status_code, 200)

        # When using readonly keys, the ping URLs should not be exposed:
        self.assertNotContains(r, str(self.a1.code))

    def test_v1_reports_status_started(self) -> None:
        self.a1.last_start = now()
        self.a1.save()
        self.a2.delete()

        r = self.get()
        self.assertEqual(r.status_code, 200)

        a1 = r.json()["checks"][0]
        self.assertEqual(a1["status"], "started")
        self.assertTrue(a1["started"])

    def test_v2_reports_started_separately(self) -> None:
        self.a1.last_start = now()
        self.a1.save()
        self.a2.delete()

        r = self.get(v=2)

        a1 = r.json()["checks"][0]
        self.assertEqual(a1["status"], "new")
        self.assertTrue(a1["started"])

    def test_it_works_with_slug_param(self) -> None:
        r = self.client.get("/api/v1/checks/?slug=alice-1", HTTP_X_API_KEY="X" * 32)
        self.assertEqual(r.status_code, 200)

        doc = r.json()
        self.assertEqual(len(doc["checks"]), 1)
        check = doc["checks"][0]
        self.assertEqual(check["name"], "Alice 1")

    def get_names(self, query: str, v: int = 1, key: str = "X" * 32) -> list[str]:
        r = self.client.get(f"/api/v{v}/checks/?{query}", HTTP_X_API_KEY=key)
        self.assertEqual(r.status_code, 200)
        return sorted(c["name"] for c in r.json()["checks"])

    def make_extra_checks(self) -> None:
        # Stored status is "up" but the last ping is long overdue: computed "down"
        down = Check(project=self.project, name="Down")
        down.status = "up"
        down.last_ping = self.now - td(days=10)
        down.save()

        # Stored status is "up", overdue but still inside the grace time
        grace = Check(project=self.project, name="Grace")
        grace.status = "up"
        grace.timeout = td(days=1)
        grace.grace = td(hours=1)
        grace.last_ping = self.now - td(days=1, minutes=10)
        grace.save()

    def test_status_single_value(self) -> None:
        self.assertEqual(self.get_names("status=new"), ["Alice 1"])
        self.assertEqual(self.get_names("status=up"), ["Alice 2"])
        self.assertEqual(self.get_names("status=down"), [])

    def test_status_multiple_values_use_or(self) -> None:
        self.assertEqual(self.get_names("status=new&status=up"), ["Alice 1", "Alice 2"])

    def test_status_uses_computed_status(self) -> None:
        self.make_extra_checks()

        self.assertEqual(self.get_names("status=down"), ["Down"])
        self.assertEqual(self.get_names("status=grace"), ["Grace"])
        self.assertEqual(self.get_names("status=down&status=grace"), ["Down", "Grace"])
        self.assertEqual(self.get_names("status=up"), ["Alice 2"])

    def test_status_does_not_return_duplicates(self) -> None:
        self.make_extra_checks()
        names = self.get_names("status=down&status=grace&status=up&status=down")
        self.assertEqual(names, ["Alice 2", "Down", "Grace"])

    def test_status_combines_with_tag(self) -> None:
        self.assertEqual(self.get_names("status=new&tag=a1-tag"), ["Alice 1"])
        self.assertEqual(self.get_names("status=up&tag=a1-tag"), [])
        self.assertEqual(self.get_names("status=new&status=up&tag=a2-tag"), ["Alice 2"])

    def test_status_combines_with_slug(self) -> None:
        self.assertEqual(self.get_names("status=new&slug=alice-1"), ["Alice 1"])
        self.assertEqual(self.get_names("status=up&slug=alice-1"), [])

    def test_status_combines_with_tag_and_slug(self) -> None:
        q = "status=new&tag=a1-tag&slug=alice-1"
        self.assertEqual(self.get_names(q), ["Alice 1"])
        self.assertEqual(self.get_names("status=up&tag=a1-tag&slug=alice-1"), [])

    def test_status_rejects_invalid_values(self) -> None:
        for query in (
            "status=bogus",
            "status=down&status=bogus",
            "status=",
            "status=DOWN",
            "status=down,grace",
        ):
            for v in (1, 2, 3):
                r = self.client.get(
                    f"/api/v{v}/checks/?{query}", HTTP_X_API_KEY="X" * 32
                )
                self.assertEqual(r.status_code, 400, (query, v))
                self.assertEqual(r.json(), {"error": "invalid status value"})

    def test_status_started_is_valid_only_on_v1(self) -> None:
        self.a1.last_start = now()
        self.a1.save()

        self.assertEqual(self.get_names("status=started", v=1), ["Alice 1"])
        for v in (2, 3):
            r = self.client.get(
                f"/api/v{v}/checks/?status=started", HTTP_X_API_KEY="X" * 32
            )
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json(), {"error": "invalid status value"})

    def test_status_matches_each_versions_status_field(self) -> None:
        self.a1.last_start = now()
        self.a1.save()

        # v1 reports "started", so the check is not "new" there
        self.assertEqual(self.get_names("status=new", v=1), [])
        self.assertEqual(self.get_names("status=new", v=2), ["Alice 1"])
        self.assertEqual(self.get_names("status=new", v=3), ["Alice 1"])

    def test_status_started_on_v1_masks_stored_down(self) -> None:
        self.a1.status = "down"
        self.a1.last_start = now()
        self.a1.save()

        self.assertEqual(self.get_names("status=started"), ["Alice 1"])
        self.assertEqual(self.get_names("status=down"), [])
        self.assertEqual(self.get_names("status=down", v=2), ["Alice 1"])

    def test_status_started_overdue_is_down(self) -> None:
        self.a1.last_start = now() - td(days=1)
        self.a1.save()

        for v in (1, 2, 3):
            self.assertEqual(self.get_names("status=down", v=v), ["Alice 1"])
        self.assertEqual(self.get_names("status=started"), [])

    def test_status_results_match_status_field(self) -> None:
        self.make_extra_checks()
        for v in (1, 2, 3):
            r = self.client.get(f"/api/v{v}/checks/", HTTP_X_API_KEY="X" * 32)
            by_status: dict[str, list[str]] = {}
            for c in r.json()["checks"]:
                by_status.setdefault(c["status"], []).append(c["name"])

            for status, names in by_status.items():
                self.assertEqual(self.get_names(f"status={status}", v=v), sorted(names))

    def test_status_works_with_readonly_key(self) -> None:
        self.project.api_key_readonly = "R" * 32
        self.project.save()
        self.make_extra_checks()

        for v in (1, 2, 3):
            r = self.client.get(
                f"/api/v{v}/checks/?status=down&status=grace", HTTP_X_API_KEY="R" * 32
            )
            self.assertEqual(r.status_code, 200)
            names = sorted(c["name"] for c in r.json()["checks"])
            self.assertEqual(names, ["Down", "Grace"])
            self.assertNotContains(r, str(self.a1.code))

            r = self.client.get(
                f"/api/v{v}/checks/?status=bogus", HTTP_X_API_KEY="R" * 32
            )
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json(), {"error": "invalid status value"})

    def test_status_filter_does_not_add_queries(self) -> None:
        with self.assertNumQueries(3):
            self.client.get("/api/v3/checks/?status=new", HTTP_X_API_KEY="X" * 32)
