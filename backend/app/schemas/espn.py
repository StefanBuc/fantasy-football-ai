from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class ESPNTeamSummary(BaseModel):
    team_id: int
    team_name: str
    abbreviation: str
    logo_url: str | None = None
    standing: int
    wins: int
    losses: int
    ties: int
    points_for: float
    points_against: float
    streak: str | None = None
    playoff_pct: float | None = None
    opponents_by_week: dict[int, int | None] = Field(default_factory=dict)


class ESPNLeagueConnectResponse(BaseModel):
    league_id: int
    season: int
    current_week: int
    league_name: str
    team_count: int
    teams: list[ESPNTeamSummary]


class ESPNLeagueConnectRequest(BaseModel):
    league_id: int = Field(gt=0)
    season: int = Field(
        ge=2018,
        le=date.today().year,
    )


class ESPNTeamProjectionRequest(BaseModel):
    refresh: bool = False
    league_id: int = Field(gt=0)
    season: int = Field(
        ge=2020,
        le=date.today().year,
    )
    team_id: int = Field(gt=0)
    week: int = Field(ge=1, le=18)


class ESPNLocalTeamProjectionRequest(BaseModel):
    refresh: bool = False
    team_id: int = Field(gt=0)
    week: int = Field(ge=1, le=18)


class ESPNOptimizeRequest(ESPNTeamProjectionRequest):
    include_free_agents: bool = False


class ESPNLocalOptimizeRequest(ESPNLocalTeamProjectionRequest):
    include_free_agents: bool = False


class ESPNLeaguePlayersRequest(BaseModel):
    league_id: int = Field(gt=0)
    season: int = Field(
        ge=2018,
        le=date.today().year,
    )
    week: int = Field(ge=1, le=18)


class ESPNLocalLeaguePlayersRequest(BaseModel):
    week: int = Field(ge=1, le=18)


class GameContext(BaseModel):
    away_team: str
    home_team: str
    neutral_site: bool | None = None
    venue: str | None = None
    indoor: bool | None = None
    weather: str | None = None
    temperature_f: float | None = None
    wind_mph: float | None = None


class ProjectionDisplay(BaseModel):
    injury_type: str | None = None
    roster_designation: Literal["Practice squad", "Starting kicker", "Backup kicker"] | None = None
    game_context: GameContext | None = None
    floor_points: float | None = None
    ceiling_points: float | None = None
    range_note: str | None = None
    range_revision: str | None = None
    kickoff_at: datetime | None = None
    prediction_saved: bool = False
    pregame_predicted_points: float | None = None


class ESPNLeaguePlayerResponse(ProjectionDisplay):
    eligible_slots: list[str] = Field(default_factory=list)
    lineup_slot: str | None = None
    player_id: str | None = None
    espn_id: int
    player_name: str
    position: str
    team: str | None
    roster_status: Literal["available", "rostered"]
    fantasy_team_id: int | None
    fantasy_team_name: str | None
    percent_owned: float | None
    percent_started: float | None
    season_average: float | None
    opponent_team: str | None
    base_predicted_points: float | None
    predicted_points: float | None
    projection_status: Literal["projected", "skipped"]
    projection_method: Literal[
        "model",
        "recent_average",
        "position_average",
    ] | None
    history_games: int | None
    projection_reason: str | None
    is_on_bye: bool
    injury_status: str | None
    availability: Literal[
        "healthy",
        "questionable",
        "doubtful",
        "unavailable",
        "unknown",
    ]


class ESPNLeaguePlayersResponse(BaseModel):
    league_id: int
    season: int
    week: int
    roster_week: int
    player_count: int
    available_count: int
    rostered_count: int
    players: list[ESPNLeaguePlayerResponse]


class ESPNRosterProjectionResponse(ProjectionDisplay):
    league_variance: float | None = Field(default=None, exclude=True)
    league_sample_size: int = Field(default=0, exclude=True)
    league_scale: float = Field(default=1.0, exclude=True)
    espn_id: int
    player_id: str | None
    player_name: str
    position: str
    lineup_slot: str
    team: str | None
    opponent_team: str | None
    base_predicted_points: float | None
    predicted_points: float | None
    status: Literal["projected", "skipped"]
    projection_method: Literal[
        "model",
        "recent_average",
        "position_average",
    ] | None
    history_games: int | None
    injury_context_used: bool
    unavailable_teammates: int
    is_on_bye: bool
    injury_status: str | None
    availability: Literal[
        "healthy",
        "questionable",
        "doubtful",
        "unavailable",
        "unknown",
    ]
    adjustment_reason: str | None
    reason: str | None


class ESPNTeamProjectionResponse(BaseModel):
    league_id: int
    league_name: str
    season: int
    week: int
    roster_week: int
    team_id: int
    team_name: str
    generated_at: datetime
    cache_hit: bool
    projected_count: int
    skipped_count: int
    players: list[ESPNRosterProjectionResponse]


class OptimizerPlayer(ProjectionDisplay):
    espn_id: int
    player_id: str | None = None
    player_name: str
    position: str
    team: str | None = None
    opponent_team: str | None = None
    predicted_points: float | None = None
    eligible_slots: list[str] = Field(default_factory=list)
    current_slot: str | None = None
    is_free_agent: bool = False
    is_on_bye: bool = False
    availability: str = "unknown"
    injury_status: str | None = None
    projection_method: str | None = None
    status: str = "skipped"


class OptimizedSlot(BaseModel):
    slot: str
    player: OptimizerPlayer | None
    locked: bool = False
    action: Literal["keep", "start", "add", "move", "empty", "locked"]


class LineupChange(BaseModel):
    action: Literal["bench", "start", "add", "move"]
    player: OptimizerPlayer
    slot: str | None = None
    reason: str


class OptimizerMoveOutcome(BaseModel):
    source: Literal["bench", "free_agent"]
    starter: int
    replaced: int | None
    actual: float | None


class OptimizerOutcome(BaseModel):
    week: int
    starts: list[str]
    benches: list[str]
    projected: float | None
    actual: float | None
    moves: list[OptimizerMoveOutcome] | None = None


class OptimizedLineupResponse(BaseModel):
    outcomes: list[OptimizerOutcome] | None = None
    season: int
    week: int
    team_id: int
    team_name: str
    include_free_agents: bool
    generated_at: datetime
    current_points: float | None
    optimized_points: float | None
    improvement: float | None
    lineup: list[OptimizedSlot]
    bench: list[OptimizerPlayer]
    changes: list[LineupChange]
    notes: list[str]


class MatchupObservation(BaseModel):
    scoring_basis: str = "app"
    checked_at: datetime
    home_score: float
    away_score: float
    home_projected_final: float | None = None
    away_projected_final: float | None = None
    home_pct: float = Field(ge=0, le=100)
    away_pct: float = Field(ge=0, le=100)
    final: bool


class ESPNScoreboardMatchup(BaseModel):
    lineup_version: str | None = None
    home_team_id: int
    home_team_name: str
    home_score: float | None
    away_team_id: int
    away_team_name: str
    away_score: float | None
    timeline: list[MatchupObservation] | None = None
    timeline_retry_at: datetime | None = None


class ESPNScoreboardResponse(BaseModel):
    week: int
    checked_at: datetime
    opponents_by_team: dict[int, int | None]
    scoreboard: list[ESPNScoreboardMatchup]


class PregameMatchupSnapshot(BaseModel):
    first_kickoff: datetime | None = None
    scoring_basis: str = "app"
    home_points: float
    away_points: float
    home_win_pct: float = Field(ge=0, le=100)
    away_win_pct: float = Field(ge=0, le=100)


class ESPNMatchupResponse(BaseModel):
    matchup_weeks: list[int] = Field(default_factory=list)
    timeline: list[MatchupObservation] | None = None
    opponents_by_team: dict[int, int | None] = Field(default_factory=dict)
    scoreboard: list[ESPNScoreboardMatchup] = Field(default_factory=list)
    home_win_pct: float | None = Field(default=None, ge=0, le=100)
    away_win_pct: float | None = Field(default=None, ge=0, le=100)
    win_probability_note: str = "Pregame estimate unavailable."
    starter_variances: dict[int, float] = Field(default_factory=dict)
    pregame_snapshot: PregameMatchupSnapshot | None = None
    league_id: int
    league_name: str
    season: int
    week: int
    home_score: float | None
    away_score: float | None
    home: ESPNTeamProjectionResponse
    away: ESPNTeamProjectionResponse


class LivePlayerRequest(BaseModel):
    espn_id: int = Field(ge=-2147483648, le=2147483647)
    player_id: str | None = Field(default=None, max_length=64)
    position: str = Field(max_length=8)
    team: str | None = Field(default=None, max_length=8)


class ESPNLiveRequest(ESPNLeagueConnectRequest):
    week: int = Field(ge=1, le=18)
    players: list[LivePlayerRequest] = Field(max_length=1200)


class ESPNLocalLiveRequest(BaseModel):
    week: int = Field(ge=1, le=18)
    players: list[LivePlayerRequest] = Field(max_length=1200)


class LivePlayerScore(ProjectionDisplay):
    espn_id: int
    game_state: Literal["pregame", "live", "final", "postponed", "bye", "unknown"]
    live_points: float | None
    game_detail: str | None = None
    remaining_fraction: float | None = Field(default=None, ge=0, le=1)


class ESPNLiveResponse(BaseModel):
    season: int
    week: int
    checked_at: datetime
    note: str
    players: list[LivePlayerScore]
