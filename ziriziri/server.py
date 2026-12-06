import asyncio
import json
import logging
from typing import Callable, List, Literal, Optional
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from ziriziri.config import MAX_UPLOAD_BYTES, STATIC_DIR
from ziriziri.driver import PrinterDriver
from ziriziri.renderer import (
    render_todo_receipt,
    render_route_sheet,
    render_wifi_card,
    render_free_text,
    render_image_dither,
    render_test_chart,
    append_cut_line,
    pil_to_chunks,
    image_to_base64_png,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="ZiriZiriDTP Web Server")


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.exception("Unhandled server error")
    return JSONResponse(
        status_code=500,
        content={"detail": "サーバー内部エラーが発生しました"},
    )

# Serve static directory
if not STATIC_DIR.exists():
    STATIC_DIR.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

driver = PrinterDriver()


# ─────────────────────────────────────────────────────────────
# Request Models
# ─────────────────────────────────────────────────────────────

class TodoItem(BaseModel):
    text: str
    checked: bool = False
    qr_type: Optional[Literal["url", "map", "memo"]] = None
    qr_data: Optional[str] = None


class TodoRequest(BaseModel):
    title: str = "TODO LIST"
    items: List[TodoItem]
    footer: Optional[str] = "ZiriZiriDTP * SWS-PT1"
    show_datetime: bool = True
    datetime_position: Literal["header", "footer"] = "header"
    show_cut_line: bool = True
    density: int = Field(default=1, ge=0, le=7)
    feed: int = Field(default=40, ge=0, le=200)


class RouteItem(BaseModel):
    name: str
    location: Optional[str] = None
    note: Optional[str] = None
    checked: bool = False
    action: Literal["navigate", "search"] = "navigate"


class RouteRequest(BaseModel):
    title: str = "🚗 ドライブルート"
    items: List[RouteItem]
    travel_mode: Literal["driving", "bicycling", "walking", "transit"] = "driving"
    footer: Optional[str] = "ZiriZiriDTP * Safe Trip!"
    show_datetime: bool = True
    datetime_position: Literal["header", "footer"] = "header"
    show_cut_line: bool = True
    density: int = Field(default=1, ge=0, le=7)
    feed: int = Field(default=40, ge=0, le=200)


class TextRequest(BaseModel):
    text: str
    font_size: int = Field(default=18, ge=8, le=72)
    align: Literal["left", "center", "right"] = "left"
    is_bold: bool = False
    show_datetime: bool = True
    datetime_position: Literal["header", "footer"] = "header"
    show_cut_line: bool = True
    density: int = Field(default=1, ge=0, le=7)
    feed: int = Field(default=40, ge=0, le=200)


class TestChartRequest(BaseModel):
    density: int = Field(default=1, ge=0, le=7)
    feed: int = Field(default=40, ge=0, le=200)
    show_datetime: bool = True
    datetime_position: Literal["header", "footer"] = "footer"
    show_cut_line: bool = True


class WifiRequest(BaseModel):
    ssid: str
    password: Optional[str] = ""
    security_type: Literal["WPA", "WEP", "nopass", "NOPASS"] = "WPA"
    hidden: bool = False
    title: str = "📶 Wi-Fi 接続カード"
    note: Optional[str] = "カメラをかざして自動接続"
    footer: Optional[str] = "ZiriZiriDTP * SWS-PT1"
    show_datetime: bool = True
    datetime_position: Literal["header", "footer"] = "footer"
    show_cut_line: bool = True
    density: int = Field(default=1, ge=0, le=7)
    feed: int = Field(default=40, ge=0, le=200)


# ─────────────────────────────────────────────────────────────
# Rendering / Upload Helpers
# ─────────────────────────────────────────────────────────────

def _render_preview_payload(render_fn: Callable[[], Image.Image], show_cut_line: bool = False) -> dict:
    img = render_fn()
    if show_cut_line:
        img = append_cut_line(img)
    return {"preview": image_to_base64_png(img), "height": img.height}


def _render_print_chunks(
    render_fn: Callable[[], Image.Image],
    show_cut_line: bool = False,
) -> tuple[list[bytes], list]:
    img = render_fn()
    if show_cut_line:
        img = append_cut_line(img)
    chunks = pil_to_chunks(img)
    pause_chunks = img.info.get("pause_chunks", [])
    return chunks, pause_chunks


async def _read_image_upload(file: UploadFile) -> bytes:
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="画像ファイルが空です")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="画像ファイルサイズが上限を超えています")
    return content


async def _dispatch_print(chunks: list[bytes], density: int, feed: int) -> dict:
    success = await driver.print_chunks(chunks, density=density, feed_after=feed)
    if not success:
        raise HTTPException(
            status_code=503,
            detail="プリンタと通信できませんでした。プリンタの電源が入っているか確認してください。",
        )
    return {"status": "ok", "chunks": len(chunks), "battery": driver.battery}



# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    """Serve SPA front-end."""
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"status": "Frontend not ready yet."})
    return FileResponse(
        index_file,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/api/status")
async def get_status():
    """Fetch real-time printer status (battery, connection)."""
    status = await driver.get_status()
    return status


@app.post("/api/preview/todo")
async def preview_todo(req: TodoRequest):
    """Generate preview image for TODO list."""
    items = [itm.model_dump() for itm in req.items]
    return await asyncio.to_thread(
        _render_preview_payload,
        lambda: render_todo_receipt(
            title=req.title,
            items=items,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
        ),
        req.show_cut_line,
    )


@app.post("/api/print/todo")
async def print_todo(req: TodoRequest):
    """Render and print TODO list."""
    items = [itm.model_dump() for itm in req.items]
    chunks, _ = await asyncio.to_thread(
        _render_print_chunks,
        lambda: render_todo_receipt(
            title=req.title,
            items=items,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
        ),
        req.show_cut_line,
    )
    return await _dispatch_print(chunks, req.density, req.feed)


@app.post("/api/preview/route")
async def preview_route(req: RouteRequest):
    """Generate preview image for travel/drive route sheet."""
    items = [itm.model_dump() for itm in req.items]
    return await asyncio.to_thread(
        _render_preview_payload,
        lambda: render_route_sheet(
            title=req.title,
            items=items,
            travel_mode=req.travel_mode,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
            show_cut_line=req.show_cut_line,
        ),
    )


@app.post("/api/print/route")
async def print_route(req: RouteRequest):
    """Render and print travel/drive route sheet with 2-spot cooling pause pacing."""
    items = [itm.model_dump() for itm in req.items]
    chunks, pause_chunks = await asyncio.to_thread(
        _render_print_chunks,
        lambda: render_route_sheet(
            title=req.title,
            items=items,
            travel_mode=req.travel_mode,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
            show_cut_line=req.show_cut_line,
        ),
    )

    async def event_generator():
        event_queue = asyncio.Queue()

        def on_prog(cur, total):
            pct = int(cur / total * 100)
            event_queue.put_nowait({
                "type": "progress",
                "cur": cur,
                "total": total,
                "percent": pct,
                "message": f"🖨️ 印刷中… ({pct}%)",
            })

        def on_pause(p_info, duration):
            finished = p_info.get("finished_spots", "")
            msg = f"☕ プリンタ冷却・休憩中 ({duration:.0f}秒)…"
            if finished:
                msg = f"☕ スポット [{finished}] 完了！冷却休憩中…"
            event_queue.put_nowait({
                "type": "pause",
                "duration": duration,
                "message": msg,
            })

        async def run_print():
            try:
                ok = await driver.print_chunks(
                    chunks,
                    density=req.density,
                    feed_after=req.feed,
                    pause_chunks=pause_chunks,
                    pause_duration=3.5,
                    on_progress=on_prog,
                    on_pause=on_pause,
                )
                if ok:
                    event_queue.put_nowait({"type": "done", "status": "ok", "battery": driver.battery})
                else:
                    event_queue.put_nowait({
                        "type": "done",
                        "status": "error",
                        "detail": "プリンタと通信できませんでした。プリンタの電源が入っているか確認してください。",
                    })
            except Exception:
                logger.exception("Route print task error")
                event_queue.put_nowait({"type": "done", "status": "error", "detail": "印刷処理中にエラーが発生しました"})

        task = asyncio.create_task(run_print())
        event_queue.put_nowait({
            "type": "progress",
            "cur": 0,
            "total": len(chunks),
            "percent": 0,
            "message": "🖨️ プリンタへ接続・送信中…",
        })

        try:
            while not task.done() or not event_queue.empty():
                try:
                    event = await asyncio.wait_for(event_queue.get(), timeout=0.2)
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    if event.get("type") == "done":
                        break
                except asyncio.TimeoutError:
                    continue
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Background route print task failed")

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/preview/wifi")
async def preview_wifi(req: WifiRequest):
    """Generate preview image for Wi-Fi guest card."""
    return await asyncio.to_thread(
        _render_preview_payload,
        lambda: render_wifi_card(
            ssid=req.ssid,
            password=req.password or "",
            security_type=req.security_type,
            hidden=req.hidden,
            title=req.title,
            note=req.note,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
            show_cut_line=req.show_cut_line,
        ),
    )


@app.post("/api/print/wifi")
async def print_wifi(req: WifiRequest):
    """Render and print Wi-Fi guest card."""
    chunks, _ = await asyncio.to_thread(
        _render_print_chunks,
        lambda: render_wifi_card(
            ssid=req.ssid,
            password=req.password or "",
            security_type=req.security_type,
            hidden=req.hidden,
            title=req.title,
            note=req.note,
            footer_text=req.footer,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
            show_cut_line=req.show_cut_line,
        ),
    )
    return await _dispatch_print(chunks, req.density, req.feed)


@app.post("/api/preview/text")
async def preview_text(req: TextRequest):
    """Generate preview image for free text."""
    return await asyncio.to_thread(
        _render_preview_payload,
        lambda: render_free_text(
            text=req.text,
            font_size=req.font_size,
            align=req.align,
            is_bold=req.is_bold,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
        ),
        req.show_cut_line,
    )


@app.post("/api/print/text")
async def print_text(req: TextRequest):
    """Render and print free text."""
    chunks, _ = await asyncio.to_thread(
        _render_print_chunks,
        lambda: render_free_text(
            text=req.text,
            font_size=req.font_size,
            align=req.align,
            is_bold=req.is_bold,
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
        ),
        req.show_cut_line,
    )
    return await _dispatch_print(chunks, req.density, req.feed)


@app.post("/api/preview/image")
async def preview_image(
    file: UploadFile = File(...),
    dither: bool = Form(True),
    contrast: float = Form(1.0, ge=0.1, le=5.0),
    show_datetime: bool = Form(True),
    datetime_position: Literal["header", "footer"] = Form("footer"),
    show_cut_line: bool = Form(True),
):
    """Generate preview image for uploaded photo."""
    content = await _read_image_upload(file)
    try:
        return await asyncio.to_thread(
            _render_preview_payload,
            lambda: render_image_dither(
                content,
                dither=dither,
                contrast=contrast,
                show_datetime=show_datetime,
                datetime_position=datetime_position,
            ),
            show_cut_line,
        )
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise HTTPException(status_code=400, detail="対応していない画像形式です")


@app.post("/api/print/image")
async def print_image_upload(
    file: UploadFile = File(...),
    dither: bool = Form(True),
    contrast: float = Form(1.0, ge=0.1, le=5.0),
    show_datetime: bool = Form(True),
    datetime_position: Literal["header", "footer"] = Form("footer"),
    show_cut_line: bool = Form(True),
    density: int = Form(1, ge=0, le=7),
    feed: int = Form(40, ge=0, le=200),
):
    """Render and print uploaded photo."""
    content = await _read_image_upload(file)
    try:
        chunks, _ = await asyncio.to_thread(
            _render_print_chunks,
            lambda: render_image_dither(
                content,
                dither=dither,
                contrast=contrast,
                show_datetime=show_datetime,
                datetime_position=datetime_position,
            ),
            show_cut_line,
        )
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise HTTPException(status_code=400, detail="対応していない画像形式です")
    return await _dispatch_print(chunks, density, feed)


@app.post("/api/preview/test")
async def preview_test_chart(req: Optional[TestChartRequest] = None):
    """Generate preview image for diagnostic test chart."""
    show_datetime = req.show_datetime if req else True
    datetime_position = req.datetime_position if req else "footer"
    show_cut_line = req.show_cut_line if req else True
    return await asyncio.to_thread(
        _render_preview_payload,
        lambda: render_test_chart(show_datetime=show_datetime, datetime_position=datetime_position),
        show_cut_line,
    )


@app.post("/api/print/test")
async def print_test_chart(req: TestChartRequest):
    """Print diagnostic test chart."""
    chunks, _ = await asyncio.to_thread(
        _render_print_chunks,
        lambda: render_test_chart(
            show_datetime=req.show_datetime,
            datetime_position=req.datetime_position,
        ),
        req.show_cut_line,
    )
    return await _dispatch_print(chunks, req.density, req.feed)

