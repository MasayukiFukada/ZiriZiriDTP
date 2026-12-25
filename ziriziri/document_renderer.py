"""Generic structured document rendering engine for thermal printing."""

from datetime import datetime
from typing import Any, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from ziriziri.config import MAX_IMAGE_HEIGHT, PRINTER_WIDTH


def _text_width(font: ImageFont.ImageFont, text: str) -> int:
    if not text:
        return 0
    bbox = font.getbbox(text)
    return max(0, int(bbox[2] - bbox[0]))


def _draw_checkbox(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int = 16,
    checked: bool = False,
) -> None:
    draw.rectangle([(x, y), (x + size, y + size)], fill=1, outline=0, width=2)
    if checked:
        draw.line([(x + 3, y + size // 2), (x + size // 2 - 1, y + size - 3)], fill=0, width=2)
        draw.line([(x + size // 2 - 1, y + size - 3), (x + size - 2, y + 3)], fill=0, width=2)


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x0: int,
    x1: int,
    y: int,
    dash: int = 5,
    gap: int = 4,
    width: int = 1,
) -> None:
    for px in range(x0, x1, dash + gap):
        draw.line([(px, y), (min(px + dash, x1), y)], fill=0, width=width)


def _fit_font_for_tokens(
    tokens: List[str],
    preferred_size: int,
    max_cell_width: int,
    bold: bool = True,
    min_size: int = 10,
) -> ImageFont.ImageFont:
    from ziriziri.renderer import get_font

    for size in range(preferred_size, min_size - 1, -1):
        font = get_font(size, bold=bold)
        if all(_text_width(font, tok) <= max_cell_width for tok in tokens):
            return font
    return get_font(min_size, bold=bold)


def _format_number_tokens(numbers: List[Any], zero_pad: int) -> List[str]:
    tokens: List[str] = []
    for item in numbers:
        if isinstance(item, bool):
            tokens.append(str(item))
        elif isinstance(item, int) and zero_pad > 0:
            tokens.append(f"{item:0{zero_pad}d}")
        else:
            tokens.append(str(item))
    return tokens


def _chunk_list(items: List[str], per_row: int) -> List[List[str]]:
    step = max(1, per_row)
    return [items[i : i + step] for i in range(0, len(items), step)]


def _prepare_header(header: Optional[dict], show_datetime: bool, datetime_position: str) -> Optional[dict]:
    from ziriziri.renderer import _strip_unsupported_emoji, get_font, wrap_text

    if not header:
        if show_datetime and datetime_position == "header":
            return {
                "has_box": False,
                "style": "none",
                "title_lines": [],
                "subtitle_lines": [],
                "show_date": True,
                "height": 34,
            }
        return None

    style = header.get("style") or "boxed"
    if style not in ("boxed", "banner", "simple"):
        style = "boxed"

    raw_title = _strip_unsupported_emoji(str(header.get("title") or "").strip())
    raw_subtitle = _strip_unsupported_emoji(str(header.get("subtitle") or "").strip())

    font_title = get_font(22, bold=True)
    font_sub = get_font(13, bold=False)

    max_w = PRINTER_WIDTH - 48
    title_lines = wrap_text(raw_title, font_title, max_w) if raw_title else []
    subtitle_lines = wrap_text(raw_subtitle, font_sub, max_w) if raw_subtitle else []

    title_line_h = 28
    sub_line_h = 18

    inner_h = len(title_lines) * title_line_h
    if subtitle_lines:
        inner_h += (6 if title_lines else 0) + len(subtitle_lines) * sub_line_h
    inner_h = max(inner_h, 28)

    show_date = show_datetime and datetime_position == "header"
    if style == "boxed":
        # Top double bar (10px) + gap (6px) + box padding (12+12) + bottom gap (8px)
        box_h = inner_h + 24
        height = 16 + box_h + (22 if show_date else 0) + 10
    elif style == "banner":
        box_h = inner_h + 22
        height = 8 + box_h + (22 if show_date else 0) + 10
    else:
        # simple
        height = 18 + inner_h + (20 if show_date else 0) + 14

    return {
        "has_box": True,
        "style": style,
        "title_lines": title_lines,
        "subtitle_lines": subtitle_lines,
        "title_line_h": title_line_h,
        "sub_line_h": sub_line_h,
        "inner_h": inner_h,
        "show_date": show_date,
        "height": height,
    }


def _draw_header(
    draw: ImageDraw.ImageDraw,
    plan: dict,
    now_str: str,
    w: int = PRINTER_WIDTH,
) -> int:
    from ziriziri.renderer import get_font

    font_title = get_font(22, bold=True)
    font_sub = get_font(13, bold=False)
    font_date = get_font(12, bold=False)

    style = plan["style"]
    if style == "none":
        if plan["show_date"]:
            draw.text((w // 2, 16), now_str, font=font_date, fill=0, anchor="mm")
            _draw_dashed_line(draw, 12, w - 12, 28)
        return plan["height"]

    title_lines = plan["title_lines"]
    subtitle_lines = plan["subtitle_lines"]
    title_line_h = plan["title_line_h"]
    sub_line_h = plan["sub_line_h"]
    inner_h = plan["inner_h"]

    if style == "boxed":
        # Top decorative double bar (low-ink, high-contrast)
        draw.rectangle([(0, 0), (w - 1, 3)], fill=0)
        draw.rectangle([(0, 6), (w - 1, 7)], fill=0)

        x0, x1 = 8, w - 9
        y0 = 16
        y1 = y0 + inner_h + 24
        draw.rectangle([(x0, y0), (x1, y1)], fill=1, outline=0, width=2)
        # Inner thin accent frame
        draw.rectangle([(x0 + 4, y0 + 4), (x1 - 4, y1 - 4)], fill=None, outline=0, width=1)
        # Four corner squares for receipt card look
        cs = 7
        for cx, cy in (
            (x0 + 4, y0 + 4),
            (x1 - 4 - cs, y0 + 4),
            (x0 + 4, y1 - 4 - cs),
            (x1 - 4 - cs, y1 - 4 - cs),
        ):
            draw.rectangle([(cx, cy), (cx + cs, cy + cs)], fill=0)

        ty = y0 + 12
        for line in title_lines:
            draw.text((w // 2, ty + title_line_h // 2), line, font=font_title, fill=0, anchor="mm")
            ty += title_line_h
        if subtitle_lines:
            if title_lines:
                ty += 6
            for line in subtitle_lines:
                draw.text((w // 2, ty + sub_line_h // 2), line, font=font_sub, fill=0, anchor="mm")
                ty += sub_line_h

        cur_y = y1 + 8
        if plan["show_date"]:
            draw.text((w // 2, cur_y + 8), now_str, font=font_date, fill=0, anchor="mm")
        return plan["height"]

    if style == "banner":
        x0, x1 = 8, w - 9
        y0 = 8
        y1 = y0 + inner_h + 22
        draw.rectangle([(x0, y0), (x1, y1)], fill=0)
        # Subtle white inner hairline
        draw.rectangle([(x0 + 3, y0 + 3), (x1 - 3, y1 - 3)], outline=1, width=1)

        ty = y0 + 11
        for line in title_lines:
            draw.text((w // 2, ty + title_line_h // 2), line, font=font_title, fill=1, anchor="mm")
            ty += title_line_h
        if subtitle_lines:
            if title_lines:
                ty += 6
            for line in subtitle_lines:
                draw.text((w // 2, ty + sub_line_h // 2), line, font=font_sub, fill=1, anchor="mm")
                ty += sub_line_h

        cur_y = y1 + 8
        if plan["show_date"]:
            draw.text((w // 2, cur_y + 8), now_str, font=font_date, fill=0, anchor="mm")
        return plan["height"]

    # style == "simple"
    draw.rectangle([(0, 0), (w - 1, 3)], fill=0)
    draw.rectangle([(0, 6), (w - 1, 7)], fill=0)
    ty = 16
    for line in title_lines:
        draw.text((w // 2, ty + title_line_h // 2), line, font=font_title, fill=0, anchor="mm")
        ty += title_line_h
    if subtitle_lines:
        if title_lines:
            ty += 6
        for line in subtitle_lines:
            draw.text((w // 2, ty + sub_line_h // 2), line, font=font_sub, fill=0, anchor="mm")
            ty += sub_line_h
    if plan["show_date"]:
        draw.text((w // 2, ty + 10), now_str, font=font_date, fill=0, anchor="mm")
        ty += 20
    _draw_dashed_line(draw, 12, w - 12, ty + 6)
    return plan["height"]


def _measure_block(block: dict, prev_type: Optional[str]) -> dict:
    from ziriziri.renderer import _strip_unsupported_emoji, get_font, make_todo_qr, wrap_text

    btype = block.get("type")
    w = PRINTER_WIDTH

    if btype == "section":
        style = block.get("style") or "underline"
        title = _strip_unsupported_emoji(str(block.get("title") or "").strip())
        badge = _strip_unsupported_emoji(str(block.get("badge") or "").strip()) if block.get("badge") else ""
        font_title = get_font(16 if style == "bar" else 17, bold=True)
        font_badge = get_font(12, bold=False)

        badge_w = _text_width(font_badge, badge) if badge else 0
        avail_w = w - 42 - (badge_w + 10 if badge else 0)
        if avail_w < 100 and badge:
            title_lines = wrap_text(title, font_title, w - 40)
            badge_below = True
        else:
            title_lines = wrap_text(title, font_title, max(100, avail_w))
            badge_below = False

        line_h = 22
        top_pad = 12 if prev_type is not None else 6
        if style == "bar":
            inner_h = len(title_lines) * line_h + (16 if badge_below else 0)
            h = top_pad + inner_h + 12 + 6
        else:
            inner_h = len(title_lines) * line_h + (16 if badge_below else 0)
            h = top_pad + inner_h + 10

        return {
            "type": "section",
            "style": style,
            "title_lines": title_lines,
            "badge": badge,
            "badge_below": badge_below,
            "font_title": font_title,
            "font_badge": font_badge,
            "line_h": line_h,
            "top_pad": top_pad,
            "height": h,
        }

    if btype == "number_row":
        label = _strip_unsupported_emoji(str(block.get("label") or "").strip()) if block.get("label") else ""
        raw_numbers = list(block.get("numbers") or [])
        per_row = max(1, min(10, int(block.get("per_row", 4))))
        zero_pad = max(0, min(6, int(block.get("zero_pad", 2))))
        checkbox = bool(block.get("checkbox", True))
        checked = bool(block.get("checked", False))
        layout = block.get("layout") or "auto"
        note = _strip_unsupported_emoji(str(block.get("note") or "").strip()) if block.get("note") else ""

        tokens = _format_number_tokens(raw_numbers, zero_pad)
        rows = _chunk_list(tokens, per_row) if tokens else []

        font_label_inline = get_font(13, bold=True)
        font_label_stacked = get_font(14, bold=True)
        font_note = get_font(12, bold=False)

        label_w_inline = _text_width(font_label_inline, label)
        # Left area available for inline label (from x=34 if checkbox else 12, up to x=108)
        inline_label_max = (108 - 34) if checkbox else (108 - 12)
        if layout == "auto":
            use_inline = bool(label) and (label_w_inline <= inline_label_max)
        elif layout == "inline":
            use_inline = label_w_inline <= inline_label_max
        else:
            use_inline = False

        if use_inline:
            grid_x0, grid_x1 = 112, w - 12  # 260px
            if per_row <= 4:
                pref_size = 22
            elif per_row == 5:
                pref_size = 18
            else:
                pref_size = 15
        else:
            grid_x0, grid_x1 = 16, w - 16  # 352px
            if per_row <= 4:
                pref_size = 24
            elif per_row == 5:
                pref_size = 20
            else:
                pref_size = 16

        cell_w = max(16, (grid_x1 - grid_x0) // per_row)
        all_tokens = tokens if tokens else ["00"]
        font_num = _fit_font_for_tokens(
            all_tokens,
            preferred_size=pref_size,
            max_cell_width=max(12, cell_w - 6),
            bold=True,
            min_size=10,
        )
        num_bbox = font_num.getbbox("08")
        num_text_h = max(14, num_bbox[3] - num_bbox[1])
        row_h = max(24, num_text_h + 10)

        label_h = 0
        if not use_inline and (label or checkbox):
            label_h = 22

        note_lines = wrap_text(note, font_note, w - 32) if note else []
        note_h = (len(note_lines) * 16 + 2) if note_lines else 0

        nums_h = len(rows) * row_h if rows else row_h
        show_sep = prev_type == "number_row"
        top_pad = 8 if show_sep else 5
        bottom_pad = 6
        h = top_pad + label_h + nums_h + note_h + bottom_pad

        return {
            "type": "number_row",
            "label": label,
            "rows": rows,
            "per_row": per_row,
            "checkbox": checkbox,
            "checked": checked,
            "use_inline": use_inline,
            "grid_x0": grid_x0,
            "grid_x1": grid_x1,
            "cell_w": cell_w,
            "row_h": row_h,
            "label_h": label_h,
            "font_num": font_num,
            "font_label": font_label_inline if use_inline else font_label_stacked,
            "font_note": font_note,
            "note_lines": note_lines,
            "show_sep": show_sep,
            "top_pad": top_pad,
            "height": h,
        }

    if btype == "item_row":
        label = _strip_unsupported_emoji(str(block.get("label") or "").strip()) if block.get("label") else ""
        text = _strip_unsupported_emoji(str(block.get("text") or ""))
        checkbox = bool(block.get("checkbox", False))
        checked = bool(block.get("checked", False))
        bold = bool(block.get("bold", False))
        font_size = max(10, min(32, int(block.get("font_size", 16))))

        font_text = get_font(font_size, bold=bold)
        font_label = get_font(max(11, font_size - 2), bold=True)

        text_x = 40 if checkbox else 14
        label_w = (_text_width(font_label, label) + 8) if label else 0
        if label and label_w <= 120:
            content_x = text_x + label_w
            stacked_label = False
        else:
            content_x = text_x
            stacked_label = bool(label)

        lines = wrap_text(text, font_text, max(80, w - 14 - content_x))
        line_h = font_size + 6
        label_h = (max(16, font_size) + 2) if stacked_label else 0
        content_h = max(20 if checkbox else line_h, len(lines) * line_h)
        h = 5 + label_h + content_h + 5

        return {
            "type": "item_row",
            "label": label,
            "stacked_label": stacked_label,
            "lines": lines,
            "checkbox": checkbox,
            "checked": checked,
            "text_x": text_x,
            "content_x": content_x,
            "font_text": font_text,
            "font_label": font_label,
            "line_h": line_h,
            "label_h": label_h,
            "height": h,
        }

    if btype == "key_value":
        key = _strip_unsupported_emoji(str(block.get("key") or ""))
        value = _strip_unsupported_emoji(str(block.get("value") or ""))
        bold = bool(block.get("bold", False))
        font_size = max(10, min(28, int(block.get("font_size", 15))))
        font_kv = get_font(font_size, bold=bold)

        key_w = _text_width(font_kv, key)
        val_w = _text_width(font_kv, value)
        line_h = font_size + 7
        two_line = (key_w + val_w + 16) > (w - 28)
        h = (line_h * 2 if two_line else line_h) + 6

        return {
            "type": "key_value",
            "key": key,
            "value": value,
            "font_kv": font_kv,
            "line_h": line_h,
            "two_line": two_line,
            "height": h,
        }

    if btype == "grid_group":
        columns = 1 if int(block.get("columns", 2)) == 1 else 2
        grids_raw = list(block.get("grids") or [])
        if not grids_raw:
            return {"type": "grid_group", "columns": columns, "rows": [], "height": 0}

        gap = 16
        grid_w = 344 if columns == 1 else 172
        font_label = get_font(12 if columns == 2 else 14, bold=True)

        prepared_grids = []
        for g in grids_raw:
            g_label = _strip_unsupported_emoji(str(g.get("label") or "").strip()) if g.get("label") else ""
            g_checkbox = bool(g.get("checkbox", False))
            g_checked = bool(g.get("checked", False))
            g_rows = [[_strip_unsupported_emoji(str(c)) for c in r] for r in (g.get("rows") or [])]
            highlights = {
                (int(pair[0]), int(pair[1]))
                for pair in (g.get("highlight_cells") or [])
                if len(pair) == 2
            }

            n_rows = len(g_rows)
            n_cols = max((len(r) for r in g_rows), default=0)
            if n_rows == 0 or n_cols == 0:
                prepared_grids.append({
                    "label": g_label,
                    "checkbox": g_checkbox,
                    "checked": g_checked,
                    "rows": [],
                    "highlights": highlights,
                    "cell_w": 0,
                    "cell_h": 0,
                    "font_cell": get_font(14, bold=True),
                    "header_h": 22 if (g_label or g_checkbox) else 0,
                    "grid_h": 0,
                    "total_h": 22 if (g_label or g_checkbox) else 0,
                })
                continue

            cell_w = grid_w // n_cols
            cell_h = 44 if columns == 1 else 36
            all_cells = [c for r in g_rows for c in r] or [""]
            pref_cell_font = 20 if columns == 1 else 16
            font_cell = _fit_font_for_tokens(
                all_cells,
                preferred_size=pref_cell_font,
                max_cell_width=max(10, cell_w - 6),
                bold=True,
                min_size=9,
            )
            header_h = 22 if (g_label or g_checkbox) else 0
            grid_h = n_rows * cell_h
            prepared_grids.append({
                "label": g_label,
                "checkbox": g_checkbox,
                "checked": g_checked,
                "rows": g_rows,
                "n_rows": n_rows,
                "n_cols": n_cols,
                "highlights": highlights,
                "cell_w": cell_w,
                "cell_h": cell_h,
                "actual_w": cell_w * n_cols,
                "font_cell": font_cell,
                "header_h": header_h,
                "grid_h": grid_h,
                "total_h": header_h + grid_h,
            })

        group_rows = [prepared_grids[i : i + columns] for i in range(0, len(prepared_grids), columns)]
        row_heights = [max(item["total_h"] for item in gr) for gr in group_rows]
        row_gap = 12
        total_h = 6 + sum(row_heights) + row_gap * (len(group_rows) - 1) + 6

        return {
            "type": "grid_group",
            "columns": columns,
            "grid_w": grid_w,
            "gap": gap,
            "row_gap": row_gap,
            "font_label": font_label,
            "group_rows": group_rows,
            "row_heights": row_heights,
            "height": total_h,
        }

    if btype == "text":
        text = _strip_unsupported_emoji(str(block.get("text") or ""))
        align = block.get("align") or "left"
        if align not in ("left", "center", "right"):
            align = "left"
        bold = bool(block.get("bold", False))
        font_size = max(10, min(36, int(block.get("font_size", 14))))
        font_t = get_font(font_size, bold=bold)
        lines: List[str] = []
        for raw_line in text.split("\n"):
            if raw_line == "":
                lines.append("")
            else:
                lines.extend(wrap_text(raw_line, font_t, w - 28))
        if not lines:
            lines = [""]
        line_h = font_size + max(4, int(font_size * 0.35))
        return {
            "type": "text",
            "align": align,
            "lines": lines,
            "font_t": font_t,
            "line_h": line_h,
            "height": 4 + len(lines) * line_h + 4,
        }

    if btype == "divider":
        style = block.get("style") or "dashed"
        if style not in ("solid", "dashed", "double", "cut"):
            style = "dashed"
        if style == "cut":
            h = 34
        elif style == "double":
            h = 16
        else:
            h = 12
        return {"type": "divider", "style": style, "height": h}

    if btype == "qr":
        data = str(block.get("data") or "").strip()
        caption = _strip_unsupported_emoji(str(block.get("caption") or "").strip()) if block.get("caption") else ""
        max_size = max(80, min(280, int(block.get("max_size", 180))))
        qr_img = None
        if data:
            try:
                qr_img = make_todo_qr(data, max_size=max_size, border=3)
            except Exception:
                qr_img = None
        font_cap = get_font(12, bold=False)
        cap_lines = wrap_text(caption, font_cap, w - 28) if caption else []
        cap_h = (len(cap_lines) * 16 + 4) if cap_lines else 0
        qr_h = qr_img.height if qr_img is not None else 0
        h = (8 + qr_h + 8 + cap_h) if (qr_img is not None or cap_lines) else 0
        return {
            "type": "qr",
            "qr_img": qr_img,
            "cap_lines": cap_lines,
            "font_cap": font_cap,
            "height": h,
        }

    raise ValueError(f"未対応のブロック種別です: {btype}")


def _draw_block(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    plan: dict,
    y: int,
    w: int = PRINTER_WIDTH,
) -> Optional[dict]:
    from ziriziri.renderer import draw_cut_line_separator

    btype = plan["type"]

    if btype == "section":
        top_pad = plan["top_pad"]
        sy = y + top_pad
        font_title = plan["font_title"]
        font_badge = plan["font_badge"]
        badge = plan["badge"]
        line_h = plan["line_h"]
        title_lines = plan["title_lines"]

        if plan["style"] == "bar":
            inner_h = len(title_lines) * line_h + (16 if plan["badge_below"] else 0)
            box_y0 = sy
            box_y1 = sy + inner_h + 8
            draw.rectangle([(10, box_y0), (w - 11, box_y1)], fill=1, outline=0, width=2)
            # Left accent stripe inside box
            draw.rectangle([(10, box_y0), (16, box_y1)], fill=0)
            ty = box_y0 + 4
            for line in title_lines:
                draw.text((22, ty + line_h // 2), line, font=font_title, fill=0, anchor="lm")
                ty += line_h
            if badge:
                if plan["badge_below"]:
                    draw.text((w - 18, ty + 8), badge, font=font_badge, fill=0, anchor="rm")
                else:
                    draw.text((w - 18, box_y0 + 4 + line_h // 2), badge, font=font_badge, fill=0, anchor="rm")
        else:
            # underline style: left black accent block + title + right badge + solid line
            draw.rectangle([(12, sy + 3), (18, sy + line_h - 3)], fill=0)
            ty = sy
            for line in title_lines:
                draw.text((24, ty + line_h // 2), line, font=font_title, fill=0, anchor="lm")
                ty += line_h
            if badge:
                if plan["badge_below"]:
                    draw.text((w - 12, ty + 8), badge, font=font_badge, fill=0, anchor="rm")
                    ty += 16
                else:
                    draw.text((w - 12, sy + line_h // 2), badge, font=font_badge, fill=0, anchor="rm")
            draw.line([(12, ty + 4), (w - 12, ty + 4)], fill=0, width=2)
        return None

    if btype == "number_row":
        if plan["show_sep"]:
            _draw_dashed_line(draw, 16, w - 16, y + 2, dash=3, gap=4, width=1)

        cur_y = y + plan["top_pad"]
        checkbox = plan["checkbox"]
        checked = plan["checked"]
        label = plan["label"]
        font_label = plan["font_label"]
        font_num = plan["font_num"]
        row_h = plan["row_h"]
        grid_x0 = plan["grid_x0"]
        cell_w = plan["cell_w"]

        if plan["use_inline"]:
            first_row_cy = cur_y + row_h // 2
            if checkbox:
                _draw_checkbox(draw, 12, first_row_cy - 8, size=16, checked=checked)
                if label:
                    draw.text((34, first_row_cy), label, font=font_label, fill=0, anchor="lm")
            elif label:
                draw.text((12, first_row_cy), label, font=font_label, fill=0, anchor="lm")
        elif label or checkbox:
            lh_cy = cur_y + plan["label_h"] // 2
            if checkbox:
                _draw_checkbox(draw, 16, lh_cy - 8, size=15, checked=checked)
                if label:
                    draw.text((38, lh_cy), label, font=font_label, fill=0, anchor="lm")
            elif label:
                draw.text((16, lh_cy), label, font=font_label, fill=0, anchor="lm")
            cur_y += plan["label_h"]

        rows = plan["rows"]
        for r_idx, row_tokens in enumerate(rows):
            row_cy = cur_y + r_idx * row_h + row_h // 2
            for c_idx, tok in enumerate(row_tokens):
                cell_cx = grid_x0 + c_idx * cell_w + cell_w // 2
                draw.text((cell_cx, row_cy), tok, font=font_num, fill=0, anchor="mm")

        ny = cur_y + (len(rows) if rows else 1) * row_h
        for nline in plan["note_lines"]:
            draw.text((16, ny), nline, font=plan["font_note"], fill=0)
            ny += 16
        return None

    if btype == "item_row":
        cur_y = y + 5
        text_x = plan["text_x"]
        content_x = plan["content_x"]
        font_label = plan["font_label"]
        font_text = plan["font_text"]
        line_h = plan["line_h"]

        if plan["checkbox"]:
            _draw_checkbox(draw, 14, cur_y + 2, size=16, checked=plan["checked"])
        if plan["label"]:
            draw.text((text_x, cur_y + 1), plan["label"], font=font_label, fill=0)
            if plan["stacked_label"]:
                cur_y += plan["label_h"]
        for line in plan["lines"]:
            draw.text((content_x, cur_y), line, font=font_text, fill=0)
            cur_y += line_h
        return None

    if btype == "key_value":
        cur_y = y + 3
        font_kv = plan["font_kv"]
        line_h = plan["line_h"]
        if plan["two_line"]:
            draw.text((14, cur_y + line_h // 2), plan["key"], font=font_kv, fill=0, anchor="lm")
            draw.text((w - 14, cur_y + line_h + line_h // 2), plan["value"], font=font_kv, fill=0, anchor="rm")
        else:
            cy = cur_y + line_h // 2
            draw.text((14, cy), plan["key"], font=font_kv, fill=0, anchor="lm")
            draw.text((w - 14, cy), plan["value"], font=font_kv, fill=0, anchor="rm")
        return None

    if btype == "grid_group":
        columns = plan["columns"]
        grid_w = plan["grid_w"]
        gap = plan["gap"]
        row_gap = plan["row_gap"]
        font_label = plan["font_label"]

        if columns == 1:
            base_x = (w - grid_w) // 2
            col_xs = [base_x]
        else:
            total_row_w = grid_w * 2 + gap
            start_x = (w - total_row_w) // 2
            col_xs = [start_x, start_x + grid_w + gap]

        cur_y = y + 6
        for gr_idx, gr in enumerate(plan["group_rows"]):
            for c_idx, g in enumerate(gr):
                gx = col_xs[c_idx]
                gy = cur_y
                if g["label"] or g["checkbox"]:
                    l_cy = gy + g["header_h"] // 2
                    if g["checkbox"]:
                        _draw_checkbox(draw, gx, l_cy - 7, size=14, checked=g["checked"])
                        if g["label"]:
                            draw.text((gx + 20, l_cy), g["label"], font=font_label, fill=0, anchor="lm")
                    elif g["label"]:
                        draw.text((gx, l_cy), g["label"], font=font_label, fill=0, anchor="lm")
                    gy += g["header_h"]

                if not g["rows"]:
                    continue
                cw = g["cell_w"]
                ch = g["cell_h"]
                actual_w = g["actual_w"]
                actual_h = g["grid_h"]
                gx_offset = (grid_w - actual_w) // 2
                ox = gx + gx_offset

                draw.rectangle([(ox, gy), (ox + actual_w, gy + actual_h)], fill=1, outline=0, width=2)
                for r_i, row_vals in enumerate(g["rows"]):
                    for col_i, cell_val in enumerate(row_vals):
                        cx0 = ox + col_i * cw
                        cy0 = gy + r_i * ch
                        cx1 = cx0 + cw
                        cy1 = cy0 + ch
                        is_hl = (r_i, col_i) in g["highlights"]
                        if is_hl:
                            draw.rectangle([(cx0, cy0), (cx1, cy1)], fill=0, outline=0, width=1)
                        else:
                            draw.rectangle([(cx0, cy0), (cx1, cy1)], outline=0, width=1)
                        draw.text(
                            ((cx0 + cx1) // 2, (cy0 + cy1) // 2),
                            cell_val,
                            font=g["font_cell"],
                            fill=1 if is_hl else 0,
                            anchor="mm",
                        )
            cur_y += plan["row_heights"][gr_idx] + row_gap
        return None

    if btype == "text":
        cur_y = y + 4
        align = plan["align"]
        font_t = plan["font_t"]
        line_h = plan["line_h"]
        for line in plan["lines"]:
            cy = cur_y + line_h // 2
            if align == "center":
                draw.text((w // 2, cy), line, font=font_t, fill=0, anchor="mm")
            elif align == "right":
                draw.text((w - 14, cy), line, font=font_t, fill=0, anchor="rm")
            else:
                draw.text((14, cy), line, font=font_t, fill=0, anchor="lm")
            cur_y += line_h
        return None

    if btype == "divider":
        style = plan["style"]
        mid_y = y + plan["height"] // 2
        if style == "cut":
            draw_cut_line_separator(draw, mid_y, w)
            return {"chunk": mid_y // 2, "reason": "cut_line"}
        if style == "double":
            draw.line([(12, mid_y - 2), (w - 12, mid_y - 2)], fill=0, width=1)
            draw.line([(12, mid_y + 2), (w - 12, mid_y + 2)], fill=0, width=1)
        elif style == "solid":
            draw.line([(12, mid_y), (w - 12, mid_y)], fill=0, width=2)
        else:
            _draw_dashed_line(draw, 12, w - 12, mid_y, dash=6, gap=4, width=1)
        return None

    if btype == "qr":
        cur_y = y + 8
        qr_img = plan["qr_img"]
        if qr_img is not None:
            qx = (w - qr_img.width) // 2
            img.paste(qr_img, (qx, cur_y))
            cur_y += qr_img.height + 6
        for cline in plan["cap_lines"]:
            draw.text((w // 2, cur_y + 8), cline, font=plan["font_cap"], fill=0, anchor="mm")
            cur_y += 16
        return None

    return None


def render_document(
    header: Optional[dict] = None,
    blocks: Optional[List[dict]] = None,
    footer_text: Optional[str] = "ZiriZiriDTP * SWS-PT1",
    show_datetime: bool = True,
    datetime_position: str = "footer",
    show_cut_line: bool = True,
) -> Image.Image:
    """Render a generic structured receipt document into a 1-bit 384px PIL image.

    Returns an even-height mode '1' image suitable for SWS-PT1 thermal printing.
    Inline cut dividers and very tall documents populate img.info['pause_chunks'].
    """
    from ziriziri.renderer import _strip_unsupported_emoji, append_cut_line, get_font

    w = PRINTER_WIDTH
    blocks = blocks or []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    header_plan = _prepare_header(header, show_datetime, datetime_position)
    header_h = header_plan["height"] if header_plan else 8

    block_plans: List[dict] = []
    prev_type: Optional[str] = None
    body_h = 0
    for blk in blocks:
        plan = _measure_block(blk, prev_type)
        block_plans.append(plan)
        body_h += plan["height"]
        if plan["height"] > 0:
            prev_type = plan["type"]

    show_footer_date = show_datetime and datetime_position == "footer"
    clean_footer = _strip_unsupported_emoji(str(footer_text).strip()) if footer_text else ""
    footer_h = 12
    if show_footer_date:
        footer_h += 18
    if clean_footer:
        footer_h += 18
    footer_h += 12

    total_h = header_h + body_h + footer_h
    if total_h % 2 != 0:
        total_h += 1

    cut_reserve = 32 if show_cut_line else 0
    if total_h + cut_reserve > MAX_IMAGE_HEIGHT:
        raise ValueError(f"ドキュメントの高さが上限 ({MAX_IMAGE_HEIGHT}px) を超えています")

    img = Image.new("1", (w, total_h), 1)
    draw = ImageDraw.Draw(img)

    # Draw header
    y = 0
    if header_plan:
        y = _draw_header(draw, header_plan, now_str, w)
    else:
        y = 8

    # Draw blocks & track pause points
    pause_chunks: List[dict] = []
    block_boundaries_y: List[int] = []
    for plan in block_plans:
        pause_info = _draw_block(img, draw, plan, y, w)
        if pause_info is not None:
            pause_chunks.append(pause_info)
        y += plan["height"]
        block_boundaries_y.append(y)

    # Draw footer
    draw.line([(12, y + 6), (w - 12, y + 6)], fill=0, width=1)
    fy = y + 18
    font_date = get_font(12, bold=False)
    font_sub = get_font(12, bold=False)
    if show_footer_date:
        draw.text((w // 2, fy), now_str, font=font_date, fill=0, anchor="mm")
        fy += 18
    if clean_footer:
        draw.text((w // 2, fy), clean_footer, font=font_sub, fill=0, anchor="mm")
    draw.rectangle([(0, total_h - 4), (w - 1, total_h - 1)], fill=0)

    # Auto cooling pauses for tall documents (> 1200px), spaced >= 800px apart
    if total_h > 1200:
        existing_y = sorted(p["chunk"] * 2 for p in pause_chunks)
        last_y = 0
        for by in block_boundaries_y:
            if by >= total_h - 200:
                continue
            if by - last_y < 800:
                continue
            if any(abs(by - ey) < 400 for ey in existing_y):
                continue
            pause_chunks.append({"chunk": by // 2, "reason": "auto_cooling"})
            existing_y.append(by)
            last_y = by
        pause_chunks.sort(key=lambda p: p["chunk"])

    img.info["pause_chunks"] = pause_chunks

    if show_cut_line:
        img = append_cut_line(img)

    return img
