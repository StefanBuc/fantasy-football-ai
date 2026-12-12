"""Durable pregame predictions. This database is never expired or cache-pruned."""

from contextlib import contextmanager
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import sqlite3

import pandas as pd

from app.config.model_config import SELECTED_PYTORCH_MODEL_VERSIONS
from app.services.performance import logger
from app.services.projection_ranges import estimate_range
from app.services.espn_benchmark import SCORING_BY_POSITION
from app.services.kicker_identity import normalize_kicker_name
from app.services.accuracy_insights import insights, range_result, paired
from app.services.league_scoring import LEAGUE_SCORING, RANGE_NOTE


SCORING = "Full PPR for QB/RB/WR/TE; app K/DST scoring (not custom ESPN scoring)."
BENCHMARK_GAME_FIELDS = ("week", "position", "player_id", "team", "opponent_team", "kickoff")
LEAGUE_HISTORY_NOTE = ("New league forecasts are graded against ESPN's final points in this league. "
                      "Older forecasts retain their original app scoring.")


def scored_row(row):
    """Expose league values together. Original app benchmarks remain available to NFL-wide history."""
    row["scoring_basis"] = "app"
    points = row.get("league_points")
    if points is None:
        return row
    for field in ("floor_points", "ceiling_points"):
        if row[field] is not None:
            row[field] = points + (row[field] - row["predicted_points"]) * row["league_scale"]
    if row["floor_points"] is not None:
        row["range_note"] = RANGE_NOTE
    row.update(predicted_points=points, scoring_basis=LEAGUE_SCORING, espn_scoring=LEAGUE_SCORING,
               espn_predicted_points=row["league_benchmark"], espn_recorded_at=row["league_benchmark_at"])
    return row


def utc_now():
    return datetime.now(timezone.utc)


def ensure_matchup_column(db, table, column, definition):
    def has_column():
        return any(row[1] == column for row in db.execute(f"PRAGMA table_info({table})"))
    if not has_column():
        try:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        except sqlite3.OperationalError:
            if not has_column():
                raise


def ensure_matchup_scoring_column(db, table):
    """Tag observations from before league scoring was introduced."""
    ensure_matchup_column(db, table, "scoring_basis", "TEXT NOT NULL DEFAULT 'app'")


def normalize_team(team):
    value = str(team or "").upper().removeprefix("TEAM:")
    return {"LAR": "LA", "WSH": "WAS"}.get(value, value)


def frozen_player(rows, position, player_id, team, espn_id):
    team = normalize_team(team)
    key = normalize_team(player_id) if position == "DST" else str(player_id)
    row = rows.get((position, key))
    if row is None and position == "K":
        legacy = rows.get((position, f"TEAM:{team}"))
        if legacy and espn_id is not None and legacy.get("league_espn_id") == espn_id:
            row = legacy
    if row and row["team"] == team and row.get("league_espn_id") in (None, espn_id):
        return row
    return None


def game_times(schedule, season, week):
    """nflverse gameday/gametime are Eastern time, including overseas games."""
    required = {"season", "week", "home_team", "away_team", "gameday", "gametime"}
    if schedule is None or not required.issubset(schedule.columns):
        return {}
    games = schedule[(schedule.season == season) & (schedule.week == week)]
    if "game_type" in games:
        games = games[games.game_type == "REG"]
    result = {}
    for game in games.to_dict("records"):
        try:
            kickoff = pd.Timestamp(f"{game['gameday']} {game['gametime']}")
            if pd.isna(kickoff):
                continue
            kickoff = kickoff.tz_localize("America/New_York").tz_convert("UTC").to_pydatetime()
        except (ValueError, TypeError):
            continue  # Unknown kickoff: never guess whether a prediction is pregame.
        home, away = normalize_team(game["home_team"]), normalize_team(game["away_team"])
        result[home] = (away, kickoff, game)
        result[away] = (home, kickoff, game)
    return result


class PredictionHistory:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("""CREATE TABLE IF NOT EXISTS predictions (
                scope TEXT NOT NULL, season INTEGER NOT NULL, week INTEGER NOT NULL,
                player_id TEXT NOT NULL, player_name TEXT, position TEXT NOT NULL,
                team TEXT NOT NULL, opponent_team TEXT NOT NULL,
                predicted_points REAL NOT NULL, projection_method TEXT NOT NULL,
                model_version TEXT NOT NULL, model_revision TEXT NOT NULL,
                generated_at TEXT NOT NULL, recorded_at TEXT NOT NULL, kickoff TEXT NOT NULL,
                actual_points REAL, actual_updated_at TEXT,
                PRIMARY KEY(scope, season, week, position, player_id)
            )""")
            range_columns = {"floor_points": "REAL", "ceiling_points": "REAL",
                             "range_note": "TEXT", "range_revision": "TEXT",
                             "espn_predicted_points": "REAL", "espn_scoring": "TEXT", "espn_recorded_at": "TEXT",
                             "roster_category": "TEXT", "roster_recorded_at": "TEXT",
                             "league_points": "REAL", "league_scale": "REAL", "league_espn_id": "INTEGER",
                             "league_benchmark": "REAL", "league_benchmark_at": "TEXT",
                             "ungraded_status": "TEXT"}
            existing = {row[1] for row in connection.execute("PRAGMA table_info(predictions)")}
            if not set(range_columns).issubset(existing):
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    existing = {row[1] for row in connection.execute("PRAGMA table_info(predictions)")}
                    for name, kind in range_columns.items():
                        if name not in existing:
                            connection.execute(f"ALTER TABLE predictions ADD COLUMN {name} {kind}")
            with connection:
                yield connection
        finally:
            connection.close()

    def record(self, *, season, week, samples, schedule, generated_at,
               model_revision, scope="weekly", model_hashes=None):
        games = game_times(schedule, season, week)
        if not games or generated_at.tzinfo is None:
            return 0
        # Take the clock after acquiring the write lock, not before waiting for it.
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = utc_now()
            generated_at = generated_at.astimezone(timezone.utc)
            if generated_at > now:
                return 0
            saved = 0
            for sample in samples:
                position = sample["position"].upper().replace("D/ST", "DST")
                player_id = sample.get("player_id")
                points = sample.get("predicted_points")
                team = normalize_team(sample.get("team"))
                game = games.get(team)
                if (not player_id or position not in SELECTED_PYTORCH_MODEL_VERSIONS
                        or points is None or not math.isfinite(points) or game is None):
                    continue
                opponent, kickoff, _ = game
                if (now >= kickoff or generated_at >= kickoff
                        or normalize_team(sample.get("opponent_team")) != opponent):
                    continue
                if position == "DST":
                    player_id = normalize_team(player_id)
                elif position == "K" and not str(player_id).startswith("TEAM:"):
                    # Keep a pre-existing legacy key for this same player/week.
                    # Corrected PK mappings must not create a second accuracy row.
                    legacy = connection.execute("""SELECT player_id,player_name FROM predictions
                        WHERE scope=? AND season=? AND week=? AND position='K' AND player_id=?""",
                        (scope, season, week, f"TEAM:{team}")).fetchone()
                    if (legacy is not None and normalize_kicker_name(sample.get("player_name"))
                            and normalize_kicker_name(legacy["player_name"]) == normalize_kicker_name(sample.get("player_name"))):
                        player_id = legacy["player_id"]
                bounds = estimate_range(points, position, sample.get("projection_method") or "model", model_hashes or {})
                if sample.get("is_on_bye") or sample.get("availability") == "unavailable":
                    bounds.update(floor_points=None, ceiling_points=None,
                                  range_note="Range unavailable for an availability-adjusted projection.")
                espn_points = sample.get("espn_predicted_points")
                scoring = SCORING_BY_POSITION[position]
                standardized = sample.get("standard_benchmark")
                if standardized is not None:
                    espn_points = standardized
                has_espn = ((standardized is not None or sample.get("espn_scoring") == scoring) and isinstance(espn_points, (int, float))
                            and math.isfinite(espn_points))
                if has_espn:
                    # A cached AI generation may be older than the archived AI.
                    # Preserve that AI forecast but still capture a fresh ESPN observation.
                    connection.execute("""UPDATE predictions SET espn_predicted_points=?,espn_scoring=?,espn_recorded_at=?
                        WHERE scope=? AND season=? AND week=? AND position=? AND player_id=?
                            AND team=? AND opponent_team=? AND kickoff=? AND kickoff>?
                            AND actual_points IS NULL AND (espn_recorded_at IS NULL OR espn_recorded_at<=?)""",
                        (float(espn_points), scoring, now.isoformat(), scope, season, week, position, str(player_id),
                         team, opponent, kickoff.isoformat(), now.isoformat(), now.isoformat()))
                category = sample.get("roster_category") if scope.startswith("espn:") else None
                if category not in {"starter", "bench", "free_agent"}:
                    category = None
                if category is not None:
                    # Lineup observations can be newer than cached AI output.
                    # Freeze them at kickoff using the same game identity as the forecast.
                    connection.execute("""UPDATE predictions SET roster_category=?,roster_recorded_at=?
                        WHERE scope=? AND season=? AND week=? AND position=? AND player_id=?
                            AND team=? AND opponent_team=? AND kickoff=? AND kickoff>?
                            AND actual_points IS NULL AND (roster_recorded_at IS NULL OR roster_recorded_at<=?)""",
                        (category, now.isoformat(), scope, season, week, position, str(player_id),
                         team, opponent, kickoff.isoformat(), now.isoformat(), now.isoformat()))
                values = (
                    scope, season, week, str(player_id), sample.get("player_name"), position,
                    team, opponent, float(points), sample.get("projection_method") or "model",
                    f"{position}_model_v{SELECTED_PYTORCH_MODEL_VERSIONS[position]}",
                    model_revision, generated_at.isoformat(), now.isoformat(), kickoff.isoformat(),
                    bounds["floor_points"], bounds["ceiling_points"], bounds["range_note"], bounds["range_revision"],
                    float(espn_points) if has_espn else None, scoring if has_espn else None,
                    now.isoformat() if has_espn else None,
                    category, now.isoformat() if category is not None else None,
                    sample.get("league_points"), sample.get("league_scale"), sample.get("espn_id") if "league_points" in sample else None,
                    sample.get("league_benchmark"), now.isoformat() if sample.get("league_benchmark") is not None else None,
                )
                cursor = connection.execute("""INSERT INTO predictions (
                    scope, season, week, player_id, player_name, position, team, opponent_team,
                    predicted_points, projection_method, model_version, model_revision,
                    generated_at, recorded_at, kickoff, floor_points, ceiling_points, range_note, range_revision,
                    espn_predicted_points, espn_scoring, espn_recorded_at, roster_category, roster_recorded_at,
                    league_points,league_scale,league_espn_id,league_benchmark,league_benchmark_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(scope,season,week,position,player_id) DO UPDATE SET
                        player_name=excluded.player_name, team=excluded.team,
                        opponent_team=excluded.opponent_team,
                        predicted_points=excluded.predicted_points,
                        projection_method=excluded.projection_method,
                        model_version=excluded.model_version, model_revision=excluded.model_revision,
                        generated_at=excluded.generated_at, recorded_at=excluded.recorded_at,
                        ungraded_status=NULL,
                        kickoff=excluded.kickoff, floor_points=excluded.floor_points,
                        ceiling_points=excluded.ceiling_points, range_note=excluded.range_note,
                        range_revision=excluded.range_revision,
                        league_points=excluded.league_points, league_scale=excluded.league_scale,
                        league_espn_id=excluded.league_espn_id,
                        league_benchmark=CASE WHEN excluded.league_benchmark IS NULL AND predictions.kickoff=excluded.kickoff
                            AND predictions.team=excluded.team THEN predictions.league_benchmark ELSE excluded.league_benchmark END,
                        league_benchmark_at=CASE WHEN excluded.league_benchmark IS NULL AND predictions.kickoff=excluded.kickoff
                            AND predictions.team=excluded.team THEN predictions.league_benchmark_at ELSE excluded.league_benchmark_at END,
                        espn_predicted_points=CASE WHEN predictions.team=excluded.team AND predictions.opponent_team=excluded.opponent_team
                            AND predictions.kickoff=excluded.kickoff THEN predictions.espn_predicted_points ELSE excluded.espn_predicted_points END,
                        espn_scoring=CASE WHEN predictions.team=excluded.team AND predictions.opponent_team=excluded.opponent_team
                            AND predictions.kickoff=excluded.kickoff THEN predictions.espn_scoring ELSE excluded.espn_scoring END,
                        espn_recorded_at=CASE WHEN predictions.team=excluded.team AND predictions.opponent_team=excluded.opponent_team
                            AND predictions.kickoff=excluded.kickoff THEN predictions.espn_recorded_at ELSE excluded.espn_recorded_at END,
                        roster_category=CASE WHEN predictions.team=excluded.team AND predictions.opponent_team=excluded.opponent_team
                            AND predictions.kickoff=excluded.kickoff THEN predictions.roster_category ELSE excluded.roster_category END,
                        roster_recorded_at=CASE WHEN predictions.team=excluded.team AND predictions.opponent_team=excluded.opponent_team
                            AND predictions.kickoff=excluded.kickoff THEN predictions.roster_recorded_at ELSE excluded.roster_recorded_at END
                    WHERE predictions.kickoff > excluded.recorded_at
                        AND (predictions.league_points IS NULL OR excluded.league_points IS NOT NULL OR predictions.kickoff!=excluded.kickoff)
                        AND predictions.generated_at <= excluded.generated_at
                        AND predictions.actual_points IS NULL""", values)
                if "league_points" not in sample or sample["league_points"] is not None:
                    saved += cursor.rowcount
                if not cursor.rowcount and sample.get("league_benchmark") is not None:
                    connection.execute("""UPDATE predictions SET league_benchmark=?, league_benchmark_at=?
                        WHERE scope=? AND season=? AND week=? AND position=? AND player_id=?
                        AND league_espn_id=? AND league_points IS NOT NULL AND actual_points IS NULL
                        AND kickoff=? AND kickoff>? AND team=? AND opponent_team=?
                        AND (league_benchmark_at IS NULL OR league_benchmark_at<=?)""",
                        (sample["league_benchmark"], now.isoformat(), scope, season, week, position, str(player_id),
                         sample.get("espn_id"), kickoff.isoformat(), now.isoformat(), team, opponent, now.isoformat()))
            return saved

    def rows(self, season, scope):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM predictions WHERE season=? AND scope=? ORDER BY week DESC, position, player_id",
                (season, scope),
            )]

    def week_records(self, season, week, scope):
        with self.connect() as connection:
            return {(row["position"], row["player_id"]): scored_row(dict(row)) for row in connection.execute(
                "SELECT * FROM predictions WHERE season=? AND week=? AND scope=?", (season, week, scope))}

    def update_actuals(self, results, ungraded=()):
        with self.connect() as connection:
            connection.executemany("""UPDATE predictions SET ungraded_status=?
                WHERE scope=? AND season=? AND week=? AND position=? AND player_id=? AND actual_points IS NULL""",
                ((status, *key) for key, status in ungraded))
            for key, points in results:
                connection.execute("""UPDATE predictions SET actual_points=?, actual_updated_at=?, ungraded_status=NULL
                    WHERE scope=? AND season=? AND week=? AND position=? AND player_id=?""",
                    (points, utc_now().isoformat(), *key))

    def weekly_benchmarks(self, season, rows):
        """Attach an archived, app-scored ESPN observation for the exact NFL player-game."""
        # Only the standardized benchmark and its original timestamp cross scopes.
        # The weekly AI forecast, published actual, and roster metadata stay independent.
        with self.connect() as connection:
            candidates = connection.execute("""SELECT e.week,e.position,e.player_id,e.team,e.opponent_team,e.kickoff,
                       e.espn_predicted_points,e.espn_scoring,e.espn_recorded_at
                FROM predictions e JOIN predictions w
                  ON w.scope='weekly' AND w.season=e.season AND w.week=e.week
                 AND w.position=e.position AND w.player_id=e.player_id AND w.team=e.team
                 AND w.opponent_team=e.opponent_team AND w.kickoff=e.kickoff
                WHERE e.season=? AND e.scope LIKE 'espn:%' AND e.espn_predicted_points IS NOT NULL
                  AND e.player_id NOT LIKE 'TEAM:%'""", (season,))
            latest = {}
            for candidate in candidates:
                observation = dict(candidate)
                if not paired(observation):
                    continue
                key = tuple(observation[field] for field in BENCHMARK_GAME_FIELDS)
                observed = datetime.fromisoformat(observation["espn_recorded_at"])
                prior = latest.get(key)
                if prior is None or observed > prior[0]:
                    latest[key] = (observed, observation)
                elif observed == prior[0] and prior[1] and prior[1]["espn_predicted_points"] != observation["espn_predicted_points"]:
                    latest[key] = (observed, None)  # Conflicting observations at the same instant.

        for row in rows:
            match = latest.get(tuple(row[field] for field in BENCHMARK_GAME_FIELDS))
            if match and match[1] and (not paired(row) or match[0] > datetime.fromisoformat(row["espn_recorded_at"])):
                for field in ("espn_predicted_points", "espn_scoring", "espn_recorded_at"):
                    row[field] = match[1][field]

    def report(self, season, scope, week=None, position=None, limit=100, offset=0, roster_category=None,
               result_status=None):
        rows = self.rows(season, scope)
        if scope == "weekly" and rows:
            self.weekly_benchmarks(season, rows)
        if scope.startswith("espn:"):
            rows = [scored_row(row) for row in rows if row["league_espn_id"] is None or row["league_points"] is not None]
        for row in rows:
            row["result_status"] = "graded" if row["actual_points"] is not None else row["ungraded_status"] or "pending"
        if result_status:
            rows = [row for row in rows if row["result_status"] == result_status]
        trend_rows = [row for row in rows if position is None or row["position"] == position]
        coverage_rows = [row for row in trend_rows if week is None or row["week"] == week]
        known = sum(row.get("roster_category") is not None for row in coverage_rows)
        if roster_category is not None:
            trend_rows = [row for row in trend_rows if (row.get("roster_category") or "unknown") == roster_category]
        filtered = [row for row in trend_rows if week is None or row["week"] == week]

        def metrics(items):
            errors = [row["predicted_points"] - row["actual_points"]
                      for row in items if row["actual_points"] is not None]
            return {"saved": len(items), "scored": len(errors),
                    **{status: sum(row["result_status"] == status for row in items)
                       for status in ("pending", "did_not_play", "unresolved")},
                    "mae": sum(abs(error) for error in errors) / len(errors) if errors else None,
                    "bias": sum(errors) / len(errors) if errors else None}

        for row in filtered:
            row["error"] = (row["predicted_points"] - row["actual_points"]
                            if row["actual_points"] is not None else None)
            row["range_result"] = range_result(row)
            row["espn_error"] = row["espn_predicted_points"] - row["actual_points"] if paired(row) and row["actual_points"] is not None else None
        return {
            "season": season, "scoring": LEAGUE_HISTORY_NOTE if scope.startswith("espn:") else SCORING, "summary": metrics(filtered),
            "roster_coverage": {"total": len(coverage_rows), "recorded": known,
                                "unknown": len(coverage_rows) - known},
            **insights(filtered),
            "by_position": [{"position": value, **metrics([row for row in filtered if row["position"] == value])}
                            for value in ("QB", "RB", "WR", "TE", "K", "DST")],
            "by_model": [{"model_version": version, "model_revision": revision, "projection_method": method,
                          **metrics([row for row in filtered if
                                     (row["model_version"], row["model_revision"], row["projection_method"])
                                     == (version, revision, method)])}
                         for version, revision, method in sorted({
                             (row["model_version"], row["model_revision"], row["projection_method"])
                             for row in filtered})],
            "weekly_trend": [{"week": value, **metrics([row for row in trend_rows if row["week"] == value])}
                             for value in sorted({row["week"] for row in trend_rows})],
            "records": filtered[offset:offset + limit], "limit": limit, "offset": offset,
        }


prediction_history = PredictionHistory(Path(os.environ.get(
    "FANTASY_HISTORY_PATH",
    str(Path(__file__).resolve().parents[2] / "data" / "predictions.sqlite3"),
)))


def record_predictions(service, *, season, week, samples, generated_at, scope="weekly",
                       strict=False, schedule=None):
    """History failure should not hide usable projections; reads surface DB errors."""
    if not samples:
        return 0
    try:
        return prediction_history.record(
            season=season, week=week, samples=samples,
            schedule=(schedule if schedule is not None else
                      getattr(getattr(service, "data", None), "schedule", None)), generated_at=generated_at,
            model_revision=getattr(service, "model_revision", "unknown"), scope=scope,
            model_hashes=getattr(service, "model_hashes", {}),
        )
    except (OSError, sqlite3.Error) as error:
        if strict:
            raise
        logger.warning("Cannot save prediction history: %s", error)
        return 0
