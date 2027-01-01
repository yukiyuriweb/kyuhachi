# /// script
# requires-python = ">=3.11"
# ///
"""Read Nobunaga's Ambition: Bushou Fuuunroku (PC-98) state from Kyuhachi RAM."""

from __future__ import annotations

import json
import struct
from dataclasses import asdict, dataclass
from typing import Any

from kyuhachi_client import KyuhachiClient

DS_BASE = 0x4475B
ADDR_HEADER = 0x44880
ADDR_YEAR_BYTE = 0x44883  # 1476 + value = year (1555 -> 79)
ADDR_MONTH = 0x44884
ADDR_PROVINCES = 0x4488A
PROVINCE_STRIDE = 45
PROVINCE_COUNT = 48
ADDR_NOBUNAGA_PROV = 0x46985  # Nobunaga's current province index (officer + 26)
ADDR_TURN_POS = 0x47AF7       # Current index into ADDR_TURN_ORDER
ADDR_TURN_ORDER = 0x47AF8
ADDR_RICE_PRICE = 0x47B30  # x10
ADDR_SOLDIER_PRICE = 0x47B31  # x10


@dataclass
class Province:
    index: int
    name: str
    clan_id: int
    gold: int
    food: int
    koku: int
    flood: int
    commerce: int
    culture: int
    tech: int
    loyalty: int
    castle: int
    action_points: int
    soldiers: int
    guns: int
    training: int
    troop_loyalty: int
    officer_ptr: int
    leader_name: str
    neighbors: list[int]


def _decode_cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("cp932", errors="replace")


def read_game_state(client: KyuhachiClient) -> dict[str, Any]:
    # Read DS region covering header, provinces, officers, and prices in one shot.
    ds_len = 0x47B40 - DS_BASE
    ds = client.read_mem(DS_BASE, ds_len)
    if len(ds) < ds_len:
        raise RuntimeError(f"short DS read: expected {ds_len} bytes, got {len(ds)}")

    def at(addr: int, size: int) -> bytes:
        off = addr - DS_BASE
        return ds[off : off + size]

    year = 1476 + at(ADDR_YEAR_BYTE, 1)[0]
    month = at(ADDR_MONTH, 1)[0]
    rice_price = at(ADDR_RICE_PRICE, 1)[0] / 10.0
    soldier_price = at(ADDR_SOLDIER_PRICE, 1)[0] / 10.0
    nobunaga_prov = at(ADDR_NOBUNAGA_PROV, 1)[0]
    turn_pos = at(ADDR_TURN_POS, 1)[0]
    turn_order = list(at(ADDR_TURN_ORDER, PROVINCE_COUNT))
    active_prov = turn_order[turn_pos] if turn_pos < len(turn_order) and turn_order[turn_pos] < PROVINCE_COUNT else nobunaga_prov

    provinces: list[Province] = []
    for i in range(PROVINCE_COUNT):
        raw = at(ADDR_PROVINCES + i * PROVINCE_STRIDE, PROVINCE_STRIDE)
        name = _decode_cstr(raw[0:5])
        gold, food, koku = struct.unpack_from("<HHH", raw, 5)
        flood = raw[11]
        commerce = struct.unpack_from("<H", raw, 12)[0]
        culture, tech, _flag, loyalty = raw[14], raw[15], raw[16], raw[17]
        castle = struct.unpack_from("<H", raw, 18)[0]
        ap = raw[20]
        clan_id = struct.unpack_from("<H", raw, 24)[0]
        neighbors = [b & 0x3F for b in raw[26:33] if b != 0xFF and (b & 0x3F) < PROVINCE_COUNT]
        soldiers = struct.unpack_from("<H", raw, 33)[0]
        guns = struct.unpack_from("<H", raw, 35)[0]
        training = raw[37]
        troop_loyalty = raw[38]
        officer_ptr = struct.unpack_from("<H", raw, 41)[0]
        leader_name = ""
        if 0 < officer_ptr < ds_len - 14:
            off_raw = ds[officer_ptr : officer_ptr + 14]
            leader_name = _decode_cstr(off_raw[0:7]) + _decode_cstr(off_raw[7:14])
        provinces.append(
            Province(
                index=i,
                name=name,
                clan_id=clan_id,
                gold=gold,
                food=food,
                koku=koku,
                flood=flood,
                commerce=commerce,
                culture=culture,
                tech=tech,
                loyalty=loyalty,
                castle=castle,
                action_points=ap,
                soldiers=soldiers,
                guns=guns,
                training=training,
                troop_loyalty=troop_loyalty,
                officer_ptr=officer_ptr,
                leader_name=leader_name,
                neighbors=neighbors,
            )
        )

    return {
        "year": year,
        "month": month,
        "rice_price": rice_price,
        "soldier_price": soldier_price,
        "nobunaga_province": nobunaga_prov,
        "turn_pos": turn_pos,
        "active_province": active_prov,
        "turn_order": turn_order,
        "provinces": [asdict(p) for p in provinces],
    }


def main() -> None:
    with KyuhachiClient() as client:
        state = read_game_state(client)
        clan_counts: dict[str, int] = {}
        for p in state["provinces"]:
            cid = f"{p['clan_id']:#06x}"
            clan_counts[cid] = clan_counts.get(cid, 0) + 1
        top_clans = sorted(clan_counts.items(), key=lambda x: -x[1])[:8]
        oda_id = state["provinces"][23]["clan_id"]
        oda_provs = [f"{p['index']+1}.{p['name']}" for p in state["provinces"] if p["clan_id"] == oda_id]
        summary = {
            "year": state["year"],
            "month": state["month"],
            "rice_price": state["rice_price"],
            "soldier_price": state["soldier_price"],
            "oda_clan_id": f"{oda_id:#06x}",
            "oda_provinces": oda_provs,
            "top_clans": top_clans,
            "province_count": len(state["provinces"]),
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
