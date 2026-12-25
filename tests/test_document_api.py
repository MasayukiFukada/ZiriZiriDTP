import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from ziriziri.config import PRINTER_WIDTH
from ziriziri.document_renderer import render_document
from ziriziri.renderer import render_document as renderer_export_document
from ziriziri.server import (
    DocumentRequest,
    app,
    get_health,
    preview_document,
    print_document,
)


def _has_black_pixels(img) -> bool:
    return any(px == 0 for px in img.get_flattened_data())


def _beat46_sample_payload() -> dict:
    return {
        "header": {
            "title": "★ BEAT46 買い目メモ ★",
            "subtitle": "2027 W01 (1/4〜1/8) / 人間 vs CPU",
            "style": "boxed",
        },
        "blocks": [
            {"type": "section", "title": "ロト7", "badge": "金曜 / ¥300×2"},
            {"type": "number_row", "label": "人間", "numbers": [3, 8, 14, 21, 27, 33, 37], "per_row": 4},
            {"type": "number_row", "label": "CPU", "numbers": [2, 11, 19, 24, 28, 31, 36], "per_row": 4},
            {"type": "section", "title": "ロト6", "badge": "木曜 / ¥200×2"},
            {"type": "number_row", "label": "人間", "numbers": [5, 12, 18, 25, 33, 41], "per_row": 4},
            {"type": "number_row", "label": "CPU", "numbers": [1, 9, 17, 22, 30, 42], "per_row": 4},
            {"type": "section", "title": "ミニロト", "badge": "火曜 / ¥200×4"},
            {"type": "number_row", "label": "人間 #1", "numbers": [4, 11, 15, 23, 29], "per_row": 4},
            {"type": "number_row", "label": "人間 #2", "numbers": [2, 7, 19, 24, 31], "per_row": 4},
            {"type": "number_row", "label": "CPU #1", "numbers": [1, 8, 14, 22, 28], "per_row": 4},
            {"type": "number_row", "label": "CPU #2", "numbers": [5, 10, 18, 26, 30], "per_row": 4},
            {"type": "section", "title": "ビンゴ5", "badge": "水曜 / ¥200×6"},
            {"type": "number_row", "label": "人間 #1", "numbers": [2, 8, 14, 18, 24, 28, 33, 39], "per_row": 4},
            {"type": "number_row", "label": "人間 #2", "numbers": [1, 7, 13, 17, 23, 27, 32, 38], "per_row": 4},
            {"type": "number_row", "label": "人間 #3", "numbers": [4, 9, 12, 19, 22, 29, 34, 37], "per_row": 4},
            {"type": "number_row", "label": "CPU #1", "numbers": [1, 9, 15, 16, 22, 27, 34, 40], "per_row": 4},
            {"type": "number_row", "label": "CPU #2", "numbers": [3, 6, 11, 20, 25, 26, 35, 36], "per_row": 4},
            {"type": "number_row", "label": "CPU #3", "numbers": [5, 10, 14, 18, 21, 30, 31, 40], "per_row": 4},
            {"type": "divider", "style": "solid"},
            {"type": "key_value", "key": "合計口数", "value": "14口", "bold": True},
            {"type": "key_value", "key": "合計金額", "value": "¥3,000", "bold": True, "font_size": 17},
        ],
        "footer": "Beat46 * Good Luck!",
        "show_datetime": True,
        "datetime_position": "footer",
        "show_cut_line": True,
        "density": 1,
        "feed": 40,
    }


async def _asgi_options(path: str, origin: str, request_method: str = "POST") -> tuple[int, dict[bytes, bytes]]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "OPTIONS",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [
            (b"host", b"localhost:8080"),
            (b"origin", origin.encode("ascii")),
            (b"access-control-request-method", request_method.encode("ascii")),
            (b"access-control-request-headers", b"content-type"),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("localhost", 8080),
    }

    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.lower(): v for k, v in start.get("headers", [])}
    return start["status"], headers


async def _asgi_get(path: str, origin: str) -> tuple[int, dict[bytes, bytes], bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [
            (b"host", b"localhost:8080"),
            (b"origin", origin.encode("ascii")),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("localhost", 8080),
    }

    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    headers = {k.lower(): v for k, v in start.get("headers", [])}
    return start["status"], headers, body


class TestDocumentRendererAndAPI(unittest.TestCase):
    def test_reexport_from_renderer(self):
        self.assertIs(render_document, renderer_export_document)

    def test_all_header_styles_and_block_types(self):
        for style in ("boxed", "banner", "simple"):
            img = render_document(
                header={"title": f"ヘッダー {style}", "subtitle": "サブタイトル", "style": style},
                blocks=[
                    {"type": "section", "title": "下線セクション", "badge": "右側バッジ", "style": "underline"},
                    {"type": "section", "title": "バーセクション", "badge": "BAR", "style": "bar"},
                    {"type": "number_row", "label": "人間", "numbers": [1, 2, 3, 4], "per_row": 4, "zero_pad": 2},
                    {"type": "number_row", "label": "CPU", "numbers": [1, 2, 3, 4, 5, 6, 7, 8], "per_row": 4},
                    {"type": "item_row", "label": "メモ", "text": "チェック付きアイテム", "checkbox": True, "checked": True},
                    {"type": "key_value", "key": "合計", "value": "¥1,500", "bold": True},
                    {
                        "type": "grid_group",
                        "columns": 2,
                        "grids": [
                            {
                                "label": "人間 #1",
                                "checkbox": True,
                                "rows": [["02", "08", "14"], ["18", "★", "24"], ["28", "33", "39"]],
                                "highlight_cells": [[1, 1]],
                            },
                            {
                                "label": "CPU #1",
                                "checkbox": True,
                                "rows": [["01", "09", "15"], ["16", "★", "22"], ["27", "34", "40"]],
                                "highlight_cells": [[1, 1]],
                            },
                        ],
                    },
                    {"type": "text", "text": "中央テキスト\n2行目", "align": "center", "bold": False, "font_size": 14},
                    {"type": "divider", "style": "double"},
                    {"type": "divider", "style": "solid"},
                    {"type": "divider", "style": "dashed"},
                    {"type": "divider", "style": "cut"},
                    {"type": "qr", "data": "https://example.com/beat46", "caption": "詳細ページ", "max_size": 140},
                ],
                footer_text="Test Footer",
                show_datetime=True,
                datetime_position="header" if style == "simple" else "footer",
                show_cut_line=True,
            )
            self.assertEqual(img.mode, "1")
            self.assertEqual(img.width, PRINTER_WIDTH)
            self.assertEqual(img.height % 2, 0)
            self.assertTrue(_has_black_pixels(img))
            cut_pauses = [p for p in img.info.get("pause_chunks", []) if p.get("reason") == "cut_line"]
            self.assertEqual(len(cut_pauses), 1)

    def test_number_row_per_row_4_height_and_layouts(self):
        img_one_row = render_document(
            blocks=[{"type": "number_row", "label": "人間", "numbers": [1, 2, 3, 4], "per_row": 4, "layout": "inline"}],
            show_datetime=False,
            show_cut_line=False,
        )
        img_two_rows = render_document(
            blocks=[
                {
                    "type": "number_row",
                    "label": "人間",
                    "numbers": [1, 2, 3, 4, 5, 6, 7, 8],
                    "per_row": 4,
                    "layout": "inline",
                }
            ],
            show_datetime=False,
            show_cut_line=False,
        )
        self.assertGreater(img_two_rows.height, img_one_row.height)
        self.assertEqual(img_one_row.height % 2, 0)
        self.assertEqual(img_two_rows.height % 2, 0)

        # Long label auto-falls back to stacked layout without error
        img_stacked = render_document(
            blocks=[
                {
                    "type": "number_row",
                    "label": "とても長いプレイヤーラベル名",
                    "numbers": [1, 2, 3, 4, 5, 6, 7, 8],
                    "per_row": 4,
                    "zero_pad": 0,
                    "layout": "auto",
                    "note": "補足メモです",
                }
            ],
            show_datetime=False,
            show_cut_line=False,
        )
        self.assertEqual(img_stacked.height % 2, 0)
        self.assertGreater(img_stacked.height, img_two_rows.height)

    def test_tall_document_auto_cooling_pauses(self):
        blocks = [
            {"type": "number_row", "label": f"#{i}", "numbers": [1, 2, 3, 4, 5, 6, 7, 8], "per_row": 4}
            for i in range(25)
        ]
        img = render_document(
            header={"title": "長尺テスト", "style": "boxed"},
            blocks=blocks,
            show_cut_line=False,
        )
        self.assertGreater(img.height, 1200)
        auto_pauses = [p for p in img.info.get("pause_chunks", []) if p.get("reason") == "auto_cooling"]
        self.assertGreaterEqual(len(auto_pauses), 1)

    def test_max_image_height_guard_and_http_400(self):
        with patch("ziriziri.document_renderer.MAX_IMAGE_HEIGHT", 120):
            with self.assertRaises(ValueError):
                render_document(
                    header={"title": "高すぎるドキュメント"},
                    blocks=[{"type": "number_row", "label": "A", "numbers": [1, 2, 3, 4, 5, 6, 7, 8]}],
                )
            req = DocumentRequest(
                header={"title": "高すぎるドキュメント"},
                blocks=[{"type": "number_row", "label": "A", "numbers": [1, 2, 3, 4, 5, 6, 7, 8]}],
            )
            with self.assertRaises(HTTPException) as ctx_prev:
                asyncio.run(preview_document(req))
            self.assertEqual(ctx_prev.exception.status_code, 400)
            with self.assertRaises(HTTPException) as ctx_print:
                asyncio.run(print_document(req))
            self.assertEqual(ctx_print.exception.status_code, 400)

    def test_pydantic_validation_for_document_request(self):
        with self.assertRaises(ValidationError):
            DocumentRequest(blocks=[{"type": "unknown_block"}])
        with self.assertRaises(ValidationError):
            DocumentRequest(blocks=[{"type": "number_row", "numbers": [1, 2], "per_row": 0}])
        with self.assertRaises(ValidationError):
            DocumentRequest(blocks=[{"type": "number_row", "numbers": [1, 2]}] * 201)

    def test_health_fast_and_printer_check(self):
        with patch("ziriziri.server.driver.get_status", new=AsyncMock()) as mock_status:
            res = asyncio.run(get_health(check_printer=False))
            mock_status.assert_not_awaited()
            self.assertEqual(res["status"], "ok")
            self.assertFalse(res["busy"])
            self.assertTrue(res["printable"])
            self.assertFalse(res["printer"]["checked"])
            self.assertIn("document", res["capabilities"])

        async def check_busy():
            from ziriziri.server import driver

            async with driver.lock:
                res_busy = await get_health(check_printer=False)
                self.assertTrue(res_busy["busy"])
                self.assertFalse(res_busy["printable"])

        asyncio.run(check_busy())

        with patch(
            "ziriziri.server.driver.get_status",
            new=AsyncMock(
                return_value={
                    "connected": True,
                    "mac": "AA:BB:CC:DE:04:EF",
                    "name": "SWS-PT1",
                    "battery": 90,
                    "version": "1.06",
                    "paper_out": False,
                    "overheat": False,
                }
            ),
        ):
            res_ok = asyncio.run(get_health(check_printer=True))
            self.assertTrue(res_ok["printer"]["checked"])
            self.assertTrue(res_ok["printer"]["connected"])
            self.assertTrue(res_ok["printable"])
            self.assertEqual(res_ok["printer"]["last_battery"], 90)
            self.assertEqual(res_ok["printer"]["version"], "1.06")

        with patch(
            "ziriziri.server.driver.get_status",
            new=AsyncMock(
                return_value={
                    "connected": True,
                    "paper_out": True,
                    "overheat": False,
                    "battery": 40,
                }
            ),
        ):
            res_paper = asyncio.run(get_health(check_printer=True))
            self.assertFalse(res_paper["printable"])
            self.assertTrue(res_paper["printer"]["paper_out"])

        with patch(
            "ziriziri.server.driver.get_status",
            new=AsyncMock(
                return_value={
                    "connected": False,
                    "paper_out": False,
                    "overheat": False,
                    "error": "Printer in sleep",
                }
            ),
        ):
            res_offline = asyncio.run(get_health(check_printer=True))
            self.assertFalse(res_offline["printable"])
            self.assertEqual(res_offline["printer"]["error"], "Printer in sleep")

    def test_cors_allows_local_and_lan_and_blocks_external(self):
        async def run():
            st_local, hdr_local = await _asgi_options("/api/print/document", "http://localhost:5173")
            self.assertEqual(st_local, 200)
            self.assertEqual(hdr_local.get(b"access-control-allow-origin"), b"http://localhost:5173")

            st_lan, hdr_lan, _ = await _asgi_get("/api/health", "http://192.168.1.25:3000")
            self.assertEqual(st_lan, 200)
            self.assertEqual(hdr_lan.get(b"access-control-allow-origin"), b"http://192.168.1.25:3000")

            st_ext, hdr_ext = await _asgi_options("/api/print/document", "https://evil.example.com")
            self.assertEqual(st_ext, 400)
            self.assertNotIn(b"access-control-allow-origin", hdr_ext)

        asyncio.run(run())

    def test_preview_and_print_document_endpoints(self):
        req = DocumentRequest(**_beat46_sample_payload())

        prev = asyncio.run(preview_document(req))
        self.assertTrue(prev["preview"].startswith("data:image/png;base64,"))
        self.assertEqual(prev["height"] % 2, 0)
        self.assertAlmostEqual(prev["estimated_mm"], round(prev["height"] / 8.0, 1))

        mock_print = AsyncMock(return_value=True)
        with patch("ziriziri.server.driver.print_chunks", new=mock_print):
            res = asyncio.run(print_document(req))
            self.assertEqual(res["status"], "ok")
            self.assertGreater(res["chunks"], 0)
            mock_print.assert_awaited_once()

        # Verify pause_chunks are forwarded when divider(style="cut") is present
        req_cut = DocumentRequest(
            header={"title": "カットテスト"},
            blocks=[
                {"type": "number_row", "label": "人間", "numbers": [1, 2, 3, 4]},
                {"type": "divider", "style": "cut"},
                {"type": "number_row", "label": "CPU", "numbers": [5, 6, 7, 8]},
            ],
        )
        mock_print_cut = AsyncMock(return_value=True)
        with patch("ziriziri.server.driver.print_chunks", new=mock_print_cut):
            asyncio.run(print_document(req_cut))
            _, kwargs = mock_print_cut.await_args
            self.assertIn("pause_chunks", kwargs)
            self.assertGreaterEqual(len(kwargs["pause_chunks"]), 1)

        # Print failure -> 503
        with patch("ziriziri.server.driver.print_chunks", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as ctx_503:
                asyncio.run(print_document(req))
            self.assertEqual(ctx_503.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
