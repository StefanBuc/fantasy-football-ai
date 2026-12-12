from espn_api.football import League
from espn_api.requests.espn_requests import EspnFantasyRequests


# espn-api 0.46 maps PYPG, RYPG and REYPG to the same names as total
# yards (3, 24, 42). ESPN can project fractional games, so the rates
# can be twice the totals. Discard them before Player collapses the IDs.
YARDS_PER_GAME_IDS = ("22", "40", "61")


def _normalize_weekly_stats(entry):
    player = entry.get("playerPoolEntry", entry).get("player", {})
    for row in player.get("stats", []):
        stats = row.get("stats")
        if row.get("scoringPeriodId") and isinstance(stats, dict):
            for key in YARDS_PER_GAME_IDS:
                stats.pop(key, None)


class WeeklyStatRequests(EspnFantasyRequests):
    def league_get(self, params=None, headers=None, extend=""):
        data = super().league_get(params=params, headers=headers, extend=extend)
        for team in data.get("teams", []):
            for entry in team.get("roster", {}).get("entries", []):
                _normalize_weekly_stats(entry)
        for entry in data.get("players", []):
            _normalize_weekly_stats(entry)
        return data


def get_league(league_id, year = 2026, espn_s2 = None, swid = None):
    from app.services.espn_connection_cache import espn_connection_cache

    def load():
        league = League(league_id=league_id, year=year, espn_s2=espn_s2, swid=swid, fetch_league=False)
        league.espn_request = WeeklyStatRequests(
            sport="nfl", year=year, league_id=league_id, cookies=league.espn_request.cookies, logger=league.logger,
        )
        league.fetch_league()
        return league

    return espn_connection_cache.get(league_id, year, espn_s2, swid, load)

def find_team(league, team_id):
    return next(
        team for team in league.teams
        if team.team_id == team_id
    )

def get_team_roster(league, team_id):
    return find_team(league, team_id).roster

def get_team_schedule(league, team_id):
    return find_team(league, team_id).schedule

def get_team_matchups(league, week):
    return league.scoreboard(matchupPeriod=week)

def get_league_standings(league):
    return league.standings()

def get_league_transactions(league):
    return league.transactions()

def get_league_free_agents(league):
    return league.free_agents()
