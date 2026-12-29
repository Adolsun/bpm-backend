from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy import delete
from sqlmodel import Session, select, update

from models.collection import Collection
from models.video import Video
from utils import bilibiliApi


def _refresh_collection_bvid(session: Session, season_id: int) -> str:
    collection = session.get(Collection, season_id)
    if collection is None:
        raise ValueError("合集不存在")

    sample = session.exec(
        select(Video)
        .where(Video.collection_id == season_id)
        .order_by(Video.order_index, Video.bvid)
        .limit(1)
    ).first()
    if sample is None:
        raise ValueError("合集内没有视频，无法刷新")
    return sample.bvid


def sync_collection_from_bilibili(
    session: Session,
    bvid: str,
    *,
    if_exists: str = "error",
    expected_season_id: Optional[int] = None,
) -> Tuple[Collection, List[Video]]:
    """从 B 站同步完整合集。

    if_exists="error"：合集已存在时拒绝创建。
    if_exists="update"：原地更新合集和视频，保留观看进度、创建时间及排序。
    """
    if if_exists not in ("error", "update"):
        raise ValueError("非法同步模式")

    collection_data, episodes = bilibiliApi.get_collection_data_and_episodes(bvid)
    season_id = collection_data["season_id"]
    if expected_season_id is not None and season_id != expected_season_id:
        raise ValueError("B站合集信息已变化，请重新添加该合集")

    collection = session.get(Collection, season_id)
    if collection is not None and if_exists == "error":
        raise ValueError("该合集已存在，请勿重复添加")

    now = datetime.now()
    is_new_collection = collection is None
    if is_new_collection:
        collection = Collection(**collection_data)
        session.add(collection)
    else:
        collection.title = collection_data["title"]
        collection.up_name = collection_data["up_name"]
        collection.updated_at = now
        collection.last_sync_at = now
    session.flush()

    old_videos = (
        {}
        if is_new_collection
        else {
            video.bvid: video
            for video in session.exec(
                select(Video).where(Video.collection_id == season_id)
            ).all()
        }
    )

    ordered_videos: List[Video] = []
    kept_bvids = set()
    for episode in episodes:
        episode_bvid = episode["bvid"]
        if episode_bvid in kept_bvids:
            continue
        kept_bvids.add(episode_bvid)
        order_index = len(ordered_videos)
        title = episode["title"]
        duration = episode["arc"]["duration"]
        video = old_videos.get(episode_bvid)
        if video is None:
            video = Video(
                bvid=episode_bvid,
                title=title,
                duration=duration,
                collection_id=season_id,
                order_index=order_index,
            )
            session.add(video)
        else:
            video.title = title
            video.duration = duration
            video.order_index = order_index
        ordered_videos.append(video)

    for old_bvid, video in old_videos.items():
        if old_bvid not in kept_bvids:
            session.delete(video)

    # 以实际去重后的视频数为准，避免 B 站重复条目导致计数不一致。
    collection.total_episodes = len(ordered_videos)
    session.flush()
    if is_new_collection:
        session.refresh(collection)
    return collection, ordered_videos


def refresh_collection_from_bilibili(
    session: Session, season_id: int
) -> Tuple[Collection, List[Video]]:
    """按本地合集 ID 刷新，使用排序最靠前的视频作为 B 站查询入口。"""
    bvid = _refresh_collection_bvid(session, season_id)
    return sync_collection_from_bilibili(
        session,
        bvid,
        if_exists="update",
        expected_season_id=season_id,
    )


def batch_update_collection_order(session: Session, updates: List[dict]) -> int:
    for item in updates:
        stmt = (
            update(Collection)
            .where(Collection.season_id == item["season_id"])
            .values(order_index=item["order_index"])
        )
        session.execute(stmt)
    session.flush()
    return len(updates)


def get_all_collections(session: Session) -> List[Collection]:
    return list(
        session.exec(
            select(Collection).order_by(
                Collection.order_index,
                Collection.created_at.desc(),
                Collection.season_id,
            )
        ).all()
    )


def get_videos_map(
    session: Session, season_ids: List[int]
) -> Dict[int, List[Video]]:
    grouped: Dict[int, List[Video]] = {season_id: [] for season_id in season_ids}
    if not season_ids:
        return grouped

    videos = session.exec(
        select(Video)
        .where(Video.collection_id.in_(season_ids))
        .order_by(Video.order_index, Video.bvid)
    ).all()
    for video in videos:
        grouped[video.collection_id].append(video)
    return grouped


def delete_collection_to_db(session: Session, season_id: int) -> bool:
    collection = session.get(Collection, season_id)
    if collection is None:
        return False
    session.delete(collection)
    return True


def delete_collections_to_db(session: Session, season_ids: List[int]) -> int:
    stmt = delete(Collection).where(Collection.season_id.in_(season_ids))
    result = session.execute(stmt)
    return result.rowcount
