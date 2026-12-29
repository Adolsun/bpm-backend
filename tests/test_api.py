import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlmodel import Session

import main
from database import get_session
from models.collection import Collection
from models.video import Video
from tests.support import (
    call_api,
    create_test_engine,
    make_collection,
    patch_bilibili,
)


class ApiFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_test_engine()

        def override_get_session():
            with Session(self.engine) as session:
                yield session

        main.app.dependency_overrides[get_session] = override_get_session
        self.addCleanup(main.app.dependency_overrides.clear)

    def api(self, method: str, path: str, payload=None):
        return call_api(main.app, method, path, payload)

    def create_collection(self, season_id, title, up_name, bvids):
        collection, episodes = make_collection(season_id, title, up_name, bvids)
        with patch_bilibili(lambda bvid: (collection, episodes)):
            status, body = self.api(
                "POST", "/collection", {"bvid": episodes[0]["bvid"]}
            )
        self.assertEqual(status, 201)
        return body["data"]

    def test_list_empty_returns_empty_array(self):
        status, body = self.api("GET", "/collection")

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["code"], 200)
        self.assertEqual(body["data"], [])

    def test_create_persists_collection_and_videos_in_order(self):
        collection, episodes = make_collection(
            1001, "测试合集", "测试UP", ["BV1first", "BV1second"]
        )
        with patch_bilibili(lambda bvid: (collection, episodes)):
            status, body = self.api("POST", "/collection", {"bvid": "BV1first"})

        self.assertEqual(status, 201)
        self.assertEqual(body["message"], "合集创建成功")
        data = body["data"]
        self.assertEqual(data["season_id"], 1001)
        self.assertEqual(data["title"], "测试合集")
        self.assertEqual(data["up_name"], "测试UP")
        self.assertEqual(data["total_episodes"], 2)
        self.assertEqual(
            [video["bvid"] for video in data["videos"]],
            ["BV1first", "BV1second"],
        )
        self.assertEqual(
            [video["order_index"] for video in data["videos"]], [0, 1]
        )
        for video in data["videos"]:
            self.assertEqual(video["watched_count"], 0)
            self.assertEqual(video["status"], "not_watched")

        status, listed = self.api("GET", "/collection")
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["data"]), 1)
        self.assertEqual(
            [video["bvid"] for video in listed["data"][0]["videos"]],
            ["BV1first", "BV1second"],
        )

    def test_duplicate_create_returns_400(self):
        self.create_collection(1001, "测试合集", "测试UP", ["BV1first"])
        collection, episodes = make_collection(
            1001, "测试合集", "测试UP", ["BV1first"]
        )
        with patch_bilibili(lambda bvid: (collection, episodes)):
            status, body = self.api("POST", "/collection", {"bvid": "BV1first"})

        self.assertEqual(status, 400)
        self.assertEqual(body["detail"], "该合集已存在，请勿重复添加")

    def test_update_preserves_progress_order_and_created_at(self):
        created = self.create_collection(
            1001, "旧标题", "旧UP", ["BV1first", "BV1second", "BV1stale"]
        )
        first, second = created["videos"][:2]

        status, body = self.api(
            "PATCH",
            "/video",
            {
                "season_id": 1001,
                "videos": [first],
                "option": 1,
            },
        )
        self.assertEqual(status, 200)
        status, body = self.api(
            "PATCH",
            "/video",
            {
                "season_id": 1001,
                "videos": [second],
                "option": 0,
            },
        )
        self.assertEqual(status, 200)

        status, body = self.api(
            "PATCH",
            "/collection/order",
            {"updates": [{"season_id": 1001, "order_index": 7}]},
        )
        self.assertEqual(status, 200)

        collection, episodes = make_collection(
            1001,
            "新标题",
            "新UP",
            ["BV1second", "BV1first", "BV1new"],
        )
        with patch_bilibili(lambda bvid: (collection, episodes)):
            status, body = self.api(
                "POST", "/collection/update", {"season_id": 1001}
            )

        self.assertEqual(status, 200)
        self.assertEqual(body["message"], "合集更新成功")
        data = body["data"]
        self.assertEqual(data["season_id"], 1001)
        self.assertEqual(data["title"], "新标题")
        self.assertEqual(data["up_name"], "新UP")
        self.assertEqual(data["total_episodes"], 3)
        self.assertEqual(data["created_at"], created["created_at"])
        self.assertEqual(data["order_index"], 7)
        self.assertEqual(
            [video["bvid"] for video in data["videos"]],
            ["BV1second", "BV1first", "BV1new"],
        )

        videos = {video["bvid"]: video for video in data["videos"]}
        self.assertNotIn("BV1stale", videos)
        self.assertEqual(videos["BV1first"]["watched_count"], 1)
        self.assertEqual(videos["BV1first"]["status"], "watched")
        self.assertEqual(videos["BV1first"]["order_index"], 1)
        self.assertEqual(videos["BV1second"]["watched_count"], 0)
        self.assertEqual(videos["BV1second"]["status"], "partially_watched")
        self.assertEqual(videos["BV1second"]["order_index"], 0)
        self.assertEqual(videos["BV1new"]["watched_count"], 0)
        self.assertEqual(videos["BV1new"]["status"], "not_watched")
        self.assertEqual(videos["BV1new"]["order_index"], 2)
        self.assertNotEqual(videos["BV1first"]["title"], first["title"])

        status, listed = self.api("GET", "/collection")
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["data"]), 1)
        self.assertEqual(listed["data"][0]["created_at"], created["created_at"])
        self.assertEqual(listed["data"][0]["order_index"], 7)
        self.assertEqual(len(listed["data"][0]["videos"]), 3)

    def test_update_missing_collection_returns_400(self):
        with patch_bilibili(lambda bvid: self.fail("不应请求B站")):
            status, body = self.api(
                "POST", "/collection/update", {"season_id": 9999}
            )

        self.assertEqual(status, 400)
        self.assertEqual(body["detail"], "合集不存在")

    def test_batch_update_failure_keeps_other_collection_intact(self):
        self.create_collection(2001, "合集A", "UP-A", ["BV1Afirst", "BV1Asecond"])
        self.create_collection(2002, "合集B", "UP-B", ["BV1Bfirst", "BV1Bsecond"])
        phase = {"value": "refresh"}

        def fetch(bvid):
            if bvid == "BV1Bfirst":
                raise HTTPException(status_code=500, detail="B站API请求受限")
            if phase["value"] == "refresh" and bvid == "BV1Afirst":
                return make_collection(
                    2001, "合集A-已更新", "UP-A", ["BV1Asecond", "BV1Afirst"]
                )
            if bvid in ("BV1Afirst", "BV1Asecond"):
                return make_collection(
                    2001, "合集A", "UP-A", ["BV1Afirst", "BV1Asecond"]
                )
            return make_collection(
                2002, "合集B", "UP-B", ["BV1Bfirst", "BV1Bsecond"]
            )

        with patch_bilibili(fetch):
            status, body = self.api(
                "POST",
                "/collections/batch-update",
                {"season_ids": [2001, 2002]},
            )

        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 200)
        self.assertEqual(len(body["data"]["succeeded"]), 1)
        self.assertEqual(len(body["data"]["failed"]), 1)
        success = body["data"]["succeeded"][0]
        self.assertEqual(success["season_id"], 2001)
        self.assertEqual(success["status"], "success")
        self.assertEqual(success["data"]["title"], "合集A-已更新")
        self.assertEqual(
            [video["bvid"] for video in success["data"]["videos"]],
            ["BV1Asecond", "BV1Afirst"],
        )
        failure = body["data"]["failed"][0]
        self.assertEqual(failure["season_id"], 2002)
        self.assertEqual(failure["error"], "更新失败")

        status, listed = self.api("GET", "/collection")
        self.assertEqual(status, 200)
        by_id = {item["season_id"]: item for item in listed["data"]}
        self.assertEqual(set(by_id), {2001, 2002})
        self.assertEqual(by_id[2001]["title"], "合集A-已更新")
        self.assertEqual(
            [video["bvid"] for video in by_id[2001]["videos"]],
            ["BV1Asecond", "BV1Afirst"],
        )
        self.assertEqual(by_id[2002]["title"], "合集B")
        self.assertEqual(
            [video["bvid"] for video in by_id[2002]["videos"]],
            ["BV1Bfirst", "BV1Bsecond"],
        )

    def test_batch_update_rolls_back_partial_database_changes(self):
        self.create_collection(2001, "合集A", "UP-A", ["BV1Afirst"])
        self.create_collection(2002, "合集B", "UP-B", ["BV1Bfirst", "BV1Bsecond"])
        phase = {"value": "seed"}

        def fetch(bvid):
            if phase["value"] == "refresh":
                if bvid == "BV1Afirst":
                    return make_collection(2001, "合集A-已更新", "UP-A", ["BV1Afirst"])
                if bvid == "BV1Bfirst":
                    return (
                        {
                            "season_id": 2002,
                            "title": "不应提交的标题",
                            "total_episodes": 1,
                            "up_name": "UP-B",
                        },
                        [{"bvid": "BV1Bnew", "title": "缺少时长字段"}],
                    )
            if bvid in ("BV1Afirst",):
                return make_collection(2001, "合集A", "UP-A", ["BV1Afirst"])
            return make_collection(
                2002, "合集B", "UP-B", ["BV1Bfirst", "BV1Bsecond"]
            )

        with patch_bilibili(fetch):
            phase["value"] = "refresh"
            status, body = self.api(
                "POST",
                "/collections/batch-update",
                {"season_ids": [2002, 2001]},
            )

        self.assertEqual(status, 200)
        self.assertEqual(
            [item["season_id"] for item in body["data"]["succeeded"]], [2001]
        )
        self.assertEqual(
            [item["season_id"] for item in body["data"]["failed"]], [2002]
        )

        status, listed = self.api("GET", "/collection")
        self.assertEqual(status, 200)
        by_id = {item["season_id"]: item for item in listed["data"]}
        self.assertEqual(by_id[2001]["title"], "合集A-已更新")
        self.assertEqual(by_id[2002]["title"], "合集B")
        self.assertEqual(
            [video["bvid"] for video in by_id[2002]["videos"]],
            ["BV1Bfirst", "BV1Bsecond"],
        )

    def test_list_orders_collections_videos_and_keeps_empty_collection(self):
        with Session(self.engine) as session:
            session.add_all(
                [
                    Collection(
                        season_id=3001,
                        title="later",
                        total_episodes=2,
                        up_name="up",
                        order_index=1,
                    ),
                    Collection(
                        season_id=3002,
                        title="first",
                        total_episodes=1,
                        up_name="up",
                        order_index=0,
                    ),
                    Collection(
                        season_id=3003,
                        title="empty",
                        total_episodes=0,
                        up_name="up",
                        order_index=2,
                    ),
                ]
            )
            session.add_all(
                [
                    Video(
                        bvid="BV1later1",
                        title="第二集",
                        duration=20,
                        collection_id=3001,
                        order_index=1,
                    ),
                    Video(
                        bvid="BV1later0",
                        title="第一集",
                        duration=10,
                        collection_id=3001,
                        order_index=0,
                    ),
                    Video(
                        bvid="BV1first0",
                        title="唯一集",
                        duration=30,
                        collection_id=3002,
                        order_index=0,
                    ),
                ]
            )
            session.commit()

        status, body = self.api("GET", "/collection")

        self.assertEqual(status, 200)
        self.assertEqual(
            [item["season_id"] for item in body["data"]], [3002, 3001, 3003]
        )
        by_id = {item["season_id"]: item for item in body["data"]}
        self.assertEqual(
            [video["bvid"] for video in by_id[3001]["videos"]],
            ["BV1later0", "BV1later1"],
        )
        self.assertEqual(by_id[3003]["videos"], [])

    def test_watch_progress_state_machine_and_invalid_option(self):
        created = self.create_collection(
            4001, "进度合集", "UP", ["BV1first", "BV1second"]
        )
        first, second = created["videos"]

        def patch_video(video, option):
            return self.api(
                "PATCH",
                "/video",
                {"season_id": 4001, "videos": [video], "option": option},
            )

        status, body = patch_video(first, 1)
        self.assertEqual(status, 200)
        self.assertEqual(body["message"], "更新观看状态成功")
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        first = by_bvid["BV1first"]
        self.assertEqual((first["watched_count"], first["status"]), (1, "watched"))

        _, body = patch_video(first, 1)
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        first = by_bvid["BV1first"]
        self.assertEqual((first["watched_count"], first["status"]), (2, "watched"))

        status, body = self.api(
            "PATCH",
            "/video",
            {"season_id": 4001, "videos": [first, second], "option": 0},
        )
        self.assertEqual(status, 200)
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        self.assertEqual(
            (by_bvid["BV1first"]["watched_count"], by_bvid["BV1first"]["status"]),
            (2, "watched"),
        )
        self.assertEqual(
            (
                by_bvid["BV1second"]["watched_count"],
                by_bvid["BV1second"]["status"],
            ),
            (0, "partially_watched"),
        )
        second = by_bvid["BV1second"]

        _, body = patch_video(first, 2)
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        first = by_bvid["BV1first"]
        self.assertEqual((first["watched_count"], first["status"]), (1, "watched"))

        _, body = patch_video(first, 2)
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        first = by_bvid["BV1first"]
        self.assertEqual(
            (first["watched_count"], first["status"]), (0, "not_watched")
        )

        _, body = patch_video(second, 2)
        by_bvid = {video["bvid"]: video for video in body["data"]["videos"]}
        self.assertEqual(
            (by_bvid["BV1second"]["watched_count"], by_bvid["BV1second"]["status"]),
            (0, "not_watched"),
        )

        status, body = patch_video(first, 9)
        self.assertEqual(status, 400)
        self.assertEqual(body["detail"], "非法option")

    def test_unexpected_error_returns_generic_500(self):
        with patch(
            "apis.collection_video.router.get_all_collections",
            side_effect=RuntimeError("内部数据库错误"),
        ):
            status, body = self.api("GET", "/collection")

        self.assertEqual(status, 500)
        self.assertEqual(body["detail"], "系统繁忙，请稍后再试")
        self.assertNotIn("内部数据库错误", str(body))


if __name__ == "__main__":
    unittest.main()
