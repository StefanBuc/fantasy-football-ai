"""Current ESPN injury descriptions keyed by ESPN athlete ID."""

import re
import requests

from app.services.result_cache import ResultCache


reports = ResultCache(ttl_seconds=900, max_entries=2, name="injury_reports")


def injury_types(season):
    def load():
        try:
            response = requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries", timeout=(2, 4))
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            return {}
        if payload.get("season", {}).get("year") != season:
            return {}
        result = {}
        for team in payload.get("injuries", []):
            for row in team.get("injuries", []):
                athlete = row.get("athlete") or {}
                pid = athlete.get("id")
                if not pid:
                    url = next((link.get("href", "") for link in athlete.get("links", []) if "playercard" in link.get("rel", [])), "")
                    match = re.search(r"/id/(\d+)(?:/|$)", url)
                    pid = match.group(1) if match else None
                kind = (row.get("details") or {}).get("type")
                if pid and str(pid).isdigit() and isinstance(kind, str) and kind.lower() not in {"", "unspecified", "not specified"}:
                    result[int(pid)] = kind
        return result
    return reports.get_or_create(season, load)
