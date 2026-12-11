from app.services.NFL_data import NFLData
from app.services.data_snapshot import FrameSnapshot
from app.services.result_cache import ResultCache


class SnapshotNFLData(NFLData):
    """Keep the normal NFLData methods while loading saved tables on demand."""

    def __init__(self, seasons: list[int], snapshot: FrameSnapshot, fields: tuple[str, ...]):
        super().__init__(seasons)
        self._snapshot = snapshot
        self._snapshot_fields = frozenset(fields)
        self._weekly_depth = ResultCache(ttl_seconds=6 * 3600, max_entries=18, name="weekly_depth")
        for name in fields:
            delattr(self, name)

    def get_week_depth_chart(self, season, week):
        # Tables in this snapshot are immutable. All positions and teams can
        # share the same normalized chart for a week.
        load = super().get_week_depth_chart
        return self._weekly_depth.get_or_create((season, week), lambda: load(season, week)).copy()

    def __getattr__(self, name):
        if name in self._snapshot_fields:
            frame = self._snapshot[name]
            setattr(self, name, frame)
            return frame
        raise AttributeError(name)
