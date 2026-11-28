"""Publish a small NFL-only preview in the background, never on page requests."""

from contextlib import closing
from datetime import datetime, timedelta
import sqlite3
from typing import Literal

from pydantic import BaseModel, Field

from app.services.prediction_history import prediction_history, game_times, normalize_team, utc_now
from app.services.performance import logger

FEATURED_PLAYERS = (("Joe Burrow", "QB"), ("Christian McCaffrey", "RB"), ("Davante Adams", "WR"))


class PreviewPlayer(BaseModel):
    name: str
    position: str
    status: Literal["available", "bye", "unavailable"] = "unavailable"
    availability: Literal["active", "out", "reserve", "inactive"] | None = None
    team: str | None = None
    opponent: str | None = None
    points: float | None = Field(default=None, allow_inf_nan=False)
    floor: float | None = Field(default=None, allow_inf_nan=False)
    ceiling: float | None = Field(default=None, allow_inf_nan=False)
    method: str | None = None
    generated_at: datetime | None = None
    kickoff: datetime | None = None


class PublicPreview(BaseModel):
    season: int
    week: int | None = None
    scoring: str = "Full PPR"
    checked_at: datetime | None = None
    stale: bool = False
    players: list[PreviewPlayer]


def empty_preview(season):
    return PublicPreview(season=season, players=[PreviewPlayer(name=name, position=position)
                                               for name, position in FEATURED_PLAYERS])


def read_public_preview(season):
    """Read only the published snapshot. No DB creation, migrations, or inference."""
    path = prediction_history.path
    if not path.exists():
        return empty_preview(season)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='public_preview'").fetchone():
            return empty_preview(season)
        row = db.execute("SELECT payload FROM public_preview WHERE season=?", (season,)).fetchone()
    if row is None:
        return empty_preview(season)
    result = PublicPreview.model_validate_json(row[0])
    # Defense in depth: this is an allowlist, never an arbitrary public player/league feed.
    if result.season != season or [(p.name, p.position) for p in result.players] != list(FEATURED_PLAYERS):
        return empty_preview(season)
    result.stale = result.checked_at is None or utc_now() - result.checked_at > timedelta(minutes=90)
    return result


def prepare_public_preview(service, season, week, schedule, clock=utc_now):
    """Refresh three real forecasts; the history writer enforces the kickoff freeze."""
    from app.services.projection_slate import build_projection_requests

    games = game_times(schedule, season, week)
    if not games:
        raise ValueError("Public preview requires a regular-season schedule.")
    scheduled = schedule[(schedule.season == season) & (schedule.week == week)]
    if "game_type" in scheduled:
        scheduled = scheduled[scheduled.game_type == "REG"]
    scheduled_teams = {normalize_team(team) for column in ("home_team", "away_team") for team in scheduled[column]}
    roster, roster_week = service.data.get_projection_roster(season=season, week=week)
    roster = roster.assign(season=season, week=week, team=roster.team.map(normalize_team))
    opponents = {team: game[0] for team, game in games.items()}
    depth = None
    players, failures, saved = [], [], 0

    def saved_player(name, position):
        # Only NFL-wide rows are eligible, even if the same player has a private league forecast.
        with prediction_history.connect() as db:
            row = db.execute("""SELECT * FROM predictions WHERE scope='weekly' AND season=? AND week=?
                AND player_name=? AND position=? ORDER BY generated_at DESC LIMIT 1""",
                (season, week, name, position)).fetchone()
        if row is None:
            return None
        return PreviewPlayer(name=name, position=position, status="available", team=row["team"],
            opponent=row["opponent_team"], points=row["predicted_points"], floor=row["floor_points"],
            ceiling=row["ceiling_points"], method=row["projection_method"],
            generated_at=row["generated_at"], kickoff=row["kickoff"])

    for name, position in FEATURED_PLAYERS:
        previous = saved_player(name, position)
        if previous is not None and previous.kickoff <= clock():
            players.append(previous)
            continue
        rows = roster[(roster.player_name == name) & (roster.position == position)]
        player = PreviewPlayer(name=name, position=position)
        if rows.empty:
            # The projection roster contains only ACT players. Retain the public
            # roster's reason for excluding a featured player, without guessing an injury.
            raw = getattr(service.data, "weekly_rosters", None)
            if raw is not None and {"season", "week", "player_name", "position", "team", "status"}.issubset(raw.columns):
                inactive = raw[(raw.season == season) & (raw.week == roster_week)
                               & (raw.player_name == name) & (raw.position == position)]
                if len(inactive) == 1:
                    code = str(inactive.iloc[0].status).strip().upper()
                    if code and code not in {"ACT", "NAN", "NONE", "<NA>"}:
                        player = previous or player
                        player.availability = {"RES": "reserve", "OUT": "out", "O": "out"}.get(code, "inactive")
                        player.team = player.team or normalize_team(inactive.iloc[0].team)
                        game = games.get(player.team)
                        if game is not None and player.kickoff is None:
                            player.opponent, player.kickoff, _ = game
                        players.append(player)
                        continue
        if len(rows) == 1:
            player.availability = "active"
            player.team = normalize_team(rows.iloc[0].team)
            game = games.get(player.team)
            if game is None:
                player.status = "bye" if player.team not in scheduled_teams else "unavailable"
            else:
                player.opponent, player.kickoff, _ = game
                if clock() < player.kickoff:
                    try:
                        if depth is None:
                            depth = service.data.get_week_depth_chart(season=season, week=week)
                        # Rank the full positional depth chart before selecting the featured player.
                        requests = [request for request in build_projection_requests(roster, opponents, position, depth)
                                    if request.player_id == str(rows.iloc[0].player_id)]
                        if requests:
                            result = service.project_requests(position, requests)
                            saved += prediction_history.record(season=season, week=week, schedule=schedule,
                                generated_at=result.generated_at, model_revision=service.model_revision,
                                model_hashes=getattr(service, "model_hashes", {}), samples=[{
                                    "player_id": item.request.player_id, "player_name": name, "position": position,
                                    "team": item.request.team, "opponent_team": item.request.opponent_team,
                                    "predicted_points": item.predicted_points, "projection_method": item.projection_method,
                                } for item in result.projections])
                    except Exception as error:
                        logger.warning("Public preview position=%s failed type=%s", position, type(error).__name__)
                        failures.append(position)
                player = saved_player(name, position) or player
                player.availability = "active"
        selected = previous if previous is not None and player.status == "unavailable" else player
        selected.availability = player.availability
        players.append(selected)

    snapshot = PublicPreview(season=season, week=week, checked_at=clock(), players=players)
    # Stored in the same durable Docker volume as history; publish all three atomically.
    with prediction_history.connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS public_preview (season INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("INSERT INTO public_preview VALUES (?,?) ON CONFLICT(season) DO UPDATE SET payload=excluded.payload",
                   (season, snapshot.model_dump_json()))
    if failures:
        raise RuntimeError("Some public forecasts could not be refreshed.")
    return {"saved_count": saved}
