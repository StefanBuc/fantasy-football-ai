"""Compare the net change to the starter group, including FLEX moves and waiver adds."""

import json
import sqlite3
from collections import defaultdict

from app.services.lineup_optimizer import normalize_slot
from app.services.performance import logger
from app.services.prediction_history import prediction_history, utc_now


def advised_swaps(result):
    """Pair new starters with the players leaving the lineup, following any FLEX moves."""
    previous = defaultdict(list)
    following = defaultdict(list)
    for change in result["changes"]:
        if change.action in ("move", "bench"):
            previous[normalize_slot(change.player.current_slot)].append(change.player)
    for entry in result["lineup"]:
        if entry.action in ("move", "start", "add"):
            following[entry.slot].append(entry.player)

    def projection(player):
        return player.predicted_points if player.predicted_points is not None else float("-inf")

    displaced = {}
    for slot, players in following.items():
        # Match the order shown for repeated RB/WR slots on the recommendation screen.
        for after, before in zip(sorted(players, key=projection, reverse=True),
                                 sorted(previous[slot], key=projection, reverse=True)):
            displaced[after.espn_id] = before.espn_id
    moved = {change.player.espn_id for change in result["changes"] if change.action == "move"}
    swaps = []
    for entry in result["lineup"]:
        if entry.action in ("start", "add"):
            replaces = displaced.get(entry.player.espn_id)
            while replaces in moved:
                replaces = displaced.get(replaces)
            swaps.append(dict(source="free_agent" if entry.action == "add" else "bench",
                              starter=entry.player.espn_id, replaced=replaces))
    return swaps


def track_recommendation(league, season, team, week, result, *, history=None):
    history = history or prediction_history
    incoming = [entry.player for entry in result["lineup"] if entry.action in ("start", "add")]
    outgoing = [change.player for change in result["changes"] if change.action == "bench"]
    changed = incoming + outgoing
    try:
        with history.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS optimizer_advice(
                league INTEGER, season INTEGER, team INTEGER, week INTEGER, signature TEXT,
                observed TEXT NOT NULL, starters TEXT NOT NULL, reserves TEXT NOT NULL, projected REAL,
                PRIMARY KEY(league,season,team,week,signature))""")
            db.execute("""CREATE TABLE IF NOT EXISTS optimizer_swaps(
                league INTEGER, season INTEGER, team INTEGER, week INTEGER, signature TEXT,
                swaps TEXT NOT NULL, PRIMARY KEY(league,season,team,week,signature))""")
            now = utc_now()
            if changed and any(not p.is_on_bye for p in changed) and all(
                    p.is_on_bye or (p.kickoff_at and p.kickoff_at > now) for p in changed):
                signature = json.dumps([sorted(p.espn_id for p in group) for group in (incoming, outgoing)])
                groups = [json.dumps([(p.espn_id, p.player_name, p.is_on_bye) for p in group])
                          for group in (incoming, outgoing)]
                key = (league, season, team, week, signature)
                saved = db.execute("INSERT OR IGNORE INTO optimizer_advice VALUES(?,?,?,?,?,?,?,?,?)",
                                   (*key, now.isoformat(), *groups, result["improvement"]))
                if saved.rowcount:
                    db.execute("INSERT INTO optimizer_swaps VALUES(?,?,?,?,?,?)",
                               (*key, json.dumps(advised_swaps(result))))
            rows = db.execute("""SELECT week,starters,reserves,projected,swaps FROM optimizer_advice
                LEFT JOIN optimizer_swaps USING(league,season,team,week,signature)
                WHERE league=? AND season=? AND team=? ORDER BY observed DESC LIMIT 20""",
                              (league, season, team)).fetchall()
            if not rows:
                return []
            scores = {(w, player): score for w, player, score in db.execute("""SELECT week,league_espn_id,
                MIN(actual_points) FROM predictions WHERE scope=? AND season=? AND league_points IS NOT NULL
                AND actual_points IS NOT NULL GROUP BY week,league_espn_id HAVING MIN(actual_points)=MAX(actual_points)""",
                (f"espn:{league}", season))}
        outcomes = []
        for w, starters, reserves, projected, swaps in rows:
            added, removed = json.loads(starters), json.loads(reserves)
            points = {player: 0 if bye else scores.get((w, player)) for player, _, bye in added + removed}
            actual = None if None in points.values() else sum(points[p[0]] for p in added) - sum(points[p[0]] for p in removed)
            moves = json.loads(swaps) if swaps is not None else None
            for move in moves or []:
                after = points[move["starter"]]
                before = points[move["replaced"]] if move["replaced"] is not None else 0
                move["actual"] = after - before if after is not None and before is not None else None
            outcomes.append(dict(week=w, starts=[p[1] for p in added], benches=[p[1] for p in removed],
                                 projected=projected, actual=actual, moves=moves))
        return outcomes
    except (sqlite3.Error, OSError):
        logger.exception("Optimizer recommendation history unavailable")
        return None
