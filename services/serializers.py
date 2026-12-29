from typing import Any, Dict, List

from models.collection import Collection
from models.video import Video


def serialize_collection(
    collection: Collection, videos: List[Video]
) -> Dict[str, Any]:
    data = collection.model_dump()
    data["videos"] = [video.model_dump() for video in videos]
    return data
