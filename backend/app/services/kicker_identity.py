"""Conservative player identity matching for legacy team-keyed kicker forecasts."""

import unicodedata


def normalize_kicker_name(name):
    if not isinstance(name, str):
        return ""
    return "".join(character for character in unicodedata.normalize("NFKD", name).casefold()
                   if character.isalnum())


def kicker_name_ids(id_map):
    """Directory-provided full-name aliases; never guess a player from their team."""
    if not {"player_name", "player_id", "position"}.issubset(id_map.columns):
        raise ValueError("Player directory is missing kicker identity fields.")
    names = {}
    for row in id_map.itertuples(index=False):
        if str(row.position).upper() not in {"K", "PK"}:
            continue
        player_id = str(row.player_id)
        if not player_id or player_id.lower() in {"nan", "none", "<na>"}:
            continue
        for alias in (row.player_name, getattr(row, "merge_name", None)):
            name = normalize_kicker_name(alias)
            if name:
                names.setdefault(name, set()).add(player_id)
    return {name: next(iter(ids)) for name, ids in names.items() if len(ids) == 1}
