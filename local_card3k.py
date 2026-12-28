"""
local_card3k.py - Call card3k (Triple Triad) onchain functions via local 8545 RPC.

Usage:
  1) Start node: python play.py
  2) Run demo:   python local_card3k.py
  3) Or import and call individual functions.

RPC notes:
- Uses eth_sendTransaction (local unlocked-style path in this playground).
- Transaction data is JSON: {"p":"zen","f":"<func>","a":[...]}
- Each tx advances a block (playground rpc.py behavior).
"""

import json
import time
import hashlib

import requests
import web3

RPC_URL = "http://127.0.0.1:8545"
ZEN_ADDR = "0x00000000000000000000000000000000007a656e"  # 'zen'


def _accounts():
    # same deterministic test accounts as func.py/setting.py
    accs = []
    for i in range(10):
        pk = hashlib.sha256(("brownie%s" % i).encode("utf8")).digest()
        accs.append(web3.Account.from_key(pk).address.lower())
    return accs


ACCOUNTS = _accounts()
ADMIN = ACCOUNTS[0]
ALICE = ACCOUNTS[1]
BOB = ACCOUNTS[2]
CHARLIE = ACCOUNTS[3]


def rpc_call(method, params=None, timeout=20):
    payload = {
        "jsonrpc": "2.0",
        "id": int(time.time() * 1000) % 1000000,
        "method": method,
        "params": params or [],
    }
    r = requests.post(RPC_URL, json=payload, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    if "error" in data and data["error"]:
        raise RuntimeError(f"RPC error: {data['error']}")
    return data.get("result")


def send_call(func_name, args, sender=ADMIN, value=0, gas=210000):
    """Send a playground function call through eth_sendTransaction."""
    calldata = {"p": "zen", "f": func_name, "a": args}
    data_hex = "0x" + json.dumps(calldata, separators=(",", ":")).encode("utf-8").hex()
    tx = {
        "from": sender,
        "to": ZEN_ADDR,
        "value": hex(int(value)),
        "gas": hex(int(gas)),
        "data": data_hex,
    }
    tx_hash = rpc_call("eth_sendTransaction", [tx], timeout=120)
    receipt = rpc_call("eth_getTransactionReceipt", [tx_hash])
    return {"tx_hash": tx_hash, "receipt": receipt, "calldata": calldata}


def get_state(asset, var, key=None):
    """Read latest state via /api/get_latest_state."""
    if key is None:
        prefix = f"{asset}-{var}"
    else:
        prefix = f"{asset}-{var}:{key}"
    r = requests.get(f"{RPC_URL}/api/get_latest_state", params={"prefix": prefix}, timeout=20)
    r.raise_for_status()
    return r.json()


def get_events(tx_hash):
    r = requests.get(f"{RPC_URL}/api/events", params={"txhash": tx_hash.replace("0x", "")}, timeout=20)
    r.raise_for_status()
    return r.json()


# ---------------- card3k wrappers ----------------

def card3k_init(sender=ADMIN, manager=None):
    args = [] if manager is None else [manager]
    return send_call("card3k_init", args, sender=sender)


def card3k_update(new_manager, sender=ADMIN):
    return send_call("card3k_update", [new_manager], sender=sender)


def card3k_set_character(name, level, up, right, down, left, exp_to_next, mintable, sender=ADMIN):
    return send_call(
        "card3k_set_character",
        [name, int(level), int(up), int(right), int(down), int(left), int(exp_to_next), bool(mintable)],
        sender=sender,
    )


def card3k_mint(name_level_pairs, sender=ALICE):
    """1..5 cards as [['Soldier',1], ...]. Whitelist level-1 characters only."""
    return send_call("card3k_mint", name_level_pairs, sender=sender)


def card3k_team(card_ids, sender=ALICE):
    """Pick up to 5 owned unlocked cards as team; remaining owned cards go to others."""
    return send_call("card3k_team", [list(card_ids)], sender=sender)


def card3k_pvp_new(card_ids, opponent=None, sender=ALICE):
    args = [list(card_ids)]
    if opponent is not None:
        args.append(opponent)
    return send_call("card3k_pvp_new", args, sender=sender)


def card3k_pvp_join(game_id, card_ids, sender=BOB):
    return send_call("card3k_pvp_join", [str(game_id), list(card_ids)], sender=sender)


def card3k_pvp_close(game_id, sender=ALICE):
    return send_call("card3k_pvp_close", [str(game_id)], sender=sender)


def card3k_pvp_move(game_id, card_id, cell, sender=ALICE):
    return send_call("card3k_pvp_move", [str(game_id), str(card_id), int(cell)], sender=sender)


def card3k_set_pow_difficulty(level, difficulty, sender=ADMIN):
    """level 0 = global default; otherwise sets leading-zero hex difficulty for that level (0..4)."""
    return send_call("card3k_set_pow_difficulty", [int(level), int(difficulty)], sender=sender)


def card3k_exp_upgrade(card_id, sender=ALICE):
    return send_call("card3k_exp_upgrade", [str(card_id)], sender=sender)


def card3k_set_place(name, x, y, neighbors=None, sender=ADMIN):
    """neighbors: dict or list of [direction, place_name], e.g. [['east','chengdu']]."""
    if neighbors is None:
        neighbors = []
    return send_call("card3k_set_place", [name, int(x), int(y), neighbors], sender=sender)


def card3k_location_init(place_name, sender=ALICE):
    return send_call("card3k_location_init", [place_name], sender=sender)


def card3k_location_move(to_place, sender=ALICE):
    return send_call("card3k_location_move", [to_place], sender=sender)


def card3k_set_boss(name, card_ids, x, y, sender=ADMIN):
    """card_ids are manager-owned real cards; the first is the next drop."""
    return send_call("card3k_set_boss", [name, list(card_ids), int(x), int(y)], sender=sender)


def card3k_pve_new(card_ids, boss_id, sender=ALICE):
    return send_call("card3k_pve_new", [list(card_ids), str(boss_id)], sender=sender)


def card3k_pve_move(game_id, card_id, cell, sender=ALICE):
    return send_call("card3k_pve_move", [str(game_id), str(card_id), int(cell)], sender=sender)


def tx_events(res):
    """Return the flattened event tuples for a tx via the /api/events endpoint."""
    try:
        outer = get_events(res["tx_hash"]).get("events", [])
        # /api/events?txhash=... returns [[tx_hash, [[func, event, *args], ...]]]
        if outer and len(outer[0]) >= 2:
            return outer[0][1]
    except Exception as e:
        print("events error:", e)
    return []


def event_args(res, event_name):
    for ev in tx_events(res):
        if len(ev) >= 2 and ev[1] == event_name:
            return ev[2:]
    return None


def _print_step(name, res):
    print(f"\n== {name} ==")
    print("tx:", res["tx_hash"])
    receipt = res.get("receipt") or {}
    print("block:", receipt.get("blockNumber"))
    print("events:", json.dumps(tx_events(res), ensure_ascii=False))


def active_pvp(addr):
    """Global state card3k-pvp_active:<addr>: current PVP game id or None."""
    return get_state("card3k", "pvp_active", addr).get("result")


def pvp_invite(addr):
    """Global state card3k-pvp_invite:<addr>: pending invite game id or None."""
    return get_state("card3k", "pvp_invite", addr).get("result")


def player_state(addr):
    """Read card3k-player:<addr> => {'team': [...], 'others': [...]}."""
    return get_state("card3k", "player", addr).get("result") or {"team": [], "others": []}


def free_cards(owner, count=5):
    """Pick `count` card ids from owner's team first, then others."""
    ps = player_state(owner)
    ids = list(ps.get("team") or []) + list(ps.get("others") or [])
    return [str(cid) for cid in ids[:count]]


def demo():
    print("RPC:", RPC_URL)
    print("ADMIN:", ADMIN)
    print("ALICE:", ALICE)
    print("BOB  :", BOB)

    # 1) init
    try:
        _print_step("card3k_init", card3k_init(sender=ADMIN))
    except Exception as e:
        print("init skipped/failed (maybe already initialized):", e)

    # clean up any leftover games from earlier demo runs so cards are unlocked
    game_count = int(get_state("card3k", "game_count").get("result") or 1)
    for gid in range(1, game_count):
        try:
            card3k_pvp_close(str(gid), sender=ALICE)
        except Exception:
            pass

    # 2) set whitelist characters (level 1, mintable)
    chars = [
        ("bingshi", 1, 5, 5, 5, 5, 2, True),
        ("daozei",   1, 3, 6, 6, 3, 10, True),
        ("gongshou",  1, 2, 7, 3, 6, 10, True),
        ("shuijun",    1, 7, 2, 6, 3, 10, True),
        ("nushou",  1, 6, 6, 2, 4, 10, True),
        ("qibing",  1, 4, 4, 7, 5, 10, True),
        # next levels for PoW upgrade demo (L1->L2 needs 2 exp, L2->L3 needs 4 exp)
        ("bingshi", 2, 7, 6, 6, 6, 4, False),
        ("bingshi", 3, 9, 8, 8, 8, 10, False),
    ]
    for c in chars:
        _print_step(f"card3k_set_character {c[0]} L{c[1]}", card3k_set_character(*c, sender=ADMIN))
    for lv in (1, 2, 3):
        _print_step(f"card3k_set_pow_difficulty L{lv}", card3k_set_pow_difficulty(lv, lv, sender=ADMIN))

    # 3) mint free (name + level, whitelist level 1 only)
    mint_alice = card3k_mint([["bingshi", 1], ["daozei", 1], ["gongshou", 1], ["nushou", 1], ["qibing", 1]], sender=ALICE)
    _print_step("card3k_mint alice", mint_alice)
    mint_bob = card3k_mint([["bingshi", 1], ["daozei", 1], ["gongshou", 1], ["nushou", 1], ["qibing", 1]], sender=BOB)
    _print_step("card3k_mint bob", mint_bob)
    mint_charlie = card3k_mint([["bingshi", 1], ["daozei", 1], ["gongshou", 1], ["nushou", 1], ["qibing", 1]], sender=CHARLIE)
    _print_step("card3k_mint charlie", mint_charlie)
    _print_step("card3k_mint charlie (single card)", card3k_mint([["bingshi", 1]], sender=CHARLIE))

    # mint 5 more for Alice so 'others' is exercised, then adjust her team
    mint_alice_extra = card3k_mint([["bingshi", 1], ["daozei", 1], ["gongshou", 1], ["shuijun", 1], ["qibing", 1]], sender=ALICE)
    _print_step("card3k_mint alice (extra 5)", mint_alice_extra)
    ps = player_state(ALICE)
    swapped = list(ps["team"])
    if ps["others"]:
        swapped[0] = ps["others"][0]
    _print_step("card3k_team alice", card3k_team(swapped, sender=ALICE))

    # read player states (team + others) and pick unlocked cards
    print("\nAlice player state:", get_state("card3k", "player", ALICE))
    print("Bob player state:", get_state("card3k", "player", BOB))
    alice_cards = free_cards(ALICE, 5)
    bob_cards = free_cards(BOB, 5)
    charlie_cards = free_cards(CHARLIE, 5)
    assert len(alice_cards) == 5 and len(bob_cards) == 5 and len(charlie_cards) == 5, 'not enough unlocked cards'
    print("\nAlice cards:", alice_cards)
    print("Bob cards:", bob_cards)
    print("Charlie cards:", charlie_cards)

    # 4) location: admin sets places, player inits and moves to adjacent place
    _print_step("card3k_set_place wujun", card3k_set_place("wujun", 1000, -1000, [["westnorth", "chengdu"], ["west", "jianye"]], sender=ADMIN))
    _print_step("card3k_set_place chengdu", card3k_set_place("chengdu", -500, -300, [["east", "jianye"]], sender=ADMIN))
    _print_step("card3k_set_place jianye", card3k_set_place("jianye", 900, -1050, [["east", "wujun"]], sender=ADMIN))
    _print_step("card3k_location_init alice", card3k_location_init("wujun", sender=ALICE))
    print("Alice location (init):", get_state("card3k", "loc", ALICE))
    _print_step("card3k_location_move alice", card3k_location_move("chengdu", sender=ALICE))
    print("Alice location (moving):", get_state("card3k", "loc", ALICE))

    # 5) PVP new / join / move / close (one active PVP per user)
    pvp_new = card3k_pvp_new(alice_cards, opponent=BOB, sender=ALICE)
    _print_step("card3k_pvp_new", pvp_new)
    # find game id from events
    game_id_args = event_args(pvp_new, "Card3kPvpNew")
    game_id = game_id_args[0] if game_id_args else None
    print("pvp game_id:", game_id)
    print("card3k-pvp_active (ALICE, BOB):", active_pvp(ALICE), active_pvp(BOB))
    print("card3k-pvp_invite (ALICE, BOB):", pvp_invite(ALICE), pvp_invite(BOB))
    dup = card3k_pvp_new(alice_cards, sender=ALICE)
    print("second PVP failed event:", json.dumps(tx_events(dup), ensure_ascii=False))
    dup_invite = card3k_pvp_new(charlie_cards, opponent=BOB, sender=CHARLIE)
    print("already-invited failed event:", json.dumps(tx_events(dup_invite), ensure_ascii=False))
    print("game_count (should still be 2):", get_state("card3k", "game_count").get("result"))

    _print_step("card3k_pvp_join", card3k_pvp_join(game_id, bob_cards, sender=BOB))
    print("card3k-pvp_active after join (ALICE, BOB):", active_pvp(ALICE), active_pvp(BOB))
    print("card3k-pvp_invite after join (ALICE, BOB):", pvp_invite(ALICE), pvp_invite(BOB))
    dup_bob = card3k_pvp_new(bob_cards, sender=BOB)
    print("BOB second PVP failed event:", json.dumps(tx_events(dup_bob), ensure_ascii=False))
    _print_step("card3k_pvp_move #1", card3k_pvp_move(game_id, alice_cards[0], 0, sender=ALICE))
    _print_step("card3k_pvp_move #2", card3k_pvp_move(game_id, bob_cards[0], 1, sender=BOB))
    # active close => no exp for both sides
    _print_step("card3k_pvp_close (active, no exp)", card3k_pvp_close(game_id, sender=BOB))
    print("card3k-pvp_active after close (ALICE, BOB):", active_pvp(ALICE), active_pvp(BOB))

    c0 = get_state("card3k", "card", alice_cards[0])
    print("Alice first card after close (exp should be unchanged):", c0)

    # 6) PVP full game to gain exp, then upgrade
    pvp2 = card3k_pvp_new(alice_cards, opponent=None, sender=ALICE)
    _print_step("card3k_pvp_new (open)", pvp2)
    game2_args = event_args(pvp2, "Card3kPvpNew")
    game2 = game2_args[0] if game2_args else None
    _print_step("card3k_pvp_join (open)", card3k_pvp_join(game2, bob_cards, sender=BOB))

    moves = [
        (ALICE, alice_cards[0], 0),
        (BOB,   bob_cards[0],   1),
        (ALICE, alice_cards[1], 2),
        (BOB,   bob_cards[1],   3),
        (ALICE, alice_cards[2], 4),
        (BOB,   bob_cards[2],   5),
        (ALICE, alice_cards[3], 6),
        (BOB,   bob_cards[3],   7),
        (ALICE, alice_cards[4], 8),
    ]
    for i, (who, cid, cell) in enumerate(moves, 1):
        _print_step(f"card3k_pvp_move game2 #{i}", card3k_pvp_move(game2, cid, cell, sender=who))

    # 6b) PoW upgrade: each run burns 1 card-bound exp; L1->L2 needs 2 runs
    if active_pvp(ALICE) is not None:
        _print_step("card3k_pvp_close game2 (free cards for PoW)", card3k_pvp_close(game2, sender=ALICE))
    card0 = get_state("card3k", "card", alice_cards[0]).get("result") or {}
    print("Alice card0 before PoW:", card0)
    for run in range(1, int(card0.get("exp", 0)) + 1):
        tx = card3k_exp_upgrade(alice_cards[0], sender=ALICE)
        _print_step(f"card3k_exp_upgrade run {run}", tx)
        print("  Card3kExpUpgrade event:", json.dumps(tx_events(tx), ensure_ascii=False))
        print("  Alice card0 after run:", get_state("card3k", "card", alice_cards[0]))

    # print("card3k-pvp_active after pvp2 settles (ALICE, BOB):", active_pvp(ALICE), active_pvp(BOB))
    # print("Alice card after pvp2:", get_state("card3k", "card", alice_cards[0]))
    # # upgrade (may fail if not enough exp; depends on result)
    # try:
    #     _print_step("card3k_exp_upgrade alice card0", card3k_exp_upgrade(alice_cards[0], sender=ALICE))
    # except Exception as e:
    #     print("upgrade failed (likely not enough exp / no next level):", e)

    # # 7) Boss + PVE. Bosses are backed by manager-owned real cards; a win
    # # transfers the first card to the player.
    # boss_mint = card3k_mint([["bingshi", 1], ["daozei", 1], ["gongshou", 1], ["nushou", 1], ["qibing", 1]], sender=ADMIN)
    # _print_step("mint boss cards", boss_mint)
    # boss_cards = free_cards(ADMIN, 5)
    # boss = card3k_set_boss("Dragon", boss_cards, 10, 20, sender=ADMIN)
    # _print_step("card3k_set_boss", boss)
    # boss_args = event_args(boss, "Card3kBossSet")
    # boss_id = boss_args[0] if boss_args else None
    # print("boss_id:", boss_id)

    # # move alice to boss location; location is time-based (depart_ts set by tx timestamp).
    # # For demo, set target to same location with speed 1; then wait and/or just call pve_new after
    # # enough real time has passed. We'll set location to (10,20) and sleep briefly if needed.
    # _print_step("card3k_location_move to boss", card3k_location_move(10, 20, 100, sender=ALICE))
    # time.sleep(1)
    # try:
    #     pve = card3k_pve_new(alice_cards, boss_id, sender=ALICE)
    #     _print_step("card3k_pve_new", pve)
    #     pve_args = event_args(pve, "Card3kPveNew")
    #     pve_game = pve_args[0] if pve_args else None
    #     # one pve move (chain will respond with strongest strategy)
    #     _print_step("card3k_pve_move", card3k_pve_move(pve_game, alice_cards[0], 0, sender=ALICE))
    # except Exception as e:
    #     print("PVE demo failed (often because not at location / cards locked / etc):", e)

    # print("\nDone.")


if __name__ == "__main__":
    demo()
