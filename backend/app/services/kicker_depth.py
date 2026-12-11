"""Resolve placekicking duties from a team's last pregame special-teams chart."""

import pandas as pd

from app.services.prediction_history import game_times, normalize_team
from app.services.projection_types import PlayerProjectionRequest


def kicker_chart(depth, schedule, season, week):
    if "dt" in depth:
        games = game_times(schedule, season, week)
        if not games:
            return pd.DataFrame()
        rows = depth.loc[depth.pos_abb.isin(["K", "PK"]) & (depth.pos_grp == "Special Teams")].copy()
        rows["team"] = rows.team.map(normalize_team)
        rows["snapshot"] = pd.to_datetime(rows.dt, utc=True, errors="coerce")
        kickoff = pd.to_datetime(rows.team.map({t: g[1] for t, g in games.items()}), utc=True)
        # A future week's chart may not be published. Do not carry assignments indefinitely.
        rows = rows.loc[(rows.snapshot < kickoff) & (rows.snapshot <= pd.Timestamp.now(tz="UTC"))
                        & (rows.snapshot >= kickoff - pd.Timedelta(days=7))]
        rows = rows.loc[rows.snapshot == rows.groupby("team").snapshot.transform("max")]
        rows = rows.rename(columns={"pos_rank": "depth_team"})
    else:
        rows = depth.loc[(depth.season == season) & (depth.week == week) & (depth.game_type == "REG")
                         & depth.formation.isin(["Special Teams", "SpecialTeams"])
                         & depth.position.isin(["K", "PK"])].rename(columns={"club_code": "team"})
    rows = rows.rename(columns={"gsis_id": "player_id"}).assign(position="K", depth_position="K")
    rows["team"] = rows.team.map(normalize_team)
    rows["depth_team"] = pd.to_numeric(rows.depth_team, errors="coerce")
    fields = ["player_id", "team", "position", "depth_position", "depth_team", "player_name", "espn_id"]
    return rows.reindex(columns=fields).drop_duplicates()


def kicker_starters(depth):
    if depth is None or depth.empty:
        return {}
    first = depth.loc[(depth.position == "K") & (depth.depth_team == 1)]
    return {row.team: row for row in first.loc[~first.team.duplicated(keep=False)].itertuples()
            if pd.notna(row.player_id)}


def weekly_kicker_requests(roster, depth, teams, opponents, season, week):
    starters = kicker_starters(depth)
    active = roster.loc[roster.position == "K"]
    requests = [PlayerProjectionRequest(player_id=str(p.player_id), player_name=p.player_name, team=p.team,
                opponent_team=opponents[p.team], season=season, upcoming_week=week)
                for p in active.itertuples() if p.team not in starters and p.team in teams]
    active_names = {(p.team, p.player_id): p.player_name for p in active.itertuples()}
    for team, p in starters.items():
        if team in teams:
            name = active_names.get((team, p.player_id))
            requests.append(PlayerProjectionRequest(player_id=p.player_id,
                player_name=name or (p.player_name if pd.notna(getattr(p, "player_name", None)) else p.player_id),
                team=team, opponent_team=opponents[team], season=season, upcoming_week=week, depth_team=1,
                use_team_kicking_history=name is None))
    return requests
