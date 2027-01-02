# /// script
# requires-python = ">=3.11"
# ///
"""Lightweight pure-stdlib screen classifier for Bushou Fuuunroku."""

from __future__ import annotations

import hashlib
import os
import struct
import tempfile
import zlib
from pathlib import Path

from kyuhachi_client import KyuhachiClient

DEFAULT_SHOT = Path(tempfile.gettempdir()) / f"kyuhachi_fuumon_live_{os.getpid()}.png"

# Measured exact region hashes (640x400 PC-98 frame).
TOP_BAR_STRATEGY = "5c525512d9"
TOP_BAR_PRISONER = "5c74ce37e5"
TOP_BAR_BLANK = "9a9291eb8f"
SIEGE_LINE_HASH = "bb9ec55526"     # "籠城しますか(Y/N)?"

HDR_BATTLE_MOVE = "be201e2cb2"     # "<移動>"
HDR_BATTLE_ATTACK = "c2fdb69551"   # "<攻撃>"
HDR_BATTLE_AMBUSH = "0497d870a9"   # "敵が移動してきました"
HDR_SELECT_TARGET = "c35c846cba"   # "どの敵を攻撃しますか？"
HDR_ATTACK_YN = "104741852f"       # "攻撃しますか(Y/N)?"
HDR_GATE_BREAK = "40cb9cead9"      # "<門 壊>"
HDR_DELEGATE_YN = "8d8e9d0761"     # "<委任> 委任しますか"
HDR_UNDELEGATE_YN = "9ae9ee2222"   # "<委任> 委任を解除しますか"
HDR_BATTLE_INFO = "71c06f7c47"     # "<情報>"

CMD_BATTLE_MENU = "07b63a8fee"     # "1.移動 2.攻撃 ..."
CMD_BATTLE_ATTACK = "0681425b06"   # "1.通常攻撃 2.突撃 ..."
CMD_SIEGE_MENU = "fab6ba319c"      # right-panel siege "1.移動 2.攻撃 ..."
HDR_SIEGE_DEPLOY = "4e27d12b27"    # right-panel siege "配置を任せますか(Y/N)?"


def _load_png_rgb(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    pos = 8
    idat = bytearray()
    width = height = 0
    color_type = 0
    while pos < len(data):
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
            if bit_depth != 8 or color_type not in (2, 6):
                raise ValueError(f"unsupported PNG {bit_depth}/{color_type}")
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    out = bytearray(width * height * 3)
    prev = bytearray(stride)
    for y in range(height):
        ftype = raw[y * (stride + 1)]
        row = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        prev = row
        base = y * width * 3
        if bpp == 4:
            for x in range(width):
                out[base + x * 3 : base + x * 3 + 3] = row[x * 4 : x * 4 + 3]
        else:
            out[base : base + width * 3] = row
    return width, height, bytes(out)


def _crop(w: int, rgb: bytes, box: tuple[int, int, int, int]) -> bytes:
    x0, y0, x1, y1 = box
    out = bytearray()
    for y in range(y0, y1):
        out.extend(rgb[(y * w + x0) * 3 : (y * w + x1) * 3])
    return bytes(out)


def _h(w: int, rgb: bytes, box: tuple[int, int, int, int]) -> str:
    return hashlib.sha256(_crop(w, rgb, box)).hexdigest()[:10]


def _cream_ratio(w: int, rgb: bytes, box: tuple[int, int, int, int]) -> float:
    sub = _crop(w, rgb, box)
    total = len(sub) // 3
    cream = sum(1 for i in range(0, len(sub), 3) if sub[i] > 220 and sub[i + 1] > 220 and sub[i + 2] > 170)
    return cream / total


def classify_png(path: Path) -> str:
    w, _hgt, rgb = _load_png_rgb(path)
    top_cr = _cream_ratio(w, rgb, (15, 45, 340, 190))
    br_cr = _cream_ratio(w, rgb, (425, 248, 615, 385))

    if top_cr > 0.6 and br_cr < 0.3:
        h_top = _h(w, rgb, (40, 10, 120, 26))
        if h_top == TOP_BAR_STRATEGY:
            return "strategy_menu"
        if h_top == TOP_BAR_PRISONER:
            return "post_win_prisoner"
        if h_top == TOP_BAR_BLANK:
            return "strategy_message"
        if _h(w, rgb, (330, 124, 460, 144)) == SIEGE_LINE_HASH:
            return "strategy_defend_yn"
        return "strategy_other"

    # Night field battles with bright illuminated terrain can push top_cr up to ~0.5.
    if top_cr < 0.6 and br_cr > 0.6:
        h_cmd = _h(w, rgb, (435, 328, 550, 365))
        h_hdr = _h(w, rgb, (425, 248, 520, 268))
        if h_hdr == HDR_DELEGATE_YN:
            return "battle_delegate_yn"
        if h_hdr == HDR_UNDELEGATE_YN:
            return "battle_undelegate_yn"
        if h_hdr == HDR_BATTLE_INFO:
            return "battle_info"
        if h_cmd == CMD_BATTLE_MENU:
            return "battle_cmd"
        if h_hdr == HDR_GATE_BREAK or h_hdr == HDR_SELECT_TARGET:
            return "battle_select_target"
        if h_cmd == CMD_BATTLE_ATTACK or h_hdr == HDR_BATTLE_ATTACK:
            return "battle_attack"
        if h_hdr == HDR_BATTLE_MOVE:
            return "battle_move"
        if h_hdr == HDR_BATTLE_AMBUSH:
            return "battle_ambush_yn"
        if h_hdr == HDR_ATTACK_YN:
            return "battle_attack_yn"
        if _h(w, rgb, (445, 315, 600, 365)) == CMD_SIEGE_MENU:
            return "siege_cmd"
        if _h(w, rgb, (425, 250, 560, 290)) == HDR_SIEGE_DEPLOY:
            return "siege_deploy_yn"
        return "battle_busy"

    return "unknown"


def detect_screen(client: KyuhachiClient, shot_path: Path = DEFAULT_SHOT) -> str:
    shot_path.parent.mkdir(parents=True, exist_ok=True)
    res = client.screenshot(shot_path)
    if not res.get("ok"):
        return "unknown"
    return classify_png(shot_path)


if __name__ == "__main__":
    with KyuhachiClient() as c:
        print(detect_screen(c))
