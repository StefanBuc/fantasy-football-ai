import nfl_data_py as nfl
import numpy as np
import pandas as pd
from urllib.error import HTTPError
from app.services.nfl_schedule import load_schedules


WEEKLY_PLAYER_STATS_URL = (
    "https://github.com/nflverse/nflverse-data/"
    "releases/download/stats_player/"
    "stats_player_week_{season}.parquet"
)
WEEKLY_ROSTERS_URL = (
    "https://github.com/nflverse/nflverse-data/"
    "releases/download/weekly_rosters/roster_weekly_{season}.parquet"
)

class NFLData:
    def __init__(self, season: list = [2020, 2021, 2022, 2023, 2024]):
        self.season = season
        self.weekly = None
        self.snap_counts = None
        self.ids = None
        self.schedule = None
        self.weekly_rosters = None
        self.depth_charts = None
        self.injuries = None

    def _load_weekly_player_data(self) -> pd.DataFrame:
        season_frames = []

        for season in self.season:
            try:
                season_data = nfl.import_weekly_data(
                    [season]
                )
            except HTTPError as error:
                if error.code != 404:
                    raise

                season_data = pd.read_parquet(
                    WEEKLY_PLAYER_STATS_URL.format(
                        season=season
                    )
                )

                float_columns = season_data.select_dtypes(
                    include=[np.float64]
                ).columns
                season_data[float_columns] = (
                    season_data[float_columns]
                    .astype(np.float32)
                )

            if (
                "recent_team" not in season_data.columns
                and "team" in season_data.columns
            ):
                season_data = season_data.rename(
                    columns={"team": "recent_team"}
                )

            season_frames.append(season_data)

        return pd.concat(
            season_frames,
            ignore_index=True,
        )

    def load_data(self):
        print("Loading NFL data...")
        
        self.weekly = self._load_weekly_player_data()
        self.snap_counts = nfl.import_snap_counts(self.season)
        self.ids = nfl.import_ids()
        
        print("Data loaded!")
    
    def load_schedule(self):
        print("Loading NFL schedule...")

        self.schedule = load_schedules(
            self.season
        )

        print("NFL schedule loaded!")
    
    def load_weekly_rosters(self):
        print("Loading weekly NFL rosters...")

        # nfl_data_py's wrapper fetches the retired habitatring schedule URL
        # just to calculate ages. Read the same roster releases directly instead.
        rosters = pd.concat([pd.read_parquet(WEEKLY_ROSTERS_URL.format(season=season))
                             for season in self.season], ignore_index=True)
        rosters = rosters.rename(columns={"gsis_id": "player_id", "full_name": "player_name"})
        if "birth_date" in rosters:
            rosters["birth_date"] = pd.to_datetime(rosters.birth_date, errors="coerce")
            schedule = self.schedule if self.schedule is not None else load_schedules(self.season)
            keys = ["season", "week"]
            dates = pd.concat([
                schedule[keys + ["gameday", "home_team"]].rename(columns={"home_team": "team"}),
                schedule[keys + ["gameday", "away_team"]].rename(columns={"away_team": "team"}),
            ], ignore_index=True)
            game_dates = pd.to_datetime(rosters.merge(dates, on=keys + ["team"], how="left",
                                                      validate="many_to_one", sort=False).gameday)
            rosters["age"] = ((game_dates - rosters.birth_date).dt.days / 365.25).round(3)
        self.weekly_rosters = rosters

        print("Weekly NFL rosters loaded!")
    
    def load_depth_charts(self):
        print("Loading NFL depth charts...")

        self.depth_charts = nfl.import_depth_charts(
            self.season
        )

        print("NFL depth charts loaded!")

    def load_injuries(self):
        print("Loading NFL injury reports...")
        injury_frames = []

        for season in self.season:
            try:
                injury_frames.append(
                    nfl.import_injuries([season])
                )
            except HTTPError as error:
                if error.code != 404:
                    raise

        self.injuries = (
            pd.concat(injury_frames, ignore_index=True)
            if injury_frames
            else pd.DataFrame()
        )
        print("NFL injury reports loaded!")
    
    def load_player_ids(self):
        print("Loading NFL player IDs...")

        self.ids = nfl.import_ids()

        print("NFL player IDs loaded!")

    def get_injuries(self) -> pd.DataFrame:
        if self.injuries is None:
            raise ValueError(
                "Injury reports have not been loaded. "
                "Call load_injuries() first."
            )

        return self.injuries.copy()
    
    def get_player_stats(self):
        if self.weekly is None:
            raise ValueError("Weekly data has not been loaded. Call load_data() first.")
        if self.snap_counts is None:
            raise ValueError("Snap counts data has not been loaded. Call load_data() first.")
        if self.ids is None:
            raise ValueError("IDs data has not been loaded. Call load_data() first.")

        player_stats_df = self.weekly.copy()
        player_snap_df = self.snap_counts.copy()
        
        ids = self.ids[
            [
                "gsis_id",
                "pfr_id"
            ]
        ]

        player_snap_df = player_snap_df.merge(
            ids,
            left_on="pfr_player_id",
            right_on="pfr_id",
            how="left"
        )
        
        cols = [
            "player_id",
            "player_name",
            "position",
            "recent_team",
            "season",
            "season_type",
            "week",
            "opponent_team",
            "fantasy_points",
            "fantasy_points_ppr",
            "targets",
            "carries",
            "receptions",
            "passing_yards",
            "passing_tds",
            "rushing_yards",
            "rushing_tds",
            "receiving_yards",
            "receiving_tds",
            "target_share",
            "wopr",
        ]
        
        player_stats_df = player_stats_df[cols]
        player_snap_df = player_snap_df.rename(columns={"player": "player_name", "team": "recent_team"})
        player_snap_df = player_snap_df[["gsis_id", "season", "week", "offense_snaps", "offense_pct"]]
        
        player_stats_df = player_stats_df.merge(
            player_snap_df,
            left_on=[
                "player_id",
                "season",
                "week"
            ],
            right_on=[
                "gsis_id",
                "season",
                "week"
            ],
            how="left"
        )        
        return player_stats_df[[col for col in cols] + ["offense_snaps", "offense_pct"]]
    
    def get_week_schedule(
        self,
        season: int,
        week: int,
    ):
        if self.schedule is None:
            raise ValueError(
                "Schedule has not been loaded. "
                "Call load_schedule() first."
            )

        required_columns = {
            "season",
            "week",
            "home_team",
            "away_team",
        }

        missing_columns = (
            required_columns
            - set(self.schedule.columns)
        )

        if missing_columns:
            raise ValueError(
                f"Schedule is missing columns: "
                f"{sorted(missing_columns)}"
            )

        games = self.schedule[
            (self.schedule["season"] == season)
            & (self.schedule["week"] == week)
        ].copy()

        if "game_type" in games.columns:
            games = games[
                games["game_type"] == "REG"
            ].copy()

        return games
    
    def get_week_roster(
        self,
        season: int,
        week: int,
    ):
        if self.weekly_rosters is None:
            raise ValueError(
                "Weekly rosters have not been loaded. "
                "Call load_weekly_rosters() first."
            )

        required_columns = {
            "player_id",
            "player_name",
            "position",
            "team",
            "season",
            "week",
            "status",
        }

        missing_columns = (
            required_columns
            - set(self.weekly_rosters.columns)
        )

        if missing_columns:
            raise ValueError(
                f"Roster is missing columns: "
                f"{sorted(missing_columns)}"
            )

        roster = self.weekly_rosters[
            (self.weekly_rosters["season"] == season)
            & (self.weekly_rosters["week"] == week)
            & (
                self.weekly_rosters["position"].isin(
                    ["QB", "RB", "WR", "TE", "K"]
                )
            )
            & (self.weekly_rosters["status"] == "ACT")
            & self.weekly_rosters["player_id"].notna()
        ].copy()

        if "game_type" in roster.columns:
            roster = roster[
                roster["game_type"] == "REG"
            ].copy()

        duplicate_players = roster[
            roster["player_id"].duplicated(
                keep=False
            )
        ]

        if not duplicate_players.empty:
            raise ValueError(
                "A player appears more than once in "
                f"the {season} week {week} active roster."
            )

        return roster[
            [
                "player_id",
                "player_name",
                "position",
                "team",
                "season",
                "week",
                "status",
            ]
        ].reset_index(drop=True)

    def get_projection_roster(
        self,
        season: int,
        week: int,
    ) -> tuple[pd.DataFrame, int]:
        if self.weekly_rosters is None:
            raise ValueError(
                "Weekly rosters have not been loaded. "
                "Call load_weekly_rosters() first."
            )

        season_rosters = self.weekly_rosters[
            self.weekly_rosters["season"] == season
        ].copy()

        available_weeks = sorted(
            {
                int(available_week)
                for available_week in season_rosters["week"]
                if int(available_week) <= week
            },
            reverse=True,
        )

        for roster_week in available_weeks:
            roster = self.get_week_roster(
                season=season,
                week=roster_week,
            )

            if not roster.empty:
                return roster, roster_week

        return self.get_week_roster(
            season=season,
            week=week,
        ), week
    
    def get_week_opponents(
        self,
        season: int,
        week: int,
    ) -> dict[str, str]:
        games = self.get_week_schedule(
            season=season,
            week=week,
        )

        opponents: dict[str, str] = {}

        for game in games.itertuples(index=False):
            home_team = str(game.home_team).upper()
            away_team = str(game.away_team).upper()

            if (
                home_team in opponents
                or away_team in opponents
            ):
                raise ValueError(
                    f"A team appears more than once in "
                    f"{season} week {week}."
                )

            opponents[home_team] = away_team
            opponents[away_team] = home_team

        return opponents

    def get_defense_stats(self):
        if self.weekly is None:
            raise ValueError("Weekly data has not been loaded. Call load_data() first.")

        df = self.weekly[
            (self.weekly["season_type"] == "REG") &
            (self.weekly["position"].isin(["QB", "RB", "WR", "TE"]))
        ]
        
        defense = (
            df
            .groupby(
                [
                    "opponent_team",
                    "season",
                    "week",
                    "position"
                ]
            )
            [
                [
                    "passing_yards",
                    "rushing_yards",
                    "receiving_yards",
                    "passing_tds",
                    "rushing_tds",
                    "receiving_tds",
                    "fantasy_points_ppr",
                    "targets",
                    "receptions",
                ]
            ]
            .sum()
            .reset_index()
        )
        
        defense = defense.rename(
            columns={
                "passing_yards": "passing_yards_allowed",
                "rushing_yards": "rushing_yards_allowed",
                "receiving_yards": "receiving_yards_allowed",
                "passing_tds": "passing_tds_allowed",
                "rushing_tds": "rushing_tds_allowed",
                "receiving_tds": "receiving_tds_allowed",
                "fantasy_points_ppr": "fantasy_points_ppr_allowed",
                "targets": "targets_allowed",
                "receptions": "receptions_allowed",
            }
        )
        
        return defense

    def get_week_depth_chart(
        self, season: int, week: int,
    ):
        from app.services.kicker_depth import kicker_chart
        offense = self._week_offensive_depth(season, week)
        if self.depth_charts.empty:
            return offense
        kickers = kicker_chart(self.depth_charts, self.schedule, season, week)
        return pd.concat([offense, kickers], ignore_index=True) if not kickers.empty else offense

    def _week_offensive_depth(
        self,
        season: int,
        week: int,
    ):
        if self.depth_charts is None:
            raise ValueError(
                "Depth charts have not been loaded. "
                "Call load_depth_charts() first."
            )

        output_columns = [
            "player_id",
            "team",
            "position",
            "depth_position",
            "depth_team",
        ]

        if self.depth_charts.empty:
            return pd.DataFrame(columns=output_columns)

        current_depth_columns = {
            "dt",
            "team",
            "gsis_id",
            "pos_grp",
            "pos_abb",
            "pos_slot",
            "pos_rank",
        }
        if current_depth_columns.issubset(
            self.depth_charts.columns
        ):
            depth_chart = self.depth_charts.copy()
            depth_chart["snapshot_at"] = pd.to_datetime(
                depth_chart["dt"],
                utc=True,
                errors="coerce",
            )

            games = (
                self.get_week_schedule(season, week)
                if self.schedule is not None
                else pd.DataFrame()
            )
            cutoff = None
            if not games.empty and "gameday" in games.columns:
                game_dates = pd.to_datetime(
                    games["gameday"],
                    utc=True,
                    errors="coerce",
                ).dropna()
                if not game_dates.empty:
                    cutoff = (
                        game_dates.min()
                        + pd.Timedelta(days=1)
                    )

            if cutoff is not None:
                depth_chart = depth_chart[
                    depth_chart["snapshot_at"] <= cutoff
                ].copy()

            depth_chart = depth_chart[
                (depth_chart["pos_grp"] == "3WR 1TE")
                & depth_chart["pos_abb"].isin(
                    ["QB", "RB", "WR", "TE"]
                )
                & depth_chart["gsis_id"].notna()
                & depth_chart["snapshot_at"].notna()
            ].copy()

            if depth_chart.empty:
                return pd.DataFrame(columns=output_columns)

            latest_snapshot = depth_chart[
                "snapshot_at"
            ].max()
            if (
                cutoff is not None
                and cutoff - latest_snapshot
                > pd.Timedelta(days=21)
            ):
                return pd.DataFrame(columns=output_columns)

            latest_by_team = depth_chart.groupby(
                "team"
            )["snapshot_at"].transform("max")
            depth_chart = depth_chart[
                depth_chart["snapshot_at"]
                == latest_by_team
            ].copy()
            depth_chart["position"] = (
                depth_chart["pos_abb"].astype(str)
            )
            depth_chart["depth_position"] = (
                depth_chart["position"]
                + ":"
                + depth_chart["pos_slot"].astype(str)
            )
            depth_chart["depth_team"] = pd.to_numeric(
                depth_chart["pos_rank"],
                errors="coerce",
            )
            depth_chart = depth_chart.dropna(
                subset=["depth_team"]
            )
            depth_chart = depth_chart.rename(
                columns={"gsis_id": "player_id"}
            )
            depth_chart = (
                depth_chart
                .sort_values("depth_team")
                .drop_duplicates(
                    subset=["player_id"],
                    keep="first",
                )
            )

            return depth_chart[
                output_columns
            ].reset_index(drop=True)

        required_columns = {
            "season",
            "week",
            "game_type",
            "club_code",
            "formation",
            "gsis_id",
            "position",
            "depth_position",
            "depth_team",
        }

        missing_columns = (
            required_columns
            - set(self.depth_charts.columns)
        )

        if missing_columns:
            raise ValueError(
                f"Depth chart is missing columns: "
                f"{sorted(missing_columns)}"
            )

        depth_chart = self.depth_charts[
            (self.depth_charts["season"] == season)
            & (self.depth_charts["week"] == week)
            & (
                self.depth_charts["game_type"]
                == "REG"
            )
            & (
                self.depth_charts["formation"]
                == "Offense"
            )
            & (
                self.depth_charts["position"].isin(
                    ["QB", "RB", "WR", "TE"]
                )
            )
            & self.depth_charts["gsis_id"].notna()
        ].copy()

        depth_chart["depth_team"] = pd.to_numeric(
            depth_chart["depth_team"],
            errors="coerce",
        )

        depth_chart = depth_chart.dropna(
            subset=["depth_team"]
        )

        depth_chart = depth_chart.rename(
            columns={
                "gsis_id": "player_id",
                "club_code": "team",
            }
        )

        # If a player appears at multiple offensive spots,
        # retain their highest depth-chart placement.
        depth_chart = (
            depth_chart
            .sort_values("depth_team")
            .drop_duplicates(
                subset=["player_id"],
                keep="first",
            )
        )

        return depth_chart[
            output_columns
        ].reset_index(drop=True)
    
    def get_player_id_map(self) -> pd.DataFrame:
        if self.ids is None:
            raise ValueError(
                "IDs data has not been loaded. "
                "Call load_data() or load_player_ids() first."
            )

        required_columns = {
            "espn_id",
            "gsis_id",
            "name",
            "position",
            "team",
        }

        missing_columns = (
            required_columns - set(self.ids.columns)
        )

        if missing_columns:
            raise ValueError(
                f"ID data is missing columns: "
                f"{sorted(missing_columns)}"
            )

        columns = ["espn_id", "gsis_id", "name", "position", "team"]
        if "merge_name" in self.ids:
            columns.append("merge_name")
        player_ids = self.ids[columns].copy()

        player_ids["espn_id"] = pd.to_numeric(
            player_ids["espn_id"],
            errors="coerce",
        )

        # The ID directory uses PK, while weekly rosters and ESPN use K.
        player_ids["position"] = player_ids["position"].astype(str).str.upper().replace({"PK": "K"})

        player_ids = player_ids[
            player_ids["position"].isin(
                ["QB", "RB", "WR", "TE", "K"]
            )
            & player_ids["espn_id"].notna()
            & player_ids["gsis_id"].notna()
        ].copy()

        player_ids["espn_id"] = (
            player_ids["espn_id"].astype("int64")
        )

        player_ids = player_ids.rename(
            columns={
                "gsis_id": "player_id",
                "name": "player_name",
            }
        )

        return player_ids.reset_index(drop=True)
