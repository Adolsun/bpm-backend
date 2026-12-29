from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, status
from loguru import logger
from pydantic import BaseModel
from sqlmodel import Session

from database import get_session
from models.video import Video
from services.collection_service import (
    batch_update_collection_order,
    delete_collection_to_db,
    delete_collections_to_db,
    get_all_collections,
    get_videos_map,
    refresh_collection_from_bilibili,
    sync_collection_from_bilibili,
)
from services.serializers import serialize_collection
from services.video_service import update_video_watched_count_to_db

router = APIRouter()


class CreateCollectionRequest(BaseModel):
    bvid: str


class UpdateCollectionRequest(BaseModel):
    season_id: int


class DeleteCollectionsRequest(BaseModel):
    season_ids: List[int]


class UpdateVideoStatusRequest(BaseModel):
    season_id: int
    videos: List[Video]
    option: int


class BatchUpdateCollectionsRequest(BaseModel):
    season_ids: List[int]


class UpdateCollectionOrderRequest(BaseModel):
    updates: List[Dict[str, int]]


def _success(message: str, data: Any = None) -> Dict[str, Any]:
    return {"status": "success", "code": 200, "message": message, "data": data}


@router.post("/collection", status_code=status.HTTP_201_CREATED)
async def create_collection(
    request: CreateCollectionRequest, session: Session = Depends(get_session)
):
    collection, videos = sync_collection_from_bilibili(
        session, request.bvid, if_exists="error"
    )
    data = serialize_collection(collection, videos)
    session.commit()
    logger.info(
        f"合集创建成功: season_id={collection.season_id}, title={collection.title}"
    )
    return _success("合集创建成功", data)


@router.delete("/collection/{season_id}", status_code=status.HTTP_200_OK)
async def delete_single_collection(
    season_id: int, session: Session = Depends(get_session)
):
    if not delete_collection_to_db(session, season_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="合集不存在"
        )
    session.commit()
    return _success("删除成功")


@router.delete("/collections", status_code=status.HTTP_200_OK)
async def delete_collections(
    request: DeleteCollectionsRequest, session: Session = Depends(get_session)
):
    delete_collections_to_db(session, request.season_ids)
    session.commit()
    return _success("删除成功")


@router.get("/collection", status_code=status.HTTP_200_OK)
async def get_collections(session: Session = Depends(get_session)):
    collections = get_all_collections(session)
    videos_map = get_videos_map(
        session, [collection.season_id for collection in collections]
    )
    data = [
        serialize_collection(collection, videos_map[collection.season_id])
        for collection in collections
    ]
    return _success("获取所有合集信息成功", data)


@router.patch("/collection/order", status_code=status.HTTP_200_OK)
async def update_collection_order(
    request: UpdateCollectionOrderRequest, session: Session = Depends(get_session)
):
    count = batch_update_collection_order(session, request.updates)
    session.commit()
    return _success(f"排序更新成功，更新了 {count} 个合集")


@router.patch("/video", status_code=status.HTTP_200_OK)
async def update_video(
    request: UpdateVideoStatusRequest, session: Session = Depends(get_session)
):
    collection, videos = update_video_watched_count_to_db(
        session, request.season_id, request.videos, request.option
    )
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="合集不存在"
        )
    data = serialize_collection(collection, videos)
    session.commit()
    return _success("更新观看状态成功", data)


@router.post("/collection/update", status_code=status.HTTP_200_OK)
async def update_collection(
    request: UpdateCollectionRequest, session: Session = Depends(get_session)
):
    collection, videos = refresh_collection_from_bilibili(session, request.season_id)
    data = serialize_collection(collection, videos)
    session.commit()
    logger.info(
        f"合集更新成功: season_id={collection.season_id}, title={collection.title}, "
        f"episodes={len(videos)}"
    )
    return _success("合集更新成功", data)


@router.post("/collections/batch-update", status_code=status.HTTP_200_OK)
async def batch_update_collections(
    request: BatchUpdateCollectionsRequest, session: Session = Depends(get_session)
):
    succeeded: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []

    for season_id in request.season_ids:
        try:
            # 每项使用 SAVEPOINT：单项失败只回滚该项，不污染其他更新。
            with session.begin_nested():
                collection, videos = refresh_collection_from_bilibili(
                    session, season_id
                )
            succeeded.append(
                {
                    "season_id": season_id,
                    "status": "success",
                    "data": serialize_collection(collection, videos),
                }
            )
        except Exception as e:
            logger.exception(f"批量更新合集失败: season_id={season_id}, error={e}")
            failed.append({"season_id": season_id, "error": "更新失败"})

    session.commit()
    return _success(
        f"批量更新完成，成功{len(succeeded)}个，失败{len(failed)}个",
        {"succeeded": succeeded, "failed": failed},
    )
