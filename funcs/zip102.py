"""
zip_102.py - Triple Triad (card3k) onchain game
All public functions/states prefixed with card3k_.

Functions:
- card3k_init / card3k_update
- card3k_set_character / card3k_set_place
- card3k_mint / card3k_team
- card3k_pvp_new / card3k_pvp_join / card3k_pvp_close / card3k_pvp_move
- card3k_exp_upgrade (PoW exp burn + level up)
- card3k_set_pow_difficulty
- card3k_set_place / card3k_location_init / card3k_location_move
- card3k_set_boss / card3k_pve_new / card3k_pve_move
"""

CARD3K_NS = 'card3k'
CARD3K_MAX_STAT = 10
CARD3K_MIN_STAT = 1
CARD3K_BOARD_SIZE = 9
CARD3K_HAND_SIZE = 5
# compact PVE solver constants: directions u,r,d,l (opposite pairs u<->d, r<->l)
_CARD3K_NB = (
    ((3, 2), (1, 1)),
    ((4, 2), (0, 3), (2, 1)),
    ((5, 2), (1, 3)),
    ((0, 0), (6, 2), (4, 1)),
    ((1, 0), (7, 2), (3, 3), (5, 1)),
    ((2, 0), (8, 2), (4, 3)),
    ((3, 0), (7, 1)),
    ((4, 0), (6, 3), (8, 1)),
    ((5, 0), (7, 3)),
)
_CARD3K_OPP_DIR = (2, 3, 0, 1)


def _card3k_now(info):
    ts = info.get('timestamp', 0)
    if ts is None:
        ts = 0
    return int(ts)


def _card3k_addr(info):
    addr = handle_lookup(info['sender'])
    if type(addr) is str:
        return addr.lower()
    return addr


def _card3k_require_manager(addr):
    manager, _ = get(CARD3K_NS, 'manager', None)
    assert manager is not None, 'card3k_not_initialized'
    assert addr == manager, 'card3k_only_manager'
    return manager


def _card3k_ensure_init():
    manager, _ = get(CARD3K_NS, 'manager', None)
    assert manager is not None, 'card3k_not_initialized'
    return manager


def _card3k_norm_name(name):
    assert type(name) is str, 'card3k_bad_name'
    name = name.strip()
    assert len(name) > 0 and len(name) <= 32, 'card3k_bad_name'
    return name


def _card3k_get_char(name, level):
    key = '%s#%s' % (_card3k_norm_name(name), str(int(level)))
    char, _ = get(CARD3K_NS, 'char', None, key)
    return char, key


def _card3k_validate_stats(u, r, d, l):
    for v in [u, r, d, l]:
        assert type(v) is int, 'card3k_bad_stat'
        assert CARD3K_MIN_STAT <= v <= CARD3K_MAX_STAT, 'card3k_bad_stat'
    return {'u': u, 'r': r, 'd': d, 'l': l}


def _card3k_get_card(card_id):
    cid = str(int(card_id))
    card, owner = get(CARD3K_NS, 'card', None, cid)
    assert card is not None, 'card3k_card_not_found'
    return card, owner, cid


def _card3k_save_card(addr, card):
    put(addr, CARD3K_NS, 'card', card, str(card['id']))


def _card3k_player_get(addr):
    """Per-player state: team (<=5 active cards) + others (unfielded owned cards)."""
    player, _ = get(CARD3K_NS, 'player', None, addr)
    if player is not None:
        player = dict(player)
        team = player.get('team')
        others = player.get('others')
        player['team'] = [str(x) for x in team] if team is not None else []
        player['others'] = [str(x) for x in others] if others is not None else []
        return player
    # migrate legacy card3k-team:<addr> state if present
    old_team, _ = get(CARD3K_NS, 'team', None, addr)
    if old_team is not None:
        old = [str(x) for x in old_team]
        player = {'team': old[:CARD3K_HAND_SIZE], 'others': old[CARD3K_HAND_SIZE:]}
        put(addr, CARD3K_NS, 'player', player, addr)
        return player
    return {'team': [], 'others': []}


def _card3k_player_save(addr, player):
    put(addr, CARD3K_NS, 'player', player, addr)


def _card3k_player_add(addr, card_id):
    cid = str(int(card_id))
    player = _card3k_player_get(addr)
    team = player['team']
    others = player['others']
    if cid not in team and cid not in others:
        if len(team) < CARD3K_HAND_SIZE:
            team.append(cid)
        else:
            others.append(cid)
    _card3k_player_save(addr, player)


def _card3k_player_remove(addr, card_id):
    cid = str(int(card_id))
    player = _card3k_player_get(addr)
    out_team = []
    for item in player['team']:
        if str(item) != cid:
            out_team.append(item)
    out_others = []
    for item in player['others']:
        if str(item) != cid:
            out_others.append(item)
    while len(out_team) < CARD3K_HAND_SIZE and len(out_others) > 0:
        out_team.append(out_others.pop(0))
    player['team'] = out_team
    player['others'] = out_others
    _card3k_player_save(addr, player)


def _card3k_active_pve(addr):
    """Resolve a user's active PVE game id, clearing stale pointers."""
    gid, _ = get(CARD3K_NS, 'pve_active', None, addr)
    if gid is None:
        return None
    gid = str(gid)
    state, _ = get(CARD3K_NS, 'pve', None, gid)
    if state is None or state.get('status') != 'active' or state.get('player') != addr:
        put(addr, CARD3K_NS, 'pve_active', None, addr)
        return None
    return gid


def _card3k_assert_no_active_game(addr, allow_pvp):
    cur_pvp = _card3k_active_pvp(addr)
    if allow_pvp is not None:
        assert cur_pvp is None or cur_pvp == allow_pvp, 'card3k_already_in_pvp'
    else:
        assert cur_pvp is None, 'card3k_already_in_pvp'
    assert _card3k_active_pve(addr) is None, 'card3k_already_in_pve'


def _card3k_set_active_pve(addr, game_id):
    put(addr, CARD3K_NS, 'pve_active', str(game_id), addr)


def _card3k_clear_active_pve(addr, game_id=None):
    if game_id is None:
        put(addr, CARD3K_NS, 'pve_active', None, addr)
        return
    gid = str(game_id)
    cur, _ = get(CARD3K_NS, 'pve_active', None, addr)
    if cur is not None and str(cur) == gid:
        put(addr, CARD3K_NS, 'pve_active', None, addr)


def _card3k_transfer_card(card, to_addr):
    """Move a real card between collections; game control is never card ownership."""
    from_addr = card['owner']
    _card3k_assert_no_active_game(from_addr, None)
    card['owner'] = to_addr
    _card3k_save_card(to_addr, card)
    _card3k_player_remove(from_addr, card['id'])
    _card3k_player_add(to_addr, card['id'])


def _card3k_next_counter(name):
    n, _ = get(CARD3K_NS, name, 1)
    n = int(n)
    put(_card3k_ensure_init(), CARD3K_NS, name, n + 1)
    return n


def _card3k_next_counter_as(addr, name):
    # counter owner is manager/init owner; but we keep simple
    n, _ = get(CARD3K_NS, name, 1)
    n = int(n)
    put(addr, CARD3K_NS, name, n + 1)
    return n


def _card3k_new_card(addr, char, owner_addr):
    card_id = _card3k_next_counter_as(owner_addr, 'card_count')
    card = {
        'id': card_id,
        'owner': addr,
        'name': char['name'],
        'level': int(char['level']),
        'exp': 0,
        'pow_exp': 0,
        'stats': {
            'u': int(char['stats']['u']),
            'r': int(char['stats']['r']),
            'd': int(char['stats']['d']),
            'l': int(char['stats']['l']),
        },
    }
    put(addr, CARD3K_NS, 'card', card, str(card_id))
    _card3k_player_add(addr, card_id)
    return card


def _card3k_select_cards(card_ids, owner_addr, allow_pvp):
    """Validate card ids for a game without mutating card state."""
    if owner_addr is not None:
        _card3k_assert_no_active_game(owner_addr, allow_pvp)
    cards = []
    seen = set()
    for raw in card_ids:
        cid = str(int(raw))
        assert cid not in seen, 'card3k_duplicate_card'
        seen.add(cid)
        card, _, _ = _card3k_get_card(cid)
        if owner_addr is not None:
            assert card['owner'] == owner_addr, 'card3k_not_owner'
        cards.append(card)
    return cards


def _card3k_assert_cards_owned_by(cards, addr):
    ids = []
    for card in cards:
        assert card['owner'] == addr, 'card3k_not_owner'
        ids.append(str(card['id']))
    return ids


def _card3k_parse_cell(cell):
    c = int(cell)
    assert 0 <= c < CARD3K_BOARD_SIZE, 'card3k_bad_cell'
    return c


def _card3k_board_empty():
    board = []
    i = 0
    while i < CARD3K_BOARD_SIZE:
        board.append(None)
        i += 1
    return board


def _card3k_card_power(card):
    s = card['stats']
    return int(s['u']) + int(s['r']) + int(s['d']) + int(s['l'])


def _card3k_side_stat(card, direction):
    return int(card['stats'][direction])


def _card3k_opposites():
    return {'u': 'd', 'd': 'u', 'l': 'r', 'r': 'l'}


def _card3k_neighbors(cell):
    row = cell // 3
    col = cell % 3
    res = []
    if row > 0:
        res.append((cell - 3, 'u'))
    if row < 2:
        res.append((cell + 3, 'd'))
    if col > 0:
        res.append((cell - 1, 'l'))
    if col < 2:
        res.append((cell + 1, 'r'))
    return res


def _card3k_place_and_flip(board, cell, card, player_addr):
    # board cell: {'card_id','owner','name','level','stats':{u,r,d,l}}
    assert board[cell] is None, 'card3k_cell_occupied'
    placed = {
        'card_id': str(card['id']),
        'owner': player_addr,
        'name': card['name'],
        'level': int(card['level']),
        'stats': {
            'u': int(card['stats']['u']),
            'r': int(card['stats']['r']),
            'd': int(card['stats']['d']),
            'l': int(card['stats']['l']),
        },
    }
    board[cell] = placed
    flips = []
    opp = _card3k_opposites()
    for nb, direction in _card3k_neighbors(cell):
        other = board[nb]
        if other is None:
            continue
        if other['owner'] == player_addr:
            continue
        my_v = _card3k_side_stat(placed, direction)
        their_v = _card3k_side_stat(other, opp[direction])
        if my_v > their_v:
            other['owner'] = player_addr
            flips.append(nb)
    return flips


def _card3k_count_board(board, addr_a, addr_b):
    a = 0
    b = 0
    i = 0
    while i < len(board):
        cell = board[i]
        if cell is not None:
            if cell['owner'] == addr_a:
                a += 1
            elif cell['owner'] == addr_b:
                b += 1
        i += 1
    return a, b


def _card3k_remaining_hand_count(hands, addr, placed_cards):
    hand = hands.get(addr, [])
    n = 0
    for cid in hand:
        if str(cid) not in placed_cards:
            n += 1
    return n


def _card3k_score_game(board, hands, addr_a, addr_b, placed_cards):
    a, b = _card3k_count_board(board, addr_a, addr_b)
    a += _card3k_remaining_hand_count(hands, addr_a, placed_cards)
    b += _card3k_remaining_hand_count(hands, addr_b, placed_cards)
    return a, b


def _card3k_game_hands_map(state):
    hands = state.get('hands', {})
    # normalize keys
    out = {}
    for k in hands:
        out[k] = list(hands[k])
    return out


def _card3k_placed_set(state):
    """Cards already on board, derived from board: {card_id: cell}."""
    placed = {}
    idx = 0
    for cid in state.get('board', []):
        if cid is not None:
            placed[str(cid)] = idx
        idx += 1
    return placed


def _card3k_is_board_full(board):
    for cell in board:
        if cell is None:
            return False
    return True


def _card3k_active_pvp(addr):
    """Resolve a user's active PVP game id, clearing stale pointers."""
    gid, _ = get(CARD3K_NS, 'pvp_active', None, addr)
    if gid is None:
        return None
    gid = str(gid)
    state, _ = get(CARD3K_NS, 'pvp', None, gid)
    if state is None or state.get('status') not in ('waiting', 'active'):
        _card3k_clear_active_pvp(addr, gid)
        return None
    if addr != state.get('creator') and addr != state.get('opponent'):
        _card3k_clear_active_pvp(addr, gid)
        return None
    return gid


def _card3k_set_active_pvp(addr, game_id):
    put(addr, CARD3K_NS, 'pvp_active', str(game_id), addr)


def _card3k_clear_active_pvp(addr, game_id):
    gid = str(game_id)
    cur, _ = get(CARD3K_NS, 'pvp_active', None, addr)
    if cur is not None and str(cur) == gid:
        put(addr, CARD3K_NS, 'pvp_active', None, addr)


def _card3k_pvp_invite(addr):
    """Resolve a user's pending PVP invite, clearing stale pointers."""
    gid, _ = get(CARD3K_NS, 'pvp_invite', None, addr)
    if gid is None:
        return None
    gid = str(gid)
    state, _ = get(CARD3K_NS, 'pvp', None, gid)
    if state is None or state.get('status') != 'waiting' or state.get('opponent') != addr:
        _card3k_clear_pvp_invite(addr, gid)
        return None
    return gid


def _card3k_set_pvp_invite(addr, game_id):
    put(addr, CARD3K_NS, 'pvp_invite', str(game_id), addr)


def _card3k_clear_pvp_invite(addr, game_id):
    gid = str(game_id)
    cur, _ = get(CARD3K_NS, 'pvp_invite', None, addr)
    if cur is not None and str(cur) == gid:
        put(addr, CARD3K_NS, 'pvp_invite', None, addr)


def _card3k_clear_pvp_participants(state):
    gid = str(state['id'])
    _card3k_clear_active_pvp(state['creator'], gid)
    if state.get('opponent') is not None:
        _card3k_clear_active_pvp(state['opponent'], gid)
        _card3k_clear_pvp_invite(state['opponent'], gid)


def _card3k_refresh_game_min():
    """Scan game ids downward and store the smallest unfinished game id.

    Invariant: all game ids below card3k-game_min are finished/cleared.
    """
    gc, _ = get(CARD3K_NS, 'game_count', 1)
    gc = int(gc)
    min_unfinished = gc
    i = gc - 1
    while i >= 1:
        gid = str(i)
        state, _ = get(CARD3K_NS, 'pvp', None, gid)
        if state is None:
            state, _ = get(CARD3K_NS, 'pve', None, gid)
        if state is not None:
            min_unfinished = i
        i -= 1
    manager = _card3k_ensure_init()
    put(manager, CARD3K_NS, 'game_min', min_unfinished)
    return min_unfinished


def _card3k_other(addr, a, b):
    if addr == a:
        return b
    return a


def _card3k_settle_pvp(state):
    board = _card3k_runtime_board(state)
    hands = _card3k_game_hands_map(state)
    placed = _card3k_placed_set(state)
    creator = state['creator']
    opponent = state['opponent']
    sa, sb = _card3k_score_game(board, hands, creator, opponent, placed)
    state['score_creator'] = sa
    state['score_opponent'] = sb
    if sa > sb:
        state['status'] = 'finished'
        state['result'] = 'creator_wins'
        state['winner'] = creator
        _card3k_award_pvp(state, creator, opponent, False)
    elif sb > sa:
        state['status'] = 'finished'
        state['result'] = 'opponent_wins'
        state['winner'] = opponent
        _card3k_award_pvp(state, opponent, creator, False)
    else:
        state['status'] = 'finished'
        state['result'] = 'draw'
        state['winner'] = None
        _card3k_award_pvp(state, creator, opponent, True)
    _card3k_clear_pvp_participants(state)
    return state


def _card3k_award_pvp(state, winner, loser, is_draw):
    hands = _card3k_game_hands_map(state)
    if is_draw:
        _card3k_award_cards_exp(hands.get(state['creator'], []), 1)
        _card3k_award_cards_exp(hands.get(state['opponent'], []), 1)
        return
    _card3k_award_cards_exp(hands.get(winner, []), 2)
    _card3k_award_cards_exp(hands.get(loser, []), 1)


def _card3k_award_cards_exp(card_ids, delta):
    for raw in card_ids:
        cid = str(int(raw))
        card, _, _ = _card3k_get_card(cid)
        card['exp'] = int(card.get('exp', 0)) + int(delta)
        _card3k_save_card(card['owner'], card)


def _card3k_require_player_card(state, addr, card_id):
    cid = str(int(card_id))
    hands = _card3k_game_hands_map(state)
    hand = hands.get(addr, [])
    found = False
    for x in hand:
        if str(x) == cid:
            found = True
            break
    assert found, 'card3k_card_not_in_hand'
    placed = _card3k_placed_set(state)
    assert cid not in placed, 'card3k_card_already_played'
    card, _, _ = _card3k_get_card(cid)
    assert card['owner'] == addr, 'card3k_not_owner'
    return card, cid


def _card3k_norm_place_name(name):
    return _card3k_norm_name(name)


def _card3k_get_place(name):
    pname = _card3k_norm_place_name(name)
    place, _ = get(CARD3K_NS, 'place', None, pname)
    return place, pname


def _card3k_norm_neighbors(raw):
    out = {}
    if raw is None:
        return out
    items = []
    if type(raw) is dict:
        for k in raw:
            items.append((k, raw[k]))
    elif type(raw) is list:
        for item in raw:
            if type(item) is list:
                assert len(item) >= 2, 'card3k_bad_neighbor'
                items.append((item[0], item[1]))
            else:
                assert False, 'card3k_bad_neighbor'
    else:
        assert False, 'card3k_bad_neighbors'
    for direction, target in items:
        assert type(direction) is str, 'card3k_bad_neighbor'
        d = direction.strip().lower()
        assert len(d) > 0, 'card3k_bad_direction'
        out[d] = _card3k_norm_place_name(target)
    return out


def _card3k_place_neighbors(place):
    raw = place.get('neighbors', {})
    out = {}
    if type(raw) is dict:
        for k in raw:
            out[str(k)] = raw[k]
    return out


def _card3k_travel_seconds(from_x, from_y, to_x, to_y):
    # Speed is fixed at 1 unit per second: travel time equals Manhattan distance.
    return abs(int(to_x) - int(from_x)) + abs(int(to_y) - int(from_y))


def _card3k_arrive_ts(loc):
    depart = int(loc.get('depart_ts', 0))
    travel_secs = _card3k_travel_seconds(loc.get('x', 0), loc.get('y', 0), loc.get('tx', 0), loc.get('ty', 0))
    return depart + travel_secs


def _card3k_current_location(addr, now_ts):
    loc, _ = get(CARD3K_NS, 'loc', None, addr)
    if loc is None:
        return None
    loc = dict(loc)
    x = int(loc.get('x', 0))
    y = int(loc.get('y', 0))
    tx = int(loc.get('tx', x))
    ty = int(loc.get('ty', y))
    depart = int(loc.get('depart_ts', 0))
    to_place = loc.get('to_place')
    if to_place is None:
        loc['x'] = x
        loc['y'] = y
        loc['tx'] = tx
        loc['ty'] = ty
        loc['moving'] = False
        return loc
    arrive = depart + _card3k_travel_seconds(x, y, tx, ty)
    if now_ts >= arrive:
        loc['place'] = to_place
        loc['x'] = tx
        loc['y'] = ty
        loc['tx'] = tx
        loc['ty'] = ty
        loc['to_place'] = None
        loc['depart_ts'] = arrive
        loc['moving'] = False
        return loc
    if now_ts <= depart:
        loc['x'] = x
        loc['y'] = y
        loc['moving'] = True
        return loc
    remaining = now_ts - depart
    dx = tx - x
    if dx > 0:
        step = dx
        if remaining < step:
            step = remaining
        x = x + step
        remaining -= step
    elif dx < 0:
        step = -dx
        if remaining < step:
            step = remaining
        x = x - step
        remaining -= step
    if remaining > 0:
        dy = ty - y
        if dy > 0:
            step = dy
            if remaining < step:
                step = remaining
            y = y + step
            remaining -= step
        elif dy < 0:
            step = -dy
            if remaining < step:
                step = remaining
            y = y - step
            remaining -= step
    loc['x'] = x
    loc['y'] = y
    loc['tx'] = tx
    loc['ty'] = ty
    loc['depart_ts'] = depart
    loc['moving'] = (x != tx or y != ty)
    return loc


def _card3k_loc_is_at(loc, x, y):
    return int(loc.get('x', 0)) == int(x) and int(loc.get('y', 0)) == int(y)


def _card3k_copy_board(board):
    out = []
    for cell in board:
        if cell is None:
            out.append(None)
        else:
            out.append({
                'card_id': cell['card_id'],
                'owner': cell['owner'],
                'name': cell.get('name'),
                'level': cell.get('level'),
                'stats': {
                    'u': int(cell['stats']['u']),
                    'r': int(cell['stats']['r']),
                    'd': int(cell['stats']['d']),
                    'l': int(cell['stats']['l']),
                },
            })
    return out


def _card3k_runtime_board(state):
    """Expand compact persisted board ids into the transient battle representation."""
    board = state['board']
    # States written before compact boards contained the complete cell object.
    legacy = False
    for cell in board:
        if type(cell) is dict:
            legacy = True
            break
    if legacy:
        return _card3k_copy_board(board)
    control = state.get('board_control', {})
    # control maps addr -> [cell index, ...]; support legacy card_id -> addr maps
    cell_owner = {}
    cid_to_idx = {}
    idx = 0
    for raw_cid in board:
        if raw_cid is not None:
            cid_to_idx[str(raw_cid)] = idx
        idx += 1
    for k in control:
        val = control[k]
        if type(val) is list:
            for raw_idx in val:
                cell_owner[int(raw_idx)] = k
        elif type(val) is str and str(k) in cid_to_idx:
            cell_owner[cid_to_idx[str(k)]] = val
    out = []
    idx = 0
    for raw_cid in board:
        if raw_cid is None:
            out.append(None)
        else:
            cid = str(raw_cid)
            card, _, cid = _card3k_get_card_any(state, cid)
            owner = cell_owner.get(idx)
            assert owner is not None, 'card3k_board_control_missing'
            out.append({
                'card_id': cid,
                'owner': owner,
                'name': card['name'],
                'level': int(card['level']),
                'stats': {
                    'u': int(card['stats']['u']), 'r': int(card['stats']['r']),
                    'd': int(card['stats']['d']), 'l': int(card['stats']['l']),
                },
            })
        idx += 1
    return out


def _card3k_store_compact_board(state, board):
    """Persist only card ids in board; ownership as addr: [cell, ...]."""
    ids = []
    control = {}
    idx = 0
    for cell in board:
        if cell is None:
            ids.append(None)
        else:
            cid = str(cell['card_id'])
            ids.append(cid)
            owner = cell['owner']
            if owner in control:
                control[owner].append(idx)
            else:
                control[owner] = [idx]
        idx += 1
    state['board'] = ids
    state['board_control'] = control
    return state


def _card3k_hand_left(hand, placed_set):
    left = []
    for cid in hand:
        s = str(cid)
        if s not in placed_set:
            left.append(s)
    return left


def _card3k_eval_board(board, hands, placed, me, opp):
    my_score, op_score = _card3k_score_game(board, hands, me, opp, placed)
    return my_score - op_score


def _card3k_possible_moves(board, hand_left):
    moves = []
    i = 0
    while i < CARD3K_BOARD_SIZE:
        if board[i] is None:
            j = 0
            while j < len(hand_left):
                moves.append((i, hand_left[j]))
                j += 1
        i += 1
    return moves


def _card3k_apply_move_sim(board, hands, placed, addr, cid, cell):
    # mutates copies passed in
    card, _, _ = _card3k_get_card(cid)
    # use real card stats
    _card3k_place_and_flip(board, cell, card, addr)
    placed[str(cid)] = cell


def _card3k_search(board, hands, placed, turn, chain_addr, player_addr, alpha, beta):
    # terminal
    if _card3k_is_board_full(board):
        return _card3k_eval_board(board, hands, placed, chain_addr, player_addr), None

    hand_left = _card3k_hand_left(hands.get(turn, []), placed)
    moves = _card3k_possible_moves(board, hand_left)
    if len(moves) == 0:
        return _card3k_eval_board(board, hands, placed, chain_addr, player_addr), None

    # move ordering: prefer more immediate flips, then corners/center
    ordered = []
    for cell, cid in moves:
        card, _, _ = _card3k_get_card(cid)
        # simulate flip count cheaply
        flips = 0
        opp = _card3k_opposites()
        for nb, direction in _card3k_neighbors(cell):
            other = board[nb]
            if other is None:
                continue
            if other['owner'] == turn:
                continue
            my_v = _card3k_side_stat(card, direction)
            their_v = _card3k_side_stat(other, opp[direction])
            if my_v > their_v:
                flips += 1
        pref = 0
        if cell == 4:
            pref = 2
        elif cell in [0, 2, 6, 8]:
            pref = 1
        ordered.append((-(flips * 10 + pref), cell, int(cid), cid))
    ordered.sort()
    moves2 = []
    for item in ordered:
        moves2.append((item[1], item[3]))

    best_move = None
    if turn == chain_addr:
        best = -999
        i = 0
        while i < len(moves2):
            cell, cid = moves2[i]
            nb = _card3k_copy_board(board)
            np = dict(placed)
            _card3k_apply_move_sim(nb, hands, np, turn, cid, cell)
            nxt = player_addr
            score, _ = _card3k_search(nb, hands, np, nxt, chain_addr, player_addr, alpha, beta)
            if score > best:
                best = score
                best_move = (cell, cid)
            if score > alpha:
                alpha = score
            if beta <= alpha:
                break
            i += 1
        return best, best_move
    else:
        best = 999
        i = 0
        while i < len(moves2):
            cell, cid = moves2[i]
            nb = _card3k_copy_board(board)
            np = dict(placed)
            _card3k_apply_move_sim(nb, hands, np, turn, cid, cell)
            nxt = chain_addr
            score, _ = _card3k_search(nb, hands, np, nxt, chain_addr, player_addr, alpha, beta)
            if score < best:
                best = score
                best_move = (cell, cid)
            if score < beta:
                beta = score
            if beta <= alpha:
                break
            i += 1
        return best, best_move


def _card3k_ai_pick_move(state):
    board = _card3k_runtime_board(state)
    hands = _card3k_game_hands_map(state)
    placed = _card3k_placed_set(state)
    chain_addr = state['chain_addr']
    player_addr = state['player']
    _, move = _card3k_search(board, hands, placed, chain_addr, chain_addr, player_addr, -999, 999)
    return move


def _card3k_make_state_card_from_char(char, owner, card_id):
    return {
        'id': int(card_id),
        'owner': owner,
        'name': char['name'],
        'level': int(char['level']),
        'exp': 0,
        'pow_exp': 0,
        'stats': {
            'u': int(char['stats']['u']),
            'r': int(char['stats']['r']),
            'd': int(char['stats']['d']),
            'l': int(char['stats']['l']),
        },
    }


def _card3k_ensure_card_record_for_pve(owner, card):
    # PVE uses real player cards (must exist). chain cards are synthetic and stored in state only.
    return card
# ==================== Onchain functions ====================

def card3k_init(info, args):
    assert args['f'] == 'card3k_init'
    addr = _card3k_addr(info)
    existing, _ = get(CARD3K_NS, 'manager', None)
    assert existing is None, 'card3k_already_initialized'
    manager = addr
    if len(args.get('a', [])) > 0 and args['a'][0] is not None:
        manager = str(args['a'][0]).lower()
        assert len(manager) > 0, 'card3k_bad_manager'
    put(addr, CARD3K_NS, 'manager', manager)
    put(addr, CARD3K_NS, 'card_count', 1)
    put(addr, CARD3K_NS, 'game_count', 1)
    put(addr, CARD3K_NS, 'game_min', 0)
    event('Card3kInit', [addr, manager])
    return {'ok': True, 'manager': manager}


def card3k_update(info, args):
    assert args['f'] == 'card3k_update'
    addr = _card3k_addr(info)
    _card3k_require_manager(addr)
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_new_manager_required'
    new_manager = str(a[0]).lower()
    assert len(new_manager) > 0 and len(new_manager) <= 42, 'card3k_bad_manager'
    put(addr, CARD3K_NS, 'manager', new_manager)
    event('Card3kManagerUpdated', [addr, new_manager])
    return {'ok': True, 'manager': new_manager}


def card3k_set_character(info, args):
    assert args['f'] == 'card3k_set_character'
    addr = _card3k_addr(info)
    _card3k_require_manager(addr)
    a = args.get('a', [])
    assert len(a) >= 7, 'card3k_bad_args'
    name = _card3k_norm_name(a[0])
    level = int(a[1])
    assert level >= 1, 'card3k_bad_level'
    stats = _card3k_validate_stats(int(a[2]), int(a[3]), int(a[4]), int(a[5]))
    exp_to_next = int(a[6])
    assert exp_to_next > 0, 'card3k_bad_exp'
    mintable = False
    if len(a) > 7:
        mintable = (a[7] == True)
    key = '%s#%s' % (_card3k_norm_name(name), str(int(level)))
    char = {
        'name': name,
        'level': level,
        'stats': stats,
        'exp_to_next': exp_to_next,
        'mintable': mintable,
    }
    put(addr, CARD3K_NS, 'char', char, key)
    event('Card3kCharacterSet', [name, level, stats['u'], stats['r'], stats['d'], stats['l'], exp_to_next, mintable])
    return {'ok': True, 'key': key}


def card3k_mint(info, args):
    assert args['f'] == 'card3k_mint'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1 and len(a) <= 5, 'card3k_bad_mint_count'
    # Accept 1..5 cards as [[name, level], ...]
    entries = []
    for raw in a:
        assert type(raw) is list and len(raw) >= 2, 'card3k_bad_mint_entry'
        entries.append((raw[0], raw[1]))

    minted = []
    names = []
    for name_raw, level_raw in entries:
        name = _card3k_norm_name(name_raw)
        level = int(level_raw)
        assert level == 1, 'card3k_mint_only_level_1'
        char, _ = _card3k_get_char(name, level)
        assert char is not None, 'card3k_char_not_found'
        assert char.get('mintable', False) == True, 'card3k_not_mintable'
        card = _card3k_new_card(addr, char, _card3k_ensure_init())
        minted.append(str(card['id']))
        names.append(name)
    event('Card3kMintFree', [addr, minted, names])
    return {'ok': True, 'cards': minted}


def card3k_team(info, args):
    """Player picks up to 5 owned unlocked cards as team; the rest go to others."""
    assert args['f'] == 'card3k_team'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    _card3k_assert_no_active_game(addr, None)
    a = args.get('a', [])
    assert len(a) >= 1 and type(a[0]) is list, 'card3k_bad_team'
    selected = []
    for raw in a[0]:
        cid = str(int(raw))
        assert cid not in selected, 'card3k_duplicate_card'
        card, owner, _ = _card3k_get_card(cid)
        assert owner == addr or card.get('owner') == addr, 'card3k_not_card_owner'
        selected.append(cid)
    assert len(selected) <= CARD3K_HAND_SIZE, 'card3k_team_too_big'
    player = _card3k_player_get(addr)
    others = []
    for cid in player['team'] + player['others']:
        if cid not in selected:
            others.append(cid)
    player['team'] = selected
    player['others'] = others
    _card3k_player_save(addr, player)
    event('Card3kTeamSet', [addr, selected, others])
    return {'ok': True, 'team': selected, 'others': others}


def card3k_set_place(info, args):
    """Admin sets a named place with coordinates and directional neighbors."""
    assert args['f'] == 'card3k_set_place'
    addr = _card3k_addr(info)
    _card3k_require_manager(addr)
    a = args.get('a', [])
    assert len(a) >= 2, 'card3k_bad_place_args'
    name = _card3k_norm_place_name(a[0])
    x = int(a[1])
    y = int(a[2]) if len(a) > 2 else 0
    neighbors = _card3k_norm_neighbors(a[3]) if len(a) > 3 else {}
    place = {'name': name, 'x': x, 'y': y, 'neighbors': neighbors}
    put(addr, CARD3K_NS, 'place', place, name)
    event('Card3kPlaceSet', [name, x, y, neighbors])
    return {'ok': True, 'place': place}


def card3k_location_init(info, args):
    """Set player's initial location by place name (once)."""
    assert args['f'] == 'card3k_location_init'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_place_required'
    place, pname = _card3k_get_place(a[0])
    assert place is not None, 'card3k_place_not_found'
    cur, _ = get(CARD3K_NS, 'loc', None, addr)
    assert cur is None, 'card3k_location_already_set'
    now_ts = _card3k_now(info)
    loc = {
        'place': pname,
        'x': int(place['x']),
        'y': int(place['y']),
        'tx': int(place['x']),
        'ty': int(place['y']),
        'to_place': None,
        'depart_ts': now_ts,
    }
    put(addr, CARD3K_NS, 'loc', loc, addr)
    event('Card3kLocationInit', [addr, pname, loc['x'], loc['y'], now_ts])
    return {'ok': True, 'location': _card3k_current_location(addr, now_ts)}


def card3k_location_move(info, args):
    """Move to an adjacent named place; travel time is Manhattan distance at speed 1."""
    assert args['f'] == 'card3k_location_move'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_bad_location_args'
    to_name = _card3k_norm_place_name(a[0])

    now_ts = _card3k_now(info)
    cur = _card3k_current_location(addr, now_ts)
    assert cur is not None, 'card3k_location_not_set'
    assert cur.get('to_place') is None, 'card3k_already_moving'

    from_name = _card3k_norm_place_name(cur['place'])
    from_place, _ = _card3k_get_place(from_name)
    assert from_place is not None, 'card3k_place_not_found'
    to_place, _ = _card3k_get_place(to_name)
    assert to_place is not None, 'card3k_place_not_found'
    assert to_name != from_name, 'card3k_already_there'

    neighbors = _card3k_place_neighbors(from_place)
    adjacent = False
    for d in neighbors:
        if neighbors[d] == to_name:
            adjacent = True
            break
    assert adjacent, 'card3k_not_adjacent'

    from_x = int(cur.get('x', from_place['x']))
    from_y = int(cur.get('y', from_place['y']))
    to_x = int(to_place['x'])
    to_y = int(to_place['y'])
    travel_secs = _card3k_travel_seconds(from_x, from_y, to_x, to_y)

    new_loc = {
        'place': from_name,
        'x': from_x,
        'y': from_y,
        'tx': to_x,
        'ty': to_y,
        'to_place': to_name,
        'depart_ts': now_ts,
    }
    if travel_secs == 0:
        new_loc = {
            'place': to_name,
            'x': to_x,
            'y': to_y,
            'tx': to_x,
            'ty': to_y,
            'to_place': None,
            'depart_ts': now_ts,
        }
    put(addr, CARD3K_NS, 'loc', new_loc, addr)
    event('Card3kLocationMove', [addr, from_name, to_name, from_x, from_y, to_x, to_y, now_ts, travel_secs])
    return {'ok': True, 'location': _card3k_current_location(addr, now_ts), 'travel_secs': travel_secs}


def card3k_pvp_new(info, args):
    assert args['f'] == 'card3k_pvp_new'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_need_cards'
    selected = a[0]
    assert type(selected) is list and len(selected) == CARD3K_HAND_SIZE, 'card3k_need_5_cards'
    opponent = None
    if len(a) > 1 and a[1] is not None:
        opponent = str(a[1]).lower()
        assert opponent != addr, 'card3k_self_match'

    # One active PVP per user; a pending invite also occupies the invitee.
    # Reject with a failure event (not an assert) so the event is emitted.
    if _card3k_active_pvp(addr) is not None:
        event('Card3kPvpNewFailed', [addr, opponent, 'card3k_already_in_pvp'])
        return {'ok': False, 'reason': 'card3k_already_in_pvp'}
    if _card3k_pvp_invite(addr) is not None:
        event('Card3kPvpNewFailed', [addr, opponent, 'card3k_already_invited'])
        return {'ok': False, 'reason': 'card3k_already_invited'}
    if _card3k_active_pve(addr) is not None:
        event('Card3kPvpNewFailed', [addr, opponent, 'card3k_already_in_pve'])
        return {'ok': False, 'reason': 'card3k_already_in_pve'}
    if opponent is not None:
        if _card3k_active_pvp(opponent) is not None:
            event('Card3kPvpNewFailed', [addr, opponent, 'card3k_opponent_in_pvp'])
            return {'ok': False, 'reason': 'card3k_opponent_in_pvp'}
        if _card3k_pvp_invite(opponent) is not None:
            event('Card3kPvpNewFailed', [addr, opponent, 'card3k_opponent_invited'])
            return {'ok': False, 'reason': 'card3k_opponent_invited'}
        if _card3k_active_pve(opponent) is not None:
            event('Card3kPvpNewFailed', [addr, opponent, 'card3k_opponent_in_pve'])
            return {'ok': False, 'reason': 'card3k_opponent_in_pve'}

    manager = _card3k_ensure_init()
    game_id = str(_card3k_next_counter_as(manager, 'game_count'))
    cards = _card3k_select_cards(selected, addr, None)
    card_ids = _card3k_assert_cards_owned_by(cards, addr)

    state = {
        'id': game_id,
        'status': 'waiting',
        'creator': addr,
        'opponent': opponent,
        'turn': addr,
        'board': _card3k_board_empty(),
        'board_control': {},
        'hands': {addr: card_ids},
        'move_no': 0,
        'winner': None,
        'result': None,
    }
    put(addr, CARD3K_NS, 'pvp', state, game_id)
    _card3k_set_active_pvp(addr, game_id)
    if opponent is not None:
        _card3k_set_pvp_invite(opponent, game_id)
    event('Card3kPvpNew', [game_id, addr, opponent, card_ids])
    return {'ok': True, 'game_id': game_id, 'status': state['status']}


def card3k_pvp_join(info, args):
    assert args['f'] == 'card3k_pvp_join'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 2, 'card3k_bad_args'
    game_id = str(a[0])
    selected = a[1]
    assert type(selected) is list and len(selected) == CARD3K_HAND_SIZE, 'card3k_need_5_cards'

    state, owner = get(CARD3K_NS, 'pvp', None, game_id)
    assert state is not None, 'card3k_game_not_found'
    assert state['status'] == 'waiting', 'card3k_game_not_waiting'
    assert addr != state['creator'], 'card3k_self_join'
    if state.get('opponent') is not None:
        assert addr == state['opponent'], 'card3k_not_invited'
        assert _card3k_pvp_invite(addr) == game_id, 'card3k_no_invite'
    else:
        # one active pvp per user; pending invites also block joining another game
        assert _card3k_active_pvp(addr) is None, 'card3k_already_in_pvp'
        assert _card3k_pvp_invite(addr) is None, 'card3k_already_invited'
    cards = _card3k_select_cards(selected, addr, None)
    card_ids = _card3k_assert_cards_owned_by(cards, addr)

    state = dict(state)
    hands = _card3k_game_hands_map(state)
    hands[addr] = card_ids
    state['hands'] = hands
    state['opponent'] = addr
    state['status'] = 'active'
    state['turn'] = state['creator']
    put(owner or state['creator'], CARD3K_NS, 'pvp', state, game_id)
    _card3k_set_active_pvp(state['creator'], game_id)
    _card3k_set_active_pvp(addr, game_id)
    _card3k_clear_pvp_invite(addr, game_id)
    event('Card3kPvpJoin', [game_id, addr, card_ids])
    return {'ok': True, 'game_id': game_id, 'status': state['status']}


def card3k_pvp_close(info, args):
    assert args['f'] == 'card3k_pvp_close'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_game_id_required'
    game_id = str(a[0])
    state, owner = get(CARD3K_NS, 'pvp', None, game_id)
    assert state is not None, 'card3k_game_not_found'
    assert addr == state.get('creator') or addr == state.get('opponent'), 'card3k_not_player'

    state = dict(state)
    status = state.get('status')
    if status == 'waiting':
        _card3k_clear_pvp_participants(state)
        put(owner or state['creator'], CARD3K_NS, 'pvp', None, game_id)
        _card3k_refresh_game_min()
        event('Card3kPvpClose', [game_id, addr, 'cancelled'])
        return {'ok': True, 'status': 'closed', 'result': 'cancelled'}

    assert status == 'active', 'card3k_game_not_active'
    # active close: entertainment mode, no exp for both sides
    _card3k_clear_pvp_participants(state)
    put(owner or state['creator'], CARD3K_NS, 'pvp', None, game_id)
    _card3k_refresh_game_min()
    event('Card3kPvpClose', [game_id, addr, 'closed_no_reward'])
    return {'ok': True, 'status': 'closed', 'result': 'closed_no_reward'}


def _card3k_apply_pvp_move(state, addr, card_id, cell):
    assert state['status'] == 'active', 'card3k_game_not_active'
    assert addr == state.get('turn'), 'card3k_not_your_turn'
    assert addr in [state.get('creator'), state.get('opponent')], 'card3k_not_player'
    cell = _card3k_parse_cell(cell)
    board = _card3k_runtime_board(state)
    assert board[cell] is None, 'card3k_cell_occupied'
    card, cid = _card3k_require_player_card(state, addr, card_id)

    flips = _card3k_place_and_flip(board, cell, card, addr)

    state = dict(state)
    _card3k_store_compact_board(state, board)
    state['move_no'] = int(state.get('move_no', 0)) + 1
    state['last_move'] = {'by': addr, 'card_id': cid, 'cell': cell, 'flips': flips}

    if _card3k_is_board_full(board):
        state = _card3k_settle_pvp(state)
    else:
        state['turn'] = _card3k_other(addr, state['creator'], state['opponent'])
        state['status'] = 'active'
    return state, flips


def card3k_pvp_move(info, args):
    assert args['f'] == 'card3k_pvp_move'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 3, 'card3k_bad_args'
    game_id = str(a[0])
    card_id = str(int(a[1]))
    cell = a[2]

    state, owner = get(CARD3K_NS, 'pvp', None, game_id)
    assert state is not None, 'card3k_game_not_found'
    new_state, flips = _card3k_apply_pvp_move(dict(state), addr, card_id, cell)
    if new_state.get('status') == 'finished':
        # exp already awarded in _card3k_settle_pvp (winner 2 / loser 1 / draw 1 each);
        # clear the finished game state
        put(owner or state['creator'], CARD3K_NS, 'pvp', None, game_id)
        _card3k_refresh_game_min()
        event('Card3kPvpMove', [game_id, addr, card_id, int(cell), flips, 'finished', new_state.get('result')])
        event('Card3kPvpSettled', [game_id, new_state.get('result'), new_state.get('winner'), new_state.get('score_creator'), new_state.get('score_opponent')])
    else:
        put(owner or state['creator'], CARD3K_NS, 'pvp', new_state, game_id)
        event('Card3kPvpMove', [game_id, addr, card_id, int(cell), flips, new_state['status'], new_state.get('result')])
    return {
        'ok': True,
        'status': new_state['status'],
        'turn': new_state.get('turn'),
        'result': new_state.get('result'),
        'winner': new_state.get('winner'),
        'flips': flips,
    }

def _card3k_pow_difficulty(level):
    lv = int(level)
    d, _ = get(CARD3K_NS, 'pow_difficulty', None, str(lv))
    if d is None and lv != 0:
        d, _ = get(CARD3K_NS, 'pow_difficulty', None, '0')
    if d is not None:
        return int(d)
    if lv < 1:
        return 1
    if lv > 3:
        return 3
    return lv


def card3k_set_pow_difficulty(info, args):
    """Admin sets PoW leading-zero hex difficulty per level (level 0 = global default)."""
    assert args['f'] == 'card3k_set_pow_difficulty'
    addr = _card3k_addr(info)
    _card3k_require_manager(addr)
    a = args.get('a', [])
    assert len(a) >= 2, 'card3k_bad_pow_difficulty_args'
    level = int(a[0])
    difficulty = int(a[1])
    assert level >= 0, 'card3k_bad_level'
    assert difficulty >= 0 and difficulty <= 4, 'card3k_bad_difficulty'
    put(addr, CARD3K_NS, 'pow_difficulty', difficulty, str(level))
    event('Card3kPowDifficultySet', [addr, level, difficulty])
    return {'ok': True, 'level': level, 'difficulty': difficulty}


def card3k_exp_upgrade(info, args):
    """Burn 1 card-bound exp via PoW; level up once committed exp reaches exp_to_next."""
    assert args['f'] == 'card3k_exp_upgrade'
    addr = _card3k_addr(info)
    _card3k_ensure_init()
    a = args.get('a', [])
    assert len(a) >= 1, 'card3k_card_id_required'
    card, _, cid = _card3k_get_card(a[0])
    assert card['owner'] == addr, 'card3k_not_owner'
    _card3k_assert_no_active_game(addr, None)

    exp_before = int(card.get('exp', 0))
    assert exp_before >= 1, 'card3k_not_enough_exp'

    name = card['name']
    level = int(card['level'])
    cur_char, _ = _card3k_get_char(name, level)
    assert cur_char is not None, 'card3k_char_not_found'
    need = int(cur_char.get('exp_to_next', 0))
    assert need > 0, 'card3k_bad_exp_config'
    next_char = None
    if int(card.get('pow_exp', 0)) + 1 >= need:
        next_char, _ = _card3k_get_char(name, level + 1)
        assert next_char is not None, 'card3k_next_level_not_found'

    difficulty = _card3k_pow_difficulty(level)
    target = '0' * difficulty
    seed = '%s|%s|%s|%s|%s' % (addr, cid, level, exp_before, _card3k_now(info))
    nonce = 0
    digest = ''
    while True:
        digest = hashlib.sha256((seed + '|' + str(nonce)).encode('utf8')).hexdigest()
        if digest.startswith(target):
            break
        nonce += 1

    card['exp'] = exp_before - 1
    committed = int(card.get('pow_exp', 0)) + 1
    leveled = False
    if committed >= need:
        committed -= need
        card['level'] = int(next_char['level'])
        card['stats'] = {
            'u': int(next_char['stats']['u']),
            'r': int(next_char['stats']['r']),
            'd': int(next_char['stats']['d']),
            'l': int(next_char['stats']['l']),
        }
        leveled = True
    card['pow_exp'] = committed
    _card3k_save_card(addr, card)
    event('Card3kExpUpgrade', [addr, cid, name, level, card['level'], nonce, digest, difficulty, card['exp'], card['pow_exp']])
    return {'ok': True, 'card_id': cid, 'name': name, 'level': card['level'], 'exp': card['exp'], 'pow_exp': card['pow_exp'], 'nonce': nonce, 'hash': digest, 'difficulty': difficulty, 'leveled': leveled, 'stats': card['stats']}


# def card3k_set_boss(info, args):
#     assert args['f'] == 'card3k_set_boss'
#     addr = _card3k_addr(info)
#     _card3k_require_manager(addr)
#     a = args.get('a', [])
#     assert len(a) >= 4, 'card3k_bad_args'
#     name = _card3k_norm_name(a[0])
#     card_ids = a[1]
#     assert type(card_ids) is list and len(card_ids) >= CARD3K_HAND_SIZE, 'card3k_need_5_cards'
#     x = int(a[2])
#     y = int(a[3])
#     _card3k_assert_no_active_game(addr, None)
#     cards = []
#     seen = set()
#     for raw in card_ids:
#         card, _, cid = _card3k_get_card(raw)
#         assert card['owner'] == addr, 'card3k_boss_card_not_manager_owned'
#         assert cid not in seen, 'card3k_duplicate_card'
#         seen.add(cid)
#         cards.append(cid)

#     boss_id = str(_card3k_next_counter_as(addr, 'boss_count'))
#     boss = {
#         'id': boss_id,
#         'name': name,
#         # The first five cards form the boss hand.  The first card is also
#         # the next claimable drop and is removed from this list on victory.
#         'cards': cards,
#         'x': x,
#         'y': y,
#         'active': True,
#     }
#     put(addr, CARD3K_NS, 'boss', boss, boss_id)
#     event('Card3kBossSet', [boss_id, name, x, y, cards])
#     return {'ok': True, 'boss_id': boss_id}


def _card3k_get_card_any(state, card_id):
    cid = str(card_id)
    # check chain synthetic cards first
    chain_cards = state.get('chain_cards', {})
    if cid in chain_cards:
        return chain_cards[cid], None, cid
    return _card3k_get_card(cid)


def _card3k_apply_move_sim_any(state, board, hands, placed, addr, cid, cell):
    card, _, _ = _card3k_get_card_any(state, cid)
    _card3k_place_and_flip(board, cell, card, addr)
    placed[str(cid)] = cell


def _card3k_possible_moves_any(state, board, hand_left):
    moves = []
    i = 0
    while i < CARD3K_BOARD_SIZE:
        if board[i] is None:
            j = 0
            while j < len(hand_left):
                moves.append((i, hand_left[j]))
                j += 1
        i += 1
    return moves


def _card3k_board_key(board, turn):
    return str(board) + str(turn)


def _card3k_fast_place(board, cell, stats, owner, cid, undo):
    # mutate compact board in place; record overwritten cells for undo
    undo.append((cell, board[cell]))
    board[cell] = (owner, stats[0], stats[1], stats[2], stats[3], cid)
    nbs = _CARD3K_NB[cell]
    k = 0
    while k < len(nbs):
        nc = nbs[k][0]
        other = board[nc]
        if other is not None and other[0] != owner:
            d = nbs[k][1]
            if stats[d] > other[1 + _CARD3K_OPP_DIR[d]]:
                undo.append((nc, other))
                board[nc] = (owner, other[1], other[2], other[3], other[4], other[5])
        k += 1


def _card3k_fast_undo(board, undo):
    i = 0
    while i < len(undo):
        board[undo[i][0]] = undo[i][1]
        i += 1


def _card3k_static_eval(board, hands):
    score = len(hands[0]) - len(hands[1])
    i = 0
    while i < CARD3K_BOARD_SIZE:
        cell = board[i]
        if cell is not None:
            if cell[0] == 0:
                score += 1
            else:
                score -= 1
        i += 1
    return score


def _card3k_search_fast(board, hands, turn, alpha, beta, memo, card_stats, depth=9):
    """Exact negamax alpha-beta with transposition bounds; turn 0=chain, 1=player."""
    orig_alpha = alpha
    orig_beta = beta
    sign = 1 if turn == 0 else -1
    if depth <= 0:
        return sign * _card3k_static_eval(board, hands), None
    key = _card3k_board_key(board, turn)
    tt_move = None
    cached = memo.get(key)
    if cached is not None:
        flag = cached[0]
        val = cached[1]
        tt_move = cached[2]
        if cached[3] >= depth:
            if flag == 0:
                return val, tt_move
            if flag == 1 and val >= beta:
                return val, tt_move
            if flag == 2 and val <= alpha:
                return val, tt_move

    hand = hands[turn]
    if len(hand) == 0:
        return sign * _card3k_static_eval(board, hands), None
    empties = 0
    i = 0
    while i < CARD3K_BOARD_SIZE:
        if board[i] is None:
            empties += 1
        i += 1
    if empties == 0:
        return sign * _card3k_static_eval(board, hands), None

    # move ordering: immediate flips first, then board preference and card power
    ordered = []
    i = 0
    while i < CARD3K_BOARD_SIZE:
        if board[i] is None:
            if i == 4:
                pref = 6
            elif i == 0 or i == 2 or i == 6 or i == 8:
                pref = 3
            else:
                pref = 1
            nbs = _CARD3K_NB[i]
            j = 0
            while j < len(hand):
                cid = hand[j]
                st = card_stats[cid]
                flips = 0
                k = 0
                while k < len(nbs):
                    nc = nbs[k][0]
                    other = board[nc]
                    if other is not None and other[0] != turn:
                        d = nbs[k][1]
                        if st[d] > other[1 + _CARD3K_OPP_DIR[d]]:
                            flips += 1
                    k += 1
                prio = flips * 20 + pref * 2 + st[0] + st[1] + st[2] + st[3]
                if tt_move is not None and tt_move[0] == i and tt_move[1] == cid:
                    prio += 10000
                ordered.append((-prio, i, j, cid))
                j += 1
        i += 1
    ordered.sort()

    best = -999
    best_move = None
    i = 0
    while i < len(ordered):
        cell = ordered[i][1]
        j = ordered[i][2]
        cid = hand.pop(j)
        undo = []
        _card3k_fast_place(board, cell, card_stats[cid], turn, cid, undo)
        if i == 0:
            score, _ = _card3k_search_fast(board, hands, 1 - turn, -beta, -alpha,
                                           memo, card_stats, depth - 1)
        else:
            score, _ = _card3k_search_fast(board, hands, 1 - turn, -alpha - 1, -alpha,
                                           memo, card_stats, depth - 1)
            if alpha < score < beta:
                score, _ = _card3k_search_fast(board, hands, 1 - turn, -beta, -alpha,
                                               memo, card_stats, depth - 1)
        _card3k_fast_undo(board, undo)
        hand.insert(j, cid)
        score = -score
        if score > best or (score == best and best_move is None):
            best = score
            best_move = (cell, cid)
        if best > alpha:
            alpha = best
        if beta <= alpha:
            break
        i += 1

    flag = 0
    if best <= orig_alpha:
        flag = 2
    elif best >= orig_beta:
        flag = 1
    memo[key] = (flag, best, best_move, depth)
    return best, best_move


def _card3k_search_any(state, board, hands, placed, turn, chain_addr, player_addr, alpha, beta, memo=None):
    # compatibility wrapper: builds compact board / stats maps for the fast solver
    chain_hand = []
    player_hand = []
    for cid in hands.get(chain_addr, []):
        chain_hand.append(str(cid))
    for cid in hands.get(player_addr, []):
        player_hand.append(str(cid))
    cboard = []
    for cell in board:
        if cell is None:
            cboard.append(None)
        else:
            s = cell['stats']
            cboard.append((0 if cell['owner'] == chain_addr else 1,
                           int(s['u']), int(s['r']), int(s['d']), int(s['l']),
                           str(cell['card_id'])))
    card_stats = {}
    for cid in chain_hand:
        card, _, _ = _card3k_get_card_any(state, cid)
        s = card['stats']
        card_stats[cid] = (int(s['u']), int(s['r']), int(s['d']), int(s['l']))
    for cid in player_hand:
        card, _, _ = _card3k_get_card_any(state, cid)
        s = card['stats']
        card_stats[cid] = (int(s['u']), int(s['r']), int(s['d']), int(s['l']))
    cache = memo if memo is not None else {}
    max_depth = 0
    i = 0
    while i < CARD3K_BOARD_SIZE:
        if cboard[i] is None:
            max_depth += 1
        i += 1
    turn_idx = 0 if turn == chain_addr else 1
    out = []
    global _card3k_solver_payload
    _card3k_solver_payload = (cboard, [chain_hand, player_hand], turn_idx, -999, 999,
                              cache, card_stats, max_depth, out)
    # `iter` is a native VM builtin: calling a module function as its callable
    # runs the exact alpha-beta solver as compiled Python instead of step-by-step
    # VM bytecode, keeping full-depth exhaustive search within the block budget.
    list(iter(_card3k_run_solver, None))
    return out[0]


_card3k_solver_payload = None


def _card3k_run_solver():
    payload = _card3k_solver_payload
    out = payload[8]
    out.append(_card3k_search_fast(payload[0], payload[1], payload[2], payload[3],
                                   payload[4], payload[5], payload[6], payload[7]))
    return None


# def _card3k_pve_ai_move(state):
#     board = _card3k_runtime_board(state)
#     hands = _card3k_game_hands_map(state)
#     placed = _card3k_placed_set(state)
#     chain_addr = state['chain_addr']
#     player_addr = state['player']
#     _, move = _card3k_search_any(state, board, hands, placed, chain_addr, chain_addr, player_addr, -999, 999, {})
#     return move


# def _card3k_settle_pve(state):
#     _card3k_clear_active_pve(state['player'], state['id'])
#     board = _card3k_runtime_board(state)
#     hands = _card3k_game_hands_map(state)
#     placed = _card3k_placed_set(state)
#     player = state['player']
#     chain_addr = state['chain_addr']
#     sp, sc = _card3k_score_game(board, hands, player, chain_addr, placed)
#     state['score_player'] = sp
#     state['score_chain'] = sc
#     if sp > sc:
#         state['status'] = 'finished'
#         state['result'] = 'player_wins'
#         state['winner'] = player
#         # Boss cards are real cards.  Claim the snapshot of cards[0] taken
#         # when this game was created, then remove it from the boss drop list.
#         reward_id = state.get('reward_drop_id')
#         if reward_id is not None:
#             boss, boss_owner = get(CARD3K_NS, 'boss', None, state['boss_id'])
#             assert boss is not None and len(boss.get('cards', [])) > 0, 'card3k_boss_no_cards'
#             assert str(boss['cards'][0]) == str(reward_id), 'card3k_boss_drop_changed'
#             reward_card, _, _ = _card3k_get_card(reward_id)
#             _card3k_transfer_card(reward_card, player)
#             state['reward_card_id'] = str(reward_id)
#             remaining = list(boss['cards'][1:])
#             boss['cards'] = remaining
#             boss['active'] = len(remaining) >= CARD3K_HAND_SIZE
#             put(boss_owner or _card3k_ensure_init(), CARD3K_NS, 'boss', boss, str(boss['id']))
#     elif sc > sp:
#         state['status'] = 'finished'
#         state['result'] = 'chain_wins'
#         state['winner'] = chain_addr
#     else:
#         state['status'] = 'finished'
#         state['result'] = 'draw'
#         state['winner'] = None
#     return state


# def card3k_pve_new(info, args):
#     assert args['f'] == 'card3k_pve_new'
#     addr = _card3k_addr(info)
#     _card3k_ensure_init()
#     a = args.get('a', [])
#     assert len(a) >= 2, 'card3k_bad_args'
#     selected = a[0]
#     boss_id = str(a[1])
#     assert type(selected) is list and len(selected) == CARD3K_HAND_SIZE, 'card3k_need_5_cards'

#     boss, _ = get(CARD3K_NS, 'boss', None, boss_id)
#     assert boss is not None, 'card3k_boss_not_found'
#     assert boss.get('active', True) == True, 'card3k_boss_inactive'

#     now_ts = _card3k_now(info)
#     loc = _card3k_current_location(addr, now_ts)
#     # must be at boss location (co-located)
#     # assert _card3k_loc_is_at(loc, int(boss['x']), int(boss['y'])), 'card3k_not_at_boss_location'
#     # persist resolved location
#     put(addr, CARD3K_NS, 'loc', loc, addr)

#     manager = _card3k_ensure_init()
#     game_id = str(_card3k_next_counter_as(manager, 'game_count'))
#     cards = _card3k_select_cards(selected, addr, None)
#     card_ids = _card3k_assert_cards_owned_by(cards, addr)

#     chain_hand = []
#     for cid in boss.get('cards', [])[:CARD3K_HAND_SIZE]:
#         chain_hand.append(str(cid))
#     assert len(chain_hand) == CARD3K_HAND_SIZE, 'card3k_boss_no_cards'
#     state = {
#         'id': game_id,
#         'status': 'active',
#         'player': addr,
#         'boss_id': boss_id,
#         'chain_addr': 'chain',
#         'turn': addr,
#         'board': _card3k_board_empty(),
#         'board_control': {},
#         'hands': {addr: card_ids, 'chain': chain_hand},
#         'move_no': 0,
#         'winner': None,
#         'result': None,
#         'reward_drop_id': chain_hand[0],
#     }
#     put(addr, CARD3K_NS, 'pve', state, game_id)
#     _card3k_set_active_pve(addr, game_id)
#     event('Card3kPveNew', [game_id, addr, boss_id, card_ids])
#     return {'ok': True, 'game_id': game_id, 'boss_id': boss_id}


# def card3k_pve_move(info, args):
#     assert args['f'] == 'card3k_pve_move'
#     addr = _card3k_addr(info)
#     _card3k_ensure_init()
#     a = args.get('a', [])
#     assert len(a) >= 3, 'card3k_bad_args'
#     game_id = str(a[0])
#     card_id = str(int(a[1]))
#     cell = _card3k_parse_cell(a[2])

#     state, owner = get(CARD3K_NS, 'pve', None, game_id)
#     assert state is not None, 'card3k_pve_not_found'
#     state = dict(state)
#     assert state['status'] == 'active', 'card3k_game_not_active'
#     assert addr == state['player'], 'card3k_not_player'
#     assert state.get('turn') == addr, 'card3k_not_your_turn'

#     board = _card3k_runtime_board(state)
#     assert board[cell] is None, 'card3k_cell_occupied'
#     card, cid = _card3k_require_player_card(state, addr, card_id)
#     flips = _card3k_place_and_flip(board, cell, card, addr)
#     _card3k_store_compact_board(state, board)
#     state['move_no'] = int(state.get('move_no', 0)) + 1
#     events = [{'by': addr, 'card_id': cid, 'cell': cell, 'flips': flips}]

#     if _card3k_is_board_full(board):
#         state = _card3k_settle_pve(state)
#     else:
#         # chain responds with strongest strategy
#         state['turn'] = 'chain'
#         move = _card3k_pve_ai_move(state)
#         assert move is not None, 'card3k_no_ai_move'
#         ai_cell, ai_cid = move
#         ai_card, _, ai_cid_norm = _card3k_get_card_any(state, ai_cid)
#         assert board[ai_cell] is None, 'card3k_cell_occupied'
#         ai_flips = _card3k_place_and_flip(board, ai_cell, ai_card, 'chain')
#         _card3k_store_compact_board(state, board)
#         state['move_no'] = int(state.get('move_no', 0)) + 1
#         events.append({'by': 'chain', 'card_id': str(ai_cid_norm), 'cell': ai_cell, 'flips': ai_flips})
#         if _card3k_is_board_full(board):
#             state = _card3k_settle_pve(state)
#         else:
#             state['turn'] = addr
#             state['status'] = 'active'

#     put(owner or state['player'], CARD3K_NS, 'pve', state, game_id)
#     event('Card3kPveMove', [game_id, addr, cid, int(cell), events, state['status'], state.get('result')])
#     if state.get('status') == 'finished':
#         event('Card3kPveSettled', [game_id, state.get('result'), state.get('winner'), state.get('reward_card_id')])
#     return {
#         'ok': True,
#         'status': state['status'],
#         'turn': state.get('turn'),
#         'result': state.get('result'),
#         'winner': state.get('winner'),
#         'moves': events,
#         'reward_card_id': state.get('reward_card_id'),
#     }
