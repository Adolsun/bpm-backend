import threading
from typing import Any, Dict, List, Set, Tuple

import requests
from fastapi import HTTPException, status
from loguru import logger
from requests.exceptions import HTTPError, RequestException

from config import (
    BILIBILI_API_BASE,
    BILIBILI_GUEST_HEADERS,
    BILIBILI_HEADERS,
    BILIBILI_WEB_URL,
)

VIEW_API_URL = f"{BILIBILI_API_BASE}/x/web-interface/view"
REQUEST_TIMEOUT = (5, 20)

# 复用访客会话，避免每个请求都重新获取 Cookie；Session 不保证线程安全，访问时加锁。
_session = requests.Session()
_session_lock = threading.Lock()


def _refresh_guest_session() -> None:
    """先访问 B 站主页获取访客 Cookie，匿名直连 API 会被风控返回 412。"""
    _session.cookies.clear()
    response = _session.get(
        BILIBILI_WEB_URL,
        headers=BILIBILI_GUEST_HEADERS,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    logger.info(f"刷新B站访客Cookie成功: {sorted(_session.cookies.keys())}")


def _request_view(bvid: str) -> requests.Response:
    return _session.get(
        VIEW_API_URL,
        params={"bvid": bvid},
        headers=BILIBILI_HEADERS,
        timeout=REQUEST_TIMEOUT,
    )


def _fetch_view_payload(bvid: str) -> Dict[str, Any]:
    """请求视频详情；遇到风控 412 时刷新访客会话并重试一次。"""
    if not _session.cookies.get("buvid3"):
        _refresh_guest_session()

    for attempt in range(2):
        response = _request_view(bvid)
        if response.status_code == status.HTTP_412_PRECONDITION_FAILED:
            if attempt == 0:
                logger.warning(f"B站API返回HTTP 412，刷新访客Cookie后重试: bvid={bvid}")
                _refresh_guest_session()
                continue
            logger.error(f"B站API拒绝请求: HTTP 412, bvid={bvid}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="B站API请求受限，请稍后再试",
            )

        response.raise_for_status()
        payload: Dict[str, Any] = response.json()
        if payload.get("code") == -412:
            if attempt == 0:
                logger.warning(f"B站API返回-412，刷新访客Cookie后重试: bvid={bvid}")
                _refresh_guest_session()
                continue
            logger.error(
                f"B站API拒绝请求: code={payload.get('code')}, "
                f"message={payload.get('message')}, bvid={bvid}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="B站API请求受限，请稍后再试",
            )
        if payload.get("code") != 0:
            logger.error(
                f"B站API返回错误: code={payload.get('code')}, "
                f"message={payload.get('message')}, bvid={bvid}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="获取B站视频信息失败，请稍后再试",
            )
        return payload

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="B站API请求受限，请稍后再试",
    )


def get_collection_data_and_episodes(
    bvid: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    try:
        logger.info(f"请求B站API: bvid={bvid}")
        with _session_lock:
            payload = _fetch_view_payload(bvid)

        data: Dict[str, Any] = payload.get("data") or {}
        ugc_season = data.get("ugc_season")
        if not ugc_season:
            logger.warning(f"该视频不是合集内容: bvid={bvid}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="该视频不是合集内容"
            )

        up_name = data["owner"]["name"]
        season_title = ugc_season["title"]
        sections = ugc_season.get("sections") or []
        if not sections:
            logger.warning(f"该视频不是合集内容: bvid={bvid}, sections=0")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="该视频不是合集内容"
            )

        # 多分节合集（如系列课程）需按分节顺序合并所有分节，不能只读取 sections[0]。
        season_id = ugc_season.get("id") or sections[0]["season_id"]
        episodes: List[Dict[str, Any]] = []
        seen_bvids: Set[str] = set()
        for section in sections:
            for episode in section.get("episodes") or []:
                episode_bvid = episode.get("bvid")
                if not episode_bvid or episode_bvid in seen_bvids:
                    continue
                seen_bvids.add(episode_bvid)
                episodes.append(episode)

        if not episodes:
            logger.warning(f"该合集没有可用视频: bvid={bvid}, season_id={season_id}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="该合集暂无视频"
            )

        collection_data = {
            "season_id": season_id,
            "title": season_title,
            "total_episodes": len(episodes),
            "up_name": up_name,
        }
        logger.info(
            f"获取合集信息成功: season_id={season_id}, title={season_title}, "
            f"sections={len(sections)}, episodes={len(episodes)}"
        )
        return collection_data, episodes
    except HTTPError as http_err:
        logger.error(f"B站API HTTP错误: {http_err}, bvid={bvid}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="无法连接B站API，请稍后再试",
        )
    except RequestException as e:
        logger.error(f"B站API请求异常: {e}, bvid={bvid}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="B站API请求超时，请稍后再试",
        )
    except HTTPException:
        raise
