"""天気プロバイダ（設計書 §5-1 / §9 P1・P4）。

インターフェース:
  weather_at(datetime) -> {"temp_c", "code", "precip_mm", "wind_kmh"}
  snapshot(datetime)   -> {"temp_c", "code", "precip_mm", "wind_kmh", "at"}

- FixtureWeather: 加速シミュレーション（--simulate）および初回フォールバック用の
  時間帯別固定プロファイル。15〜16時に小雨を置き雨天ルールも検証可能にしている。
- OpenMeteoWeather: 実時間モード用。Open-Meteo hourly を past_days=3 つきで
  1リクエスト取得し、イベント発生時刻で引く（§9 P4）。タイムアウトや外部API障害時は
  前回値（state.weather_now）の継続、未取得時は FixtureWeather にフォールバックし、
  エンジン自体は正常終了させる（§5-1 / §9 P1）。

code は WMO 天気コード（Open-Meteo 互換）: 0=快晴, 1=晴れ, 2=一部曇り,
3=曇り, 61=雨。標準ライブラリのみ。
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

DEFAULT_OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_TIMEOUT_SEC = 10.0

# hour -> (temp_c, code, precip_mm, wind_kmh)
_FIXTURE = {
    0: (7.0, 2, 0.0, 8.0), 1: (7.0, 2, 0.0, 8.0), 2: (6.5, 2, 0.0, 7.0),
    3: (6.5, 2, 0.0, 7.0), 4: (6.0, 2, 0.0, 7.0), 5: (6.5, 2, 0.0, 8.0),
    6: (8.0, 1, 0.0, 9.0), 7: (10.0, 1, 0.0, 10.0), 8: (12.0, 0, 0.0, 10.0),
    9: (14.0, 0, 0.0, 11.0), 10: (16.0, 1, 0.0, 12.0), 11: (17.0, 1, 0.0, 12.0),
    12: (18.0, 2, 0.0, 13.0), 13: (18.0, 2, 0.0, 13.0), 14: (17.0, 3, 0.0, 14.0),
    15: (16.0, 61, 0.9, 15.0), 16: (16.0, 61, 0.6, 14.0),
    17: (15.0, 2, 0.0, 12.0), 18: (13.0, 1, 0.0, 10.0), 19: (12.0, 1, 0.0, 9.0),
    20: (11.0, 2, 0.0, 8.0), 21: (10.0, 2, 0.0, 8.0), 22: (9.0, 2, 0.0, 7.0),
    23: (8.0, 2, 0.0, 7.0),
}


class FixtureWeather:
    """固定フィクスチャ。どの日付でも同じプロファイルを返す。"""

    def weather_at(self, dt):
        temp, code, precip, wind = _FIXTURE[dt.hour]
        return {"temp_c": temp, "code": code,
                "precip_mm": precip, "wind_kmh": wind}

    def snapshot(self, dt):
        w = self.weather_at(dt)
        w = dict(w)
        w["at"] = dt.replace(minute=0, second=0, microsecond=0).isoformat(
            timespec="seconds")
        return w


def _valid_weather_dict(d):
    if not isinstance(d, dict):
        return None
    try:
        temp = float(d["temp_c"])
        code = int(d["code"])
        precip = float(d["precip_mm"])
        wind = float(d["wind_kmh"])
    except (KeyError, TypeError, ValueError):
        return None
    out = {
        "temp_c": temp,
        "code": code,
        "precip_mm": precip,
        "wind_kmh": wind,
    }
    if isinstance(d.get("at"), str) and d["at"]:
        out["at"] = d["at"]
    return out


class OpenMeteoWeather:
    """Open-Meteo hourly プロバイダ（past_days=3、障害時フォールバック付き）。"""

    def __init__(self, lat, lon, timezone="Asia/Tokyo", previous_weather=None,
                 past_days=3, forecast_days=2, base_url=None,
                 timeout=DEFAULT_TIMEOUT_SEC):
        self.lat = float(lat)
        self.lon = float(lon)
        self.timezone_name = timezone
        self.tz = ZoneInfo(timezone)
        self.previous_weather = _valid_weather_dict(previous_weather)
        self.fixture = FixtureWeather()
        self.hourly = {}
        self._sorted_hours = []
        self.degraded = False
        self.error = None

        endpoint = base_url or os.environ.get("OPEN_METEO_URL") or DEFAULT_OPEN_METEO_URL
        self._fetch(endpoint, past_days=past_days,
                    forecast_days=forecast_days, timeout=timeout)

    def _fetch(self, endpoint, past_days, forecast_days, timeout):
        params = urllib.parse.urlencode({
            "latitude": self.lat,
            "longitude": self.lon,
            "hourly": "temperature_2m,weather_code,precipitation,wind_speed_10m",
            "past_days": int(past_days),
            "forecast_days": int(forecast_days),
            "timezone": self.timezone_name,
        })
        sep = "&" if "?" in endpoint else "?"
        url = f"{endpoint}{sep}{params}"
        req = urllib.request.Request(
            url, headers={"User-Agent": "ambient-walker/1.0"}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            hourly = payload["hourly"]
            times = hourly["time"]
            temps = hourly["temperature_2m"]
            codes = hourly["weather_code"]
            precips = hourly["precipitation"]
            winds = hourly["wind_speed_10m"]
            if not (isinstance(times, list) and len(times) > 0
                    and len(times) == len(temps) == len(codes)
                    == len(precips) == len(winds)):
                raise ValueError("invalid hourly array lengths")
            parsed = {}
            for t_str, temp, code, precip, wind in zip(
                times, temps, codes, precips, winds
            ):
                if None in (t_str, temp, code, precip, wind):
                    continue
                key = str(t_str)[:16]  # "YYYY-MM-DDTHH:00"
                parsed[key] = {
                    "temp_c": round(float(temp), 1),
                    "code": int(code),
                    "precip_mm": round(float(precip), 2),
                    "wind_kmh": round(float(wind), 1),
                }
            if not parsed:
                raise ValueError("no valid hourly entries")
            self.hourly = parsed
            self._sorted_hours = sorted(
                (datetime.fromisoformat(k), k) for k in parsed
            )
        except Exception as exc:
            self.degraded = True
            self.error = f"{type(exc).__name__}: {exc}"
            print(
                f"[WARN] Open-Meteo 取得失敗のためフォールバックを使用します "
                f"({type(exc).__name__})",
                file=sys.stderr,
            )

    def _to_local(self, dt):
        if dt.tzinfo is not None:
            return dt.astimezone(self.tz)
        return dt

    def _fallback_at(self, dt_local):
        if self.previous_weather is not None:
            return {
                "temp_c": self.previous_weather["temp_c"],
                "code": self.previous_weather["code"],
                "precip_mm": self.previous_weather["precip_mm"],
                "wind_kmh": self.previous_weather["wind_kmh"],
            }
        return self.fixture.weather_at(dt_local)

    def weather_at(self, dt):
        dt_local = self._to_local(dt)
        key = dt_local.strftime("%Y-%m-%dT%H:00")
        if key in self.hourly:
            return dict(self.hourly[key])
        if self._sorted_hours:
            naive_hour = dt_local.replace(
                minute=0, second=0, microsecond=0, tzinfo=None
            )
            best_dt, best_key = min(
                self._sorted_hours,
                key=lambda item: abs((item[0] - naive_hour).total_seconds()),
            )
            if abs((best_dt - naive_hour).total_seconds()) <= 6 * 3600:
                return dict(self.hourly[best_key])
        return self._fallback_at(dt_local)

    def snapshot(self, dt):
        dt_local = self._to_local(dt)
        hour_iso = dt_local.replace(
            minute=0, second=0, microsecond=0
        ).isoformat(timespec="seconds")
        if self.degraded and self.previous_weather is not None:
            w = self._fallback_at(dt_local)
            w["at"] = self.previous_weather.get("at") or hour_iso
            return w
        w = dict(self.weather_at(dt_local))
        w["at"] = hour_iso
        return w
