# /// script
# requires-python = ">=3.11"
# ///
"""Rule-based AI loop for Nobunaga's Ambition: Bushou Fuuunroku (PC-98)."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from fuumon_screen import detect_screen
from fuumon_state import read_game_state
from kyuhachi_client import KyuhachiClient

# PC-98 scan codes matching Kyuhachi's PC98Keys.swift.
KEY_DIGITS = {
    0: 0x0A,
    1: 0x01,
    2: 0x02,
    3: 0x03,
    4: 0x04,
    5: 0x05,
    6: 0x06,
    7: 0x07,
    8: 0x08,
    9: 0x09,
}
KEY_RETURN = 0x1C
KEY_SPACE = 0x34
KEY_Y = 0x15
KEY_N = 0x2E

ADDR_DEF_CAMP = 0x48B1C    # (x, y) defending main camp

ODA_CLAN_ID = 0x0E52
DEFAULT_LOG = Path(__file__).resolve().parent / "logs" / "fuumon_run.jsonl"


def type_number(client: KyuhachiClient, value: int, wait: int = 18) -> None:
    for ch in str(value):
        client.key_tap(KEY_DIGITS[int(ch)], hold=5, wait=wait)
    client.key_tap(KEY_RETURN, hold=5, wait=wait + 10)


def press_key(client: KyuhachiClient, code: int, wait: int = 20) -> None:
    client.key_tap(code, hold=5, wait=wait)


def train_troops(client: KyuhachiClient, officer_slot: int = 4) -> None:
    """2.軍事 -> 6.訓練 -> 武将番号 -> Y."""
    type_number(client, 2)
    type_number(client, 6)
    type_number(client, officer_slot, wait=30)
    press_key(client, KEY_Y, wait=60)


def hire_soldiers(client: KyuhachiClient, officer_slot: int = 5, amount: int = 20) -> None:
    """2.軍事 -> 5.兵雇用 -> 武将番号 -> 雇う兵数 -> Y."""
    type_number(client, 2)
    type_number(client, 5)
    type_number(client, officer_slot, wait=30)
    type_number(client, amount, wait=30)
    press_key(client, KEY_Y, wait=60)


def sell_rice(client: KyuhachiClient, officer_slot: int = 2, amount: int = 50) -> None:
    """3.取引 -> 1.米売 -> 武将番号 -> 数量 -> Y."""
    type_number(client, 3, wait=45)
    press_key(client, KEY_SPACE, wait=25)
    type_number(client, 1, wait=35)
    type_number(client, officer_slot, wait=35)
    type_number(client, amount, wait=35)
    press_key(client, KEY_Y, wait=60)


def buy_rice(client: KyuhachiClient, officer_slot: int = 2, amount: int = 50) -> None:
    """3.取引 -> 2.米買 -> 武将番号 -> 数量 -> Y."""
    type_number(client, 3, wait=45)
    press_key(client, KEY_SPACE, wait=25)
    type_number(client, 2, wait=35)
    type_number(client, officer_slot, wait=35)
    type_number(client, amount, wait=35)
    press_key(client, KEY_Y, wait=60)


def rest_month(client: KyuhachiClient, wait_after_confirm: int = 240) -> None:
    """0.休養 -> Return -> Y -> wait for CPU turns."""
    type_number(client, 0)
    press_key(client, KEY_Y, wait=wait_after_confirm)


MAX_ATTACK_OFFICERS = 3
MAX_TROOPS_PER_OFFICER = 100
MAX_DEPLOY_TROOPS = MAX_ATTACK_OFFICERS * MAX_TROOPS_PER_OFFICER
HIRE_SOLDIER_CAP = 160


def launch_attack(
    client: KyuhachiClient,
    target_province_no: int,
    officer_slot: int = 1,
    troops: int = 80,
    unit_type: int = 1,
    food: int = 80,
    keeper_slot: int | None = 4,
    officer_slots: list[int] | None = None,
) -> None:
    """2.軍事 -> 3.合戦 -> 対象国 -> 出陣武将(複数可) -> (総大将) -> 各兵数/部隊 -> Y -> 兵糧 -> Y -> (城主)."""
    if officer_slots is not None:
        slots = list(officer_slots)
    elif troops > MAX_TROOPS_PER_OFFICER:
        # 1 officer can lead at most 100 troops; split across multiple officers.
        needed = min(MAX_ATTACK_OFFICERS, (troops + MAX_TROOPS_PER_OFFICER - 1) // MAX_TROOPS_PER_OFFICER)
        # Prefer low officer slot numbers so provinces with fewer than 7 officers don't drop out-of-range picks.
        candidates = [officer_slot, 1, 2, 3, 4, 5, 6, 7, 8]
        slots = []
        for s in candidates:
            if s not in slots and s != keeper_slot:
                slots.append(s)
            if len(slots) == needed:
                break
    else:
        slots = [officer_slot]

    if not slots:
        raise ValueError("officer_slots must not be empty")
    if len(set(slots)) != len(slots):
        raise ValueError(f"officer_slots must not contain duplicates: {slots}")
    if troops < len(slots) or troops > len(slots) * MAX_TROOPS_PER_OFFICER:
        raise ValueError(
            f"troops={troops} cannot be split across {len(slots)} officers "
            f"(allowed range: {len(slots)}..{len(slots) * MAX_TROOPS_PER_OFFICER})"
        )

    type_number(client, 2)
    type_number(client, 3)
    type_number(client, target_province_no)
    for s in slots:
        type_number(client, s, wait=25)
    press_key(client, KEY_RETURN, wait=30)
    if len(slots) > 1:
        type_number(client, 1, wait=25)  # 1st selected officer as commander

    remaining = troops
    for idx, _s in enumerate(slots):
        left_slots = len(slots) - idx
        if left_slots == 1:
            alloc = remaining
        else:
            alloc = min(MAX_TROOPS_PER_OFFICER, max(1, remaining - (left_slots - 1)))
        remaining -= alloc
        type_number(client, alloc, wait=22)
        type_number(client, unit_type, wait=22)

    press_key(client, KEY_Y, wait=30)
    type_number(client, food, wait=30)
    press_key(client, KEY_Y, wait=120)
    if keeper_slot is not None:
        type_number(client, keeper_slot, wait=25)
        press_key(client, KEY_N, wait=240)
    press_key(client, KEY_Y, wait=180)


def choose_hex_dir(mx: int, my: int, tx: int, ty: int) -> int:
    """Pick a PC-98 hex direction digit (7,8,9,1,2,3) toward (tx, ty)."""
    dx = tx - mx
    dy = ty - my
    if dx > 0:
        return 3 if (dy > 0 or my <= 1) else 9
    if dx < 0:
        return 1 if (dy > 0 or my <= 1) else 7
    if dy < 0:
        return 8
    return 2


def _is_battle_screen(screen: str) -> bool:
    return screen.startswith("battle_") or screen in ("siege_cmd", "siege_deploy_yn")


def battle_coords(client: KyuhachiClient) -> tuple[tuple[int, int], tuple[int, int]]:
    raw = client.read_mem(ADDR_DEF_CAMP, 6)
    if len(raw) < 6:
        raise RuntimeError(f"short battle coord read: expected 6 bytes, got {len(raw)}")
    def_camp = (raw[0], raw[1])
    active = (raw[4], raw[5])
    return def_camp, active


def play_battle(
    client: KyuhachiClient,
    clan_id: int,
    max_ticks: int = 300,
    max_seconds: float | None = 30.0,
    max_stuck: int = 8,
) -> bool:
    """Screen-aware tactical loop with stuck and wall-clock circuit breakers."""
    before_count = sum(1 for p in read_game_state(client)["provinces"] if p["clan_id"] == clan_id)
    charge_dirs = [2, 1, 3, 9, 8, 7]
    dir_idx = 0
    attack_failed = False
    force_attack = False
    attack_tries = 0
    recent_coords: list[tuple[int, int]] = []
    stuck_moves = 0
    total_stuck = 0
    started = time.monotonic()
    for _tick in range(max_ticks):
        if max_seconds is not None and time.monotonic() - started >= max_seconds:
            print(json.dumps({"event": "battle_abort", "reason": "timeout", "max_seconds": max_seconds}), flush=True)
            break
        screen = detect_screen(client)
        state = read_game_state(client)
        now_count = sum(1 for p in state["provinces"] if p["clan_id"] == clan_id)

        if screen == "post_win_prisoner":
            press_key(client, KEY_DIGITS[3], wait=20)
            press_key(client, KEY_RETURN, wait=20)
            press_key(client, KEY_SPACE, wait=25)
            continue

        if screen == "strategy_message":
            press_key(client, KEY_SPACE, wait=25)
            continue

        if screen == "strategy_menu":
            return now_count > before_count

        if screen in ("battle_ambush_yn", "battle_attack_yn", "siege_deploy_yn"):
            press_key(client, KEY_Y, wait=40)
            attack_failed = False
            continue

        if screen == "battle_delegate_yn":
            press_key(client, KEY_Y, wait=40)
            continue

        if screen == "battle_undelegate_yn":
            press_key(client, KEY_N, wait=25)
            continue

        if screen == "battle_info":
            press_key(client, KEY_RETURN, wait=25)
            continue

        if screen == "siege_cmd":
            # In castle defense, delegate (7) if allowed; wait (3) if disabled.
            press_key(client, KEY_DIGITS[7], wait=15)
            press_key(client, KEY_DIGITS[3], wait=25)
            client.wait_frames(90)
            continue

        if screen == "battle_move":
            (tx, ty), (mx, my) = battle_coords(client)
            if (mx, my) in recent_coords:
                stuck_moves += 1
                total_stuck += 1
            else:
                stuck_moves = 0
            if total_stuck >= max_stuck:
                print(json.dumps({"event": "battle_abort", "reason": "stuck", "coords": [mx, my], "total_stuck": total_stuck}), flush=True)
                break
            recent_coords.append((mx, my))
            if len(recent_coords) > 6:
                recent_coords.pop(0)
            d = choose_hex_dir(mx, my, tx, ty)
            up_diag, down_diag = (7, 1) if d in (7, 1) else (9, 3)
            other_down = 3 if down_diag == 1 else 1
            other_up = 9 if up_diag == 7 else 7
            if my <= 1:
                alt = down_diag
            elif ty < my:
                alt = up_diag
            elif ty > my:
                alt = down_diag
            else:
                alt = up_diag if d == down_diag else down_diag
            if stuck_moves == 0:
                seq = (d, alt, d)
            elif my <= 1:
                if stuck_moves == 1:
                    seq = (2, 2, down_diag)
                elif stuck_moves == 2:
                    seq = (other_down, 2, 2)
                elif stuck_moves == 3:
                    seq = (other_down, other_down, 2)
                elif stuck_moves == 4:
                    seq = (down_diag, 2, down_diag)
                else:
                    stuck_moves = 0
                    recent_coords.clear()
                    press_key(client, KEY_RETURN, wait=25)
                    force_attack = True
                    continue
            elif stuck_moves == 1:
                seq = (2, 2, down_diag)
            elif stuck_moves == 2:
                seq = (other_down, 2, 2)
            elif stuck_moves == 3:
                seq = (8, 8, up_diag)
            elif stuck_moves == 4:
                seq = (other_up, 8, 8)
            else:
                # Exhausted detours: cancel move and try attacking adjacent enemy.
                stuck_moves = 0
                recent_coords.clear()
                press_key(client, KEY_RETURN, wait=25)
                force_attack = True
                continue
            for step_d in seq:
                press_key(client, KEY_DIGITS[step_d], wait=12)
            press_key(client, KEY_DIGITS[0], wait=30)
            attack_failed = False
            continue

        if screen == "battle_select_target":
            if dir_idx >= 6:
                dir_idx = 0
                press_key(client, KEY_RETURN, wait=25)  # cancel target select
                attack_failed = True
                continue
            d = charge_dirs[dir_idx]
            dir_idx += 1
            press_key(client, KEY_DIGITS[d], wait=12)
            press_key(client, KEY_DIGITS[0], wait=25)
            continue

        if screen == "battle_attack":
            if attack_tries == 0:
                attack_tries = 1
                press_key(client, KEY_DIGITS[2], wait=15)   # 2.突撃
            elif attack_tries == 1:
                attack_tries = 2
                press_key(client, KEY_DIGITS[5], wait=15)   # 5.門壊 (for castle gates)
            else:
                attack_tries = 0
                press_key(client, KEY_RETURN, wait=25)      # no target; exit to move
                attack_failed = True
            continue

        if screen == "battle_cmd":
            attack_tries = 0
            # Try delegating sub-units (no Return); commanders stay on battle_cmd.
            press_key(client, KEY_DIGITS[7], wait=20)
            nxt = detect_screen(client)
            if nxt == "battle_delegate_yn":
                press_key(client, KEY_Y, wait=40)
                continue
            if nxt == "battle_undelegate_yn":
                # Keep sub-unit delegated, then wait (3) to advance its turn.
                press_key(client, KEY_N, wait=20)
                if detect_screen(client) == "battle_cmd":
                    press_key(client, KEY_DIGITS[3], wait=30)
                continue
            if nxt != "battle_cmd":
                continue
            (tx, ty), (mx, my) = battle_coords(client)
            if not force_attack and (attack_failed or abs(tx - mx) + abs(ty - my) > 3):
                attack_failed = False
                dir_idx = 0
                press_key(client, KEY_DIGITS[1], wait=20)  # 1.移動
            else:
                force_attack = False
                attack_failed = True
                dir_idx = 0
                press_key(client, KEY_DIGITS[2], wait=20)  # 2.攻撃
            continue

        # battle_busy / unknown: just wait, never send blind keys.
        client.wait_frames(45)
        press_key(client, KEY_SPACE, wait=15)

    return sum(1 for p in read_game_state(client)["provinces"] if p["clan_id"] == clan_id) > before_count


def choose_action(state: dict[str, Any], prov_index: int, clan_id: int) -> tuple[str, dict[str, Any]]:
    provs = state["provinces"]
    p = provs[prov_index]
    ap = p["action_points"]

    if ap < 20:
        return "rest", {}

    # Look for a weak neighboring enemy province, keeping a small garrison behind.
    enemies = [provs[n] for n in p["neighbors"] if provs[n]["clan_id"] != clan_id]
    enemies.sort(key=lambda e: e["soldiers"])
    if enemies and p["soldiers"] >= 80 and p["training"] >= 50:
        target = enemies[0]
        garrison = min(25, p["soldiers"] // 4) if len(enemies) > 1 else 0
        attack_force = min(p["soldiers"] - garrison, MAX_DEPLOY_TROOPS)
        if attack_force >= target["soldiers"] and attack_force >= 50:
            if p["food"] >= p["soldiers"]:
                if ap < 50:
                    return "rest", {}
                return "attack", {
                    "target_index": target["index"],
                    "target_no": target["index"] + 1,
                    "target_name": target["name"],
                    "troops": attack_force,
                    "garrison": garrison,
                }
            price_x10 = max(1, round(state["rice_price"] * 10))
            affordable_rice = (p["gold"] * 10) // price_x10
            if affordable_rice >= 20:
                need = min(p["soldiers"] * 2 - p["food"], 120)
                return "buy_rice", {"officer_slot": 2, "amount": min(need, affordable_rice)}

    if p["gold"] < 60 and state["rice_price"] >= 1.2 and p["food"] >= p["soldiers"] * 2 + 40:
        sell_amount = min(80, p["food"] - p["soldiers"] * 2)
        return "sell_rice", {"officer_slot": 2, "amount": sell_amount}

    if p["training"] < 70:
        return "train", {"officer_slot": 4}

    affordable = int(p["gold"] // max(0.1, state["soldier_price"]))
    if affordable >= 5 and p["soldiers"] < HIRE_SOLDIER_CAP:
        return "hire", {"officer_slot": 5, "amount": min(15, affordable, HIRE_SOLDIER_CAP - p["soldiers"])}

    return "rest", {}


def log_record(log_path: Path, record: dict[str, Any]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_autonomous(
    client: KyuhachiClient,
    steps: int = 8,
    prov_index: int | None = None,
    clan_id: int = ODA_CLAN_ID,
    log_path: Path = DEFAULT_LOG,
) -> None:
    client.set_turbo(True)
    used_slots: set[int] = set()
    last_ym: tuple[int, int] | None = None
    officer_order = [2, 3, 4, 5, 6, 7, 1]
    try:
        for step in range(steps):
            screen = detect_screen(client)
            if _is_battle_screen(screen):
                won = play_battle(client, clan_id=clan_id, max_ticks=400)
                print(json.dumps({"step": step, "event": "battle_resumed", "won": won}), flush=True)
                log_record(log_path, {"step": step, "event": "battle_resumed", "won": won})
                after_screen = detect_screen(client)
                if not won and _is_battle_screen(after_screen):
                    print(json.dumps({"step": step, "event": "battle_halted", "screen": after_screen}), flush=True)
                    log_record(log_path, {"step": step, "event": "battle_halted", "screen": after_screen})
                    break
                continue
            if screen == "strategy_defend_yn":
                print(json.dumps({"step": step, "event": "defend_siege", "choice": "Y"}), flush=True)
                log_record(log_path, {"step": step, "event": "defend_siege", "choice": "Y"})
                press_key(client, KEY_Y, wait=40)
                won = play_battle(client, clan_id=clan_id, max_ticks=120)
                after_screen = detect_screen(client)
                if not won and _is_battle_screen(after_screen):
                    print(json.dumps({"step": step, "event": "battle_halted", "screen": after_screen}), flush=True)
                    log_record(log_path, {"step": step, "event": "battle_halted", "screen": after_screen})
                    break
                continue
            if screen == "post_win_prisoner":
                press_key(client, KEY_DIGITS[3], wait=20)
                press_key(client, KEY_RETURN, wait=20)
                press_key(client, KEY_SPACE, wait=25)
                continue
            if screen == "strategy_message":
                press_key(client, KEY_SPACE, wait=25)
                if detect_screen(client) == "strategy_message":
                    press_key(client, KEY_Y, wait=25)
                continue

            if screen != "strategy_menu":
                client.wait_frames(30)
                continue

            state = read_game_state(client)
            ym = (state["year"], state["month"])
            active_idx = prov_index if prov_index is not None else state["active_province"]
            if active_idx >= len(state["provinces"]) or state["provinces"][active_idx]["clan_id"] != clan_id:
                nobunaga_idx = state["nobunaga_province"]
                if nobunaga_idx < len(state["provinces"]) and state["provinces"][nobunaga_idx]["clan_id"] == clan_id:
                    active_idx = nobunaga_idx
                else:
                    client.wait_frames(30)
                    continue
            turn_key = (ym[0], ym[1], active_idx)
            if turn_key != last_ym:
                used_slots.clear()
                last_ym = turn_key
            p = state["provinces"][active_idx]
            action, params = choose_action(state, active_idx, clan_id)
            if action in ("train", "hire", "sell_rice", "buy_rice"):
                # Try officer rotation; fall back to slot 1 (daimyo) if needed.
                slot = next((s for s in officer_order if s not in used_slots), None)
                if slot is None:
                    action, params = "rest", {}
                else:
                    params["officer_slot"] = slot
                    used_slots.add(slot)
            oda_provs = [f"{x['index']+1}.{x['name']}" for x in state["provinces"] if x["clan_id"] == clan_id]

            record: dict[str, Any] = {
                "step": step,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "year": state["year"],
                "month": state["month"],
                "province": f"{p['index']+1}.{p['name']}",
                "ap": p["action_points"],
                "gold": p["gold"],
                "food": p["food"],
                "soldiers": p["soldiers"],
                "training": p["training"],
                "oda_count": len(oda_provs),
                "oda_provinces": oda_provs,
                "action": action,
                "params": params,
            }
            print(json.dumps(record, ensure_ascii=False), flush=True)
            log_record(log_path, record)

            if action == "train":
                train_troops(client, officer_slot=params["officer_slot"])
            elif action == "hire":
                hire_soldiers(client, officer_slot=params["officer_slot"], amount=params["amount"])
            elif action == "sell_rice":
                sell_rice(client, officer_slot=params["officer_slot"], amount=params["amount"])
            elif action == "buy_rice":
                buy_rice(client, officer_slot=params["officer_slot"], amount=params["amount"])
            elif action == "attack":
                launch_attack(
                    client,
                    target_province_no=params["target_no"],
                    officer_slot=1,
                    troops=params["troops"],
                    unit_type=1,
                    food=min(p["food"], int(params["troops"] * 1.5)),
                    keeper_slot=4,
                )
                won = play_battle(client, clan_id=clan_id)
                log_record(log_path, {"step": step, "event": "battle_done", "won": won, "target": params["target_name"]})
                print(json.dumps({"step": step, "event": "battle_done", "won": won, "target": params["target_name"]}, ensure_ascii=False), flush=True)
                after_screen = detect_screen(client)
                if not won and _is_battle_screen(after_screen):
                    print(json.dumps({"step": step, "event": "battle_halted", "screen": after_screen}), flush=True)
                    log_record(log_path, {"step": step, "event": "battle_halted", "screen": after_screen})
                    break
            else:
                rest_month(client, wait_after_confirm=240)
            if action in ("train", "hire", "sell_rice", "buy_rice") and detect_screen(client) != "strategy_menu":
                press_key(client, KEY_RETURN, wait=15)
                press_key(client, KEY_RETURN, wait=15)
            client.wait_frames(30)
    finally:
        client.set_turbo(False)


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: uv run scripts/fuumon_ai.py [status|demo_train|run]", file=sys.stderr)
        sys.exit(1)

    cmd = sys.argv[1]
    with KyuhachiClient() as client:
        if cmd == "status":
            s = read_game_state(client)
            print(json.dumps({"year": s["year"], "month": s["month"], "owari": s["provinces"][23]}, indent=2, ensure_ascii=False))
        elif cmd == "demo_train":
            state_arg = sys.argv[2] if len(sys.argv) >= 3 else os.environ.get("FUUMON_BASE_STATE")
            if state_arg:
                res = client.load_state(Path(state_arg))
                if not res.get("ok"):
                    raise RuntimeError(f"load_state failed: {res}")
            client.set_turbo(True)
            try:
                before = read_game_state(client)["provinces"][23]
                train_troops(client, officer_slot=4)
                client.wait_frames(60)
                after = read_game_state(client)["provinces"][23]
            finally:
                client.set_turbo(False)
            print("BEFORE:", json.dumps({"ap": before["action_points"], "training": before["training"], "troop_loyalty": before["troop_loyalty"]}, ensure_ascii=False))
            print("AFTER: ", json.dumps({"ap": after["action_points"], "training": after["training"], "troop_loyalty": after["troop_loyalty"]}, ensure_ascii=False))
        elif cmd == "run":
            steps = int(sys.argv[2]) if len(sys.argv) >= 3 else 6
            state_arg = sys.argv[3] if len(sys.argv) >= 4 else os.environ.get("FUUMON_BASE_STATE")
            if state_arg:
                res = client.load_state(Path(state_arg))
                if not res.get("ok"):
                    raise RuntimeError(f"load_state failed: {res}")
            run_autonomous(client, steps=steps)
        else:
            print(f"unknown action: {cmd}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
