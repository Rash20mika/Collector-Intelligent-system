import base64
import io
import json
import os
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from groq import APIError

import incident_dashboard
import web_app


class FakeWorkspaceConnection:
    def __init__(self):
        self.tasks = {}
        self.minutes = {}
        self.next_task_id = 1
        self.next_minutes_id = 1
        self.result = None
        self.results = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        normalized_query = " ".join(query.split()).lower()
        params = params or ()
        self.result = None
        self.results = []
        if normalized_query.startswith("insert into collector_tasks"):
            task_id = self.next_task_id
            self.next_task_id += 1
            now = datetime.now(timezone.utc)
            task = {
                "id": task_id,
                "task_date": params[0],
                "task_text": params[1],
                "collector_account_id": params[2],
                "pa_account_id": params[3],
                "is_complete": False,
                "created_at": now,
                "updated_at": now,
            }
            self.tasks[task_id] = task
            self.result = self._task_tuple(task)
        elif normalized_query.startswith("select id, task_date, task_text, is_complete"):
            start, end, owner_id = params
            owner_column = (
                "collector_account_id"
                if "collector_account_id = %s" in normalized_query
                else "pa_account_id"
            )
            matching = [
                task for task in self.tasks.values()
                if start <= task["task_date"] <= end
                and task[owner_column] == owner_id
            ]
            matching.sort(key=lambda task: (task["task_date"], task["is_complete"], task["id"]))
            self.results = [self._task_tuple(task) for task in matching]
        elif normalized_query.startswith("update collector_tasks"):
            assignments = normalized_query.split(" set ", 1)[1].split(" where ", 1)[0]
            task_id, owner_id = params[-2:]
            owner_column = (
                "collector_account_id"
                if "collector_account_id = %s" in normalized_query
                else "pa_account_id"
            )
            task = self.tasks.get(task_id)
            if task and task[owner_column] == owner_id:
                value_index = 0
                for assignment in assignments.split(", "):
                    column = assignment.split(" = ", 1)[0]
                    if column == "updated_at":
                        task[column] = datetime.now(timezone.utc)
                    else:
                        task[column] = params[value_index]
                        value_index += 1
                self.result = self._task_tuple(task)
        elif normalized_query.startswith("delete from collector_tasks"):
            task_id, pa_id = params
            task = self.tasks.get(task_id)
            if task and task["pa_account_id"] == pa_id:
                del self.tasks[task_id]
                self.result = (task_id,)
        elif normalized_query.startswith("insert into meeting_minutes"):
            minutes_id = self.next_minutes_id
            self.next_minutes_id += 1
            record = {
                "id": minutes_id,
                "meeting_date": params[0],
                "department": params[1],
                "information": params[2],
                "chunks": getattr(params[3], "obj", params[3]),
                "collector_account_id": params[4],
                "pa_account_id": params[5],
            }
            self.minutes[minutes_id] = record
            self.result = (minutes_id,)
        elif normalized_query.startswith("select meeting_date, department, chunks"):
            collector_id, meeting_date = params
            self.results = [
                (record["meeting_date"], record["department"], record["chunks"])
                for record in self.minutes.values()
                if record["collector_account_id"] == collector_id
                and record["meeting_date"] == meeting_date
            ]
        return self

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.results

    @staticmethod
    def _task_tuple(task):
        return tuple(
            task[key]
            for key in ("id", "task_date", "task_text", "is_complete", "created_at", "updated_at")
        )


class WebsiteAuthenticationTests(unittest.TestCase):
    def setUp(self):
        database_url = patch.object(web_app, "DATABASE_URL", "")
        database_url.start()
        self.addCleanup(database_url.stop)

    def test_session_token_expires_and_rejects_tampering(self):
        token = web_app.create_session_token(now=1_000)

        self.assertTrue(web_app.is_valid_session(token, now=1_001))
        self.assertFalse(web_app.is_valid_session(token, now=1_000 + web_app.SESSION_TTL_SECONDS))
        self.assertFalse(web_app.is_valid_session(f"{token}x", now=1_001))

    def test_session_token_preserves_role(self):
        token = web_app.create_session_token(role="pa")

        self.assertEqual(web_app._session_role(token), "pa")

    def test_protected_api_requires_a_session(self):
        status, _, body = self._request("/api/index")

        self.assertEqual(status, "401 Unauthorized")
        self.assertIn("Sign in", json.loads(body)["error"])

    def test_assistant_evaluation_metrics_are_scoped_to_collector_accounts(self):
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]
        pa_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "pa", 41
        ).split(";", 1)[0]

        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "evaluations.sqlite3"
        ):
            status, _, body = self._request(
                "/api/assistant/evaluations", cookie=collector_cookie
            )
            pa_status, _, pa_body = self._request(
                "/api/assistant/evaluations", cookie=pa_cookie
            )

        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body)["evaluatedAnswers"], 0)
        self.assertEqual(pa_status, "403 Forbidden")
        self.assertIn("Collector accounts only", json.loads(pa_body)["error"])

    def test_assistant_benchmark_metrics_are_collector_only(self):
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]
        pa_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "pa", 41
        ).split(";", 1)[0]

        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "ASSISTANT_BENCHMARK_RESULTS_PATH", Path(temp_dir) / "missing.csv"
        ):
            status, _, body = self._request(
                "/api/assistant/benchmark", cookie=collector_cookie
            )
            pa_status, _, pa_body = self._request(
                "/api/assistant/benchmark", cookie=pa_cookie
            )

        self.assertEqual(status, "200 OK")
        self.assertFalse(json.loads(body)["available"])
        self.assertEqual(pa_status, "403 Forbidden")
        self.assertIn("Collector accounts only", json.loads(pa_body)["error"])

    def test_chat_api_passes_authenticated_collector_id_to_evaluation_flow(self):
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]
        with patch.object(web_app, "_chat_response", return_value={"answer": "ok"}) as chat:
            status, _, body = self._request(
                "/api/chat",
                method="POST",
                payload={"question": "What happened?"},
                cookie=collector_cookie,
            )

        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body), {"answer": "ok"})
        chat.assert_called_once_with({"question": "What happened?"}, collector_id=18)

    def test_makkal_mitra_allows_public_help_without_exposing_incident_database(self):
        public_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "public", 29
        ).split(";", 1)[0]
        app_help_body = {
            "question": "How do I submit a public issue?",
            "district": "Madurai",
        }
        public_info_body = {
            "question": "What is the water supply status in Madurai?",
            "district": "Madurai",
        }
        with patch.object(
            web_app, "_chat_response", return_value={"answer": "ok"}
        ) as chat:
            help_status, _, _ = self._request(
                "/api/makkal-mitra",
                method="POST",
                payload=app_help_body,
                cookie=public_cookie,
            )
            info_status, _, _ = self._request(
                "/api/makkal-mitra",
                method="POST",
                payload=public_info_body,
                cookie=public_cookie,
            )
            legacy_chat_status, _, _ = self._request(
                "/api/chat",
                method="POST",
                payload=public_info_body,
                cookie=public_cookie,
            )

        self.assertEqual(help_status, "200 OK")
        self.assertEqual(info_status, "200 OK")
        self.assertEqual(legacy_chat_status, "403 Forbidden")
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(
            chat.call_args_list[0].kwargs,
            {
                "assistant_name": "Makkal Mitra",
                "application_context": web_app.MAKKAL_MITRA_APPLICATION_GUIDE,
                "allow_incident_data": False,
                "retrieve_sources": False,
            },
        )
        self.assertFalse(chat.call_args_list[1].kwargs["allow_incident_data"])
        self.assertTrue(chat.call_args_list[1].kwargs["retrieve_sources"])

    def test_map_district_counts_and_incident_list_use_the_seven_day_window(self):
        now = datetime.now(timezone.utc)
        published_after, _ = incident_dashboard.current_and_previous_day_window(now)
        records = [
            ("madurai-today", "Madurai report from today", now - timedelta(seconds=1)),
            ("madurai-yesterday", "Madurai report from yesterday", published_after + timedelta(seconds=1)),
            ("madurai-old", "Madurai older report", published_after - timedelta(seconds=1)),
        ]
        cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]

        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "incidents.sqlite3"
        ):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            timestamp = now.isoformat(timespec="seconds")
            connection = incident_dashboard.connect_database(str(web_app.DATABASE_PATH))
            try:
                connection.executemany(
                    """
                    INSERT INTO incidents
                        (id, title, district, category, description, status, severity,
                         is_verified, published_at, first_seen_at, last_seen_at)
                    VALUES (?, ?, 'Madurai', 'flood_rain', '', NULL, NULL, 0, ?, ?, ?)
                    """,
                    [
                        (incident_id, title, published_at.isoformat(timespec="seconds"), timestamp, timestamp)
                        for incident_id, title, published_at in records
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            status, _, body = self._request("/api/districts", cookie=cookie)
            self.assertEqual(status, "200 OK")
            districts = {
                item["name"]: item["reported_incidents"]
                for item in json.loads(body)["districts"]
            }
            self.assertEqual(districts["Madurai"], 3)

            status, _, body = self._request(
                "/api/incidents",
                cookie=cookie,
                query_string="district=Madurai&period=7d",
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(len(json.loads(body)["incidents"]), 3)

            status, _, body = self._request(
                "/api/incidents",
                cookie=cookie,
                query_string="district=Madurai&period=2d",
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(len(json.loads(body)["incidents"]), 2)

            status, _, body = self._request(
                "/api/incidents",
                cookie=cookie,
                query_string="district=Madurai",
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(len(json.loads(body)["incidents"]), 3)

    def test_google_news_queries_cover_eleven_categories_in_both_editions(self):
        self.assertEqual(len(web_app.GOOGLE_NEWS_CATEGORY_SEARCHES), 11)
        for category in web_app.GOOGLE_NEWS_CATEGORY_SEARCHES:
            english = urlsplit(web_app._google_news_feed_url(category, "en"))
            tamil = urlsplit(web_app._google_news_feed_url(category, "ta"))
            english_query = parse_qs(english.query)
            tamil_query = parse_qs(tamil.query)
            self.assertEqual(english.hostname, "news.google.com")
            self.assertIn("when:7d", english_query["q"][0])
            self.assertEqual(english_query["hl"], ["en-IN"])
            self.assertEqual(english_query["ceid"], ["IN:en"])
            self.assertIn("when:7d", tamil_query["q"][0])
            self.assertEqual(tamil_query["hl"], ["ta"])
            self.assertEqual(tamil_query["ceid"], ["IN:ta"])

    def test_google_news_request_retries_rate_limit_responses(self):
        response = SimpleNamespace(content=b"<rss/>")
        rate_limited = web_app.requests.HTTPError("rate limited")
        rate_limited.response = SimpleNamespace(
            status_code=429, headers={"Retry-After": "0"}
        )
        with patch.object(
            web_app, "_GOOGLE_NEWS_MIN_INTERVAL_SECONDS", 0
        ), patch.object(
            web_app, "_GOOGLE_NEWS_LAST_REQUEST", 0.0
        ), patch.object(
            web_app, "_approved_request", side_effect=[rate_limited, response]
        ) as approved_request, patch.object(web_app.time, "sleep"):
            result = web_app._google_news_request("https://news.google.com/rss/search")

        self.assertIs(result, response)
        self.assertEqual(approved_request.call_count, 2)

    def test_google_news_location_normalizer_covers_city_aliases_and_all_districts(self):
        self.assertEqual(web_app._google_news_location("Fire in Pollachi", "")[0], "Coimbatore")
        self.assertEqual(web_app._google_news_location("Flooding in Trichy", "")[0], "Tiruchirappalli")
        self.assertEqual(web_app._google_news_location("Heavy rain in Ooty", "")[0], "Nilgiris")
        self.assertEqual(
            web_app._google_news_location("Heavy rain in Udhagamandalam", ""),
            ("Nilgiris", "Ooty"),
        )
        self.assertEqual(len(web_app.DISTRICTS), 38)

        payload = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"dtname": name},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[78, 10], [78.1, 10], [78.1, 10.1], [78, 10]]],
                    },
                }
                for name in web_app.DISTRICTS
            ],
        }
        features, _ = incident_dashboard.validate_boundary_geojson(
            payload, web_app.DISTRICTS
        )
        self.assertEqual(
            {feature["properties"]["district"] for feature in features},
            set(web_app.DISTRICTS),
        )

    def test_google_news_parser_filters_old_reports_and_extracts_town_aliases(self):
        feed = """<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
          <item><title>Road accident near Pollachi - The Hindu</title>
            <description>Several people were injured near Pollachi.</description>
            <link>https://news.google.com/rss/articles/pollachi-1</link>
            <pubDate>Wed, 25 Nov 2026 10:00:00 GMT</pubDate>
            <source url="https://thehindu.com">The Hindu</source>
          </item>
          <item><title>திருச்சியில் சாலை விபத்து</title>
            <description>திருச்சி பகுதியில் விபத்து ஏற்பட்டது.</description>
            <link>https://news.google.com/rss/articles/trichy-1</link>
            <pubDate>Wed, 25 Nov 2026 10:30:00 GMT</pubDate>
            <source url="https://dinamalar.com">Dinamalar</source>
          </item>
          <item><title>Old fire report in Ooty</title>
            <link>https://news.google.com/rss/articles/ooty-old</link>
            <pubDate>Tue, 17 Nov 2026 10:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""
        now = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)

        records = web_app._google_news_records_from_xml(
            feed.encode("utf-8"), "road_accident", now
        )

        self.assertEqual(len(records), 2)
        self.assertEqual(
            {(record["district"], record["place_name"]) for record in records},
            {("Coimbatore", "Pollachi"), ("Tiruchirappalli", "Trichy")},
        )
        self.assertEqual(records[0]["source"], "The Hindu")

    def test_google_news_parser_excludes_forecasts_and_non_incident_category_matches(self):
        now = datetime.now(timezone.utc)
        published = now.strftime("%a, %d %b %Y %H:%M:%S GMT")
        feed = f"""<rss><channel>
          <item><title>Heavy rain alert for Ooty tomorrow</title>
            <link>https://news.google.com/rss/articles/forecast</link>
            <pubDate>{published}</pubDate>
          </item>
          <item><title>IMD update: Heavy rain for Chennai for two days</title>
            <link>https://news.google.com/rss/articles/imd-update</link>
            <pubDate>{published}</pubDate>
          </item>
          <item><title>Cyclone Akvan shifts course, heavy rain likely in Chennai</title>
            <link>https://news.google.com/rss/articles/rain-likely</link>
            <pubDate>{published}</pubDate>
          </item>
          <item><title>Tiruvannamalai Maha Deepam in a flood of devotees</title>
            <link>https://news.google.com/rss/articles/deepam</link>
            <pubDate>{published}</pubDate>
          </item>
          <item><title>தமிழ்நாட்டில் இன்று மின்தடை: கோவை மாவட்டங்களின் முழு லிஸ்ட்</title>
            <link>https://news.google.com/rss/articles/power-cut-list</link>
            <pubDate>{published}</pubDate>
          </item>
          <item><title>Hospital inaugurates a new ward in Chennai</title>
            <link>https://news.google.com/rss/articles/hospital-opening</link>
            <pubDate>{published}</pubDate>
          </item>
        </channel></rss>"""

        self.assertEqual(
            web_app._google_news_records_from_xml(
                feed.encode("utf-8"), "flood_rain", now
            ),
            [],
        )
        self.assertEqual(
            web_app._google_news_records_from_xml(
                feed.encode("utf-8"), "health", now
            ),
            [],
        )
        self.assertEqual(
            web_app._google_news_records_from_xml(
                feed.encode("utf-8"), "cyclone", now
            ),
            [],
        )
        self.assertEqual(
            web_app._google_news_records_from_xml(
                feed.encode("utf-8"), "infrastructure", now
            ),
            [],
        )

    def test_google_news_deduplication_is_same_day_place_and_category_aware(self):
        records = [
            {
                "district": "Nilgiris",
                "category": "road_accident",
                "place_name": "Ooty",
                "title": "Three killed as minibus plunges into gorge near Ooty",
                "published_at": "2026-11-25T05:30:00+00:00",
                "url": "https://news.google.com/rss/articles/ooty-1",
            },
            {
                "district": "Nilgiris",
                "category": "road_accident",
                "place_name": "Ooty",
                "title": "ஊட்டியில் விபத்தில் மூவர் உயிரிழப்பு",
                "published_at": "2026-11-25T06:00:00+00:00",
                "url": "https://news.google.com/rss/articles/ooty-2",
            },
            {
                "district": "Nilgiris",
                "category": "road_accident",
                "place_name": "Ooty",
                "title": "Minibus crash near Ooty leaves three dead",
                "published_at": "2026-11-26T02:00:00+00:00",
                "url": "https://news.google.com/rss/articles/ooty-3",
            },
            {
                "district": "Tiruchirappalli",
                "category": "road_accident",
                "place_name": "Trichy",
                "title": "Bus crash near Trichy leaves three injured",
                "published_at": "2026-11-25T05:30:00+00:00",
                "url": "https://news.google.com/rss/articles/trichy-1",
            },
            {
                "district": "Tiruchirappalli",
                "category": "road_accident",
                "place_name": "Tiruchirappalli",
                "title": "திருச்சியில் பேருந்து விபத்தில் மூவர் காயம்",
                "published_at": "2026-11-25T06:00:00+00:00",
                "url": "https://news.google.com/rss/articles/trichy-2",
            },
        ]

        unique = web_app._deduplicate_google_news_records(records)

        self.assertEqual(len(unique), 3)

    def test_google_news_deduplicates_same_day_reports_with_shared_event_details(self):
        records = [
            {
                "district": "Kallakurichi",
                "category": "crime_law",
                "place_name": "Kallakurichi",
                "title": (
                    "Udhayanidhi Stalin submits petition to Tamil Nadu DGP "
                    "demanding arrest of Kallakurichi and Thuraiyur TVK MLAs"
                ),
                "published_at": "2026-11-25T05:30:00+00:00",
                "url": "https://news.google.com/rss/articles/kallakurichi-1",
            },
            {
                "district": "Kallakurichi",
                "category": "crime_law",
                "place_name": "Kallakurichi",
                "title": (
                    "JUSTNOW | \"கள்ளக்குறிச்சி TVK MLA-வை கைது செய்ய தேவையில்லை\" "
                    "- கார்த்தி சிதம்பரம்"
                ),
                "published_at": "2026-11-25T06:00:00+00:00",
                "url": "https://news.google.com/rss/articles/kallakurichi-2",
            },
            {
                "district": "Kallakurichi",
                "category": "crime_law",
                "place_name": "Kallakurichi",
                "title": "Theft reported at a shop in Kallakurichi",
                "published_at": "2026-11-25T07:00:00+00:00",
                "url": "https://news.google.com/rss/articles/kallakurichi-3",
            },
        ]

        unique = web_app._deduplicate_google_news_records(records)

        self.assertEqual(len(unique), 2)

    def test_google_news_refresh_queries_both_languages_and_replaces_map_snapshot(self):
        now = datetime.now(timezone.utc)
        published = now.strftime("%a, %d %b %Y %H:%M:%S GMT")
        feed = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel><item>
          <title>Flooding reported near Pollachi</title>
          <description>Flooding was reported near Pollachi in Coimbatore district.</description>
          <link>https://news.google.com/rss/articles/live-pollachi</link>
          <pubDate>{published}</pubDate>
          <source url="https://news.example">Example News</source>
        </item></channel></rss>""".encode("utf-8")
        response = SimpleNamespace(content=feed)

        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "incidents.sqlite3"
        ), patch.object(
            web_app, "_approved_request", return_value=response
        ) as approved_request, patch.object(
            web_app, "_geocode_google_news_place", return_value=(10.658, 76.934, None)
        ) as geocode, patch.object(
            web_app, "_GOOGLE_NEWS_MIN_INTERVAL_SECONDS", 0
        ):
            result = web_app._refresh_google_news_incidents()

            self.assertEqual(approved_request.call_count, 22)
            self.assertEqual(geocode.call_count, 1)
            self.assertEqual(result["refresh"]["feedsQueried"], 22)
            self.assertEqual(result["refresh"]["recordsSeen"], 2)
            self.assertEqual(result["refresh"]["uniqueIncidents"], 1)
            coimbatore = result["districts"]["Coimbatore"]
            self.assertEqual(coimbatore["dominantCategory"], "flood_rain")
            self.assertEqual(coimbatore["totalCount"], 1)
            self.assertEqual(coimbatore["incidents"][0]["placeName"], "Pollachi")

    def test_daily_refresh_is_scheduled_for_630_am_ist(self):
        before_refresh = datetime(2026, 11, 25, 0, 59, tzinfo=timezone.utc)
        at_refresh = datetime(2026, 11, 25, 1, 0, tzinfo=timezone.utc)

        self.assertEqual(
            web_app._next_incident_refresh(before_refresh).isoformat(),
            "2026-11-25T06:30:00+05:30",
        )
        self.assertEqual(
            web_app._next_incident_refresh(at_refresh).isoformat(),
            "2026-11-26T06:30:00+05:30",
        )

    def test_nominatim_results_are_persistently_cached(self):
        response = SimpleNamespace(
            json=lambda: [{"lat": "10.658", "lon": "76.934"}]
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "incidents.sqlite3"
        ), patch.object(
            web_app, "_approved_request", return_value=response
        ) as approved_request, patch.object(web_app, "_NOMINATIM_LAST_REQUEST", 0.0):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            first = web_app._geocode_google_news_place("Coimbatore", "Pollachi")
            second = web_app._geocode_google_news_place("Coimbatore", "Pollachi")

            self.assertEqual(first, (10.658, 76.934, None))
            self.assertEqual(second, first)
            approved_request.assert_called_once()
            self.assertIn("nominatim.openstreetmap.org/search", approved_request.call_args.args[1])

    def test_get_incidents_returns_all_38_canonical_districts(self):
        cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]
        now = datetime.now(timezone.utc)
        timestamp = now.isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "incidents.sqlite3"
        ):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            connection = incident_dashboard.connect_database(str(web_app.DATABASE_PATH))
            try:
                connection.execute(
                    """
                    INSERT INTO map_incidents
                        (id, district, title, category, place_name, lat, lon, source,
                         published_at, url)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "map-incident-1", "Coimbatore", "Road accident in Pollachi",
                        "road_accident", "Pollachi", 10.658, 76.934, "The Hindu",
                        timestamp, "https://news.google.com/rss/articles/pollachi-1",
                    ),
                )
                connection.execute(
                    "INSERT INTO map_refresh_state (key, value) VALUES ('last_updated', ?)",
                    (timestamp,),
                )
                connection.commit()
            finally:
                connection.close()

            status, _, body = self._request("/api/incidents", cookie=cookie)

        self.assertEqual(status, "200 OK")
        result = json.loads(body)
        self.assertEqual(set(result["districts"]), set(web_app.DISTRICTS))
        coimbatore = result["districts"]["Coimbatore"]
        self.assertEqual(coimbatore["dominantCategory"], "road_accident")
        self.assertEqual(coimbatore["totalCount"], 1)
        self.assertEqual(coimbatore["lastUpdated"], timestamp)
        self.assertEqual(
            set(coimbatore["incidents"][0]),
            {"title", "category", "placeName", "lat", "lon", "source", "publishedAt", "url"},
        )

    def test_post_incident_refresh_returns_updated_map(self):
        cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 18
        ).split(";", 1)[0]
        fresh_map = {"districts": {"Madurai": {"totalCount": 2}}, "lastUpdated": "now"}
        with patch.object(
            web_app, "_refresh_google_news_incidents", return_value=fresh_map
        ) as refresh:
            status, _, body = self._request(
                "/api/incidents/refresh", method="POST", payload={}, cookie=cookie
            )

        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body), fresh_map)
        refresh.assert_called_once_with()

    def test_shared_login_credentials_cannot_bypass_database_accounts(self):
        with patch.dict(os.environ, {"WEB_USERNAME": "officer", "WEB_PASSWORD": "long-test-password"}):
            status, headers, body = self._request(
                "/api/login",
                method="POST",
                payload={"username": "officer", "password": "long-test-password"},
            )

        self.assertEqual(status, "503 Service Unavailable")
        self.assertIn("DATABASE_URL", json.loads(body)["error"])
        self.assertNotIn("Set-Cookie", dict(headers))

    def test_login_requires_postgresql(self):
        with patch.dict(os.environ, {}, clear=True):
            status, _, body = self._request(
                "/api/login",
                method="POST",
                payload={"username": "officer", "password": "anything"},
            )

        self.assertEqual(status, "503 Service Unavailable")
        self.assertIn("DATABASE_URL", json.loads(body)["error"])

    def test_collector_can_register_sign_in_and_load_personal_profile(self):
        database = {"row": None}

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).upper()
                if normalized_query.startswith("INSERT INTO COLLECTOR_ACCOUNTS"):
                    database["row"] = (7, *params)
                    self.result = database["row"][:5]
                elif normalized_query.startswith("SELECT"):
                    self.result = database["row"]
                    if "WHERE ID = %S" in normalized_query:
                        self.result = self.result[:5] if self.result else None
                return self

            def fetchone(self):
                return self.result

        connection = FakeConnection()
        registration = {
            "full_name": "  Nila Collector  ",
            "email": "NILA@example.com",
            "phone": "+91 98765 43210",
            "city": "Madurai",
            "password": "a-secure-test-password",
            "password_confirmation": "a-secure-test-password",
        }
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", None
        ), patch("web_app._migrate_legacy_tasks"), patch(
            "web_app.psycopg.connect", return_value=connection
        ):
            status, headers, body = self._request(
                "/api/register", method="POST", payload=registration
            )
            response = json.loads(body)
            self.assertEqual(status, "201 Created")
            self.assertEqual(response["collector_profile"]["full_name"], "Nila Collector")
            self.assertEqual(response["collector_profile"]["email"], "nila@example.com")
            self.assertTrue(
                web_app._verify_collector_password(
                    registration["password"], database["row"][5]
                )
            )
            self.assertNotEqual(database["row"][5], registration["password"])

            cookie = dict(headers)["Set-Cookie"].split(";", 1)[0]
            status, _, body = self._request("/api/session", cookie=cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["collector_profile"]["city"], "Madurai")

            status, _, body = self._request(
                "/api/login",
                method="POST",
                payload={
                    "username": "nila@example.com",
                    "password": registration["password"],
                },
            )

        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body)["role"], "collector")
        self.assertEqual(json.loads(body)["collector_profile"]["full_name"], "Nila Collector")

    def test_collector_registration_requires_postgresql(self):
        registration = {
            "full_name": "Nila Collector",
            "email": "nila@example.com",
            "phone": "9876543210",
            "city": "Madurai",
            "password": "a-secure-test-password",
            "password_confirmation": "a-secure-test-password",
        }
        with patch.object(web_app, "DATABASE_URL", ""):
            session_status, _, session_body = self._request("/api/session")
            status, _, body = self._request(
                "/api/register", method="POST", payload=registration
            )

        self.assertEqual(session_status, "200 OK")
        self.assertFalse(json.loads(session_body)["collector_registration_available"])
        self.assertIn("Madurai", json.loads(session_body)["collector_cities"])
        self.assertEqual(status, "503 Service Unavailable")
        self.assertIn("PostgreSQL", json.loads(body)["error"])

    def test_collector_registration_rejects_invalid_password_confirmation(self):
        registration = {
            "full_name": "Nila Collector",
            "email": "nila@example.com",
            "phone": "9876543210",
            "city": "Madurai",
            "password": "a-secure-test-password",
            "password_confirmation": "a-different-test-password",
        }
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch(
            "web_app.psycopg.connect"
        ) as connect:
            status, _, body = self._request(
                "/api/register", method="POST", payload=registration
            )

        self.assertEqual(status, "400 Bad Request")
        self.assertIn("passwords do not match", json.loads(body)["error"])
        connect.assert_not_called()

    def test_collector_registration_reports_duplicate_email(self):
        class DuplicateEmailConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, _params=None):
                if "INSERT INTO collector_accounts" in query:
                    raise web_app.psycopg.errors.UniqueViolation("duplicate email")
                return self

        registration = {
            "full_name": "Nila Collector",
            "email": "nila@example.com",
            "phone": "9876543210",
            "city": "Madurai",
            "password": "a-secure-test-password",
            "password_confirmation": "a-secure-test-password",
        }
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", None
        ), patch("web_app._migrate_legacy_tasks"), patch(
            "web_app.psycopg.connect", return_value=DuplicateEmailConnection()
        ):
            status, _, body = self._request(
                "/api/register", method="POST", payload=registration
            )

        self.assertEqual(status, "409 Conflict")
        self.assertIn("already exists", json.loads(body)["error"])

    def test_pa_request_approval_links_tasks_and_notifies_district_collector(self):
        database = {
            "collectors": {
                17: {
                    "id": 17,
                    "full_name": "Madurai Collector",
                    "email": "collector.madurai@example.com",
                    "phone": "+91 98765 43210",
                    "city": "Madurai",
                },
                18: {
                    "id": 18,
                    "full_name": "Chennai Collector",
                    "email": "collector.chennai@example.com",
                    "phone": "+91 97890 12345",
                    "city": "Chennai",
                },
            },
            "pa": {},
            "next_pa_id": 41,
            "tasks": {},
            "next_task_id": 1,
        }

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).lower()
                params = params or ()
                self.result = None
                self.results = []
                if normalized_query.startswith("insert into pa_accounts"):
                    pa_id = database["next_pa_id"]
                    database["next_pa_id"] += 1
                    record = {
                        "id": pa_id,
                        "full_name": params[0],
                        "email": params[1],
                        "phone": params[2],
                        "city": params[3],
                        "password_hash": params[4],
                        "status": "pending",
                        "approved_by_collector_id": None,
                        "created_at": datetime.now(timezone.utc),
                    }
                    database["pa"][pa_id] = record
                    self.result = (
                        pa_id,
                        record["full_name"],
                        record["email"],
                        record["phone"],
                        record["city"],
                        record["status"],
                        record["created_at"],
                    )
                elif normalized_query.startswith(
                    "select count(*) from collector_accounts where city"
                ):
                    self.result = (sum(
                        row["city"] == params[0]
                        for row in database["collectors"].values()
                    ),)
                elif normalized_query.startswith(
                    "select id, full_name, email, phone, city from collector_accounts"
                ):
                    record = database["collectors"].get(params[0])
                    self.result = (
                        tuple(record[key] for key in ("id", "full_name", "email", "phone", "city"))
                        if record else None
                    )
                elif normalized_query.startswith(
                    "select id, full_name, email, phone, city, password_hash"
                ) and "from pa_accounts" in normalized_query:
                    record = next(
                        (row for row in database["pa"].values() if row["email"] == params[0]),
                        None,
                    )
                    self.result = (
                        tuple(record[key] for key in (
                            "id", "full_name", "email", "phone", "city",
                            "password_hash", "status", "approved_by_collector_id",
                        ))
                        if record else None
                    )
                elif normalized_query.startswith("select id, full_name, email, phone, city, approved_by_collector_id"):
                    record = database["pa"].get(params[0])
                    if record and record["status"] == "approved":
                        self.result = tuple(record[key] for key in (
                            "id", "full_name", "email", "phone", "city",
                            "approved_by_collector_id",
                        ))
                elif normalized_query.startswith("select id, full_name, email, phone, city, created_at"):
                    self.results = [
                        tuple(record[key] for key in (
                            "id", "full_name", "email", "phone", "city", "created_at",
                        ))
                        for record in database["pa"].values()
                        if record["city"] == params[0] and record["status"] == "pending"
                    ]
                elif normalized_query.startswith("update pa_accounts"):
                    decision, collector_id, pa_id, city = params
                    record = database["pa"].get(pa_id)
                    if record and record["city"] == city and record["status"] == "pending":
                        record["status"] = decision
                        record["approved_by_collector_id"] = collector_id
                        self.result = (
                            record["id"],
                            record["full_name"],
                            record["city"],
                            record["status"],
                        )
                elif normalized_query.startswith("select city, status from pa_accounts"):
                    record = database["pa"].get(params[0])
                    self.result = (record["city"], record["status"]) if record else None
                elif normalized_query.startswith("insert into collector_tasks"):
                    task_id = database["next_task_id"]
                    database["next_task_id"] += 1
                    now = datetime.now(timezone.utc)
                    task = {
                        "id": task_id,
                        "task_date": params[0],
                        "task_text": params[1],
                        "collector_account_id": params[2],
                        "pa_account_id": params[3],
                        "is_complete": False,
                        "created_at": now,
                        "updated_at": now,
                    }
                    database["tasks"][task_id] = task
                    self.result = (
                        task_id,
                        task["task_date"],
                        task["task_text"],
                        task["is_complete"],
                        task["created_at"],
                        task["updated_at"],
                    )
                elif normalized_query.startswith(
                    "select id, task_date, task_text, is_complete"
                ):
                    start, end, owner_id = params
                    owner_column = (
                        "collector_account_id"
                        if "collector_account_id = %s" in normalized_query
                        else "pa_account_id"
                    )
                    self.results = [
                        (
                            task["id"],
                            task["task_date"],
                            task["task_text"],
                            task["is_complete"],
                            task["created_at"],
                            task["updated_at"],
                        )
                        for task in database["tasks"].values()
                        if start <= task["task_date"] <= end
                        and task[owner_column] == owner_id
                    ]
                return self

            def fetchone(self):
                return self.result

            def fetchall(self):
                return self.results

        connection = FakeConnection()
        credentials = {
            "WEB_USERNAME": "",
            "WEB_PASSWORD": "",
            "PA_USERNAME": "",
            "PA_PASSWORD": "",
        }
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_URL", "postgresql://test/db"
        ), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", None
        ), patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "tasks.sqlite3"
        ), patch.dict(os.environ, credentials), patch(
            "web_app.psycopg.connect", return_value=connection
        ), patch(
            "web_app.requests.post"
        ) as external_message:
            status, headers, body = self._request(
                "/api/register-pa",
                method="POST",
                payload={
                    "full_name": "Priya PA",
                    "email": "priya.pa@example.com",
                    "phone": "+91 91234 56789",
                    "city": "Madurai",
                    "password": "a-secure-pa-test-password",
                    "password_confirmation": "a-secure-pa-test-password",
                },
            )
            result = json.loads(body)
            self.assertEqual(status, "201 Created")
            self.assertEqual(result["request"]["status"], "pending")
            self.assertIn("in-app approval inbox", result["message"])
            self.assertNotIn("Set-Cookie", dict(headers))

            status, _, body = self._request(
                "/api/login",
                method="POST",
                payload={
                    "username": "priya.pa@example.com",
                    "password": "a-secure-pa-test-password",
                },
            )
            self.assertEqual(status, "403 Forbidden")
            self.assertIn("awaiting Collector approval", json.loads(body)["error"])

            madurai_cookie = web_app._session_cookie(
                {"wsgi.url_scheme": "http"}, "collector", 17
            ).split(";", 1)[0]
            chennai_cookie = web_app._session_cookie(
                {"wsgi.url_scheme": "http"}, "collector", 18
            ).split(";", 1)[0]
            status, _, body = self._request(
                "/api/pa-requests", cookie=madurai_cookie
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(len(json.loads(body)["requests"]), 1)

            status, _, body = self._request(
                "/api/pa-requests/41",
                method="PATCH",
                payload={"decision": "approved"},
                cookie=chennai_cookie,
            )
            self.assertEqual(status, "403 Forbidden")

            status, _, body = self._request(
                "/api/pa-requests/41",
                method="PATCH",
                payload={"decision": "approved"},
                cookie=madurai_cookie,
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["request"]["status"], "approved")

            status, headers, body = self._request(
                "/api/login",
                method="POST",
                payload={
                    "username": "priya.pa@example.com",
                    "password": "a-secure-pa-test-password",
                },
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["role"], "pa")
            pa_cookie = dict(headers)["Set-Cookie"].split(";", 1)[0]
            status, _, body = self._request("/api/session", cookie=pa_cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["pa_profile"]["city"], "Madurai")
            status, _, body = self._request(
                "/api/tasks",
                method="POST",
                payload={
                    "task_date": web_app._today().isoformat(),
                    "task_text": "Review Madurai flood response",
                },
                cookie=pa_cookie,
            )
            self.assertEqual(status, "201 Created")

            status, _, body = self._request("/api/tasks", cookie=madurai_cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(
                json.loads(body)["tasks"][0]["task_text"],
                "Review Madurai flood response",
            )
            status, _, body = self._request("/api/tasks", cookie=chennai_cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["tasks"], [])

            status, _, body = self._request(
                "/api/register-pa",
                method="POST",
                payload={
                    "full_name": "Anu PA",
                    "email": "anu.pa@example.com",
                    "phone": "+91 92345 67890",
                    "city": "Chennai",
                    "password": "another-secure-pa-password",
                    "password_confirmation": "another-secure-pa-password",
                },
            )
            self.assertEqual(status, "201 Created")
            status, _, body = self._request(
                "/api/pa-requests/42",
                method="PATCH",
                payload={"decision": "rejected"},
                cookie=chennai_cookie,
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["request"]["status"], "rejected")
            status, _, body = self._request(
                "/api/login",
                method="POST",
                payload={
                    "username": "anu.pa@example.com",
                    "password": "another-secure-pa-password",
                },
            )
            self.assertEqual(status, "403 Forbidden")
            self.assertIn("not approved", json.loads(body)["error"])
            external_message.assert_not_called()

    def test_pa_login_receives_pa_role(self):
        credentials = {
            "WEB_USERNAME": "collector",
            "WEB_PASSWORD": "collector-test-password",
            "PA_USERNAME": "assistant",
            "PA_PASSWORD": "pa-test-password",
        }
        with patch.dict(os.environ, credentials):
            status, headers, body = self._request(
                "/api/login",
                method="POST",
                payload={"username": "assistant", "password": "pa-test-password"},
            )

        self.assertEqual(status, "503 Service Unavailable")
        self.assertIn("DATABASE_URL", json.loads(body)["error"])
        self.assertNotIn("Set-Cookie", dict(headers))

    def test_pa_tasks_persist_and_collector_can_only_mark_complete(self):
        connection = FakeWorkspaceConnection()
        collector_profile = {
            "id": 17,
            "full_name": "Madurai Collector",
            "email": "collector.madurai@example.com",
            "phone": "+91 98765 43210",
            "city": "Madurai",
        }
        pa_profile = {
            "id": 41,
            "full_name": "Madurai PA",
            "email": "pa.madurai@example.com",
            "phone": "+91 91234 56789",
            "city": "Madurai",
            "approved_by_collector_id": 17,
        }
        pa_cookie = web_app._session_cookie({"wsgi.url_scheme": "http"}, "pa", 41).split(";", 1)[0]
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 17
        ).split(";", 1)[0]

        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch("web_app.psycopg.connect", return_value=connection), patch.object(
            web_app, "_get_collector_profile", return_value=collector_profile
        ), patch.object(
            web_app, "_get_pa_profile", return_value=pa_profile
        ):
            status, _, body = self._request(
                "/api/tasks",
                method="POST",
                payload={
                    "task_date": web_app._today().isoformat(),
                    "task_text": "Review district report",
                },
                cookie=pa_cookie,
            )
            task = json.loads(body)["task"]
            self.assertEqual(status, "201 Created")
            stored_task = connection.tasks[task["id"]]
            self.assertEqual(stored_task["collector_account_id"], 17)
            self.assertEqual(stored_task["pa_account_id"], 41)

            status, _, body = self._request("/api/tasks", cookie=collector_cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["tasks"][0]["task_text"], "Review district report")

            status, _, body = self._request(
                f"/api/tasks/{task['id']}",
                method="PATCH",
                payload={"task_text": "Change not allowed"},
                cookie=collector_cookie,
            )
            self.assertEqual(status, "403 Forbidden")

            status, _, body = self._request(
                f"/api/tasks/{task['id']}",
                method="PATCH",
                payload={"is_complete": True},
                cookie=collector_cookie,
            )
            self.assertEqual(status, "200 OK")
            self.assertTrue(json.loads(body)["task"]["is_complete"])

            status, _, body = self._request(
                f"/api/tasks/{task['id']}",
                method="PATCH",
                payload={"task_text": "Updated by PA"},
                cookie=pa_cookie,
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["task"]["task_text"], "Updated by PA")

            status, _, _ = self._request(
                f"/api/tasks/{task['id']}",
                method="DELETE",
                cookie=collector_cookie,
            )
            self.assertEqual(status, "403 Forbidden")

    def test_meeting_minutes_are_pa_uploaded_and_semantically_retrieved_for_collector(self):
        uploaded_date = web_app._today().isoformat()
        pa_cookie = web_app._session_cookie({"wsgi.url_scheme": "http"}, "pa", 41).split(";", 1)[0]
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 17
        ).split(";", 1)[0]
        connection = FakeWorkspaceConnection()
        pa_profile = {
            "id": 41,
            "full_name": "Madurai PA",
            "email": "pa.madurai@example.com",
            "phone": "+91 91234 56789",
            "city": "Madurai",
            "approved_by_collector_id": 17,
        }
        collector_profiles = {
            17: {"id": 17, "full_name": "Madurai Collector", "city": "Madurai"},
            18: {"id": 18, "full_name": "Chennai Collector", "city": "Chennai"},
        }
        llm_messages = []

        def fake_embedder(texts):
            return [
                [1.0, 0.0]
                if "bridge" in text.lower() or "repair" in text.lower()
                else [0.0, 1.0]
                for text in texts
            ]

        fake_llm = SimpleNamespace(
            invoke=lambda messages: (
                llm_messages.append(messages)
                or SimpleNamespace(content="The bridge repair is scheduled for next month.")
            )
        )
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch("web_app.psycopg.connect", return_value=connection), patch.object(
            web_app, "_get_pa_profile", return_value=pa_profile
        ), patch.object(
            web_app, "_get_collector_profile",
            side_effect=lambda collector_id: collector_profiles.get(collector_id),
        ), patch.object(
            web_app, "_meeting_embedder", return_value=fake_embedder
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ):
            for department, information in (
                ("Revenue Department", "Land registration applications need identity documents."),
                ("Public Works Department", "Bridge repair is scheduled for next month after inspection."),
            ):
                status, _, _ = self._request(
                    "/api/meeting-minutes/upload",
                    method="POST",
                    payload={
                        "meeting_date": uploaded_date,
                        "department": department,
                        "information": information,
                    },
                    cookie=pa_cookie,
                )
                self.assertEqual(status, "201 Created")

            status, _, body = self._request(
                "/api/meeting-minutes/chat",
                method="POST",
                payload={
                    "meeting_date": uploaded_date,
                    "question": "What is the bridge repair schedule?",
                },
                cookie=collector_cookie,
            )

            self.assertEqual(status, "200 OK")
            self.assertIn("next month", json.loads(body)["answer"])
            evidence = llm_messages[0][-1]["content"]
            self.assertIn("Public Works Department", evidence)
            self.assertIn("Bridge repair", evidence)
            self.assertNotIn("Revenue Department", evidence)
            self.assertEqual(len(connection.minutes), 2)
            self.assertTrue(all(
                record["collector_account_id"] == 17
                for record in connection.minutes.values()
            ))
            self.assertEqual(
                web_app._retrieve_meeting_minutes(uploaded_date, "meeting recap", 18),
                [],
            )

    def test_meeting_minutes_routes_enforce_pa_and_collector_roles(self):
        pa_cookie = f"{web_app.COOKIE_NAME}={web_app.create_session_token(role='pa')}"
        collector_cookie = (
            f"{web_app.COOKIE_NAME}={web_app.create_session_token(role='collector')}"
        )

        status, _, _ = self._request(
            "/api/meeting-minutes/chat",
            method="POST",
            payload={"meeting_date": web_app._today().isoformat(), "question": "What was decided?"},
            cookie=pa_cookie,
        )
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self._request(
            "/api/meeting-minutes/upload",
            method="POST",
            payload={
                "meeting_date": web_app._today().isoformat(),
                "department": "Revenue",
                "information": "Meeting information.",
            },
            cookie=collector_cookie,
        )
        self.assertEqual(status, "403 Forbidden")

    def test_broad_meeting_query_retrieves_date_notes_for_a_concise_groq_summary(self):
        uploaded_date = web_app._today().isoformat()
        older_date = (web_app._today() - timedelta(days=1)).isoformat()
        pa_cookie = web_app._session_cookie({"wsgi.url_scheme": "http"}, "pa", 41).split(";", 1)[0]
        collector_cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "collector", 17
        ).split(";", 1)[0]
        connection = FakeWorkspaceConnection()
        pa_profile = {
            "id": 41,
            "full_name": "Madurai PA",
            "email": "pa.madurai@example.com",
            "phone": "+91 91234 56789",
            "city": "Madurai",
            "approved_by_collector_id": 17,
        }
        collector_profile = {
            "id": 17,
            "full_name": "Madurai Collector",
            "city": "Madurai",
        }
        llm_messages = []

        def fake_embedder(texts):
            return [[0.0, 1.0] if text == "About meeting" else [1.0, 0.0] for text in texts]

        def fake_invoke(messages):
            llm_messages.append(messages)
            return SimpleNamespace(content="- Enrollment needs follow-up.\n- Attendance should be monitored.")

        fake_llm = SimpleNamespace(invoke=fake_invoke)
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch("web_app.psycopg.connect", return_value=connection), patch.object(
            web_app, "_get_pa_profile", return_value=pa_profile
        ), patch.object(
            web_app, "_get_collector_profile", return_value=collector_profile
        ), patch.object(
            web_app, "_meeting_embedder", return_value=fake_embedder
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ):
            for meeting_date, department, information in (
                (uploaded_date, "Education Department", "Student enrollment needs follow-up."),
                (uploaded_date, "School Administration", "Daily attendance should be monitored."),
                (older_date, "Health Department", "The clinic schedule was reviewed."),
            ):
                status, _, _ = self._request(
                    "/api/meeting-minutes/upload",
                    method="POST",
                    payload={
                        "meeting_date": meeting_date,
                        "department": department,
                        "information": information,
                    },
                    cookie=pa_cookie,
                )
                self.assertEqual(status, "201 Created")

            status, _, body = self._request(
                "/api/meeting-minutes/chat",
                method="POST",
                payload={"meeting_date": uploaded_date, "question": "About meeting"},
                cookie=collector_cookie,
            )

        self.assertEqual(status, "200 OK")
        self.assertIn("Enrollment needs follow-up", json.loads(body)["answer"])
        evidence = llm_messages[0][-1]["content"]
        self.assertIn("Student enrollment needs follow-up", evidence)
        self.assertIn("Daily attendance should be monitored", evidence)
        self.assertNotIn("clinic schedule", evidence)
        self.assertIn("only the essential points as concise bullets", llm_messages[0][0]["content"])

    def test_meeting_minutes_surfaces_groq_api_errors_as_gateway_errors(self):
        collector_cookie = (
            f"{web_app.COOKIE_NAME}={web_app.create_session_token(role='collector')}"
        )

        def fail_invoke(_messages):
            raise APIError("upstream unavailable", request=None, body=None)

        fake_llm = SimpleNamespace(invoke=fail_invoke)
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app,
            "_retrieve_meeting_minutes",
            return_value=[{
                "meeting_date": web_app._today().isoformat(),
                "department": "Revenue",
                "text": "The department will provide a status report.",
                "score": 0.8,
            }],
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            status, _, body = self._request(
                "/api/meeting-minutes/chat",
                method="POST",
                payload={
                    "meeting_date": web_app._today().isoformat(),
                    "question": "What will the department provide?",
                },
                cookie=collector_cookie,
            )

        self.assertEqual(status, "502 Bad Gateway")
        self.assertIn("could not generate an answer", json.loads(body)["error"])

    def test_public_registration_creates_a_public_session_and_login_role(self):
        profile = {
            "id": 73,
            "full_name": "Nila Resident",
            "age": 34,
            "email": "nila@example.com",
            "phone": "+919876543210",
            "district": "Madurai",
            "area": "Anna Nagar",
        }
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_login_is_limited", return_value=False
        ), patch.object(web_app, "_register_public_user", return_value=profile), patch.object(
            web_app, "_authenticate_registered_collector", return_value=None
        ), patch.object(web_app, "_authenticate_registered_pa", return_value=None), patch.object(
            web_app, "_authenticate_registered_public_user", return_value=profile
        ), patch.object(web_app, "_get_public_profile", return_value=profile):
            status, headers, body = self._request(
                "/api/register-public",
                method="POST",
                payload={"email": "nila@example.com"},
            )
            response = json.loads(body)
            self.assertEqual(status, "201 Created")
            self.assertEqual(response["role"], "public")
            self.assertEqual(response["public_profile"]["district"], "Madurai")

            cookie = dict(headers)["Set-Cookie"].split(";", 1)[0]
            status, _, body = self._request("/api/session", cookie=cookie)
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["role"], "public")
            self.assertEqual(json.loads(body)["public_profile"]["area"], "Anna Nagar")

            status, headers, body = self._request(
                "/api/login",
                method="POST",
                payload={"username": "nila@example.com", "password": "valid-password"},
            )
            self.assertEqual(status, "200 OK")
            self.assertEqual(json.loads(body)["role"], "public")
            self.assertEqual(
                web_app._session_role(
                    dict(headers)["Set-Cookie"].split(";", 1)[0].split("=", 1)[1]
                ),
                "public",
            )

    def test_public_accounts_cannot_access_collector_dashboard_apis(self):
        cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "public", 73
        ).split(";", 1)[0]
        status, _, body = self._request("/api/dashboard", cookie=cookie)

        self.assertEqual(status, "403 Forbidden")
        self.assertIn("public issue reports only", json.loads(body)["error"])

    def test_public_users_can_transcribe_audio_for_issue_descriptions(self):
        cookie = web_app._session_cookie(
            {"wsgi.url_scheme": "http"}, "public", 73
        ).split(";", 1)[0]
        audio = b"sample audio bytes"
        payload = {
            "audio_base64": base64.b64encode(audio).decode("ascii"),
            "filename": "issue-recording.webm",
            "content_type": "audio/webm",
        }
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.speech_transcription,
            "transcribe_audio",
            return_value="Water supply is interrupted.",
        ) as transcribe:
            status, _, body = self._request(
                "/api/transcribe",
                method="POST",
                payload=payload,
                cookie=cookie,
            )

        self.assertEqual(status, "200 OK")
        self.assertEqual(
            json.loads(body),
            {"transcript": "Water supply is interrupted."},
        )
        transcribe.assert_called_once_with(
            audio_bytes=audio,
            filename="issue-recording.webm",
            content_type="audio/webm",
            api_key="test-key",
        )

    def test_public_user_registration_is_postgres_backed_and_password_hashed(self):
        registration = {
            "full_name": "Nila Resident",
            "age": 34,
            "email": "nila@example.com",
            "phone": "+919876543210",
            "district": "Madurai",
            "area": "Anna Nagar",
            "password": "a-secure-public-password",
            "password_confirmation": "a-secure-public-password",
        }
        database = {"row": None}

        class FakePublicAccountConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).lower()
                if normalized_query.startswith("insert into public_users"):
                    database["row"] = (73, *params)
                    self.result = (73, *params[:6])
                elif normalized_query.startswith("select id, full_name, age, email"):
                    self.result = database["row"]
                else:
                    self.result = None
                return self

            def fetchone(self):
                return self.result

        connection = FakePublicAccountConnection()
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_collector_db_connection", return_value=connection
        ), patch.object(web_app, "_ensure_collector_account_table"):
            profile = web_app._register_public_user(registration)
            authenticated = web_app._authenticate_registered_public_user(
                "NILA@example.com", registration["password"]
            )

        self.assertEqual(profile["id"], 73)
        self.assertEqual(profile["age"], 34)
        self.assertEqual(profile["district"], "Madurai")
        self.assertTrue(
            web_app._verify_collector_password(registration["password"], database["row"][7])
        )
        self.assertEqual(authenticated["email"], "nila@example.com")

    def test_public_registration_validates_age_and_profile_fields(self):
        registration = {
            "full_name": " Nila Resident ",
            "age": 34,
            "email": "NILA@example.com",
            "phone": "+91 98765 43210",
            "district": "Madurai",
            "area": " Anna Nagar ",
            "password": "a-secure-public-password",
            "password_confirmation": "a-secure-public-password",
        }
        account = web_app._validate_public_registration(registration)
        self.assertEqual(account["email"], "nila@example.com")
        self.assertEqual(account["district"], "Madurai")
        self.assertEqual(account["area"], "Anna Nagar")

        registration["age"] = True
        with self.assertRaises(web_app.RequestError):
            web_app._validate_public_registration(registration)

    def test_public_issue_categories_and_area_normalization(self):
        self.assertEqual(
            web_app._categorize_public_issue("The drainage is blocked and water is overflowing."),
            "drainage",
        )
        self.assertEqual(
            web_app._categorize_public_issue("No drinking water supply in the neighbourhood."),
            "water",
        )
        self.assertEqual(
            web_app._categorize_public_issue("There is a large pothole on the road."),
            "roads",
        )
        self.assertEqual(
            web_app._categorize_public_issue("The local school needs a classroom repair."),
            "education",
        )
        self.assertEqual(
            web_app._normalize_public_issue_area("  Anna-Nagar "),
            web_app._normalize_public_issue_area("anna nagar"),
        )

    def test_ai_classification_translates_tamil_and_selects_a_supported_department(self):
        response = SimpleNamespace(content=json.dumps({
            "english_translation": "There is heavy water stagnation in my area.",
            "department": "Municipal Administration and Water Supply Department",
        }))
        fake_llm = SimpleNamespace(invoke=Mock(return_value=response))
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test-key",
            "PRIMARY_MODEL": "openai/gpt-oss-120b",
        }), patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ) as chat_groq:
            result = web_app._classify_public_issue_department(
                "என்னுடைய ஏரியாவில் தண்ணீர் தேக்கம் அதிகமாக உள்ளது.",
                "Chennai",
                "K K Nagar",
            )

        self.assertEqual(
            result["english_description"],
            "There is heavy water stagnation in my area.",
        )
        self.assertEqual(web_app._categorize_public_issue(result["english_description"]), "water")
        self.assertEqual(
            result["department"],
            "Municipal Administration and Water Supply Department",
        )
        chat_groq.assert_called_once_with(
            model="openai/gpt-oss-120b",
            temperature=0,
            api_key="test-key",
        )
        classification_input = json.loads(fake_llm.invoke.call_args.args[0][1]["content"])
        self.assertEqual(classification_input["district"], "Chennai")
        self.assertEqual(classification_input["area"], "K K Nagar")
        self.assertIn("என்னுடைய ஏரியாவில்", classification_input["report"])

    def test_ai_classification_rejects_department_names_outside_the_allowed_list(self):
        response = SimpleNamespace(content=json.dumps({
            "english_translation": "The ration shop is closed.",
            "department": "Ration Shop Department",
        }))
        fake_llm = SimpleNamespace(invoke=Mock(return_value=response))
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test-key",
            "PRIMARY_MODEL": "openai/gpt-oss-120b",
        }), patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ):
            with self.assertRaises(web_app.RequestError) as error:
                web_app._classify_public_issue_department(
                    "ரேஷன் கடை மூடப்பட்டுள்ளது",
                    "Chennai",
                    "K K Nagar",
                )

        self.assertEqual(error.exception.status, "502 Bad Gateway")

    def test_public_issue_submissions_deduplicate_by_district_area_and_category(self):
        class FakeIssueConnection:
            def __init__(self):
                self.issues = {}
                self.reports = set()
                self.next_id = 1
                self.result = None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).lower()
                params = params or ()
                self.result = None
                if normalized_query.startswith("insert into public_issues"):
                    (
                        district,
                        area,
                        area_key,
                        category,
                        description,
                        department,
                        english_description,
                        creator_id,
                    ) = params
                    key = (district, area_key, category, department)
                    issue = self.issues.get(key)
                    if issue is None:
                        issue = {
                            "id": self.next_id,
                            "district": district,
                            "area_name": area,
                            "description": description,
                            "category": category,
                            "department": department,
                            "english_description": english_description,
                            "status": "open",
                            "created_by": creator_id,
                            "created_at": datetime.now(timezone.utc),
                        }
                        self.issues[key] = issue
                        self.next_id += 1
                    self.result = tuple(
                        issue[key]
                        for key in (
                            "id",
                            "area_name",
                            "description",
                            "category",
                            "department",
                            "english_description",
                            "status",
                            "created_at",
                        )
                    )
                elif normalized_query.startswith("insert into public_issue_reports"):
                    self.reports.add((params[0], params[1]))
                elif normalized_query.startswith("select count(*) from public_issue_reports"):
                    self.result = (
                        sum(issue_id == params[0] for issue_id, _ in self.reports),
                    )
                return self

            def fetchone(self):
                return self.result

        profiles = {
            1: {"id": 1, "district": "Madurai"},
            2: {"id": 2, "district": "Madurai"},
            3: {"id": 3, "district": "Chennai"},
        }
        connection = FakeIssueConnection()
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch.object(web_app, "_get_public_profile", side_effect=profiles.get), patch.object(
            web_app, "_collector_db_connection", return_value=connection
        ), patch.object(web_app, "_ensure_collector_account_table"        ), patch.object(
            web_app,
            "_classify_public_issue_department",
            side_effect=[
                {
                    "department": "Municipal Administration and Water Supply Department",
                    "english_description": "No water supply in the area.",
                },
                {
                    "department": "Municipal Administration and Water Supply Department",
                    "english_description": "Water is not supplied in the area.",
                },
                {
                    "department": "Municipal Administration and Water Supply Department",
                    "english_description": "No water supply in the area.",
                },
                {
                    "department": "Agriculture and Farmers Welfare Department",
                    "english_description": "Irrigation water for crops is unavailable.",
                },
            ],
        ):
            first = web_app._submit_public_issue(
                1,
                {"area_name": "Anna Nagar", "description": "No water supply in the area."},
            )
            duplicate = web_app._submit_public_issue(
                2,
                {"area_name": "anna-nagar", "description": "Water is not supplied in the area!"},
            )
            other_district = web_app._submit_public_issue(
                3,
                {"area_name": "anna nagar", "description": "No water supply in the area."},
            )
            different_department = web_app._submit_public_issue(
                2,
                {"area_name": "Anna Nagar", "description": "No irrigation water for crops."},
            )

        self.assertEqual(first["id"], duplicate["id"])
        self.assertEqual(
            first["department"],
            "Municipal Administration and Water Supply Department",
        )
        self.assertEqual(first["english_description"], "No water supply in the area.")
        self.assertEqual(first["report_count"], 1)
        self.assertEqual(duplicate["report_count"], 2)
        self.assertNotEqual(first["id"], other_district["id"])
        self.assertNotEqual(first["id"], different_department["id"])
        self.assertEqual(len(connection.issues), 3)

    def test_collector_public_issue_list_is_filtered_to_registered_district(self):
        class FakeIssueListConnection:
            def __init__(self):
                self.queries = []
                self.result = []

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).lower()
                self.queries.append((normalized_query, params))
                if normalized_query.startswith("select i.id, i.area_name"):
                    self.result = [
                        (
                            91,
                            "Anna Nagar",
                            "Water supply is unavailable.",
                            "water",
                            "Municipal Administration and Water Supply Department",
                            "Water supply is unavailable.",
                            "open",
                            2,
                            datetime.now(timezone.utc),
                            [
                                {
                                    "details": "Water supply is unavailable.",
                                    "english_details": "Water supply is unavailable.",
                                },
                                {
                                    "details": "நேற்று முதல் தண்ணீர் இல்லை.",
                                    "english_details": "There has been no water since yesterday.",
                                },
                            ],
                        )
                    ]
                elif normalized_query.startswith("select category, count(*)"):
                    self.result = [("water", 1)]
                return self

            def fetchall(self):
                return self.result

        connection = FakeIssueListConnection()
        collector = {
            "id": 17,
            "full_name": "Madurai Collector",
            "email": "collector@example.com",
            "phone": "9876543210",
            "city": "Madurai",
        }
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch.object(web_app, "_get_collector_profile", return_value=collector), patch.object(
            web_app, "_collector_db_connection", return_value=connection
        ), patch.object(web_app, "_ensure_collector_account_table"):
            result = web_app._list_public_issues("collector", 17)

        self.assertEqual(result["district"], "Madurai")
        self.assertEqual(result["open_count"], 1)
        self.assertEqual(
            result["issues"][0]["department"],
            "Municipal Administration and Water Supply Department",
        )
        self.assertEqual(
            result["issues"][0]["reports"][1]["english_details"],
            "There has been no water since yesterday.",
        )
        self.assertEqual(result["issues"][0]["report_count"], 2)
        self.assertIn("i.district = %s and i.status = 'open'", connection.queries[0][0])
        self.assertEqual(connection.queries[0][1], ("Madurai",))

    def test_collector_cannot_resolve_an_issue_from_another_district(self):
        class FakeResolutionConnection:
            def __init__(self):
                self.result = None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                normalized_query = " ".join(query.split()).lower()
                self.result = None
                if normalized_query.startswith("select district, status from public_issues"):
                    self.result = ("Chennai", "open")
                return self

            def fetchone(self):
                return self.result

        collector = {
            "id": 17,
            "full_name": "Madurai Collector",
            "email": "collector@example.com",
            "phone": "9876543210",
            "city": "Madurai",
        }
        connection = FakeResolutionConnection()
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch.object(web_app, "_get_collector_profile", return_value=collector), patch.object(
            web_app, "_collector_db_connection", return_value=connection
        ), patch.object(web_app, "_ensure_collector_account_table"):
            with self.assertRaises(web_app.RequestError) as error:
                web_app._resolve_public_issue(91, 17)

        self.assertEqual(error.exception.status, "403 Forbidden")

    def test_collector_can_resolve_an_open_issue_in_own_district(self):
        class FakeResolutionConnection:
            def __init__(self):
                self.query = ""
                self.params = None
                self.result = None

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, params=None):
                self.query = " ".join(query.split()).lower()
                self.params = params
                self.result = (params[1], "resolved")
                return self

            def fetchone(self):
                return self.result

        collector = {
            "id": 17,
            "full_name": "Madurai Collector",
            "email": "collector@example.com",
            "phone": "9876543210",
            "city": "Madurai",
        }
        connection = FakeResolutionConnection()
        with patch.object(web_app, "DATABASE_URL", "postgresql://test/db"), patch.object(
            web_app, "_COLLECTOR_SCHEMA_URL", "postgresql://test/db"
        ), patch.object(web_app, "_get_collector_profile", return_value=collector), patch.object(
            web_app, "_collector_db_connection", return_value=connection
        ), patch.object(web_app, "_ensure_collector_account_table"):
            result = web_app._resolve_public_issue(91, 17)

        self.assertEqual(result, {"id": 91, "status": "resolved"})
        self.assertIn("where id = %s and district = %s and status = 'open'", connection.query)
        self.assertEqual(connection.params, (17, 91, "Madurai"))

    def _request(self, path, method="GET", payload=None, cookie="", query_string=""):
        raw_body = json.dumps(payload or {}).encode("utf-8")
        environ = {
            "PATH_INFO": path,
            "QUERY_STRING": query_string,
            "REQUEST_METHOD": method,
            "CONTENT_LENGTH": str(len(raw_body)) if payload is not None else "0",
            "CONTENT_TYPE": "application/json",
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(raw_body),
        }
        if cookie:
            environ["HTTP_COOKIE"] = cookie
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        body = b"".join(web_app.application(environ, start_response))
        return captured["status"], captured["headers"], body


class WebsiteChatResponseTests(unittest.TestCase):
    def test_makkal_mitra_application_help_uses_only_the_trusted_app_guide(self):
        payload = {
            "response_type": "text",
            "title": "Submitting an issue",
            "summary": "Public residents can use the issue form.",
            "answer": "Review the report before submitting it.",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []
        fake_llm = SimpleNamespace(
            invoke=lambda messages: (
                calls.append(messages) or SimpleNamespace(content=json.dumps(payload))
            )
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index"
        ) as load_index, patch.object(
            web_app, "_tavily_web_search"
        ) as tavily_search, patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ):
            response = web_app._chat_response(
                {"question": "How do I submit a public issue?"},
                assistant_name="Makkal Mitra",
                application_context=web_app.MAKKAL_MITRA_APPLICATION_GUIDE,
                allow_incident_data=False,
                retrieve_sources=False,
            )

        self.assertIn("You are Makkal Mitra", calls[0][0]["content"])
        self.assertIn("Trusted application guide", calls[0][-1]["content"])
        self.assertIn("Public residents can submit", calls[0][-1]["content"])
        self.assertEqual(response["sources"], [])
        self.assertEqual(response["last_updated"], "")
        load_index.assert_not_called()
        tavily_search.assert_not_called()

    def test_answer_evaluation_parser_validates_score_ranges_and_claim_counts(self):
        parsed = web_app._parse_answer_evaluation(json.dumps({
            "accuracy_score": 87.5,
            "relevance_score": 92,
            "factual_claims": 4,
            "unsupported_claims": 1,
            "missing_claims": 2,
        }))

        self.assertEqual(parsed["accuracy_score"], 87.5)
        self.assertEqual(parsed["relevance_score"], 92)
        self.assertEqual(parsed["missing_claims"], 2)
        self.assertIsNone(web_app._parse_answer_evaluation(json.dumps({
            "accuracy_score": 101,
            "relevance_score": 92,
            "factual_claims": 4,
            "unsupported_claims": 1,
        })))
        self.assertIsNone(web_app._parse_answer_evaluation(json.dumps({
            "accuracy_score": 87,
            "relevance_score": 92,
            "factual_claims": 2,
            "unsupported_claims": 3,
            "missing_claims": 0,
        })))
        self.assertIsNone(web_app._parse_answer_evaluation(json.dumps({
            "accuracy_score": 87,
            "relevance_score": 92,
            "factual_claims": 2,
            "unsupported_claims": 1,
            "missing_claims": -1,
        })))

    def test_assistant_evaluation_summary_is_collector_scoped_and_claim_weighted(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "evaluations.sqlite3"
        ):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            with closing(incident_dashboard.connect_database(
                str(web_app.DATABASE_PATH)
            )) as connection, connection:
                connection.executemany(
                    """
                    INSERT INTO assistant_answer_evaluations
                        (collector_id, status, accuracy_score, relevance_score,
                         factual_claims, unsupported_claims, missing_claims,
                         evaluator_model, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (18, "scored", 80, 90, 5, 2, 2, "test-model", now),
                        (18, "scored", 100, 70, 5, 0, None, "test-model", now),
                        (18, "pending", None, None, None, None, None, "test-model", now),
                        (19, "scored", 0, 0, 10, 10, 0, "test-model", now),
                    ],
                )

            summary = web_app._assistant_evaluation_summary(18)

        self.assertEqual(summary["evaluatedAnswers"], 2)
        self.assertEqual(summary["pendingAnswers"], 1)
        self.assertEqual(summary["accuracy"], 90)
        self.assertEqual(summary["relevance"], 80)
        self.assertEqual(summary["hallucinationRate"], 20)
        self.assertEqual(summary["precision"], 80)
        self.assertEqual(summary["recall"], 60)
        self.assertEqual(summary["overallAverage"], 78)
        self.assertEqual(summary["averageMetricCount"], 5)
        self.assertEqual(summary["recallEvaluatedAnswers"], 1)
        self.assertEqual(summary["missingClaims"], 2)
        self.assertEqual(summary["factualClaims"], 10)
        self.assertEqual(summary["unsupportedClaims"], 2)

    def test_assistant_evaluation_average_excludes_unavailable_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "evaluations.sqlite3"
        ):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            with closing(incident_dashboard.connect_database(
                str(web_app.DATABASE_PATH)
            )) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO assistant_answer_evaluations
                        (collector_id, status, accuracy_score, relevance_score,
                         factual_claims, unsupported_claims, missing_claims,
                         evaluator_model, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (18, "scored", 80, 90, 4, 1, None, "test-model", now),
                )

            summary = web_app._assistant_evaluation_summary(18)

        self.assertIsNone(summary["recall"])
        self.assertEqual(summary["overallAverage"], 80)
        self.assertEqual(summary["averageMetricCount"], 4)

    def test_assistant_benchmark_summary_averages_per_response_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            results_path = Path(temp_dir) / "benchmark.csv"
            results_path.write_text(
                "query,status,accuracy,relevance,hallucination_rate,precision,recall,error\n"
                "Question 1,scored,80,90,25,75,60,\n"
                "Question 2,scored,100,70,0,100,,\n"
                "Question 3,failed,,,,,,RuntimeError\n",
                encoding="utf-8",
            )
            with patch.object(
                web_app, "ASSISTANT_BENCHMARK_RESULTS_PATH", results_path
            ):
                summary = web_app._assistant_benchmark_summary()

        self.assertTrue(summary["available"])
        self.assertEqual(summary["queryCount"], 3)
        self.assertEqual(summary["scoredAnswers"], 2)
        self.assertEqual(summary["failedAnswers"], 1)
        self.assertEqual(summary["averages"]["accuracy"]["average"], 90)
        self.assertEqual(summary["averages"]["accuracy"]["responseCount"], 2)
        self.assertEqual(summary["averages"]["hallucinationRate"]["average"], 12.5)
        self.assertEqual(summary["averages"]["precision"]["average"], 87.5)
        self.assertEqual(summary["averages"]["recall"]["average"], 60)
        self.assertEqual(summary["averages"]["recall"]["responseCount"], 1)

    def test_assistant_evaluation_database_adds_recall_column_to_existing_table(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "evaluations.sqlite3"
            with closing(incident_dashboard.connect_database(str(database_path))) as connection, connection:
                connection.execute(
                    """
                    CREATE TABLE assistant_answer_evaluations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        collector_id INTEGER NOT NULL,
                        status TEXT NOT NULL,
                        accuracy_score REAL,
                        relevance_score REAL,
                        factual_claims INTEGER,
                        unsupported_claims INTEGER,
                        evaluator_model TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        completed_at TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO assistant_answer_evaluations
                        (collector_id, status, evaluator_model, created_at)
                    VALUES (18, 'pending', 'test-model', ?)
                    """,
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
                )

            incident_dashboard.initialize_database(str(database_path))

            with closing(incident_dashboard.connect_database(str(database_path))) as connection:
                columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(assistant_answer_evaluations)"
                    )
                }
                row = connection.execute(
                    "SELECT missing_claims FROM assistant_answer_evaluations"
                ).fetchone()

        self.assertIn("missing_claims", columns)
        self.assertIsNone(row["missing_claims"])

    def test_assistant_evaluation_worker_scores_against_retrieved_evidence(self):
        evaluator_output = json.dumps({
            "accuracy_score": 88,
            "relevance_score": 94,
            "factual_claims": 4,
            "unsupported_claims": 1,
            "missing_claims": 2,
        })
        calls = []
        fake_evaluator = SimpleNamespace(
            invoke=lambda messages: (
                calls.append(messages) or SimpleNamespace(content=evaluator_output)
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "evaluations.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch(
            "langchain_groq.ChatGroq", return_value=fake_evaluator
        ):
            incident_dashboard.initialize_database(str(web_app.DATABASE_PATH))
            with closing(incident_dashboard.connect_database(
                str(web_app.DATABASE_PATH)
            )) as connection, connection:
                cursor = connection.execute(
                    """
                    INSERT INTO assistant_answer_evaluations
                        (collector_id, status, evaluator_model, created_at)
                    VALUES (18, 'pending', 'test-model', ?)
                    """,
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
                )
                evaluation_id = int(cursor.lastrowid)

            web_app._run_assistant_evaluation(
                evaluation_id,
                "How many reports were found?",
                "Three reports were found.",
                "[1] District portal\nThree reports were listed.",
                "test-model",
            )
            summary = web_app._assistant_evaluation_summary(18)

        self.assertIn("reference_evidence", calls[0][-1]["content"])
        self.assertIn("missing_claims", calls[0][0]["content"])
        self.assertEqual(summary["evaluatedAnswers"], 1)
        self.assertEqual(summary["accuracy"], 88)
        self.assertEqual(summary["relevance"], 94)
        self.assertEqual(summary["hallucinationRate"], 25)
        self.assertEqual(summary["precision"], 75)
        self.assertEqual(summary["recall"], 60)

    def test_user_link_extraction_searches_official_subdomains_for_short_page_shells(self):
        page_url = "https://www.tn.gov.in/go.php?dep_id=Mg==&year=MjAyNg=="
        shell_content = "Government of Tamil Nadu. " * 6
        search_content = (
            "The Agriculture - Farmers Welfare Department published new Government Orders. "
            * 5
        )
        extract_response = SimpleNamespace(json=lambda: {
            "results": [{
                "url": page_url,
                "title": "Government of Tamil Nadu",
                "raw_content": shell_content,
            }]
        })
        search_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "url": "https://cms.tn.gov.in/government-orders/agriculture",
                    "title": "Agriculture - Farmers Welfare Department",
                    "content": search_content,
                },
                {
                    "url": "https://tn.gov.in.attacker.example/fake",
                    "title": "Unrelated result",
                    "content": "This result must not be used.",
                },
            ]
        })
        crawl_response = SimpleNamespace(json=lambda: {
            "results": [],
            "failed_results": [{"url": page_url, "error": "No crawlable links found."}],
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app,
            "_approved_request",
            side_effect=[crawl_response, extract_response, search_response],
        ) as approved_request:
            pages = web_app._extract_user_links(
                [page_url], "What are the farmer welfare department orders?"
            )

        self.assertEqual(len(pages), 1)
        self.assertEqual(
            pages[0]["url"],
            "https://cms.tn.gov.in/government-orders/agriculture",
        )
        self.assertIn("Farmers Welfare", pages[0]["content"])
        self.assertEqual(approved_request.call_count, 3)
        crawl_payload = approved_request.call_args_list[0].kwargs["json_body"]
        self.assertEqual(crawl_payload["url"], page_url)
        self.assertFalse(crawl_payload["allow_external"])
        search_payload = approved_request.call_args_list[2].kwargs["json_body"]
        self.assertEqual(search_payload["include_domains"], ["tn.gov.in"])

    def test_user_link_extraction_crawls_from_the_submitted_url(self):
        page_url = "https://www.tn.gov.in/services.php"
        crawl_content = "Tamil Nadu government services include these citizen services. " * 6
        crawl_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "url": "https://www.tn.gov.in/services/citizen-services.php",
                    "title": "Citizen Services",
                    "raw_content": crawl_content,
                },
                {
                    "url": "https://tn.gov.in.attacker.example/services",
                    "title": "Unrelated page",
                    "raw_content": "This page must not be used.",
                },
            ],
            "failed_results": [],
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app,
            "_approved_request",
            return_value=crawl_response,
        ) as approved_request:
            pages = web_app._extract_user_links(
                [page_url], "What services are available?"
            )

        self.assertEqual(len(pages), 1)
        self.assertEqual(
            pages[0]["url"],
            "https://www.tn.gov.in/services/citizen-services.php",
        )
        self.assertIn("citizen services", pages[0]["content"])
        self.assertEqual(approved_request.call_count, 1)
        crawl_call = approved_request.call_args_list[0]
        self.assertTrue(crawl_call.args[1].endswith("/crawl"))
        crawl_payload = crawl_call.kwargs["json_body"]
        self.assertEqual(crawl_payload["url"], page_url)
        self.assertEqual(crawl_payload["max_depth"], 2)
        self.assertEqual(crawl_payload["select_domains"], [r"^(?:[a-z0-9-]+\.)*tn\.gov\.in$"])

    def test_user_link_extraction_keeps_sufficient_direct_page_content(self):
        page_url = "https://www.tn.gov.in/go.php?dep_id=Mg==&year=MjAyNg=="
        direct_content = "Agriculture department Government Order details. " * 8
        extract_response = SimpleNamespace(json=lambda: {
            "results": [{
                "url": page_url,
                "title": "Agriculture Government Orders",
                "raw_content": direct_content,
            }]
        })
        crawl_response = SimpleNamespace(json=lambda: {
            "results": [],
            "failed_results": [],
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", side_effect=[crawl_response, extract_response]
        ) as approved_request:
            pages = web_app._extract_user_links([page_url], "Summarize these orders")

        self.assertEqual(pages[0]["url"], page_url)
        self.assertIn("Government Order details", pages[0]["content"])
        self.assertEqual(approved_request.call_count, 2)

    def test_incident_refresh_ingests_each_tavily_district_group(self):
        record = {
            "title": "Flooding reported in Madurai",
            "description": "Flooding affected streets in Madurai.",
            "district": "Madurai",
            "category": "flood_rain",
            "published_at": datetime.now(timezone.utc) - timedelta(minutes=1),
            "source_url": "https://www.thehindu.com/news/cities/Madurai/weekly-test/",
            "source_name": "The Hindu - Madurai",
            "evidence_level": "reported_news",
        }
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "incidents.sqlite3"
        ), patch.object(web_app, "_refresh_rss_source", return_value=[]), patch.object(
            web_app, "_refresh_tavily_incidents", return_value=[record]
        ) as tavily_refresh, patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}):
            result = web_app._refresh_incident_database()
            snapshot = incident_dashboard.dashboard_snapshot(
                str(web_app.DATABASE_PATH)
            )

        self.assertEqual(tavily_refresh.call_count, 3)
        southern_query = tavily_refresh.call_args_list[2].args[0]
        self.assertIn("Dindigul", southern_query)
        self.assertIn("Kodaikanal", southern_query)
        tavily_results = [
            item for item in result["results"] if item["source"].startswith("Tavily Search")
        ]
        self.assertEqual(len(tavily_results), 3)
        self.assertEqual(sum(item["incidents_added"] for item in tavily_results), 1)
        self.assertEqual(snapshot["reported_by_district_7d"], {"Madurai": 1}, result)

    def test_tavily_incident_search_ingests_only_approved_recent_district_reports(self):
        now = datetime.now(timezone.utc)
        search_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "title": "Flooding reported in Madurai",
                    "url": "https://www.thehindu.com/news/cities/Madurai/flooding/",
                    "published_date": (now - timedelta(days=2)).isoformat(),
                    "content": "Heavy rain caused flooding in several Madurai streets.",
                    "raw_content": "Unrelated page navigation and article recommendations.",
                },
                {
                    "title": "Old fire report in Madurai",
                    "url": "https://www.thehindu.com/news/cities/Madurai/old-fire/",
                    "published_date": (now - timedelta(days=8)).isoformat(),
                    "content": "A fire was reported in Madurai.",
                },
                {
                    "title": "Undated Madurai road incident",
                    "url": "https://www.thehindu.com/news/cities/Madurai/undated/",
                    "content": "A road accident was reported in Madurai.",
                },
                {
                    "title": "Flooding reported in Madurai",
                    "url": "https://unapproved.example/madurai/flooding/",
                    "published_date": (now - timedelta(days=1)).isoformat(),
                    "content": "Heavy rain caused flooding in Madurai.",
                },
                {
                    "title": "Tamil Nadu rainfall update",
                    "url": "https://www.thehindu.com/news/cities/Madurai/weather/",
                    "published_date": (now - timedelta(days=1)).isoformat(),
                    "content": "The weekly weather outlook is published.",
                },
                {
                    "title": "Minibus falls into gorge on Kodaikanal-Palani ghat road, 18 injured | Madurai News",
                    "url": "https://timesofindia.indiatimes.com/city/madurai/minibus-crash/articleshow/1.cms",
                    "published_date": (now - timedelta(days=5)).isoformat(),
                    "content": (
                        "MADURAI: A minibus fell into a gorge near Savarikkadu "
                        "along the Kodaikanal-Palani ghat road."
                    ),
                },
                {
                    "title": "Falls emerge as injury threat in India, surpass road crashes | Hyderabad News",
                    "url": "https://timesofindia.indiatimes.com/city/hyderabad/falls/articleshow/2.cms",
                    "published_date": (now - timedelta(days=1)).isoformat(),
                    "content": "Recent recommendations mention Madurai and Chennai in navigation.",
                },
                {
                    "title": "Tenkasi district takes precautionary measures to avert avian influenza outbreak",
                    "url": "https://www.thehindu.com/news/cities/Madurai/tenkasi-health/",
                    "published_date": (now - timedelta(days=1)).isoformat(),
                    "content": "Officials disinfect vehicles to prevent the disease from entering Tenkasi.",
                },
            ]
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", return_value=search_response
        ) as approved_request:
            records = web_app._refresh_tavily_incidents(
                "Madurai district incident reports in the past week"
            )

        self.assertEqual(len(records), 2)
        madurai_record = next(record for record in records if record["district"] == "Madurai")
        dindigul_record = next(record for record in records if record["district"] == "Dindigul")
        self.assertEqual(madurai_record["category"], "flood_rain")
        self.assertEqual(madurai_record["source_name"], "The Hindu - Madurai")
        self.assertEqual(
            madurai_record["description"],
            search_response.json()["results"][0]["content"],
        )
        self.assertEqual(dindigul_record["category"], "road_accident")
        self.assertIn("Kodaikanal-Palani", dindigul_record["description"])
        search_payload = approved_request.call_args.kwargs["json_body"]
        self.assertEqual(search_payload["topic"], "general")
        self.assertEqual(search_payload["time_range"], "week")
        self.assertEqual(search_payload["search_depth"], "basic")
        self.assertTrue(search_payload["filter_by_published_date"])
        self.assertNotIn("include_raw_content", search_payload)
        self.assertIn("www.thehindu.com", search_payload["include_domains"])

    def test_tavily_searches_approved_sites_and_extracts_matching_pages(self):
        search_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "title": "Revenue Department information",
                    "url": "https://madurai.nic.in/revenue/",
                    "content": "Search excerpt.",
                    "published_date": "2026-11-20",
                },
                {
                    "title": "Tanishq robbery reported in Madurai",
                    "url": "https://www.thehindu.com/news/cities/Madurai/tanishq-robbery/",
                    "content": "A robbery was reported at a Madurai Tanishq showroom.",
                    "published_date": "2026-11-12",
                },
            ]
        })
        extract_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "url": "https://madurai.nic.in/revenue/",
                    "raw_content": "Extracted page text about the Revenue Department.",
                },
                {
                    "url": "https://www.thehindu.com/news/cities/Madurai/tanishq-robbery/",
                    "raw_content": "Extracted report about the Madurai Tanishq robbery.",
                },
            ]
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", side_effect=[search_response, extract_response]
        ) as approved_request:
            excerpts, notice = web_app._tavily_web_search(
                "About Madurai Tanishq robbery"
            )

        self.assertIsNone(notice)
        self.assertEqual(len(excerpts), 2)
        self.assertIn("Extracted page text", excerpts[0]["content"])
        self.assertIn("Extracted report", excerpts[1]["content"])
        self.assertEqual(excerpts[1]["evidence_level"], "reported_news")
        requested_domains = approved_request.call_args_list[0].kwargs["json_body"]["include_domains"]
        self.assertIn("madurai.nic.in", requested_domains)
        self.assertIn("www.thehindu.com", requested_domains)
        self.assertIn("api.agmarknet.gov.in", requested_domains)
        self.assertIn("news.google.com", requested_domains)
        self.assertEqual(approved_request.call_count, 2)

    def test_tavily_targets_agmarknet_for_market_price_questions(self):
        response = SimpleNamespace(json=lambda: {"results": []})
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", return_value=response
        ) as approved_request:
            excerpts, notice = web_app._tavily_web_search(
                "What are today's tomato market prices in Chennai?"
            )

        payload = approved_request.call_args.kwargs["json_body"]
        self.assertEqual(excerpts, [])
        self.assertIn("Agmarknet", payload["query"])
        self.assertIn("agmarknet.gov.in", payload["include_domains"])
        self.assertIn("api.agmarknet.gov.in", payload["include_domains"])
        self.assertNotIn("city.imd.gov.in", payload["include_domains"])

    def test_tavily_targets_imd_and_official_weather_sources(self):
        response = SimpleNamespace(json=lambda: {"results": []})
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", return_value=response
        ) as approved_request:
            excerpts, notice = web_app._tavily_web_search(
                "What is the weather forecast and warning for Chennai?",
                district="Chennai",
            )

        payload = approved_request.call_args.kwargs["json_body"]
        self.assertEqual(excerpts, [])
        self.assertIn("official IMD weather", payload["query"])
        self.assertIn("api.imd.gov.in", payload["include_domains"])
        self.assertIn("mausam.imd.gov.in", payload["include_domains"])
        self.assertIn("sachet.ndma.gov.in", payload["include_domains"])
        self.assertNotIn("api.agmarknet.gov.in", payload["include_domains"])
        self.assertNotIn("city.imd.gov.in", payload["include_domains"])

    def test_tavily_search_scopes_sources_to_selected_district(self):
        search_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "title": "Chennai district services",
                    "url": "https://chennai.nic.in/revenue/",
                    "content": "Chennai district information.",
                },
                {
                    "title": "Greater Chennai Corporation water services",
                    "url": "https://chennaicorporation.gov.in/gcc/water/",
                    "content": "Chennai water services.",
                },
                {
                    "title": "Madurai district services",
                    "url": "https://madurai.nic.in/revenue/",
                    "content": "Madurai district information.",
                },
                {
                    "title": "Tamil Nadu Assembly",
                    "url": "https://tnla.neva.gov.in/",
                    "content": "Statewide legislative information.",
                },
            ]
        })
        extract_response = SimpleNamespace(json=lambda: {
            "results": [
                {
                    "url": "https://chennai.nic.in/revenue/",
                    "raw_content": "Extracted Chennai district information.",
                },
                {
                    "url": "https://chennaicorporation.gov.in/gcc/water/",
                    "raw_content": "Extracted Chennai water services.",
                },
                {
                    "url": "https://madurai.nic.in/revenue/",
                    "raw_content": "Extracted Madurai district information.",
                },
                {
                    "url": "https://tnla.neva.gov.in/",
                    "raw_content": "Extracted statewide legislative information.",
                },
            ]
        })
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}), patch.object(
            web_app, "_approved_request", side_effect=[search_response, extract_response]
        ) as approved_request:
            excerpts, notice = web_app._tavily_web_search(
                "water supply", district="Chennai"
            )

        self.assertIsNone(notice)
        self.assertEqual(
            [excerpt["source_name"] for excerpt in excerpts],
            [
                "NIC Portal - Chennai District",
                "Greater Chennai Corporation",
                "Tamil Nadu Legislative Assembly (NeVA)",
            ],
        )
        search_payload = approved_request.call_args_list[0].kwargs["json_body"]
        self.assertEqual(search_payload["query"], "Chennai district water supply")
        requested_domains = search_payload["include_domains"]
        self.assertIn("chennai.nic.in", requested_domains)
        self.assertIn("chennaicorporation.gov.in", requested_domains)
        self.assertIn("tnla.neva.gov.in", requested_domains)
        self.assertNotIn("madurai.nic.in", requested_domains)
        self.assertNotIn("maduraicorporation.co.in", requested_domains)
        extracted_urls = approved_request.call_args_list[1].kwargs["json_body"]["urls"]
        self.assertNotIn("https://madurai.nic.in/revenue/", extracted_urls)

    def test_chat_filters_local_index_sources_to_selected_district(self):
        payload = {
            "response_type": "text",
            "title": "Chennai water services",
            "summary": "Official information is available.",
            "answer": "The Greater Chennai Corporation handles local water services.",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []

        def fake_invoke(messages):
            calls.extend(messages)
            return SimpleNamespace(content=json.dumps(payload))

        class FakeIndex:
            def search(self, *_args, **_kwargs):
                return [
                    {
                        "source_id": "district_portal",
                        "title": "Madurai services",
                        "url": "https://madurai.nic.in/",
                        "text": "Madurai-only evidence.",
                        "evidence_level": "official",
                    },
                    {
                        "source_id": "chennai_district_portal",
                        "title": "Chennai services",
                        "url": "https://chennai.nic.in/",
                        "text": "Chennai-only evidence.",
                        "evidence_level": "official",
                    },
                    {
                        "source_id": "tn_legislative_assembly",
                        "title": "Tamil Nadu Assembly",
                        "url": "https://tnla.neva.gov.in/",
                        "text": "Statewide evidence.",
                        "evidence_level": "official",
                    },
                ]

        fake_llm = SimpleNamespace(invoke=fake_invoke)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=FakeIndex()
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ) as tavily_search, patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ), patch.object(web_app, "_queue_assistant_evaluation", return_value=73):
            response = web_app._chat_response({
                "question": "What water services are available?",
                "district": "Chennai",
            })

        evidence_prompt = calls[-1]["content"]
        self.assertIn("Chennai-only evidence.", evidence_prompt)
        self.assertIn("Statewide evidence.", evidence_prompt)
        self.assertNotIn("Madurai-only evidence.", evidence_prompt)
        cited_urls = [source["url"] for source in response["sources"]]
        self.assertIn("https://chennai.nic.in/", cited_urls)
        self.assertIn("https://tnla.neva.gov.in/", cited_urls)
        self.assertNotIn("https://madurai.nic.in/", cited_urls)
        tavily_search.assert_called_once_with(
            "What water services are available?", "Chennai"
        )

    def test_unlinked_question_includes_tavily_evidence_and_citation(self):
        payload = {
            "response_type": "text",
            "title": "Source summary",
            "summary": "The district portal provides the requested information [1].",
            "answer": "Its official page contains details relevant to the question [1].",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": ["The page is an approved official source [1]."],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []

        def fake_invoke(messages):
            calls.append(messages)
            return SimpleNamespace(content=json.dumps(payload))

        fake_llm = SimpleNamespace(invoke=fake_invoke)
        tavily_result = [{
            "title": "District portal page",
            "url": "https://madurai.nic.in/department/",
            "content": "Retrieved information from the district portal.",
            "source_name": "Madurai District Portal",
            "evidence_level": "official",
        }]
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=(tavily_result, None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm), patch.object(
            web_app, "_queue_assistant_evaluation", return_value=73
        ) as queue_evaluation:
            response = web_app._chat_response(
                {"question": "What information is on the district portal?"},
                collector_id=18,
            )

        self.assertIn("Retrieved information from the district portal.", calls[0][-1]["content"])
        self.assertIn("Source references: [1]", calls[0][-1]["content"])
        self.assertIn("cite every external factual statement", calls[0][0]["content"])
        self.assertEqual(response["sources"][0]["url"], "https://madurai.nic.in/department/")
        self.assertEqual(response["sources"][0]["citation_id"], "1")
        self.assertEqual(response["evaluation"], {"status": "pending", "id": 73})
        queue_evaluation.assert_called_once()
        self.assertEqual(queue_evaluation.call_args.args[:3], (
            18,
            "What information is on the district portal?",
            "Its official page contains details relevant to the question [1].",
        ))
        self.assertIn("Retrieved information from the district portal.", queue_evaluation.call_args.args[3])

    def test_structured_response_validation_rejects_incomplete_payload(self):
        payload = {
            "response_type": "donut_chart",
            "title": "Incident types",
            "summary": "Reported incident categories.",
            "answer": "The records contain two categories.",
            "visualization_type": "donut_chart",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }

        self.assertEqual(web_app._parse_chat_response(json.dumps(payload))["response_type"], "donut_chart")
        self.assertIsNone(web_app._parse_chat_response('{"response_type":"donut_chart"}'))
        self.assertIsNone(web_app._parse_chat_response("not JSON"))

    def test_chat_visualization_uses_calculated_incident_records_not_model_values(self):
        records = [
            {
                "title": "Madurai flood report",
                "district": "Madurai",
                "category": "flood_rain",
                "published_at": datetime(2026, 11, 10, tzinfo=timezone.utc),
                "source_url": "https://news.example/flood",
                "source_name": "Test News",
            },
            {
                "title": "Chennai fire report",
                "district": "Chennai",
                "category": "fire",
                "published_at": datetime(2026, 11, 11, tzinfo=timezone.utc),
                "source_url": "https://news.example/fire",
                "source_name": "Test News",
            },
        ]
        payload = {
            "response_type": "donut_chart",
            "title": "Incident types",
            "summary": "Reported categories.",
            "answer": "Two reports were retrieved.",
            "visualization_type": "donut_chart",
            "visualization_data": {"labels": ["invented"], "values": [9999]},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        fake_llm = SimpleNamespace(
            invoke=lambda messages: SimpleNamespace(content=json.dumps(payload))
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            incident_dashboard.ingest_records(
                str(web_app.DATABASE_PATH), records, web_app.DISTRICTS
            )
            response = web_app._chat_response({"question": "What types of incidents are reported?"})

        self.assertEqual(response["response_type"], "donut_chart")
        self.assertEqual(response["visualization_data"]["labels"], ["fire", "flood_rain"])
        self.assertEqual(response["visualization_data"]["values"], [1, 1])
        self.assertNotIn("invented", response["visualization_data"]["labels"])
        self.assertTrue(response["last_updated"])

    def test_chat_last_seven_days_filters_totals_and_incident_evidence(self):
        now = datetime.now(timezone.utc)
        records = [
            {
                "title": "Recent flooding report",
                "district": "Madurai",
                "category": "flood_rain",
                "published_at": now - timedelta(days=2),
                "source_url": "https://www.thehindu.com/madurai/recent-flood/",
                "source_name": "The Hindu - Madurai",
            },
            {
                "title": "Older fire report",
                "district": "Chennai",
                "category": "fire",
                "published_at": now - timedelta(days=10),
                "source_url": "https://www.thehindu.com/chennai/older-fire/",
                "source_name": "The Hindu - Chennai",
            },
        ]
        payload = {
            "response_type": "text",
            "title": "Reported incidents",
            "summary": "",
            "answer": "One incident was reported in the requested period.",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []
        fake_llm = SimpleNamespace(
            invoke=lambda messages: (
                calls.append(messages) or SimpleNamespace(content=json.dumps(payload))
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            incident_dashboard.ingest_records(
                str(web_app.DATABASE_PATH), records, web_app.DISTRICTS
            )
            response = web_app._chat_response({
                "question": "Summarize reported incidents across Tamil Nadu in the last 7 days"
            })

        model_evidence = calls[0][-1]["content"]
        self.assertIn('"total_incidents":1', model_evidence)
        self.assertIn("Recent flooding report", model_evidence)
        self.assertNotIn("Older fire report", model_evidence)
        self.assertEqual(
            [source["url"] for source in response["sources"]],
            ["https://www.thehindu.com/madurai/recent-flood/"],
        )
        self.assertTrue(response["last_updated"])

    def test_chat_limits_sources_to_reliable_relevant_levels(self):
        sources = [
            {"name": "News one", "url": "https://news-one.example/report", "evidence_level": "reported_news"},
            {"name": "Official one", "url": "https://one.gov.in/report", "evidence_level": "official"},
            {"name": "Unrated", "url": "https://unrated.example/report", "evidence_level": "unspecified"},
            {"name": "Official two", "url": "https://two.gov.in/report", "evidence_level": "official"},
            {"name": "News two", "url": "https://news-two.example/report", "evidence_level": "reported_news"},
        ]

        selected = web_app._select_chat_sources(sources, limit=3)

        self.assertEqual(
            [source["name"] for source in selected],
            ["Official one", "Official two", "News one"],
        )
        self.assertLessEqual(len(selected), 3)

    def test_chat_surfaces_groq_sdk_parameter_mismatch_as_service_error(self):
        fake_llm = SimpleNamespace(
            invoke=lambda _messages: (_ for _ in ()).throw(
                TypeError("Completions.create() got an unexpected keyword argument 'reasoning_effort'")
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            with self.assertRaises(web_app.RequestError) as error:
                web_app._chat_response({"question": "Explain the role of the Revenue Department."})

        self.assertEqual(error.exception.status, "503 Service Unavailable")
        self.assertIn("compatible Groq SDK", error.exception.message)

    def test_chat_explains_groq_rate_limit_errors(self):
        rate_limit_error = APIError("rate limited", request=None, body=None)
        rate_limit_error.status_code = 429
        fake_llm = SimpleNamespace(
            invoke=lambda _messages: (_ for _ in ()).throw(rate_limit_error)
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            with self.assertRaises(web_app.RequestError) as error:
                web_app._chat_response({"question": "Explain the Revenue Department."})

        self.assertEqual(error.exception.status, "502 Bad Gateway")
        self.assertIn("rate limit or usage quota", error.exception.message)

    def test_unsupported_rainfall_chart_falls_back_to_text_with_limitation(self):
        payload = {
            "response_type": "line_chart",
            "title": "Rainfall trends",
            "summary": "Rainfall data summary.",
            "answer": "The retrieved sources do not contain rainfall measurements.",
            "visualization_type": "line_chart",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        fake_llm = SimpleNamespace(
            invoke=lambda messages: SimpleNamespace(content=json.dumps(payload))
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            response = web_app._chat_response({"question": "Compare rainfall trends"})

        self.assertEqual(response["response_type"], "text")
        self.assertEqual(response["visualization_type"], "none")
        self.assertEqual(response["visualization_data"], {})
        self.assertIn("Rainfall measurements were not available", response["answer"])

    def test_malformed_model_json_retries_as_plain_text(self):
        outputs = iter([
            '{"response_type":"unknown"}',
            "The Revenue Department administers land records and revenue functions.",
        ])
        calls = []

        def fake_invoke(messages):
            calls.append(messages)
            return SimpleNamespace(content=next(outputs))

        fake_llm = SimpleNamespace(
            invoke=fake_invoke
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            response = web_app._chat_response(
                {"question": "Explain the role of the Revenue Department."}
            )

        self.assertEqual(response["response_type"], "text")
        self.assertEqual(response["visualization_type"], "none")
        self.assertIn("Revenue Department", response["answer"])
        self.assertIn("Do not answer from general knowledge", calls[1][0]["content"])

    def test_unlinked_general_question_without_evidence_reports_no_reliable_source(self):
        payload = {
            "response_type": "text",
            "title": "Revenue Department",
            "summary": "No matching official source was retrieved.",
            "answer": "I could not verify this from the reliable sources searched.",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []

        def fake_invoke(messages):
            calls.append(messages)
            return SimpleNamespace(content=json.dumps(payload))

        fake_llm = SimpleNamespace(invoke=fake_invoke)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch("langchain_groq.ChatGroq", return_value=fake_llm):
            response = web_app._chat_response(
                {"question": "Explain the role of the Revenue Department."}
            )

        self.assertEqual(response["response_type"], "text")
        self.assertIn("could not verify", response["answer"])
        self.assertIn("Do not fill evidence gaps from general knowledge", calls[0][0]["content"])


class AssistantRetrievalTests(unittest.TestCase):
    def test_all_district_nic_portals_are_registered_for_index_and_tavily(self):
        district_sources = [
            (source_id, source)
            for source_id, source in web_app.SOURCES.items()
            if source_id.startswith("nic_")
            and source.get("district") in web_app.DISTRICTS
            and source.get("enabled")
        ]

        self.assertEqual(len(web_app.DISTRICTS), 38)
        self.assertEqual(len(district_sources), 38)
        self.assertIn("chennai.nic.in", web_app.SOURCES["nic_chennai"]["domains"])
        for district in web_app.DISTRICTS:
            source_id = f"nic_{district.lower().replace(' ', '_')}"
            self.assertIn(source_id, web_app.SOURCES)
            self.assertEqual(web_app.SOURCES[source_id]["district"], district)
            self.assertEqual(web_app.SOURCES[source_id]["evidence_level"], "official")

    def test_retrieval_queries_add_focused_and_district_context_variants(self):
        queries = web_app._assistant_retrieval_queries(
            "Could you explain recent flood reports in Madurai district?",
            "Madurai",
        )

        self.assertEqual(queries[0], "Could you explain recent flood reports in Madurai district?")
        self.assertTrue(any("flood" in query and "report" in query for query in queries[1:]))
        self.assertTrue(any(query.lower().startswith("madurai ") for query in queries[1:]))

    def test_incident_evidence_is_limited_to_query_relevant_records(self):
        reports = [
            {
                "title": "Madurai flood report",
                "description": "Heavy rain caused flooding near the river.",
                "category": "flood_rain",
                "district": "Madurai",
                "published_at": "2026-11-27T09:00:00+00:00",
            },
            {
                "title": "Madurai fire report",
                "description": "A fire damaged a warehouse.",
                "category": "fire",
                "district": "Madurai",
                "published_at": "2026-11-27T10:00:00+00:00",
            },
        ]

        results = web_app._rank_incident_evidence(
            "Recent flood incidents in Madurai", reports, "Madurai"
        )

        self.assertEqual([report["category"] for report in results], ["flood_rain"])

    def test_general_questions_do_not_attach_incident_statistics(self):
        self.assertFalse(
            web_app._query_uses_incident_data(
                "Explain the Agriculture Department's seed support schemes."
            )
        )
        self.assertTrue(
            web_app._query_uses_incident_data(
                "Summarize reported flood incidents in Madurai."
            )
        )
        self.assertTrue(web_app._query_uses_incident_data("மதுரையில் வெள்ளம் பற்றிய தகவல்"))

    def test_general_chat_does_not_retrieve_or_append_incident_data(self):
        payload = {
            "response_type": "text",
            "title": "Agriculture schemes",
            "summary": "",
            "answer": "The retrieved sources describe agriculture support.",
            "visualization_type": "none",
            "visualization_data": {},
            "key_observations": [],
            "priority_alerts": [],
            "sources": [],
            "last_updated": "",
        }
        calls = []
        fake_llm = SimpleNamespace(
            invoke=lambda messages: (
                calls.append(messages) or SimpleNamespace(content=json.dumps(payload))
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            web_app, "DATABASE_PATH", Path(temp_dir) / "chat.sqlite3"
        ), patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch.object(
            web_app.district_index, "load_index", return_value=None
        ), patch.object(
            web_app, "_tavily_web_search", return_value=([], None)
        ), patch.object(
            web_app, "_chat_visualization_data"
        ) as structured_data, patch.object(
            web_app, "_latest_database_evidence"
        ) as incident_records, patch(
            "langchain_groq.ChatGroq", return_value=fake_llm
        ):
            web_app._chat_response({
                "question": "Explain the Agriculture Department seed support scheme."
            })

        structured_data.assert_not_called()
        incident_records.assert_not_called()
        self.assertNotIn("Calculated local incident summary", calls[0][-1]["content"])
        self.assertIn("No matching local source passages", calls[0][-1]["content"])

    def test_hybrid_index_searches_focused_query_variants(self):
        chunks = [
            {
                "id": 0,
                "title": "Agriculture support",
                "text": "Farmers can receive a seed subsidy through the agriculture scheme.",
                "url": "https://example.gov.in/agriculture",
            },
            {
                "id": 1,
                "title": "Road repair",
                "text": "The highways department maintains bridges and road surfaces.",
                "url": "https://example.gov.in/highways",
            },
        ]
        index = web_app.district_index.HybridIndex(chunks)

        baseline = index.search("unrelated question", k=2)
        expanded = index.search(
            "unrelated question",
            k=2,
            query_variants=["agriculture seed subsidy"],
        )

        self.assertEqual(baseline, [])
        self.assertEqual([hit["id"] for hit in expanded], [0])


if __name__ == "__main__":
    unittest.main()
