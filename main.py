import os
import sys

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from apis.collection_video.router import router as collection_video_router

os.makedirs("logs", exist_ok=True)

logger.remove()
logger.add(sys.stderr, level="INFO")
logger.add(
    "logs/app.log",
    rotation="500 MB",
    retention="10 days",
    level="INFO",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{function}:{line} - {message}",
)

app = FastAPI()

origins = ["http://localhost:5173"]

# --- CORS 配置 ---
# 允许所有来源（开发时方便，生产环境请配置更严格的规则）
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],  # 允许所有方法
    allow_headers=["*"],  # 允许所有请求头
)


@app.exception_handler(ValueError)
async def handle_value_error(request: Request, exc: ValueError):
    return JSONResponse(
        status_code=400,
        content={"status": "error", "code": 400, "detail": str(exc)},
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception):
    logger.opt(exception=(type(exc), exc, exc.__traceback__)).error(
        f"未处理异常: {exc}"
    )
    return JSONResponse(
        status_code=500,
        content={"status": "error", "code": 500, "detail": "系统繁忙，请稍后再试"},
    )


app.include_router(collection_video_router, tags=["合集视频管理"])

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
