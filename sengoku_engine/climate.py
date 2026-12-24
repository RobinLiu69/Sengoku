"""四季、氣溫、各地天候與收成。天候以地方為單位，每天為每個地方各擲一次。"""
from __future__ import annotations

from .catalog import RULES
from .realm import CLIMATES, HARVESTS, SEASONS

ORDER = list(SEASONS)
YEAR = RULES["season_days"] * len(ORDER)


def date(day):
    """（第幾年, 季節, 該季第幾天）；第 0、1 天都是第一年春季的第 1 天。"""
    day = max(0, day - 1)
    return day // YEAR + 1, ORDER[day % YEAR // RULES["season_days"]], day % RULES["season_days"] + 1


class Climate:
    """全國天候。weather、forecast、temperature、harvest 都是 {地方: 值}。"""

    def __init__(self, regions, rng):
        self.regions, self.rng = regions, rng
        self.tables = {}                # {（季節, 地方）: （天候清單, 權重）}
        self.harvest = {r: "normal" for r in regions}
        self.drift = dict.fromkeys(regions, 0.0)
        self.snow = dict.fromkeys(regions, 0.0)         # 積雪深度
        self.swell = dict.fromkeys(regions, 0.0)        # 河川增水的程度
        self.forecast = {r: "clear" for r in regions}
        self.next_temperature = self.temperatures(1)
        self.advance(0)

    def table(self, season, region):
        """某季某地各種天候的權重：冬季的雨和陰天有一部分變成雪，暴風雨依各地頻率調整。"""
        key = season, region
        if key not in self.tables:
            local, weights = CLIMATES[region], dict(SEASONS[season]["weather"])
            if "storm" in weights:
                weights["storm"] *= local["typhoon"]
            if season == "winter":
                snow = weights["rain"] * local["snow"] + weights["cloudy"] * local["snow"] * 0.6
                weights["rain"] *= 1 - local["snow"]
                weights["cloudy"] *= 1 - local["snow"] * 0.6
                weights["snow"], weights["blizzard"] = snow * 0.72, snow * 0.28
            self.tables[key] = list(weights), list(weights.values())
        return self.tables[key]

    def temperatures(self, day):
        """氣溫 = 季節平均（季節間平滑過渡）+ 各地差異 + 每日隨機起伏。"""
        _, season, index = date(day)
        ahead = ORDER[(ORDER.index(season) + 1) % len(ORDER)]
        behind = ORDER[ORDER.index(season) - 1]
        share = (index - 1) / RULES["season_days"] - 0.5
        other = SEASONS[ahead if share > 0 else behind]["temp"]
        middle = SEASONS[season]["temp"] + (other - SEASONS[season]["temp"]) * abs(share)
        result = {}
        for region in self.regions:
            self.drift[region] = self.drift[region] * 0.7 + self.rng.uniform(-2.5, 2.5)
            result[region] = round(middle + CLIMATES[region]["temp"] + self.drift[region])
        return result

    def settle(self):
        """依今天的天候更新積雪與河水。"""
        snow, swell = RULES["snow"], RULES["swell"]
        for region, weather in self.weather.items():
            warm = max(0, self.temperature[region] - 2) * 0.12          # 氣溫越高，雪融得越快
            depth = self.snow[region] + snow["fall"].get(weather, -0.1 - warm)
            self.snow[region] = min(snow["max"], max(0.0, depth))
            water = self.swell[region] + swell["rise"].get(weather, -swell["fall"])
            self.swell[region] = min(swell["max"], max(0.0, water))

    def advance(self, day):
        """進入第 day 天：昨天的預報成真，再擲出明天的預報。回傳今年新公布的收成（只在每年秋季第一天）。"""
        self.weather, self.temperature = self.forecast, self.next_temperature
        self.settle()
        self.next_temperature = self.temperatures(day + 1)
        season = date(day + 1)[1]
        self.forecast = {}
        for region in self.regions:
            kinds, weights = self.table(season, region)
            kind = self.rng.choices(kinds, weights)[0]
            if self.next_temperature[region] <= 0 and kind == "rain":
                kind = "snow"
            self.forecast[region] = kind
        _, season, index = date(day)
        if day and season == "autumn" and index == 1:
            names, weights = list(HARVESTS), [h["weight"] for h in HARVESTS.values()]
            self.harvest = {r: self.rng.choices(names, weights)[0] for r in self.regions}
            return True
        if season == "winter" and index == 1:
            self.harvest = {r: "normal" for r in self.regions}
        return False
