"""Grade pregame and live probabilities against the final league score."""

from datetime import datetime, timedelta

import pytz

from app.services.league_scoring import LEAGUE_SCORING
from app.services.matchup_timeline import INTERVAL


EASTERN = pytz.timezone("America/New_York")
SUNDAY_CHECKPOINTS = {13: "Sunday 1:30 PM ET", 16: "Sunday 4:30 PM ET", 20: "Sunday 8:30 PM ET"}


def observed_time(observed):
    try:
        stamp = datetime.fromisoformat(observed)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


def sunday_checkpoint(stamp):
    if stamp is None:
        return None
    local = stamp.astimezone(EASTERN)
    if local.weekday() != 6 or local.hour not in SUNDAY_CHECKPOINTS:
        return None
    cutoff = local.replace(minute=30, second=0, microsecond=0)
    if cutoff - timedelta(minutes=15) <= local <= cutoff:
        return SUNDAY_CHECKPOINTS[local.hour], cutoff.timestamp()
    return None


def metrics(label, samples):
    count = len(samples)
    favorites = [(p, won) for p, won in samples if p != .5]
    return dict(label=label, graded=count,
                brier=sum((p - won) ** 2 for p, won in samples) / count if count else None,
                favorite_wins=sum((p > .5) == won for p, won in favorites),
                favorites=len(favorites))


def calibration_bands(samples):
    groups = {lower: [] for lower in range(50, 100, 10)}
    for p, won in samples:
        if p == .5:
            continue
        chance = round(100 * max(p, 1 - p), 6)
        groups[min(90, int(chance // 10) * 10)].append((chance, (p > .5) == won))
    return [dict(lower_pct=lower, count=len(items), wins=sum(win for _, win in items),
                 mean_forecast_pct=sum(chance for chance, _ in items) / len(items) if items else None)
            for lower, items in groups.items()]


def matchup_accuracy(history, league, season, week):
    with history.connect() as db:
        finals, live, pregame = {}, {}, {}
        first_final_at = {}
        checkpoints = {label: {} for label in SUNDAY_CHECKPOINTS.values()}
        params = (league, season, LEAGUE_SCORING) + ((week,) if week else ())
        filters = "season=? AND scoring_basis=?" + (" AND week=?" if week else "")
        def available(table):
            return any(row[1] == "scoring_basis" for row in db.execute(f"PRAGMA table_info({table})"))
        if available("matchup_timeline"):
            rows = db.execute(f"""SELECT week, home, away, final, home_score, away_score, home_pct, bucket, observed
                FROM matchup_timeline WHERE league=? AND {filters} ORDER BY bucket""", params)
            for w, home, away, final, home_score, away_score, pct, bucket, observed in rows:
                first, second = sorted((home, away))
                key = (w, first, second)
                if final and home_score is not None and away_score is not None:
                    if key not in first_final_at:
                        stamp = observed_time(observed)
                        first_final_at[key] = stamp.timestamp() if stamp else bucket * INTERVAL.total_seconds()
                    finals[key] = (None if home_score == away_score else (home_score > away_score) == (home == first), bucket)
                elif not final and key not in first_final_at and pct is not None and 0 <= pct <= 100:
                    probability = (pct if home == first else 100 - pct) / 100
                    live.setdefault(key, (probability, bucket))
                    checkpoint = sunday_checkpoint(observed_time(observed))
                    if checkpoint:
                        label, cutoff = checkpoint
                        checkpoints[label][key] = (probability, cutoff)
        if available("matchup_pregame"):
            rows = db.execute(f"""SELECT week,team1,team2,pct1 FROM matchup_pregame WHERE league_id=?
                AND {filters} AND julianday(observed)<julianday(cutoff) AND pct1 BETWEEN 0 AND 100""", params)
            pregame = {(w, team1, team2): pct / 100 for w, team1, team2, pct in rows}
    pre, first_live = [], []
    for key, (won, final_bucket) in finals.items():
        if won is None:
            continue
        if key in pregame:
            pre.append((pregame[key], won))
        if key in live and live[key][1] < final_bucket:
            first_live.append((live[key][0], won))
    report = [metrics("Pregame", pre), metrics("First live update", first_live)]
    for label, candidates in checkpoints.items():
        samples = [(p, finals[key][0]) for key, (p, cutoff) in candidates.items()
                   if key in finals and finals[key][0] is not None and cutoff < first_final_at[key]]
        report.append({**metrics(label, samples), "bands": calibration_bands(samples)})
    return report
