#!/usr/bin/env python3
"""
Extract crisp transparent 16-bit pixel Wukong sprites from the approved design comp
using ffmpeg (raw rgb24 decode) + Python stdlib (flood-fill cutout + PNG encoder).
"""
from __future__ import annotations

from collections import deque
import colorsys
import os
import struct
import subprocess
import sys
import zlib

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sprites")
W, H = 896, 1200


def write_png_rgba(path: str, width: int, height: int, rgba: bytearray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)  # filter type 0
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw_rows), 9))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as f:
        f.write(png)


def load_rgb(path: str) -> bytes:
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    )
    assert len(raw) == W * H * 3, f"Unexpected raw size {len(raw)}"
    return raw


def crop_rgb(raw: bytes, x0: int, y0: int, x1: int, y1: int):
    cw, ch = x1 - x0, y1 - y0
    out = bytearray(cw * ch * 3)
    for y in range(ch):
        src_off = ((y0 + y) * W + x0) * 3
        dst_off = y * cw * 3
        out[dst_off : dst_off + cw * 3] = raw[src_off : src_off + cw * 3]
    return cw, ch, out


def is_dark_outline(r: int, g: int, b: int) -> bool:
    # Espresso / dark brown outline pixels around every pixel Wukong sprite
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    return luma < 112 and max(r, g, b) < 135


def extract_outlined_character(raw: bytes, box: tuple[int, int, int, int], pad: int = 2):
    """
    Flood-fill from the crop perimeter stopping strictly at the dark pixel outline.
    Works seamlessly across sky, sage cloud, and golden cloud backgrounds because every
    Wukong character & prop is enclosed by a dark espresso pixel border.
    """
    x0, y0, x1, y1 = box
    cw, ch, rgb = crop_rgb(raw, x0, y0, x1, y1)

    outside = bytearray(cw * ch)
    q = deque()

    def try_push(x: int, y: int) -> None:
        idx = y * cw + x
        if outside[idx]:
            return
        r, g, b = rgb[idx * 3], rgb[idx * 3 + 1], rgb[idx * 3 + 2]
        if not is_dark_outline(r, g, b):
            outside[idx] = 1
            q.append((x, y))

    for x in range(cw):
        try_push(x, 0)
        try_push(x, ch - 1)
    for y in range(ch):
        try_push(0, y)
        try_push(cw - 1, y)

    while q:
        x, y = q.popleft()
        if x > 0:
            try_push(x - 1, y)
        if x + 1 < cw:
            try_push(x + 1, y)
        if y > 0:
            try_push(x, y - 1)
        if y + 1 < ch:
            try_push(x, y + 1)

    # Clean up JPEG 1px anti-aliased fringe just outside the dark outline:
    # Any pixel still marked inside that touches `outside` AND is bright (not dark outline) gets trimmed.
    for _ in range(2):
        to_remove = []
        for y in range(ch):
            for x in range(cw):
                idx = y * cw + x
                if outside[idx]:
                    continue
                r, g, b = rgb[idx * 3], rgb[idx * 3 + 1], rgb[idx * 3 + 2]
                luma = 0.299 * r + 0.587 * g + 0.114 * b
                if luma >= 120:
                    touches_out = (
                        (x > 0 and outside[idx - 1])
                        or (x + 1 < cw and outside[idx + 1])
                        or (y > 0 and outside[idx - cw])
                        or (y + 1 < ch and outside[idx + cw])
                    )
                    if touches_out:
                        to_remove.append(idx)
        for idx in to_remove:
            outside[idx] = 1

    # Also detect small enclosed background holes (e.g. cloud color trapped inside tail/arm loops):
    # Sky or sage/gold cloud pixels inside dark loops that are NOT part of fur/face/props.
    # For safety, keep interior intact unless it matches exact sky blue (232..255, 240..255, 244..255)
    # and is surrounded by dark outline.
    for y in range(1, ch - 1):
        for x in range(1, cw - 1):
            idx = y * cw + x
            if outside[idx]:
                continue
            r, g, b = rgb[idx * 3], rgb[idx * 3 + 1], rgb[idx * 3 + 2]
            # Pale blue sky tint never appears inside Wukong (scroll is warm cream, lens is saturated blue)
            if r > 228 and g > 240 and b > 246 and (b - r) >= 4:
                outside[idx] = 1

    # Also remove tiny isolated stray specks (< 40 px) from adjacent cloud border
    visited = bytearray(cw * ch)
    for y in range(ch):
        for x in range(cw):
            idx = y * cw + x
            if outside[idx] or visited[idx]:
                continue
            comp = []
            cq = deque([(x, y)])
            visited[idx] = 1
            while cq:
                cx, cy = cq.popleft()
                cidx = cy * cw + cx
                comp.append(cidx)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < cw and 0 <= ny < ch:
                        nidx = ny * cw + nx
                        if not outside[nidx] and not visited[nidx]:
                            visited[nidx] = 1
                            cq.append((nx, ny))
            if len(comp) < 40:
                for cidx in comp:
                    outside[cidx] = 1

    return trim_rgba(cw, ch, rgb, outside, pad)


def extract_coordinator_cloud(raw: bytes, box: tuple[int, int, int, int], pad: int = 2):
    """
    Extract the entire bottom Coordinator Wukong nestled in his golden pixel cloud.
    Flood-fill sky pixels from border, then strip thin incoming connector arrows on left/right.
    """
    x0, y0, x1, y1 = box
    cw, ch, rgb = crop_rgb(raw, x0, y0, x1, y1)

    def is_sky_or_arrow(x: int, y: int, r: int, g: int, b: int) -> bool:
        # Sky background ~(243, 249, 254)
        if abs(r - 243) + abs(g - 249) + abs(b - 254) < 38:
            return True
        if r > 225 and g > 235 and b > 240:
            return True
        # Incoming green connector line on the far left edge (x < 48, y > 130)
        if x < 48 and y > 130 and g > r + 4 and b > r - 8:
            return True
        # Floating golden sparkles / dotted spark arrow in top-right corner (above/right of Wukong's right ear)
        if (x > 268 and y < 115) or (x > 236 and y < 82 and r > 180 and g > 140):
            return True
        # Returning grey-brown dashed arrow on the far right
        if x > 328 and y < 225:
            return True
        return False

    outside = bytearray(cw * ch)
    q = deque()

    def try_push(x: int, y: int) -> None:
        idx = y * cw + x
        if outside[idx]:
            return
        r, g, b = rgb[idx * 3], rgb[idx * 3 + 1], rgb[idx * 3 + 2]
        if is_sky_or_arrow(x, y, r, g, b):
            outside[idx] = 1
            q.append((x, y))

    for x in range(cw):
        try_push(x, 0)
        try_push(x, ch - 1)
    for y in range(ch):
        try_push(0, y)
        try_push(cw - 1, y)

    while q:
        x, y = q.popleft()
        if x > 0:
            try_push(x - 1, y)
        if x + 1 < cw:
            try_push(x + 1, y)
        if y > 0:
            try_push(x, y - 1)
        if y + 1 < ch:
            try_push(x, y + 1)

    # Trim 1px bright bluish JPEG sky fringe touching outside
    for _ in range(2):
        to_remove = []
        for y in range(ch):
            for x in range(cw):
                idx = y * cw + x
                if outside[idx]:
                    continue
                r, g, b = rgb[idx * 3], rgb[idx * 3 + 1], rgb[idx * 3 + 2]
                # Bluish sky halo has b >= r and high lightness
                if b >= r - 2 and (r + g + b) > 540:
                    touches_out = (
                        (x > 0 and outside[idx - 1])
                        or (x + 1 < cw and outside[idx + 1])
                        or (y > 0 and outside[idx - cw])
                        or (y + 1 < ch and outside[idx + cw])
                    )
                    if touches_out:
                        to_remove.append(idx)
        for idx in to_remove:
            outside[idx] = 1

    # Keep only largest connected foreground component (eliminates any stray sparkle pixel)
    visited = bytearray(cw * ch)
    best_comp = []
    for y in range(ch):
        for x in range(cw):
            idx = y * cw + x
            if outside[idx] or visited[idx]:
                continue
            comp = []
            cq = deque([(x, y)])
            visited[idx] = 1
            while cq:
                cx, cy = cq.popleft()
                cidx = cy * cw + cx
                comp.append(cidx)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < cw and 0 <= ny < ch:
                        nidx = ny * cw + nx
                        if not outside[nidx] and not visited[nidx]:
                            visited[nidx] = 1
                            cq.append((nx, ny))
            if len(comp) > len(best_comp):
                best_comp = comp

    keep = bytearray(cw * ch)
    for idx in best_comp:
        keep[idx] = 1
    for i in range(cw * ch):
        outside[i] = 0 if keep[i] else 1

    # Also remove tiny isolated stray specks (< 40 px) from adjacent cloud border
    visited = bytearray(cw * ch)
    for y in range(ch):
        for x in range(cw):
            idx = y * cw + x
            if outside[idx] or visited[idx]:
                continue
            comp = []
            cq = deque([(x, y)])
            visited[idx] = 1
            while cq:
                cx, cy = cq.popleft()
                cidx = cy * cw + cx
                comp.append(cidx)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < cw and 0 <= ny < ch:
                        nidx = ny * cw + nx
                        if not outside[nidx] and not visited[nidx]:
                            visited[nidx] = 1
                            cq.append((nx, ny))
            if len(comp) < 40:
                for cidx in comp:
                    outside[cidx] = 1

    return trim_rgba(cw, ch, rgb, outside, pad)


def trim_rgba(cw: int, ch: int, rgb: bytearray, outside: bytearray, pad: int):
    xs, ys = [], []
    for y in range(ch):
        for x in range(cw):
            if not outside[y * cw + x]:
                xs.append(x)
                ys.append(y)
    min_x = max(0, min(xs) - pad)
    max_x = min(cw - 1, max(xs) + pad)
    min_y = max(0, min(ys) - pad)
    max_y = min(ch - 1, max(ys) + pad)

    tw = max_x - min_x + 1
    th = max_y - min_y + 1
    rgba = bytearray(tw * th * 4)
    for y in range(th):
        for x in range(tw):
            sidx = (min_y + y) * cw + (min_x + x)
            didx = (y * tw + x) * 4
            if outside[sidx]:
                rgba[didx : didx + 4] = b"\x00\x00\x00\x00"
            else:
                rgba[didx] = rgb[sidx * 3]
                rgba[didx + 1] = rgb[sidx * 3 + 1]
                rgba[didx + 2] = rgb[sidx * 3 + 2]
                rgba[didx + 3] = 255
    return tw, th, rgba


def resize_nearest(w: int, h: int, rgba: bytearray, target_h: int):
    target_w = max(1, round(w * target_h / h))
    out = bytearray(target_w * target_h * 4)
    for y in range(target_h):
        sy = min(h - 1, int((y + 0.5) * h / target_h))
        for x in range(target_w):
            sx = min(w - 1, int((x + 0.5) * w / target_w))
            si = (sy * w + sx) * 4
            di = (y * target_w + x) * 4
            out[di : di + 4] = rgba[si : si + 4]
    return target_w, target_h, out


def recolor_scarf(w: int, h: int, rgba: bytearray, mode: str):
    """Create clean scarf color variants (tester=amber from verifier, research=plum from docs)."""
    out = bytearray(rgba)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            a = out[i + 3]
            if a == 0:
                continue
            r, g, b = out[i] / 255.0, out[i + 1] / 255.0, out[i + 2] / 255.0
            hue, sat, val = colorsys.rgb_to_hsv(r, g, b)
            # Scarf lives in middle-lower torso band (55%..80% of sprite height)
            y_frac = y / h
            x_frac = x / w
            if mode == "tester" and 0.54 <= y_frac <= 0.80 and x_frac >= 0.30 and 0.55 <= hue <= 0.72 and sat > 0.22:
                # Indigo scarf -> Warm amber-gold scarf (keep magnifying glass lens bright blue)
                nr, ng, nb = colorsys.hsv_to_rgb(0.10, min(1.0, sat * 1.15), min(1.0, val * 1.08))
                out[i], out[i + 1], out[i + 2] = int(nr * 255), int(ng * 255), int(nb * 255)
            elif mode == "research" and 0.54 <= y_frac <= 0.82 and x_frac <= 0.72 and 0.36 <= hue <= 0.56 and sat > 0.22:
                # Teal scarf -> Royal plum-violet scarf
                nr, ng, nb = colorsys.hsv_to_rgb(0.76, min(1.0, sat * 1.05), min(1.0, val * 1.02))
                out[i], out[i + 1], out[i + 2] = int(nr * 255), int(ng * 255), int(nb * 255)
            elif mode == "planner" and 0.54 <= y_frac <= 0.82 and x_frac <= 0.72 and 0.36 <= hue <= 0.56 and sat > 0.22:
                # Teal scarf -> Crisp sky-cobalt scarf for Planner
                nr, ng, nb = colorsys.hsv_to_rgb(0.57, min(1.0, sat * 1.18), min(1.0, val * 1.12))
                out[i], out[i + 1], out[i + 2] = int(nr * 255), int(ng * 255), int(nb * 255)
            elif mode == "planner" and 0.55 <= y_frac <= 0.90 and x_frac >= 0.72 and sat < 0.35 and val > 0.65:
                # Parchment scroll -> Blueprint cyan-tinted plan scroll for Planner
                out[i] = max(0, int(out[i] * 0.86))
                out[i + 1] = min(255, int(out[i + 1] * 0.98))
                out[i + 2] = min(255, int(out[i + 2] * 1.08))
    return w, h, out


def make_preview(preview_path: str, sprites: list[tuple[str, int, int, bytearray]]) -> None:
    pw, ph = 1180, 420
    canvas = bytearray(pw * ph * 4)
    # Top half light sky #F5FAFD, bottom half dark IDE #1B1F27
    for y in range(ph):
        bg = (245, 250, 253, 255) if y < ph // 2 else (27, 31, 39, 255)
        for x in range(pw):
            i = (y * pw + x) * 4
            canvas[i : i + 4] = bytes(bg)

    def blit(sw, sh, srgba, ox, oy):
        for y in range(sh):
            dy = oy + y
            if dy < 0 or dy >= ph:
                continue
            for x in range(sw):
                dx = ox + x
                if dx < 0 or dx >= pw:
                    continue
                si = (y * sw + x) * 4
                if srgba[si + 3] > 0:
                    di = (dy * pw + dx) * 4
                    canvas[di : di + 4] = srgba[si : si + 4]

    cursor_x = 16
    for _name, sw, sh, srgba in sprites:
        blit(sw, sh, srgba, cursor_x, 105 - sh // 2)
        blit(sw, sh, srgba, cursor_x, 315 - sh // 2)
        cursor_x += sw + 14

    write_png_rgba(preview_path, pw, ph, canvas)


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: extract_pixel_sprites.py <source-comp.jpg> [preview.png]")
    comp_path = sys.argv[1]
    preview_path = sys.argv[2] if len(sys.argv) > 2 else None

    raw = load_rgb(comp_path)
    os.makedirs(OUT_DIR, exist_ok=True)

    # Extract each sprite from exact verified regions in 896x1200 comp
    header = extract_outlined_character(raw, (20, 20, 102, 102), pad=1)
    author = extract_outlined_character(raw, (85, 340, 250, 520), pad=1)
    docs = extract_outlined_character(raw, (250, 340, 412, 520), pad=1)
    verifier = extract_outlined_character(raw, (600, 340, 775, 520), pad=1)
    coord = extract_coordinator_cloud(raw, (272, 620, 628, 922), pad=1)

    # Downscale cleanly with nearest-neighbor to keep crisp 16-bit edges and tiny bundle size
    header_s = resize_nearest(*header, target_h=64)
    author_s = resize_nearest(*author, target_h=120)
    docs_s = resize_nearest(*docs, target_h=120)
    verifier_s = resize_nearest(*verifier, target_h=120)
    tester_s = recolor_scarf(*verifier_s, mode="tester")
    research_s = recolor_scarf(*docs_s, mode="research")
    planner_s = recolor_scarf(*docs_s, mode="planner")
    coord_s = resize_nearest(*coord, target_h=186)

    outputs = [
        ("header-wukong.png", *header_s),
        ("clone-research.png", *research_s),
        ("clone-planner.png", *planner_s),
        ("clone-author.png", *author_s),
        ("clone-docs.png", *docs_s),
        ("clone-tester.png", *tester_s),
        ("clone-verifier.png", *verifier_s),
        ("coordinator-cloud.png", *coord_s),
    ]

    total_bytes = 0
    for filename, sw, sh, srgba in outputs:
        out_path = os.path.join(OUT_DIR, filename)
        write_png_rgba(out_path, sw, sh, srgba)
        size = os.path.getsize(out_path)
        total_bytes += size
        print(f"wrote {filename}: {sw}x{sh} ({size / 1024:.1f} KiB)")

    print(f"total sprites size: {total_bytes / 1024:.1f} KiB")
    if preview_path:
        make_preview(preview_path, outputs)
        print(f"wrote preview: {preview_path}")


if __name__ == "__main__":
    main()
