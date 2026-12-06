import asyncio
import unittest
from io import BytesIO
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException, UploadFile
from PIL import Image
from pydantic import ValidationError

from ziriziri.config import MAX_UPLOAD_BYTES, PRINTER_WIDTH
from ziriziri.renderer import (
    format_wifi_qr_data,
    get_font,
    pil_to_chunks,
    render_free_text,
    render_image_dither,
    render_test_chart,
    render_wifi_card,
)
from ziriziri.server import (
    RouteItem,
    RouteRequest,
    TextRequest,
    TodoItem,
    TodoRequest,
    preview_image,
    preview_text,
    preview_test_chart,
    print_image_upload,
    print_route,
    print_todo,
)


class TestRendererAndServer(unittest.TestCase):
    def test_pil_to_chunks_inversion_and_odd_height_padding(self):
        # 3 rows: row 0 all black (0), row 1 all white (1), row 2 all black (0)
        img = Image.new("1", (PRINTER_WIDTH, 3), 1)
        for x in range(PRINTER_WIDTH):
            img.putpixel((x, 0), 0)
            img.putpixel((x, 2), 0)

        chunks = pil_to_chunks(img)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0][:48], b"\xff" * 48)
        self.assertEqual(chunks[0][48:], b"\x00" * 48)
        self.assertEqual(chunks[1][:48], b"\xff" * 48)
        self.assertEqual(chunks[1][48:], b"\x00" * 48)

    def test_get_font_regular_vs_bold(self):
        regular = get_font(16, bold=False)
        bold = get_font(16, bold=True)
        self.assertNotEqual(getattr(regular, "path", None), getattr(bold, "path", None))

    def test_render_free_text_wrapping_and_datetime(self):
        long_text = "あいうえおかきくけこ" * 6
        img_short = render_free_text("短い", font_size=18, show_datetime=True, datetime_position="header")
        img_long = render_free_text(long_text, font_size=18, show_datetime=True, datetime_position="footer")
        self.assertEqual(img_long.width, PRINTER_WIDTH)
        self.assertEqual(img_long.height % 2, 0)
        self.assertGreater(img_long.height, img_short.height)

    def test_render_image_dither_transparent_png_and_exif_transpose(self):
        # Transparent RGBA image should composite onto white background (not black)
        rgba = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        buf = BytesIO()
        rgba.save(buf, format="PNG")
        out = render_image_dither(buf.getvalue(), dither=False, show_datetime=False)
        self.assertEqual(out.width, PRINTER_WIDTH)
        self.assertEqual(out.height % 2, 0)
        # Expect predominantly white (1)
        black_pixels = sum(1 for px in out.get_flattened_data() if px == 0)
        self.assertEqual(black_pixels, 0)

        # Odd scaled height with show_datetime=False should crop to even height
        odd_src = Image.new("RGB", (384, 101), (255, 255, 255))
        odd_buf = BytesIO()
        odd_src.save(odd_buf, format="PNG")
        odd_out = render_image_dither(odd_buf.getvalue(), dither=False, show_datetime=False)
        self.assertEqual(odd_out.height, 100)
        self.assertEqual(odd_out.height % 2, 0)

        # EXIF Orientation=6 (90 deg CW rotation needed): 400x200 raw -> transposed 200x400 -> tall output
        rect = Image.new("RGB", (400, 200), (255, 255, 255))
        exif = rect.getexif()
        exif[274] = 6
        jbuf = BytesIO()
        rect.save(jbuf, format="JPEG", exif=exif.tobytes())
        rotated_out = render_image_dither(jbuf.getvalue(), dither=False, show_datetime=False)
        self.assertGreater(rotated_out.height, PRINTER_WIDTH)

    def test_render_test_chart_dimensions(self):
        img = render_test_chart(show_datetime=True, datetime_position="footer")
        self.assertEqual(img.width, PRINTER_WIDTH)
        self.assertEqual(img.height % 2, 0)

    def test_wifi_preserves_leading_and_trailing_spaces(self):
        qr_str = format_wifi_qr_data(ssid=" MyNet ", password=" pass ", security_type="WPA")
        self.assertEqual(qr_str, "WIFI:T:WPA;S: MyNet ;P: pass ;;")
        img = render_wifi_card(ssid=" MyNet ", password=" pass ", show_cut_line=False)
        self.assertEqual(img.width, PRINTER_WIDTH)
        self.assertEqual(img.height % 2, 0)

    def test_server_pydantic_validation(self):
        with self.assertRaises(ValidationError):
            TodoRequest(items=[], feed=99999)
        with self.assertRaises(ValidationError):
            TodoRequest(items=[], density=99)
        with self.assertRaises(ValidationError):
            TextRequest(text="abc", font_size=0)
        with self.assertRaises(ValidationError):
            TextRequest(text="abc", align="justify")

    def test_server_preview_endpoints_and_upload_errors(self):
        res_text = asyncio.run(preview_text(TextRequest(text="Hello", is_bold=True)))
        self.assertTrue(res_text["preview"].startswith("data:image/png;base64,"))

        res_test = asyncio.run(preview_test_chart(None))
        self.assertTrue(res_test["preview"].startswith("data:image/png;base64,"))

        empty_upload = UploadFile(file=BytesIO(b""), filename="empty.png")
        with self.assertRaises(HTTPException) as ctx_empty:
            asyncio.run(preview_image(file=empty_upload))
        self.assertEqual(ctx_empty.exception.status_code, 400)

        bad_upload = UploadFile(file=BytesIO(b"not-an-image"), filename="bad.txt")
        with self.assertRaises(HTTPException) as ctx_bad:
            asyncio.run(preview_image(file=bad_upload))
        self.assertEqual(ctx_bad.exception.status_code, 400)

        oversize_upload = UploadFile(file=BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), filename="big.png")
        with self.assertRaises(HTTPException) as ctx_big:
            asyncio.run(preview_image(file=oversize_upload))
        self.assertEqual(ctx_big.exception.status_code, 413)

        # Extreme aspect ratio height limit (DoS protection)
        tall_img = Image.new("1", (1, 100), 1)
        tall_buf = BytesIO()
        tall_img.save(tall_buf, format="PNG")
        tall_upload = UploadFile(file=BytesIO(tall_buf.getvalue()), filename="tall.png")
        with patch("ziriziri.renderer.MAX_IMAGE_HEIGHT", 500):
            with self.assertRaises(HTTPException) as ctx_tall:
                asyncio.run(
                    preview_image(
                        file=tall_upload,
                        dither=True,
                        contrast=1.0,
                        show_datetime=False,
                        datetime_position="footer",
                        show_cut_line=False,
                    )
                )
            self.assertEqual(ctx_tall.exception.status_code, 400)

    def test_server_print_endpoints_and_route_sse(self):
        with patch("ziriziri.server.driver.print_chunks", new=AsyncMock(return_value=True)):
            res_ok = asyncio.run(print_todo(TodoRequest(items=[TodoItem(text="Milk")])))
            self.assertEqual(res_ok["status"], "ok")
            self.assertGreater(res_ok["chunks"], 0)

            png = Image.new("1", (10, 10), 1)
            pbuf = BytesIO()
            png.save(pbuf, format="PNG")
            img_res = asyncio.run(
                print_image_upload(
                    file=UploadFile(file=BytesIO(pbuf.getvalue()), filename="ok.png"),
                    dither=True,
                    contrast=1.0,
                    show_datetime=True,
                    datetime_position="footer",
                    show_cut_line=True,
                    density=1,
                    feed=40,
                )
            )
            self.assertEqual(img_res["status"], "ok")

        with patch("ziriziri.server.driver.print_chunks", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as ctx_503:
                asyncio.run(print_todo(TodoRequest(items=[TodoItem(text="Milk")])))
            self.assertEqual(ctx_503.exception.status_code, 503)

        async def run_sse_check():
            req = RouteRequest(
                items=[RouteItem(name="A"), RouteItem(name="B"), RouteItem(name="C")]
            )
            with patch("ziriziri.server.driver.print_chunks", new=AsyncMock(side_effect=RuntimeError("boom"))):
                resp = await print_route(req)
                events = []
                async for chunk in resp.body_iterator:
                    events.append(chunk)
                joined = "".join(events)
                self.assertIn("印刷処理中にエラーが発生しました", joined)
                self.assertNotIn("boom", joined)

        asyncio.run(run_sse_check())


if __name__ == "__main__":
    unittest.main()
