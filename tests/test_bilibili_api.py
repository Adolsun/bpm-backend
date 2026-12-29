import json
import unittest
from unittest.mock import patch

import requests
from fastapi import HTTPException

from utils import bilibiliApi


def make_json_response(status_code: int, payload: dict) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    response.encoding = "utf-8"
    response._content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return response


def make_html_response(status_code: int) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.encoding = "utf-8"
    response._content = b"<html></html>"
    return response


def make_episode(bvid: str) -> dict:
    return {"bvid": bvid, "title": bvid, "arc": {"duration": 60}}


def make_video_payload(sections: list) -> dict:
    return {
        "code": 0,
        "message": "OK",
        "data": {
            "owner": {"name": "test-up"},
            "ugc_season": {
                "id": 8088328,
                "title": "test-season",
                "sections": sections,
            },
        },
    }


class BilibiliApiTests(unittest.TestCase):
    def setUp(self):
        bilibiliApi._session.cookies.clear()
        self.addCleanup(bilibiliApi._session.cookies.clear)
        self.get_patcher = patch.object(bilibiliApi._session, "get")
        self.mock_get = self.get_patcher.start()
        self.addCleanup(self.get_patcher.stop)

    def test_primes_guest_session_before_first_api_request(self):
        payload = make_video_payload(
            [{"season_id": 8088328, "episodes": [make_episode("BV1first")]}]
        )
        seen_cookies = []

        def fake_get(url, **kwargs):
            if url == bilibiliApi.BILIBILI_WEB_URL:
                bilibiliApi._session.cookies.set("buvid3", "fresh-guest-cookie")
                return make_html_response(200)
            seen_cookies.append(bilibiliApi._session.cookies.get("buvid3"))
            return make_json_response(200, payload)

        self.mock_get.side_effect = fake_get

        collection, episodes = bilibiliApi.get_collection_data_and_episodes("BV1seed")

        self.assertEqual(seen_cookies, ["fresh-guest-cookie"])
        self.assertEqual(self.mock_get.call_count, 2)
        self.assertEqual(
            self.mock_get.call_args_list[0].args[0], bilibiliApi.BILIBILI_WEB_URL
        )
        self.assertEqual(
            self.mock_get.call_args_list[1].args[0], bilibiliApi.VIEW_API_URL
        )
        self.assertEqual(self.mock_get.call_args_list[1].kwargs["timeout"], (5, 20))
        self.assertEqual(collection["total_episodes"], 1)
        self.assertEqual(episodes[0]["bvid"], "BV1first")

    def test_retries_once_after_http_412_with_refreshed_guest_cookies(self):
        bilibiliApi._session.cookies.set("buvid3", "expired-guest-cookie")
        payload = make_video_payload(
            [{"season_id": 8088328, "episodes": [make_episode("BV1first")]}]
        )
        api_cookies = []

        def fake_get(url, **kwargs):
            if url == bilibiliApi.BILIBILI_WEB_URL:
                bilibiliApi._session.cookies.set("buvid3", "fresh-guest-cookie")
                return make_html_response(200)
            api_cookies.append(bilibiliApi._session.cookies.get("buvid3"))
            if len(api_cookies) == 1:
                return make_json_response(
                    412, {"code": -412, "message": "request was banned"}
                )
            return make_json_response(200, payload)

        self.mock_get.side_effect = fake_get

        collection, episodes = bilibiliApi.get_collection_data_and_episodes("BV1seed")

        self.assertEqual(api_cookies, ["expired-guest-cookie", "fresh-guest-cookie"])
        self.assertEqual(self.mock_get.call_count, 3)
        self.assertEqual(collection["season_id"], 8088328)
        self.assertEqual(len(episodes), 1)

    def test_retries_once_after_api_level_minus_412(self):
        bilibiliApi._session.cookies.set("buvid3", "expired-guest-cookie")
        payload = make_video_payload(
            [{"season_id": 8088328, "episodes": [make_episode("BV1first")]}]
        )
        api_attempts = 0

        def fake_get(url, **kwargs):
            nonlocal api_attempts
            if url == bilibiliApi.BILIBILI_WEB_URL:
                bilibiliApi._session.cookies.set("buvid3", "fresh-guest-cookie")
                return make_html_response(200)
            api_attempts += 1
            if api_attempts == 1:
                return make_json_response(
                    200, {"code": -412, "message": "request was banned"}
                )
            return make_json_response(200, payload)

        self.mock_get.side_effect = fake_get

        _, episodes = bilibiliApi.get_collection_data_and_episodes("BV1seed")

        self.assertEqual(api_attempts, 2)
        self.assertEqual(len(episodes), 1)

    def test_merges_all_sections_in_order_and_deduplicates_episodes(self):
        bilibiliApi._session.cookies.set("buvid3", "ready-guest-cookie")
        payload = make_video_payload(
            [
                {
                    "season_id": 8088328,
                    "episodes": [make_episode("BV1one"), make_episode("BV1two")],
                },
                {
                    "season_id": 8088328,
                    "episodes": [make_episode("BV1two"), make_episode("BV1three")],
                },
                {"season_id": 8088328, "episodes": [make_episode("BV1four")]},
            ]
        )
        self.mock_get.return_value = make_json_response(200, payload)

        collection, episodes = bilibiliApi.get_collection_data_and_episodes("BV1seed")

        self.assertEqual(collection["season_id"], 8088328)
        self.assertEqual(collection["title"], "test-season")
        self.assertEqual(collection["up_name"], "test-up")
        self.assertEqual(collection["total_episodes"], 4)
        self.assertEqual(
            [episode["bvid"] for episode in episodes],
            ["BV1one", "BV1two", "BV1three", "BV1four"],
        )
        self.mock_get.assert_called_once_with(
            bilibiliApi.VIEW_API_URL,
            params={"bvid": "BV1seed"},
            headers=bilibiliApi.BILIBILI_HEADERS,
            timeout=bilibiliApi.REQUEST_TIMEOUT,
        )

    def test_non_collection_video_returns_400(self):
        bilibiliApi._session.cookies.set("buvid3", "ready-guest-cookie")
        self.mock_get.return_value = make_json_response(
            200, {"code": 0, "message": "OK", "data": {"owner": {"name": "test-up"}}}
        )

        with self.assertRaises(HTTPException) as context:
            bilibiliApi.get_collection_data_and_episodes("BV1single")

        self.assertEqual(context.exception.status_code, 400)
        self.assertEqual(context.exception.detail, "该视频不是合集内容")


if __name__ == "__main__":
    unittest.main()
