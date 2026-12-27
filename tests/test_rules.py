"""規則測試：道具、地圖、天候、內政、外交、行軍、攻城與會戰。執行：python -m unittest discover tests"""
import marshal
import random
import unittest

from helpers import BOW, RIDER, SIEGE, SPEAR, agent, events, give, march_to, on_road, one_army, place, ready, set_sky

from sengoku_engine import catalog, realm
from sengoku_engine.battle import Battle, Site
from sengoku_engine.climate import Climate, date
from sengoku_engine.match import Match
from sengoku_engine.model import LIVE, OUTSIDE, Army, Leader, RuleError, check_loadout, conditions, unit_price
from sengoku_engine.sandbox import LocalPlayer
from sengoku_engine.sight import PROBED, glimpse
from sengoku_engine.war import capacity, seats
from sengoku_engine.worldmap import MAPS, REGIONS, load_map, pick_homes, routes

RULES, REALM, TACTICS, TERRAIN = catalog.RULES, realm.REALM, catalog.TACTICS, catalog.TERRAIN
HOLD = {"engage": lambda state: "hold"}
FIGHT = {"engage": lambda state: "attack"}


class CatalogTest(unittest.TestCase):
    TABLES = (catalog.UNITS, catalog.WEAPONS, catalog.ARMORS, catalog.GEARS)

    def test_items_reference_known_effects_and_classes(self):
        for table in self.TABLES:
            for key, item in table.items():
                self.assertLessEqual(set(item["effects"]), set(catalog.EFFECTS), key)
                self.assertLessEqual(set(item.get("only", [])), {"foot", "mounted"}, key)
                self.assertLessEqual(set(item.get("classes", [])), set(catalog.WEAPON_CLASSES), key)
        for formation in catalog.FORMATIONS.values():
            self.assertLessEqual(set(formation["effects"]), set(catalog.FORMATION_EFFECTS))
            self.assertLessEqual(set(formation["beats"]), set(catalog.FORMATIONS))
        for unit in catalog.UNITS.values():
            self.assertIn(unit["kind"], catalog.KINDS)

    def test_every_item_is_usable_by_some_unit(self):
        def usable(weapon, armor="none", gear="none"):
            for unit in catalog.UNITS:
                try:
                    check_loadout(unit, weapon, armor, gear)
                    return True
                except RuleError:
                    pass
            return False
        self.assertTrue(all(usable(w) for w in catalog.WEAPONS))
        self.assertTrue(all(any(usable(w, a) for w in catalog.WEAPONS) for a in catalog.ARMORS))
        self.assertTrue(all(any(usable(w, "none", g) for w in catalog.WEAPONS) for g in catalog.GEARS))

    def test_requirements_can_be_met_somewhere(self):
        cities = load_map("japan")["cities"].values()
        known = {"tech": set(realm.TECHS), "doctrine": set(realm.DOCTRINES), "region": {c["region"] for c in cities},
                 "trait": {c["trait"] for c in cities}, "castle": {c["castle"] for c in cities}, "port": {""}}
        for table in (*self.TABLES, catalog.FORMATIONS):
            for key, item in table.items():
                for need in item["needs"]:
                    for kind, value in conditions(need):
                        self.assertIn(value, known[kind], key)

    def test_realm_tables_reference_known_keys(self):
        for table in (realm.TECHS, realm.DOCTRINES):
            for key, item in table.items():
                self.assertLessEqual(set(item["effects"]), set(realm.BONUSES), key)
        for key, item in realm.BUILDINGS.items():
            self.assertLessEqual(set(item["effects"]), set(realm.BUILDING_EFFECTS), key)
        for table, slot in ((realm.TECHS, "needs"), (realm.BUILDINGS, "needs"), (realm.SHIPS, "needs"), (realm.DOCTRINES, "techs")):
            for key, item in table.items():
                self.assertLessEqual(set(item.get(slot, ())), set(realm.TECHS), key)

    def test_tech_tree_has_no_loops(self):
        done = set()
        for _ in realm.TECHS:
            done |= {k for k, t in realm.TECHS.items() if set(t["needs"]) <= done}
        self.assertEqual(done, set(realm.TECHS))


class MapTest(unittest.TestCase):
    def test_maps_are_connected_and_valid(self):
        for mid in MAPS:
            world = load_map(mid)
            neighbors = {c: {} for c in world["cities"]}
            for a, b, length, kind, _ in world["roads"]:
                self.assertNotIn(b, neighbors[a], (a, b))
                self.assertGreater(length, 0)
                self.assertIn(kind, realm.ROUTES)
                neighbors[a][b] = neighbors[b][a] = length
            distance, step = routes(mid)
            for cid, city in world["cities"].items():
                self.assertEqual(len(distance[cid]), len(neighbors), cid)
                self.assertGreaterEqual(len(neighbors[cid]), 2 if mid == "japan" else 1, cid)
                self.assertIn(city["trait"], realm.TRAITS)
                self.assertIn(city["castle"], realm.CASTLES)
                self.assertIn(city["terrain"], catalog.SITES)
                self.assertIn(city["region"], REGIONS)
            start, goal = min(neighbors), max(neighbors)
            walked, here = 0, start
            while here != goal:
                walked, here = walked + neighbors[here][step[here][goal]], step[here][goal]
            self.assertEqual(walked, distance[start][goal])

    def test_land_routes_never_use_the_sea(self):
        world = load_map("japan")
        kinds = {frozenset(r[:2]): r[3] for r in world["roads"]}
        distance, step = routes("japan", False)
        island = {c for c, city in world["cities"].items() if city["region"] == "shikoku"}
        self.assertTrue(island)
        self.assertFalse(island & set(distance["gifu"]))                    # 四國沒有陸路可達
        here = "gifu"
        goal = max(distance["gifu"], key=distance["gifu"].get)
        while here != goal:
            self.assertNotEqual(kinds[frozenset((here, step[here][goal]))], "sea")
            here = step[here][goal]

    def test_homes_are_distinct_and_fair(self):
        world, (distance, _) = load_map("japan"), routes("japan")
        for count in (2, 24, capacity("japan")):
            homes = pick_homes(world, distance, count, random.Random(3))
            self.assertEqual(len(set(homes)), count)
            wealth = dict.fromkeys(homes, 0)
            for cid, city in world["cities"].items():
                wealth[min(homes, key=lambda h: (distance[cid][h], h))] += city["income"]
            if count == 24:
                self.assertGreater(min(wealth.values()), 0.55 * sum(wealth.values()) / count)
        self.assertGreaterEqual(capacity("japan"), 40)

    def test_seats_rotate_between_rounds(self):
        first, second = (seats(6, 2, turn, 1, "chubu") for turn in (0, 1))
        self.assertEqual((len(set(first)), len(set(second))), (6, 6))
        self.assertNotEqual(first, second)


class ClimateTest(unittest.TestCase):
    def test_calendar(self):
        year = 4 * RULES["season_days"]
        self.assertEqual([date(d) for d in (0, 1, 30, 31, 61, 91, year, year + 1)],
                         [(1, "spring", 1), (1, "spring", 1), (1, "spring", 30), (1, "summer", 1), (1, "autumn", 1),
                          (1, "winter", 1), (1, "winter", 30), (2, "spring", 1)])

    def test_forecast_always_comes_true(self):
        climate = Climate(list(REGIONS), random.Random(5))
        for day in range(1, 200):
            expected = climate.forecast
            climate.advance(day)
            self.assertEqual(climate.weather, expected)

    def test_seasons_shape_weather_and_harvest(self):
        climate, seen, warmth, crops = Climate(list(REGIONS), random.Random(2)), {}, {}, set()
        for day in range(1, 5 * 120 + 1):
            climate.advance(day)
            season = date(day)[1]
            for region, kind in climate.weather.items():
                seen.setdefault((season, region), []).append(kind)
            warmth.setdefault((season, "ezo"), []).append(climate.temperature["ezo"])
            warmth.setdefault((season, "kyushu"), []).append(climate.temperature["kyushu"])
            crops |= set(climate.harvest.values()) if season == "autumn" else set()
            if season in ("winter", "spring"):
                self.assertEqual(set(climate.harvest.values()), {"normal"})
        self.assertNotIn("snow", seen["summer", "kyushu"])
        self.assertGreater(seen["winter", "hokuriku"].count("snow"), seen["winter", "kyushu"].count("snow"))
        self.assertGreater(seen["autumn", "kyushu"].count("storm"), 0)
        mean = {k: sum(v) / len(v) for k, v in warmth.items()}
        self.assertLess(mean["winter", "ezo"], mean["winter", "kyushu"] - 5)
        self.assertLess(mean["winter", "kyushu"], mean["summer", "kyushu"] - 15)
        self.assertEqual(crops, set(realm.HARVESTS))

    def test_rain_slows_mountain_passes_more_than_highways(self):
        def pace(weather, start, end):
            match = ready({"build": one_army(SPEAR)}, {})
            set_sky(match, weather)
            army = match.factions["F1"].armies[0]
            on_road(match, army, start, end)
            return match.daily_pace(army)
        highway, trail = (pace("rain", *road) / pace("clear", *road) for road in (("kiyosu", "gifu"), ("gujo", "kiso")))
        self.assertLess(trail, highway)
        self.assertLess(highway, 1)

    def test_cold_hurts_only_armies_in_the_field(self):
        cape = dict(SPEAR, gear="mino")
        for city, squad, loss in (("gifu", SPEAR, 0), ("suwa", SPEAR, 6), ("suwa", cape, 0)):
            match = ready({"build": one_army(dict(squad, soldiers=500))}, {})
            set_sky(match, "snow", RULES["cold"]["below"] - 1)
            army = match.factions["F1"].armies[0]
            place(match, army, city)
            match.cities["suwa"].defense = match.cities["suwa"].max_defense = 10 ** 6
            match.play_day()
            self.assertEqual((army.soldiers, match.factions["F1"].stats["frozen"]), (500 - loss, loss))

    def test_heat_wears_out_marching_armies(self):
        match = ready({"build": one_army(SPEAR), "command": march_to("gujo")}, {})
        set_sky(match, "clear", RULES["heat"]["above"] + 1)
        squad = match.factions["F1"].armies[0].squads[0]
        match.play_day()
        self.assertEqual(squad.morale, squad.max_morale - RULES["heat"]["morale"])


class NationTest(unittest.TestCase):
    """開局、滅亡、統一與排名。"""

    def test_muster_respects_budget_and_rules(self):
        rich = dict(SPEAR, unit="samurai", armor="oyoroi", soldiers=60)
        bad, locked = dict(SPEAR, unit="peasant", weapon="tanegashima"), dict(SPEAR, weapon="nagae_yari")
        match = ready({"build": lambda i: {"armies": [{"squads": [bad, locked, rich, dict(rich, gear="nobori")]}] * 60}}, {})
        faction = match.factions["F1"]
        self.assertGreaterEqual(faction.gold, 0)
        self.assertLessEqual(len(faction.armies), RULES["max_armies"])
        self.assertEqual(sum(a.value for a in faction.armies) + faction.gold, RULES["start_gold"])
        self.assertTrue(all(s.unit == "samurai" for a in faction.armies for s in a.squads))
        self.assertTrue(any("槍衾" in issue for issue in match.issues["F1"]))

    def test_doctrine_changes_the_opening(self):
        def start(doctrine, *squads):
            return ready({"build": lambda i: {"doctrine": doctrine, "research": ["volley"], "tax": "heavy",
                                              "armies": [{"leader": "fierce", "squads": list(squads)}]}}, {})
        gun = {"unit": "gunner", "weapon": "tanegashima", "soldiers": 50, "row": "rear"}
        match = start("firearms", SPEAR, gun)
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        self.assertEqual(match.issues["F1"], [])
        self.assertEqual((faction.techs, faction.queue, faction.tax), (["smithing", "tanegashima"], ["volley"], "heavy"))
        self.assertEqual(army.leader.kind, "fierce")
        self.assertEqual(faction.gold, RULES["start_gold"] - 1000 - round(50 * 15 * 0.9) - REALM["leader_cost"])
        self.assertEqual(start("naval").factions["F1"].ships, realm.DOCTRINES["naval"]["ships"])
        self.assertTrue(any("還不能使用" in i for i in start("martial", SPEAR, gun).issues["F1"]))
        self.assertTrue(any("家風" in i for i in start("banana", SPEAR).issues["F1"]))

    def test_nation_falls_only_when_every_city_is_lost(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)}, {"build": one_army(SPEAR)})
        match.cities["ueda"].owner = "F2"
        match.cities["kofu"].owner = "F1"                                   # 居城失守，但還有上田
        match.play_day()
        self.assertTrue(match.factions["F2"].alive)
        self.assertTrue(match.factions["F2"].armies)
        match.cities["ueda"].owner = "F1"
        match.play_day()
        fallen = match.factions["F2"]
        self.assertEqual((fallen.alive, fallen.armies, fallen.rank, fallen.fallen_day), (False, [], 3, 2))
        self.assertIsNone(match.result)
        match.cities["hamamatsu"].owner = "F1"
        match.play_day()
        self.assertEqual((match.result["winner"], match.result["unified"]), ("F1", True))
        self.assertEqual([f.rank for f in match.factions.values()], [1, 3, 2])

    def test_conquest_unifies_the_land(self):
        match = Match([LocalPlayer({"build": one_army(SIEGE), "command": march_to("kofu")}), LocalPlayer({})],
                      1, "chubu", ["gifu", "kofu"])
        result = match.play()
        self.assertEqual((result["winner"], result["unified"]), ("F1", True))
        self.assertLess(result["days"], 60)

    def test_day_limit_ranks_by_cities_then_army(self):
        match = ready({}, {"build": one_army(SPEAR)}, {}, max_days=2)
        match.cities["ueda"].owner = "F3"
        match.play_day()
        match.play_day()
        self.assertFalse(match.result["unified"])
        self.assertEqual([f.rank for f in match.factions.values()], [3, 2, 1])


class RealmTest(unittest.TestCase):
    """金、米、民忠、建築、研究、造船。"""

    def test_upkeep_and_desertion(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=900))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        due = round(9000 * RULES["upkeep"])
        self.assertEqual((match.upkeep(faction), faction.gold), (due, 1000))
        income = city.income
        match.play_day()
        self.assertEqual((faction.gold, faction.soldiers), (1000 + income - due, 900))
        faction.gold = 0
        city.income = 0
        match.play_day()
        self.assertEqual((faction.gold, faction.soldiers), (0, 900 - round(900 * RULES["desertion"])))
        self.assertTrue(any(e["type"] == "unpaid" for e in faction.events))

    def test_armies_eat_rice_and_farms_follow_the_seasons(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=500))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        farm = city.farm
        match.play_day()
        self.assertAlmostEqual(faction.rice, RULES["start_rice"] + farm * realm.SEASONS["spring"]["farm"] - 500 * RULES["ration"], delta=1)
        match.day = 65
        self.assertEqual(match.domains()[2]["F1"], round(city.farm * realm.SEASONS["autumn"]["farm"]))
        match.climate.harvest["tokai"] = "poor"
        self.assertEqual(match.domains()[2]["F1"], round(city.farm * realm.SEASONS["autumn"]["farm"] * realm.HARVESTS["poor"]["farm"]))

    def test_empty_granary_starves_even_the_garrison(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=800))}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        match.cities["gifu"].base_farm = faction.rice = 0
        match.refresh_economy()
        for _ in range(RULES["base_food"] + 1):
            match.play_day()
        self.assertEqual(army.food, 0)
        self.assertLess(army.soldiers, 800)

    def test_supply_and_starvation_in_the_field(self):
        match = ready({"build": one_army(SPEAR)}, {})
        army = match.factions["F1"].armies[0]
        place(match, army, "suwa")
        match.cities["suwa"].max_defense = match.cities["suwa"].defense = 10 ** 6
        for _ in range(RULES["base_food"] - 1):
            match.play_day()
        self.assertEqual((army.food, army.soldiers), (1, 100))
        match.play_day()
        self.assertEqual((army.food, army.soldiers), (0, 92))

    def test_trade_has_a_daily_limit(self):
        match = ready({}, {})
        faction, rule = match.factions["F1"], REALM["trade"]
        match.apply_orders(faction, [{"type": "trade", "rice": 1000}, {"type": "trade", "rice": 9999}, {"type": "trade", "rice": -10}])
        self.assertEqual(faction.rice, RULES["start_rice"] + rule["daily"])
        self.assertEqual(faction.gold, RULES["start_gold"] - round(rule["daily"] * rule["buy"]))
        self.assertEqual(len(faction.errors), 1)

    def test_loyalty_drives_income_and_revolts(self):
        match = ready({}, {}, seed=3)
        faction, city = match.factions["F1"], match.cities["suwa"]
        give(match, "F1", "suwa")
        city.loyalty = 100
        match.refresh_economy()
        rich = city.income
        city.loyalty = 0
        match.refresh_economy()
        self.assertAlmostEqual(city.income / rich, REALM["loyalty"]["floor"], delta=0.02)
        match.apply_orders(faction, [{"type": "tax", "rate": "heavy"}])
        for _ in range(120):
            match.play_day()
            if city.owner is None:
                break
        self.assertIsNone(city.owner)
        self.assertEqual((events(match, "revolt")[0]["success"], faction.stats["revolts"]), (True, 1))

    def test_tax_trades_income_for_loyalty(self):
        result = {}
        for rate in REALM["tax"]:
            match = ready({}, {})
            give(match, "F1", "suwa")
            match.apply_orders(match.factions["F1"], [{"type": "tax", "rate": rate}])
            for _ in range(10):
                match.play_day()
            result[rate] = match.cities["suwa"].income, match.cities["suwa"].loyalty
        self.assertLess(result["light"][0], result["normal"][0])
        self.assertLess(result["normal"][0], result["heavy"][0])
        self.assertGreater(result["light"][1], result["normal"][1])
        self.assertGreater(result["normal"][1], result["heavy"][1])

    def test_buildings_take_time_and_need_slots(self):
        match = ready({}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        before = city.income
        match.apply_orders(faction, [{"type": "build", "city": "gifu", "building": b} for b in ("market", "paddy")])
        self.assertEqual((city.project, len(faction.errors)), (["market", realm.BUILDINGS["market"]["days"]], 1))
        for _ in range(realm.BUILDINGS["market"]["days"]):
            self.assertEqual(city.buildings, [])
            match.play_day()
        self.assertEqual(city.buildings, ["market"])
        self.assertGreater(city.income, before * 1.25)
        city.buildings = ["market", "paddy", "school", "granary", "office"][:city.slots]
        faction.errors = []
        match.apply_orders(faction, [{"type": "build", "city": "gifu", "building": "shrine"},
                                     {"type": "build", "city": "gifu", "building": "harbor"}])
        self.assertEqual(len(faction.errors), 2)
        match.apply_orders(faction, [{"type": "demolish", "city": "gifu", "building": "paddy"},
                                     {"type": "build", "city": "gifu", "building": "shrine"}])
        self.assertEqual((len(faction.errors), city.project[0]), (2, "shrine"))

    def test_research_unlocks_items_and_follows_prerequisites(self):
        match = ready({"build": one_army(SPEAR)}, {})
        faction, squad = match.factions["F1"], match.factions["F1"].armies[0].squads[0]
        better = {"type": "equip", "squad": squad.id, "armor": "tosei"}
        match.apply_orders(faction, [better, {"type": "research", "tech": "tosei"}])
        self.assertIn("當世具足", faction.errors[0])
        faction.knowledge = realm.TECHS["smithing"]["cost"]
        match.play_day()
        self.assertEqual((faction.techs, faction.queue), (["smithing"], ["tosei"]))
        faction.knowledge = realm.TECHS["tosei"]["cost"]
        match.play_day()
        self.assertEqual((faction.techs, faction.queue), (["smithing", "tosei"], []))
        match.apply_orders(faction, [better])
        self.assertEqual((faction.errors, squad.armor), ([], "tosei"))

    def test_recruiting_limits_and_discount(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=50))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        gold, room = faction.gold, city.recruit_left
        match.apply_orders(faction, [
            {"type": "reinforce", "squad": "F1-1-1", "soldiers": 50},
            {"type": "raise", "city": "gifu", "squads": [dict(SPEAR, soldiers=99999)]},     # 自動減到徵兵上限
            {"type": "reinforce", "squad": "F1-1-1", "soldiers": 1},                        # 今日額度用完
            {"type": "raise", "city": "kiyosu", "squads": [SPEAR]}])                        # 不是我方城池
        self.assertEqual(faction.gold, gold - 10 * room)
        self.assertEqual((faction.soldiers, city.recruit_left), (50 + room, 0))
        self.assertEqual(len(faction.errors), 2)
        ranch = next(c for c in match.cities.values() if c.trait == "horse")
        self.assertAlmostEqual(unit_price("cavalry", "yumi", "none", "none", None, ranch), (catalog.UNITS["cavalry"]["cost"] + 5) * 0.8)

    def test_soldiers_have_no_upper_limit(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=700), dict(SPEAR, soldiers=200))}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        self.assertEqual([s.soldiers for s in faction.armies[0].squads], [900])     # 相同裝備自動合併
        faction.gold, city.recruit_left = 10 ** 9, 10 ** 6
        match.apply_orders(faction, [{"type": "reinforce", "squad": "F1-1-1", "soldiers": 500000}])
        self.assertEqual((faction.errors, faction.soldiers), ([], 500900))

    def test_army_limit_grows_with_cities(self):
        tiny, rule = [dict(SPEAR, soldiers=10)], RULES["command"]
        match = ready({"build": lambda info: {"armies": [{"squads": tiny}] * 60}}, {})
        faction = match.factions["F1"]
        self.assertEqual(len(faction.armies), rule["base"] + rule["city"])
        more = {"type": "raise", "city": "gifu", "squads": tiny}
        match.apply_orders(faction, [more])
        self.assertIn("上限", faction.errors[-1])
        give(match, "F1", "gujo", "kiyosu")
        match.set_command(match.domains()[0])
        match.apply_orders(faction, [more] * 9)
        self.assertEqual(len(faction.armies), rule["base"] + 3 * rule["city"])
        give(match, "F2", "gujo", "kiyosu")
        match.set_command(match.domains()[0])
        self.assertEqual(len(faction.armies), rule["base"] + 3 * rule["city"])      # 丟了城，已有的部隊不會解散

    def test_a_handful_of_men_cannot_paralyse_a_city(self):
        match = ready({}, {"build": one_army(dict(SPEAR, soldiers=RULES["harass"] - 1))})
        place(match, match.factions["F2"].armies[0], "gifu")
        order = {"type": "raise", "city": "gifu", "squads": [SPEAR]}
        match.apply_orders(match.factions["F1"], [order])
        self.assertEqual((len(match.factions["F1"].armies), match.besieged("gifu", "F1")), (1, False))
        match.factions["F2"].armies[0].squads[0].soldiers = RULES["harass"]
        match.locate()
        match.apply_orders(match.factions["F1"], [order])
        self.assertEqual((len(match.factions["F1"].armies), match.besieged("gifu", "F1")), (1, True))

    def test_splitting_raiders_brings_no_extra_loot(self):
        def loot(parts):
            match = ready({"build": lambda info: {"armies": [{"squads": [dict(SPEAR, soldiers=600 // parts)]}] * parts}}, {})
            for army in match.factions["F1"].armies:
                army.siege_mode = "raid"
                place(match, army, "gujo")
            match.besiege(match.cities["gujo"])
            return match.factions["F1"].stats["looted"]
        self.assertGreater(loot(1), 0)
        self.assertLessEqual(loot(6), loot(1) + 6)

    def test_scattered_pickets_cannot_cut_off_a_retreat(self):
        for pickets, escaped in ((10, True), (150, False)):
            match = ready({"build": one_army(dict(SPEAR, soldiers=500))}, {"build": lambda info: {"armies": [
                {"squads": [dict(SPEAR, soldiers=pickets)]}] * 8}})
            army, around = match.factions["F1"].armies[0], list(match.cities["gifu"].neighbors)
            for picket, cid in zip(match.factions["F2"].armies, around):
                place(match, picket, cid)
            match.withdraw(army, routed=True)
            self.assertEqual((bool(army.squads), army.road is not None), (escaped, escaped))

    def test_a_merged_army_cannot_lend_its_leader_again(self):
        match = ready({"build": lambda info: {"armies": [{"squads": [SPEAR]}] * 3}}, {})
        faction = match.factions["F1"]
        match.apply_orders(faction, [{"type": "appoint", "army": "F1-1", "leader": "rider"},
                                     {"type": "merge", "army": "F1-1", "to": "F1-2"}, {"type": "merge", "army": "F1-1", "to": "F1-3"}])
        self.assertEqual([a.leader.kind if a.leader else None for a in faction.armies], ["rider", None])
        self.assertEqual(len(faction.errors), 1)

    def test_transfer_merge_and_redirect(self):
        match = ready({"build": one_army(SPEAR, BOW)}, {})
        faction = match.factions["F1"]
        match.apply_orders(faction, [{"type": "transfer", "squad": "F1-1-2", "to": "new", "name": "弓隊"},
                                     {"type": "transfer", "squad": "F1-1-1", "to": "F1-2", "soldiers": 40},
                                     {"type": "appoint", "army": "F1-2", "leader": "rider"}])
        self.assertEqual([[s.soldiers for s in a.squads] for a in faction.armies], [[60], [100, 40]])
        match.apply_orders(faction, [{"type": "merge", "army": "F1-2", "to": "F1-1"}])
        self.assertEqual([[s.soldiers for s in a.squads] for a in faction.armies], [[100, 100]])
        self.assertEqual(faction.armies[0].leader.kind, "rider")            # 大將跟著併過去
        army = faction.armies[0]
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "gujo"}])
        match.march(army)
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "gifu"}])
        match.march(army)
        self.assertEqual(army.city, "gifu")
        self.assertEqual(faction.errors, [])

    def test_merging_never_copies_soldiers_or_generals(self):
        kits = [dict(SPEAR, soldiers=10, armor=a, row=r) for a in ("none", "haraate", "domaru") for r in ("front", "rear", "wing", "reserve")]
        match = ready({"build": lambda i: {"armies": [
            {"squads": kits}, {"squads": [dict(kits[2], soldiers=500), dict(SPEAR, weapon="bamboo_spear", soldiers=10)], "leader": "fierce"}]}}, {})
        one = match.factions["F1"]
        full, extra = one.armies
        self.assertEqual(len(full.squads), RULES["max_squads"])
        full.squads[1].row = full.squads[0].row             # 兩支小隊變成一模一樣，仍然占兩個位置
        before = one.soldiers
        match.apply_orders(one, [{"type": "merge", "army": extra.id, "to": full.id}] * 3)
        self.assertEqual((one.soldiers, len(one.errors)), (before, 3))
        full.squads.pop()
        before = one.soldiers
        match.apply_orders(one, [{"type": "merge", "army": extra.id, "to": full.id},
                                 {"type": "recruit", "army": extra.id, "squad": dict(SPEAR, soldiers=10)}])
        self.assertEqual((one.soldiers, len(one.armies)), (before + 10, 2))
        self.assertEqual([a.leader is None for a in (full, extra)], [False, True])

    def test_newcomers_thin_out_the_field_works(self):
        match = ready({"build": lambda i: {"armies": [{"squads": [dict(SPEAR, soldiers=n)]} for n in (100, 300, 100)]}}, {})
        one = match.factions["F1"]
        dug, fresh, other = one.armies
        dug.works = other.works = 1.0
        match.apply_orders(one, [{"type": "merge", "army": fresh.id, "to": dug.id}])
        self.assertAlmostEqual(dug.works, 0.25)
        match.apply_orders(one, [{"type": "reinforce", "squad": other.squads[0].id, "soldiers": 100}])
        self.assertAlmostEqual(other.works, 0.5)

    def test_swapping_gear_is_never_cheaper_than_recruiting(self):
        """有折扣的裝備徵來再換掉，不能比直接徵募便宜。"""
        match = ready({}, {})
        one = match.factions["F1"]
        city = match.cities[one.home]
        city.trait, one.bonus["gun_cost"], one.gold = "gunsmith", -0.3, 10 ** 6
        gun = dict(unit="ashigaru", weapon="tanegashima", armor="domaru", gear="none", soldiers=100)
        one.techs += ["guns", "nanban"]

        def spent(orders):
            before, city.recruit_left = one.gold, 999
            match.apply_orders(one, orders)
            self.assertEqual(one.errors, [])
            return before - one.gold
        direct = spent([{"type": "raise", "squads": [dict(gun, weapon="yari")]}])
        cheap = spent([{"type": "raise", "squads": [gun]}])
        swapped = spent([{"type": "equip", "squad": one.armies[-1].squads[0].id, "weapon": "yari"}])
        self.assertGreaterEqual(cheap + swapped, direct)

    def test_training_and_leaders_grow(self):
        match = ready({"build": one_army(SPEAR)}, {})
        faction, city, army = match.factions["F1"], match.cities["gifu"], match.factions["F1"].armies[0]
        city.buildings.append("dojo")
        city.rebuild()
        match.apply_orders(faction, [{"type": "raise", "city": "gifu", "squads": [BOW]}])
        self.assertEqual(faction.armies[1].squads[0].training, RULES["training"]["start"] + realm.BUILDINGS["dojo"]["effects"]["training"])
        before = army.squads[0].training
        match.play_day()
        self.assertEqual(army.squads[0].training, before + 1)
        match.apply_orders(faction, [{"type": "appoint", "army": "F1-1", "leader": "steadfast"}])
        first = army.leader.battle("taken")
        army.leader.learn(1000)
        self.assertEqual(army.leader.level, REALM["leader_level"]["max"])
        self.assertLess(army.leader.battle("taken"), first)


class DiplomacyTest(unittest.TestCase):
    def propose(self, match, kind="truce", days=60):
        match.apply_orders(match.factions["F1"], [{"type": "pact", "to": "F2", "kind": kind, "days": days}])
        match.apply_orders(match.factions["F2"], [{"type": "pact", "to": "F1", "kind": kind, "days": 20}])
        match.day += match.ride(match.factions["F1"], match.factions["F2"].home)        # 使者在路上
        match.diplomacy()

    def test_pact_needs_both_sides_and_expires(self):
        match = ready({}, {}, {})
        match.apply_orders(match.factions["F1"], [{"type": "pact", "to": "F2", "kind": "truce"}])
        match.diplomacy()
        self.assertFalse(match.friendly("F1", "F2"))
        travel = match.ride(match.factions["F1"], match.factions["F2"].home)
        self.assertGreater(travel, 0)
        self.assertEqual(match.me(match.factions["F2"], 0, 0)["offers"], {})                # 使者還沒到
        match.day += travel
        self.assertEqual(match.me(match.factions["F2"], 0, 0)["offers"]["F1"]["kind"], "truce")
        self.propose(match)
        self.assertEqual(match.factions["F1"].pacts, {"F2": {"kind": "truce", "until": match.day + 20}})
        self.assertFalse(match.allied("F1", "F2"))
        for _ in range(21):
            match.play_day()
        self.assertFalse(match.friendly("F1", "F2"))

    def test_truce_prevents_battle_and_siege(self):
        match = ready({"build": one_army(dict(SIEGE, soldiers=300)), **FIGHT}, {"build": one_army(SPEAR), **FIGHT}, {})
        self.propose(match)
        place(match, match.factions["F1"].armies[0], "kofu")
        match.play_day()
        city = match.cities["kofu"]
        self.assertEqual((match.day_battles, city.defense), ([], city.max_defense))

    def test_allies_share_vision_and_supply(self):
        match = ready({"build": one_army(SPEAR)}, {}, {})
        self.assertNotIn("suwa", match.vision(match.factions["F1"]))
        self.propose(match, "alliance")
        self.assertIn("suwa", match.vision(match.factions["F1"]))
        army = match.factions["F1"].armies[0]
        place(match, army, "kofu")
        army.food = 1
        match.play_day()
        self.assertEqual(army.food, army.max_food)

    def test_breaking_a_pact_has_notice_and_a_price(self):
        match = ready({}, {}, {})
        self.propose(match)
        loyalty = match.cities["gifu"].loyalty
        match.apply_orders(match.factions["F1"], [{"type": "break", "to": "F2"}])
        self.assertEqual(match.factions["F2"].pacts["F1"]["until"], match.day + REALM["break_notice"])
        self.assertEqual(match.cities["gifu"].loyalty, loyalty - REALM["break_loyalty"])

    def test_hegemon_and_final_duel_void_all_pacts(self):
        match = ready({}, {}, {})
        self.propose(match)
        give(match, "F1", *list(match.cities)[:10], "gifu")
        give(match, "F2", "kofu")
        give(match, "F3", "hamamatsu")
        match.diplomacy()
        self.assertFalse(match.friendly("F1", "F2"))

    def test_envoy_moves_gifts_and_words(self):
        match = ready({}, {}, {})
        one, two = match.factions["F1"], match.factions["F2"]
        match.apply_orders(one, [{"type": "envoy", "to": "F2", "gold": 500, "rice": 10 ** 9, "text": "共討濱松"}])
        self.assertEqual((one.gold, two.gold, one.rice), (RULES["start_gold"] - 500, RULES["start_gold"], 0))
        ride = match.ride(one, two.home)
        self.assertGreater(ride, 0)
        for later, arrived in ((ride - 1, 0), (ride, 500), (ride, 500)):            # 金米和使者一起到，而且只到一次
            match.day = later
            match.gifts_arrive()
            self.assertEqual(two.gold, RULES["start_gold"] + arrived)
        match.day = 0
        seen = [event for late, event in match.events_for(two, {})]
        self.assertEqual((seen[0]["text_said"], seen[0]["by"], seen[0]["faction"]), ("共討濱松", "me", "F1"))
        self.assertEqual(match.events_for(match.factions["F3"], dict.fromkeys(match.cities, 3)), [])

    def test_repeating_an_offer_does_not_delay_it(self):
        def ask(other, every):
            return {"command": lambda s: [{"type": "pact", "to": other, "kind": "truce"}] if s["day"] % every == 1 % every else []}
        signed = []
        for every in (1, 100):
            match = ready(ask("F2", every), ask("F1", every), {})
            self.assertGreater(match.ride(match.factions["F1"], match.factions["F2"].home), 0)
            while not match.factions["F1"].pacts and match.day < 20:
                match.play_day()
            signed.append(match.day)
        self.assertEqual(*signed)

    def test_envoys_cannot_flood_the_news(self):
        match = ready({}, {}, {})
        one, two = match.factions["F1"], match.factions["F2"]
        match.apply_orders(one, [{"type": "envoy", "to": "F2", "text": "喂"}] * 100 + [{"type": "envoy", "to": "F3", "text": "喂"}])
        self.assertEqual([e["by"] for e in events(match, "envoy")], ["F2", "F3"])
        self.assertIn("今天已經遣使", one.errors[0])
        two.mail = [(0, {"type": "envoy", "mine": True})] * 500             # 就算收到再多書信，要緊的消息仍排在前面
        match.event("tech", "要事", ["F2"], faction="F2")
        match.deliver_events(two, match.domains()[0]["F2"])
        self.assertEqual(two.events[0]["type"], "tech")

    def test_unseen_cities_do_not_reveal_their_owner(self):
        match = ready({}, {}, {})
        one = match.factions["F1"]
        match.play_day()
        dark = [c for c in match.cities if c not in match.vision(one)]
        self.assertGreater(len({match.cities[c].owner for c in dark}), 1)
        match.apply_orders(one, [{"type": "plot", "act": "incite", "city": c} for c in dark])
        self.assertEqual({e.split("（")[0] for e in one.errors}, {"指令 plot 被拒絕：目標城不在視野內"})

    def test_plots_hit_the_target_city(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)}, {})
        one, two, city = match.factions["F1"], match.factions["F2"], match.cities["kofu"]
        one.bonus["plot"] = 9                                   # 必定接近上限的成功率
        order = {"type": "plot", "city": "kofu", "act": "traitor"}
        match.apply_orders(one, [order])
        self.assertIn("視野", one.errors[0])
        place(match, one.armies[0], "suwa")

        def scheme(act):
            for _ in range(20):
                one.plotted, one.errors, before = 0, [], one.stats["plots"]
                match.apply_orders(one, [dict(order, act=act), order])
                self.assertEqual(len(one.errors), 1)            # 每天只能一次
                if one.stats["plots"] > before:
                    return
        scheme("traitor")
        self.assertAlmostEqual(city.defense, city.max_defense * (1 - realm.PLOTS["traitor"]["defense"]))
        loyalty = city.loyalty
        scheme("incite")
        self.assertEqual(city.loyalty, loyalty - realm.PLOTS["incite"]["loyalty"])
        rice = two.rice
        scheme("arson")
        self.assertAlmostEqual(two.rice, rice * (1 - realm.PLOTS["arson"]["rice"]))
        morale = two.armies[0].squads[0].morale
        scheme("rumor")
        self.assertEqual(two.armies[0].squads[0].morale, morale - realm.PLOTS["rumor"]["morale"])

    def test_cities_can_be_talked_into_changing_sides(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)}, {})
        one, order = match.factions["F1"], {"type": "plot", "city": "kiyosu", "act": "persuade"}
        one.gold, one.bonus["persuade"] = 10 ** 5, 9
        city = match.cities["kiyosu"]
        city.defense -= 100
        for _ in range(30):
            one.plotted = 0
            match.apply_orders(one, [order])
            if city.owner == "F1":
                break
        self.assertEqual((city.owner, city.defense), ("F1", city.max_defense - 100))        # 城防不變
        self.assertEqual(one.stats["persuaded"], 1)

        one.plotted, one.errors = 0, []
        match.apply_orders(one, [dict(order, city="kofu")])
        self.assertIn("相鄰", one.errors[0])
        give(match, "F2", "gujo")
        gujo, two = match.cities["gujo"], match.factions["F2"]
        gujo.loyalty = 80
        self.assertEqual(match.persuasion(one, gujo), 0)                    # 民忠高的城不會投降，但要去勸（或先探查）才知道
        gujo.loyalty = 20
        self.assertGreater(match.persuasion(one, gujo), 0)
        place(match, two.armies[0], "gujo")
        self.assertEqual(match.persuasion(one, gujo), 0)                    # 有守軍
        gold, one.plotted, one.errors = one.gold, 0, []
        match.apply_orders(one, [dict(order, city="gujo")])
        self.assertEqual((one.errors, one.gold), ([], gold - realm.PLOTS["persuade"]["cost"]))

    def test_a_city_won_on_the_day_the_last_one_fell_becomes_the_home(self):
        match = ready({}, {}, {})
        two, city = match.factions["F2"], match.cities["kiyosu"]
        give(match, "F3", "kiyosu")
        match.capture(match.cities["kofu"], "F1", ["F1", "F2"])
        match.capture(city, "F2", ["F2", "F3"])
        self.assertEqual((two.home, match.factions["F3"].home), ("kiyosu", "hamamatsu"))
        self.assertEqual([e["city"] for e in events(match, "home")], ["kiyosu"])
        self.assertLess(city.loyalty, realm.PLOTS["persuade"]["loyalty"])
        self.assertEqual(match.persuasion(match.factions["F1"], city), 0)       # 居城不會投降

    def test_prestige_follows_deeds_and_moves_loyalty_and_morale(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=300)), **FIGHT}, {"build": one_army(dict(SPEAR, soldiers=100)), **HOLD}, {})
        one, two = match.factions["F1"], match.factions["F2"]
        for faction in (one, two):
            place(match, faction.armies[0], "kiyosu")
        match.play_day()
        self.assertGreater(one.prestige, 50)
        self.assertLess(two.prestige, 50)
        one.pacts["F3"] = match.factions["F3"].pacts["F1"] = {"kind": "truce", "until": 99}
        before = one.prestige
        match.apply_orders(one, [{"type": "break", "to": "F3"}])
        self.assertAlmostEqual(one.prestige, before + REALM["prestige"]["break"])

        squad = one.armies[0].squads[0]
        one.prestige = 50.0
        one.recount()
        usual, city = squad.max_morale, match.cities["gifu"]
        one.prestige = 100.0
        match.uphold(one)
        self.assertEqual(squad.max_morale, usual + 5)
        self.assertLess(one.prestige, 100)                                                 # 逐日回到基準
        give(match, "F1", "kiyosu")
        match.cities["kiyosu"].trait = "capital"
        one.prestige = 50.0
        match.uphold(one)
        self.assertGreater(one.prestige, 50)
        self.assertEqual(dict(match.command_states(match.alive()))["F1"]["me"]["prestige"], round(one.prestige, 1))


class IntelTest(unittest.TestCase):
    """情報：視野的詳細程度、報告與軍令的遲緩、細作與虛報。"""
    NINJA = {"unit": "ninja", "weapon": "katana", "soldiers": 50}

    def setUp(self):
        self.rule = REALM["intel"]
        for table in (self.rule, realm.MISSIONS):
            self.addCleanup(table.update, dict(table))

    @staticmethod
    def mission(act, risk=None, **effects):
        """暫時改變一種細作任務的風險與效果；測試結束後還原。"""
        mission = realm.MISSIONS[act]
        realm.MISSIONS[act] = dict(mission, risk=mission["risk"] if risk is None else risk, effects=dict(mission["effects"], **effects))

    @staticmethod
    def look(match, fid="F1"):
        """這一天早晨 fid 收到的 state（不推進天數）。"""
        return dict(match.command_states(match.alive()))[fid]

    def test_distance_decides_how_much_is_visible(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(dict(SPEAR, soldiers=400))})
        mine, foe = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        match.day = 1
        place(match, foe, "gujo")                                           # 鄰城：只看得到概數
        far = self.look(match)["enemy_armies"][0]
        self.assertEqual((far["detail"], far["squads"], far["leader"], far["food"], far["destination"]), (1, [], None, None, None))
        self.assertLessEqual(abs(far["soldiers"] / 400 - 1), self.rule["blur"] + 0.13)
        place(match, mine, "gujo")                                          # 同一座城：看得清編成，但不知道士氣與兵糧
        near = self.look(match)["enemy_armies"][0]
        self.assertEqual((near["detail"], near["soldiers"], near["squads"][0]["unit"]), (2, 400, "ashigaru"))
        self.assertEqual((near["squads"][0]["morale"], near["food"]), (None, None))
        place(match, mine, "gifu")
        match.factions["F1"].spies["gujo"] = agent("stay")
        deep = self.look(match)["enemy_armies"][0]                          # 有細作：瞭若指掌
        self.assertEqual((deep["detail"], deep["food"], deep["squads"][0]["morale"]), (3, foe.food, foe.squads[0].morale))

    def test_a_garrison_hides_behind_its_walls(self):
        """躲在自家城裡的守軍，遠處看不出有沒有人；派細作、斥候或親自到城下才知道虛實。"""
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)})
        one, guard = match.factions["F1"], match.factions["F2"].armies[0]
        give(match, "F2", "gujo")
        match.day = 1

        def known(fid="F1"):
            state = self.look(match, fid)
            return state["cities"]["gujo"]["garrison"], [a["detail"] for a in state["enemy_armies"]]
        self.assertEqual(known(), (None, []))
        self.assertEqual(known("F2"), (False, []))
        place(match, guard, "gujo")
        self.assertEqual(known(), (None, []))
        self.assertEqual(known("F2"), (True, []))
        one.spies["gujo"] = agent("scout")
        self.assertEqual(known(), (True, [3]))
        place(match, guard, "kiso")
        self.assertFalse(known()[0])
        one.spies.clear()
        place(match, guard, "gujo")
        place(match, one.armies[0], "gujo")                                 # 圍城的部隊看得到守軍，守軍也看得到他
        self.assertEqual(known(), (True, [2]))
        self.assertEqual(known("F2"), (True, [2]))
        match.cities["gujo"].owner = None                                   # 不是自己的城就沒有城牆可躲
        place(match, one.armies[0], "gifu")
        self.assertEqual(known(), (False, [1]))

    def test_scouts_see_the_neighbouring_cities_clearly(self):
        scout = {"unit": "hayauma", "weapon": "bajo_yari", "armor": "none", "gear": "none", "soldiers": self.rule["scouts"], "row": "reserve"}
        for men, detail in ((self.rule["scouts"], 2), (self.rule["scouts"] - 10, 1)):
            match = ready({"build": one_army(SPEAR, dict(scout, soldiers=men))}, {"build": one_army(SPEAR)})
            match.day = 1
            place(match, match.factions["F2"].armies[0], "gujo")
            self.assertEqual(self.look(match)["enemy_armies"][0]["detail"], detail)

    def test_city_secrets_stay_unknown_until_probed(self):
        match = ready({"build": one_army(SPEAR)}, {})
        one, city = match.factions["F1"], match.cities["gujo"]
        give(match, "F2", "gujo")
        city.loyalty, city.buildings, city.defense = 33.0, ["market"], 50.0
        match.day = 5
        known = self.look(match)["cities"]["gujo"]
        self.assertEqual((known["owner"], known["defense"], known["seen"]), ("F2", 50.0, 5))        # 城外看得到的
        self.assertEqual((known["loyalty"], known["buildings"], known["probed"]), (None, None, None))
        one.spies["gujo"] = agent("scout")
        known = self.look(match)["cities"]["gujo"]
        self.assertEqual((known["loyalty"], known["buildings"], known["probed"]), (33, ["market"], 5))
        one.spies.clear()
        match.day, city.loyalty = 6, 80.0
        known = self.look(match)["cities"]["gujo"]
        self.assertEqual((known["loyalty"], known["probed"], known["seen"]), (33, 5, 6))             # 停在上次探得的樣子

    def test_a_spy_inside_opens_the_gates_unless_turned(self):
        aid, left, odds = realm.MISSIONS["gate"]["effects"], {}, {}
        for lie in (None, "none", 1.8):
            match = ready({"build": one_army(SIEGE)}, {})
            one, city = match.factions["F1"], match.cities["gujo"]
            give(match, "F2", "gujo")
            city.defense = city.max_defense = 1000.0
            if lie != "none":
                one.spies["gujo"] = agent("gate", lie)
            place(match, one.armies[0], "gujo")
            match.day = 0
            match.open_book(one)
            one.book["gujo"] = (*one.book["gujo"][:PROBED], 0, *one.book["gujo"][PROBED + 1:])         # 已經探明
            odds[lie] = match.insider("F1", "gujo", "night")
            match.besiege(city)
            left[lie] = 1000 - city.defense
        self.assertAlmostEqual(left[None] / left["none"], 1 + aid["siege"], places=2)
        self.assertAlmostEqual(left[1.8] / left["none"], 1 - aid["siege"], places=2)
        self.assertEqual(odds, {None: aid["night"], "none": 0.0, 1.8: -aid["night"]})

    def test_unseen_conquests_are_not_reported(self):
        match = ready({}, {})
        far = next(c for c in match.cities if c not in match.vision(match.factions["F1"]) and match.cities[c].owner is None)
        match.factions["F1"].spies[far] = agent("scout")
        self.look(match)
        match.factions["F1"].spies.clear()
        match.day = 1
        give(match, "F2", far)
        state = self.look(match)
        self.assertEqual((state["cities"][far]["owner"], state["cities"][far]["visible"]), ("neutral", False))
        self.assertEqual(state["factions"]["F2"]["cities"], 0)

    def test_opening_knowledge_stops_at_the_horizon(self):
        """開局只知道自己的城；鄰城只看得到城外，其餘的城連主人是誰都不知道。"""
        match = ready({}, {})
        one, rival = match.factions["F1"], match.factions["F2"]
        for state in (match.build_state("F1"), self.look(match)):
            cities, near, rides = state["cities"], match.vision(one), match.rides(one)[0]
            self.assertEqual(({c: v["delay"] for c, v in cities.items()}, cities[one.home]["probed"] is None), (rides, False))
            for cid, city in cities.items():
                known = {key for key in LIVE if city[key] is not None} - {"project"}
                self.assertEqual(known, set() if cid not in near else set(LIVE[:OUTSIDE]) if cid != one.home else set(LIVE) - {"project"}, cid)
                self.assertEqual((city["seen"] is None, city["probed"] is None), (cid not in near, cid != one.home))
            self.assertEqual([state["factions"]["F2"][key] for key in ("cities", "home", "techs", "gold", "spied")], [0, None, [], None, None])
        one.spies[rival.home] = agent("scout")
        for match.day in range(1, 2 + rides[rival.home]):
            state = self.look(match)
        self.assertEqual((state["factions"]["F2"]["home"], state["cities"][rival.home]["owner"]), (rival.home, "F2"))

    def distant(self, *extra):
        """F1 的部隊在兩天使番路程外的清洲。"""
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR), **HOLD}, *extra)
        one, army = match.factions["F1"], match.factions["F1"].armies[0]
        give(match, "F1", "kiyosu")
        place(match, army, "kiyosu")
        self.rule["courier"] = match.distance["gifu"]["kiyosu"] / 2.5
        match.ridden.clear()
        self.assertEqual(match.rides(one)[0]["kiyosu"], 2)
        return match, one, army

    def test_orders_reach_distant_armies_days_later(self):
        match, one, army = self.distant()
        match.play_day()
        match.apply_orders(one, [{"type": "formation", "army": army.id, "formation": "choda"}])
        self.assertEqual((army.formation, len(one.couriers)), ("gyorin", 1))
        match.play_day()
        self.assertEqual(army.formation, "gyorin")
        match.play_day()
        self.assertEqual((army.formation, one.couriers), ("choda", []))
        match.apply_orders(one, [{"type": "formation", "army": army.id, "formation": "gyorin"}])
        place(match, army, "gifu")                                          # 走近居城，較晚的命令反而先到
        match.apply_orders(one, [{"type": "formation", "army": army.id, "formation": "kakuyoku"}])
        match.day += 1
        match.apply_orders(one, [{"type": "formation", "army": army.id, "formation": "kakuyoku"}])
        self.assertEqual(one.couriers, [])                                  # 舊的軍令作廢
        for _ in range(3):
            match.play_day()
        self.assertEqual(army.formation, "kakuyoku")

    def test_orders_travel_to_the_squad_they_are_about(self):
        """順便填上近處部隊的編號，不能讓給遠方小隊的軍令立刻生效。"""
        match, one, army = self.distant()
        match.order_raise(one, {"squads": [dict(SPEAR, soldiers=10)]})
        near = one.armies[-1]
        match.apply_orders(one, [{"type": "row", "squad": army.squads[0].id, "army": near.id, "row": "rear"}])
        self.assertEqual((army.squads[0].row, len(one.couriers)), ("front", 1))

    def test_reports_from_distant_armies_are_old(self):
        match, one, army = self.distant()
        for _ in range(3):
            match.play_day()
        men, today = army.soldiers, match.day + 1
        army.squads[0].soldiers -= 40
        match.day = today
        view = self.look(match)["my_armies"][0]
        self.assertEqual((view["soldiers"], view["seen"]), (men, today - 2))
        match.day += 2
        self.look(match)
        one.armies.clear()                                                  # 全軍覆沒，兩天後才知道
        reports = []
        for _ in range(4):
            match.day += 1
            reports.append(len(self.look(match)["my_armies"]))
        self.assertEqual(reports, [1, 1, 0, 0])

    def test_news_takes_the_same_road(self):
        match, one, army = self.distant()
        foe = match.factions["F2"].armies[0]
        match.play_day()
        place(match, foe, "kiyosu")
        match.players["F1"].functions["engage"] = lambda state: "attack"
        fought, heard = None, None
        for _ in range(5):
            match.play_day()
            if match.day_battles and not fought:
                fought = match.day
            news = [e for e in one.events if e["type"] == "battle"]
            if news and not heard:
                heard = match.day
                self.assertEqual(news[0]["day"], fought)
        self.assertEqual(heard - fought, 2)

    def test_a_besieged_city_falls_silent_unless_ninja_slip_out(self):
        for squad, silent in ((SPEAR, ["gifu"]), (self.NINJA, [])):
            match = ready({"build": lambda i, s=squad: {"doctrine": "shadow", "armies": [{"squads": [s]}]}}, {})
            match.ringed = {"gifu"}
            one = match.factions["F1"]
            self.assertEqual(match.me(one, 0, 0)["silent"], silent)
            give(match, "F1", "hamamatsu")
            match.day += 1
            days = match.rides(one)[0]
            self.assertEqual(days["gifu"], 0)
            self.assertEqual(days["gujo"], self.rule["siege"] if silent else 0)

    def test_beacons_and_relay_horses_speed_up_the_news(self):
        match, one, _ = self.distant()
        match.day += 1
        match.cities["kiyosu"].buildings.append("beacon")
        match.cities["kiyosu"].rebuild()
        self.assertEqual(match.rides(one)[0]["kiyosu"], 1)
        one.bonus["courier"] = 0.4
        self.assertEqual(match.rides(one)[0]["kiyosu"], 0)

    def test_the_seat_of_power_can_move_and_flees_when_lost(self):
        match = ready({}, {})
        one = match.factions["F1"]
        give(match, "F1", "kiyosu", "gujo")
        match.cities["kiyosu"].loyalty = 80.0
        match.apply_orders(one, [{"type": "home", "city": "kiyosu"}, {"type": "home", "city": "gifu"}])
        self.assertEqual((one.home, one.gold), ("gifu", RULES["start_gold"] - self.rule["move"]["cost"]))      # 還在路上
        self.assertIn("已經是居城", one.errors[0])
        match.play_day()
        self.assertEqual((one.home, one.moving), ("kiyosu", None))
        match.apply_orders(one, [{"type": "home", "city": "gifu"}])
        self.assertIn("20 天內", one.errors[0])
        prestige = one.prestige
        match.capture(match.cities["kiyosu"], "F2", ["F1", "F2"])
        self.assertEqual(one.home, "gifu")
        self.assertEqual(one.prestige, prestige + REALM["prestige"]["home"])
        self.assertTrue(events(match, "home"))

    def test_spies_travel_report_and_get_caught(self):
        match = ready({}, {"build": one_army(SPEAR)})
        one, city = match.factions["F1"], match.cities["kofu"]
        self.rule["spy"] = dict(self.rule["spy"], chance=9, risk=0, alert=0)
        match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": "stay"}, {"type": "spy", "city": "kofu"}])
        self.assertIn("已有細作", one.errors[0])
        travel = one.spies["kofu"]["arrive"] - match.day
        self.assertGreater(travel, 1)
        for _ in range(travel):
            self.assertFalse(one.spies["kofu"]["inside"])
            match.play_day()
        city.loyalty = 47.0
        for _ in range(match.rides(one)[0]["kofu"] + 1):
            match.play_day()
        state = self.look(match)
        self.assertEqual(state["enemy_armies"][0]["detail"], 3)
        self.assertEqual(round(state["cities"]["kofu"]["loyalty"]), 47 if city.loyalty == 47 else state["cities"]["kofu"]["loyalty"])
        self.assertEqual(state["factions"]["F2"]["gold"] is not None, True)             # 居城的細作還能探得國情
        self.assertGreater(state["factions"]["F2"]["spied"], 0)
        self.rule["spy"] = dict(self.rule["spy"], risk=1, turn=0)
        match.play_day()
        self.assertEqual((one.spies, match.factions["F2"].stats["caught"]), ({}, 1))

    def test_turned_spies_send_back_lies(self):
        match = ready({}, {"build": one_army(dict(SPEAR, soldiers=200))})
        one = match.factions["F1"]
        self.rule["spy"] = dict(self.rule["spy"], risk=1, turn=1)
        one.spies["kofu"] = agent("stay")
        for _ in range(4):
            match.play_day()
        men = self.look(match)["enemy_armies"][0]["soldiers"]
        self.assertIn(men, [round(200 * lie) for lie in self.rule["spy"]["lie"]])
        self.assertNotIn("spy", [e["type"] for e in one.events])                        # 自己並不知情

    def test_guises_fool_only_distant_eyes(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(dict(SPEAR, soldiers=1000))})
        mine, foe = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        match.day = 1
        place(match, foe, "gujo")
        plain, speed = self.look(match)["enemy_armies"][0]["soldiers"], foe.speed
        for guise in ("large", "small"):
            match.apply_orders(match.factions["F2"], [{"type": "guise", "army": foe.id, "as": guise}])
            foe.guise = guise                                               # 使番可能要跑一天
            seen = self.look(match)["enemy_armies"][0]["soldiers"]
            self.assertAlmostEqual(seen / plain, realm.GUISES[guise]["seems"], delta=0.12)
            self.assertLess(foe.speed, speed)
        place(match, mine, "gujo")
        self.assertEqual(self.look(match)["enemy_armies"][0]["soldiers"], 1000)

    def test_forged_armies_are_believed_until_scouted(self):
        match = ready({}, {}, {"build": one_army(SPEAR)})
        one, two = match.factions["F1"], match.factions["F2"]
        match.forge(one, two, match.cities["kofu"], {"men": 2000, "as": "F3"})
        match.day = 1
        ghost = self.look(match, "F2")["enemy_armies"][0]
        self.assertEqual((ghost["faction"], ghost["detail"], ghost["soldiers"]), ("F3", 1, 2000))
        real = dict(glimpse(match.factions["F3"].armies[0].view(), 1), faction="F3", seen=1)
        self.assertEqual(list(ghost), list(real))                           # 光看欄位分不出真假
        two.spies[ghost["road"]["from"]] = agent("stay")
        match.haunt(two)
        self.assertEqual((two.ghosts, events(match, "exposed")[0]["faction"]), ([], "F1"))
        two.spies.clear()
        match.forge(one, two, match.cities["kofu"], {})
        for _ in range(3 * self.rule["forge"]["most"]):
            match.forge(one, two, match.cities["kofu"], {})
        self.assertEqual(len(two.ghosts), self.rule["forge"]["most"])       # 再多的假消息也塞不滿情報
        for _ in range(self.rule["forge"]["days"] + 1):
            match.play_day()
        self.assertEqual(two.ghosts, [])                                    # 日久自破

    def test_enemy_armies_are_listed_by_nation_and_number(self):
        """他國部隊依國家與編號排列；虛報的部隊也照編號排進去，從順序看不出真假。"""
        many = {"build": lambda i: {"armies": [{"squads": [SPEAR]}] * 2}}
        match = ready({}, {}, many, many)
        three, four = match.factions["F3"], match.factions["F4"]
        for army in three.armies + four.armies:
            place(match, army, "suwa")
        four.armies[0].id = "F4-10"                                         # 編號比大小，不是比字串
        match.forge(match.factions["F1"], match.factions["F2"], match.cities["kofu"], {"as": "F3"})
        match.day = 1
        want = ["F3-1", "F3-2", "F3-3", "F4-2", "F4-10"]
        self.assertEqual([g["id"] for g in match.factions["F2"].ghosts], ["F3-3"])
        self.assertEqual([a["id"] for a in self.look(match, "F2")["enemy_armies"]], want)
        match.players["F2"].packed = True                                   # 傳給獨立行程的精簡格式也一樣
        self.assertEqual([marshal.loads(row[1])["id"] for row in self.look(match, "F2")["enemy_armies"]], want)

    def test_letters_crossing_enemy_land_can_be_read(self):
        match, one, army = self.distant()
        self.rule.update(intercept=1.0, intercept_max=1.0)
        place(match, army, "hamamatsu")
        give(match, "F2", "hamamatsu", "kiyosu", "okazaki")
        match.day += 1
        match.apply_orders(one, [{"type": "move", "army": army.id, "to": "gifu"}])
        letter = events(match, "intercept")[0]
        self.assertEqual((letter["by"], letter["army"], letter["to"]), ("F2", army.id, "gifu"))
        self.assertEqual(one.couriers[0]["arrive"], match.day + match.rides(one)[0]["hamamatsu"] + 1)
        self.assertEqual(match.events_for(one, {}), [])                     # 發信的一方並不知道

    SCOUTS = {"unit": "hayauma", "weapon": "bajo_yari", "armor": "none", "gear": "none", "soldiers": 40, "row": "reserve"}

    def meet(self, mine, theirs, arrive=("F1", "F2"), answer="hold", prepare=lambda match: None, city="kiyosu", seed=1):
        """F1 與 F2 的部隊在同一座城遇上；arrive：當天才到的國家。回傳（match, F1 與 F2 在 engage() 收到的 state）。"""
        seen = {}

        def ask(fid):
            def engage(state):
                seen[fid] = state
                return answer
            return engage
        match = ready({"build": one_army(*mine), "engage": ask("F1")}, {"build": one_army(*theirs), "engage": ask("F2")}, seed=seed)
        match.day = 1
        for fid in ("F1", "F2"):
            army = match.factions[fid].armies[0]
            place(match, army, city)
            army.moved = fid in arrive
        prepare(match)
        match.locate()
        match.day_battles = []
        site = match.city_site(match.cities[city])
        match.encounter(site, {f: list(a) for f, a in match.garrison[city].items()})
        return match, seen["F1"], seen["F2"]

    def test_marching_blind_into_an_enemy_shows_only_banners(self):
        """行軍途中撞上敵人只看得到估計；有斥候、早就在場或在自己的城裡才看得清楚。"""
        big, scouts = dict(SPEAR, soldiers=1000), self.SCOUTS

        def detail(mine, theirs, **options):
            _, one, two = self.meet(mine, theirs, **options)
            return one["enemy_armies"][0]["detail"], two["enemy_armies"][0]["detail"]
        self.assertEqual(detail([SPEAR], [big]), (1, 1))
        self.assertEqual(detail([SPEAR, scouts], [big]), (3, 1))
        self.assertEqual(detail([SPEAR], [big], arrive=("F1",)), (1, 2))
        self.assertEqual(detail([SPEAR], [big], prepare=lambda match: give(match, "F2", "kiyosu")), (1, 2))
        self.assertEqual(detail([SPEAR], [big], prepare=lambda match: match.factions["F1"].spies.update(kiyosu=agent())), (3, 1))
        many = dict(scouts, soldiers=int(40 / self.rule["screen"]) + 10)
        self.assertEqual(detail([SPEAR, scouts], [SPEAR, many]), (1, 3))         # 斥候太少，被對方的斥候驅離

        _, one, _ = self.meet([SPEAR], [big])
        foe = one["enemy_armies"][0]
        self.assertEqual((foe["squads"], foe["formation"], foe["leader"]), ([], None, None))
        self.assertEqual((one["enemy_power"], one["powers"]), (foe["power"], {"F2": foe["power"]}))
        self.assertEqual(foe["power"], round(foe["soldiers"] * self.rule["typical"], 1))

        def bluff(match):
            match.factions["F2"].armies[0].guise = "large"
        _, fooled, _ = self.meet([SPEAR], [big], prepare=bluff)
        self.assertAlmostEqual(fooled["enemy_power"] / one["enemy_power"], realm.GUISES["large"]["seems"], delta=0.1)
        _, wise, _ = self.meet([SPEAR, scouts], [big], prepare=bluff)
        self.assertEqual(wise["enemy_armies"][0]["soldiers"], 1000)

    def test_a_turned_spy_deceives_the_general_too(self):
        lie = 0.5
        for spy in (agent("gate", lie), agent("gate")):
            def prepare(match):
                give(match, "F2", "kiyosu")
                match.factions["F1"].spies["kiyosu"] = spy
            _, one, _ = self.meet([SPEAR], [dict(SPEAR, soldiers=1000)], prepare=prepare)
            self.assertEqual((one["enemy_armies"][0]["detail"], one["enemy_armies"][0]["soldiers"]), (3, 500 if spy["lie"] else 1000))
            self.assertEqual(one["night_chance"]["F2"], round(RULES["night"]["base"] + realm.MISSIONS["gate"]["effects"]["night"] * (1 + 1 / self.rule["spy"]["roots"]), 2))

    def test_the_blind_side_suffers_in_the_opening_rounds(self):
        big, scouts = dict(SPEAR, soldiers=800), dict(self.SCOUTS, soldiers=60)
        match, _, _ = self.meet([big], [big, scouts], answer="attack")
        self.assertEqual(match.day_battles[0]["blind"], ["F1"])
        match, _, _ = self.meet([big], [big], answer="attack")
        self.assertEqual(match.day_battles[0]["blind"], [])                 # 雙方都看不清，誰也沒占便宜
        blind = Battle.__new__(Battle)
        blind.blind = {"F1"}

        class Unit:
            side = "F1"
        rounds = TACTICS["blind_rounds"]
        self.assertEqual([blind.fog(Unit, n) for n in range(1, rounds + 2)], [TACTICS["blind_taken"]] * rounds + [1.0])

    def test_scouts_may_see_through_an_ambush(self):
        def hide(match):
            army = match.factions["F2"].armies[0]
            army.pace, army.moved = "ambush", False
        big, city = dict(SPEAR, soldiers=300), "suwa"
        found = {}
        for name, mine in (("scouts", [big, self.SCOUTS]), ("none", [big])):
            found[name] = 0
            for seed in range(20):
                seen = []
                match = ready({"build": one_army(*mine), "engage": lambda state: seen.append(1) or "hold"},
                              {"build": one_army(big), "engage": lambda state: "attack"}, seed=seed)
                match.day = 1
                match.cities[city].terrain = "forest"
                for fid in ("F1", "F2"):
                    place(match, match.factions[fid].armies[0], city)
                match.factions["F1"].armies[0].moved = True
                hide(match)
                match.day_battles = []
                match.encounter(match.city_site(match.cities[city]), {f: list(a) for f, a in match.garrison[city].items()})
                self.assertEqual(match.day_battles[0]["surprised"], [] if seen else ["F1"])
                found[name] += bool(seen)
        self.assertEqual(found["none"], 0)
        self.assertTrue(4 <= found["scouts"] <= 16, found)

    def test_unprobed_cities_are_harder_to_take(self):
        left, odds = {}, {}
        for probed in (None, 0, 5):
            match = ready({"build": one_army(SIEGE)}, {})
            one, city = match.factions["F1"], match.cities["gujo"]
            give(match, "F2", "gujo")
            city.defense = city.max_defense = 1000.0
            match.day = 5 + self.rule["fresh"]
            match.open_book(one)
            one.book["gujo"] = (*one.book["gujo"][:PROBED], probed, *one.book["gujo"][PROBED + 1:])
            place(match, one.armies[0], "gujo")
            match.besiege(city)
            left[probed], odds[probed] = 1000 - city.defense, match.informed(one, city)
        self.assertEqual(odds, {None: False, 0: False, 5: True})
        self.assertAlmostEqual(left[None] / left[5], 1 - self.rule["unknown"]["siege"], places=2)
        self.assertEqual(left[None], left[0])
        city.owner = None
        one.book["gujo"] = (*one.book["gujo"][:PROBED], None, *one.book["gujo"][PROBED + 1:])
        self.assertTrue(match.informed(one, city))                          # 中立城沒有祕密

    def test_a_long_buried_spy_helps_more(self):
        match = ready({}, {})
        one, gain, roots = match.factions["F1"], realm.MISSIONS["gate"]["effects"]["siege"], self.rule["spy"]["roots"]
        one.spies["kofu"] = agent("gate")
        for match.day, times in ((0, 1), (roots // 2, 1.5), (roots, 2), (roots * 5, 2)):
            self.assertAlmostEqual(match.insider("F1", "kofu", "siege"), gain * times)
        give(match, "F1", *[c for c in match.cities if match.cities[c].owner is None][:self.rule["spy"]["per"]])
        self.look(match)
        self.assertEqual(match.spy_limit(one), self.rule["spy"]["limit"] + 1)

    def test_a_spy_at_court_overhears_marching_orders(self):
        def told(lie=None, act="listen", leak=1.0, city="kofu"):
            self.mission("listen", leak=leak)
            match = ready({}, {"build": one_army(SPEAR)})
            match.day = 1
            match.factions["F1"].spies[city] = agent(act, lie)
            for target in ("suwa", "suwa", "ueda"):                         # 同一道軍令只聽得到一次
                match.apply_orders(match.factions["F2"], [{"type": "move", "army": "F2-1", "to": target}])
            return match, events(match, "intercept")
        match, heard = told()
        self.assertEqual([(e["army"], e["to"], e["soldiers"], e["source"]) for e in heard], [("F2-1", "suwa", 100, "spy"), ("F2-1", "ueda", 100, "spy")])
        late = match.rides(match.factions["F1"])[0]["kofu"]
        self.assertGreater(late, 0)
        self.assertEqual([day for day, _ in match.events_for(match.factions["F1"], {})], [late, late])     # 消息要使番帶回來
        self.assertEqual(match.events_for(match.factions["F2"], {}), [])
        self.assertEqual([len(told(**options)[1]) for options in ({"act": "stay"}, {"leak": 0}, {"city": "suwa"})], [0, 0, 0])
        _, lies = told(lie=1.8)
        self.assertEqual({(e["to"], e["soldiers"]) for e in lies}, {("gifu", 180)})      # 反間送回的去向與人數都是假的

    def test_outside_the_seat_a_listener_hears_only_the_garrison(self):
        self.mission("listen", leak=1.0)
        match = ready({}, {"build": lambda i: {"armies": [{"squads": [SPEAR]}, {"squads": [SPEAR]}]}})
        one, two = match.factions["F1"], match.factions["F2"]
        give(match, "F2", "suwa")
        place(match, two.armies[1], "suwa")
        one.spies["suwa"] = agent("listen")
        match.apply_orders(two, [{"type": "move", "army": a.id, "to": "ueda"} for a in two.armies])
        self.assertEqual([e["army"] for e in events(match, "intercept")], ["F2-2"])

    def test_missions_wear_a_city_down(self):
        """破壞與離間每天損害城池，經營越久越厲害；已被收買的細作不動手。"""
        def after(act, lie=None, since=0):
            self.mission(act, risk=0, **({"delay": 1.0} if act == "sabotage" else {}))
            match = ready({}, {"build": one_army(SPEAR)})
            one, city = match.factions["F1"], match.cities["kofu"]
            match.day, city.project = 60, ["market", 9]
            one.spies["kofu"] = agent(act, lie, since)
            before = city.stores, city.defense, city.loyalty, match.factions["F2"].armies[0].squads[0].morale, -city.project[1]
            match.spies_at_work()
            now = city.stores, city.defense, city.loyalty, match.factions["F2"].armies[0].squads[0].morale, -city.project[1]
            return city, [round(x - y, 6) for x, y in zip(before, now)]
        harm, unrest = realm.MISSIONS["sabotage"]["effects"], realm.MISSIONS["sow"]["effects"]
        for since, times in ((60, 1), (0, 2)):
            city, lost = after("sabotage", since=since)
            self.assertEqual(lost, [round(x, 6) for x in (harm["stores"] * times, city.max_defense * harm["defense"] * times, 0, 0, 1)])
            _, lost = after("sow", since=since)
            self.assertEqual(lost, [0, 0, unrest["loyalty"] * times, unrest["morale"] * times, 0])
        for act in ("sabotage", "sow"):
            self.assertEqual(after(act, lie=1.8)[1], [0] * 5)
        self.assertEqual(after("stay")[1], [0] * 5)

    def test_sabotage_leaves_traces_without_a_name(self):
        self.mission("sabotage", risk=0)
        self.rule["spy"] = dict(self.rule["spy"], trace=1)
        match = ready({}, {}, {})
        match.factions["F1"].spies["kofu"] = agent("sabotage")
        match.spies_at_work()
        told = [[e for _, e in match.events_for(f, {"kofu": 3}) if e["type"] == "trace"] for f in match.factions.values()]
        self.assertEqual([len(x) for x in told], [0, 1, 0])
        self.assertEqual((told[1][0]["faction"], told[1][0]["act"], "F1" in str(told[1][0])), ("me", "sabotage", False))

    def test_watchmen_guard_their_own_city(self):
        match = ready({}, {})
        one, two, city = match.factions["F1"], match.factions["F2"], match.cities["kofu"]
        match.apply_orders(two, [{"type": "spy", "city": "gifu", "act": "guard"}, {"type": "spy", "city": "kofu", "act": "stay"},
                                 {"type": "spy", "city": "kofu", "act": "guard"}])
        self.assertEqual((len(two.errors), list(two.spies)), (2, ["kofu"]))
        plain = match.vigilance(two, city)
        match.day = two.spies["kofu"]["arrive"]
        match.spies_at_work()
        watch = realm.MISSIONS["guard"]["effects"]["watch"]
        self.assertAlmostEqual(match.vigilance(one, city), plain + watch)
        match.day += self.rule["spy"]["roots"]
        self.assertAlmostEqual(match.vigilance(one, city), plain + 2 * watch)
        give(match, "F1", "kofu")                                           # 城丟了，目付也就散了
        match.spies_at_work()
        self.assertEqual(two.spies, {})

    def test_a_spy_can_take_up_another_mission(self):
        match = ready({}, {})
        one = match.factions["F1"]
        match.day, one.spies["kofu"] = 40, agent("stay")
        gold = one.gold
        match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": "gate"}])
        self.assertEqual((one.errors, one.gold), ([], gold - realm.MISSIONS["gate"]["cost"]))
        self.assertEqual((one.spies["kofu"]["act"], one.spies["kofu"]["inside"], one.spies["kofu"]["since"]), ("gate", True, 40))
        self.assertAlmostEqual(match.insider("F1", "kofu", "siege"), realm.MISSIONS["gate"]["effects"]["siege"])    # 要重新經營
        match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": act} for act in ("gate", "scout", "guard")])
        self.assertEqual(len(one.errors), 3)

    def test_a_nation_without_cities_cannot_send_spies(self):
        match = ready({}, {})
        one = match.factions["F1"]
        match.cities["gifu"].owner = None
        gold = one.gold
        match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": "scout"}])
        self.assertIn("沒有城池", one.errors[0])
        self.assertEqual((one.spies, one.gold), ({}, gold))

    def test_friends_inside_make_a_conquered_city_loyal(self):
        calm = {}
        for act in ("stay", "gate"):
            match = ready({"build": one_army(SPEAR)}, {})
            give(match, "F2", "gujo")
            match.factions["F1"].spies["gujo"] = agent(act)
            match.capture(match.cities["gujo"], "F1", ["F1", "F2"])
            calm[act] = match.cities["gujo"].loyalty
        self.assertEqual(calm["gate"] - calm["stay"], realm.MISSIONS["gate"]["effects"]["calm"])

    def test_turned_spies_say_what_their_captor_wants(self):
        self.mission("listen", leak=1.0)
        match = ready({}, {"build": one_army(SPEAR)})
        one, two = match.factions["F1"], match.factions["F2"]
        match.day, one.spies["kofu"] = 1, agent("listen", lie=1.8)
        self.assertEqual(self.look(match, "F2")["me"]["turned"], [{"city": "kofu", "faction": "F1", "act": "listen", "as": "large", "to": None}])
        self.assertEqual(self.look(match)["me"]["turned"], [])
        feed = {"type": "feed", "city": "kofu", "from": "F1", "as": "small", "to": "nagashima"}
        match.apply_orders(one, [dict(feed, **{"from": "F2"})])
        self.assertEqual(len(one.errors), 1)
        match.apply_orders(two, [feed, {"type": "move", "army": "F2-1", "to": "suwa"}])
        self.assertEqual(two.errors, [])
        letter = events(match, "intercept")[0]
        self.assertEqual((letter["to"], letter["soldiers"], one.stats["fooled"], one.stats["intercepts"]), ("nagashima", 50, 1, 0))
        match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": "recall"}])                 # 召回來才查明真相
        self.assertEqual([(e["turned"], e["by"]) for e in events(match, "spy")], [(True, "F2")])
        self.assertEqual(one.spies, {})

    def test_a_turned_spy_is_freed_when_his_captor_loses_the_city(self):
        for owner in (None, "F3"):
            match = ready({}, {}, {})
            one, city = match.factions["F1"], match.cities["kofu"]
            match.day = 1
            for wait in (0, 1):                                             # 城獨立或易主之後立刻召回，或過一天才召回
                one.spies["kofu"], city.owner = agent("stay", lie=1.8), owner
                if wait:
                    match.spies_at_work()
                    self.assertIsNone(one.spies["kofu"]["lie"])
                match.day_events.clear()
                match.apply_orders(one, [{"type": "spy", "city": "kofu", "act": "recall"}])
                self.assertEqual((one.errors, one.spies, [e["by"] for e in events(match, "spy")]), ([], {}, [] if wait else ["F2"]))

    def test_false_orders_sound_like_real_ones(self):
        self.mission("listen", leak=1.0)
        heard = {}
        for kind in ("move", "decoy"):
            match = ready({}, {"build": one_army(SPEAR)})
            one, two = match.factions["F1"], match.factions["F2"]
            match.day, one.spies["kofu"] = 1, agent("listen")
            gold = two.gold
            match.apply_orders(two, [{"type": kind, "army": "F2-1", "to": "suwa"}])
            self.assertEqual((two.errors, two.armies[0].destination), ([], "suwa" if kind == "move" else None))
            heard[kind] = [e for _, e in match.events_for(one, {}) if e["type"] == "intercept"]
        self.assertEqual(gold - two.gold, self.rule["decoy"])
        self.assertEqual((len(heard["move"]), heard["move"]), (1, heard["decoy"]))                  # 對方看不出真假

    def test_captured_spies_confess(self):
        match = ready({}, {"command": lambda state: []})
        self.rule["spy"] = dict(self.rule["spy"], risk=1, turn=0)
        one, two = match.factions["F1"], match.factions["F2"]
        one.spies["kofu"] = agent()
        self.assertIsNone(self.look(match, "F2")["factions"]["F1"]["gold"])
        match.play_day()
        match.play_day()
        known = self.look(match, "F2")["factions"]["F1"]
        self.assertEqual((known["home"], two.stats["caught"], known["spied"]), ("gifu", 1, 1))
        self.assertIsNotNone(known["gold"])
        self.assertIsNone(self.look(match)["factions"]["F2"]["gold"])       # 派出細作的一方沒有得到什麼

    def test_successful_plots_leave_no_name(self):
        match = ready({"build": one_army(SPEAR)}, {"build": one_army(SPEAR)}, {})
        one, two = match.factions["F1"], match.factions["F2"]
        place(match, one.armies[0], "suwa")
        one.name = "某國"
        for chance, culprit in ((9, None), (-9, "F1")):
            one.bonus["plot"], one.plotted, match.day_events, seen = chance, 0, [], None
            while not seen or seen["success"] != (chance > 0):
                one.plotted, one.gold, match.day_events = 0, 10 ** 5, []
                match.apply_orders(one, [{"type": "plot", "city": "kofu", "act": "incite"}])
                seen = match.events_for(two, {})[0][1]
            self.assertEqual(seen["faction"], culprit)
            self.assertEqual(one.name in seen["text"], culprit is not None)


class CampaignTest(unittest.TestCase):
    """行軍、視野、遭遇、埋伏、海路與攻城。"""

    def test_march_takes_days_and_captures_city(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=700)), "command": march_to("gujo")}, {})
        army = match.factions["F1"].armies[0]
        self.assertEqual((army.speed, match.distance["gifu"]["gujo"]), (3, 6))
        match.play_day()
        self.assertEqual((army.city, army.road["done"]), (None, 3))
        match.play_day()
        self.assertEqual(army.city, "gujo")
        while match.day < 6 and match.cities["gujo"].owner is None:
            match.play_day()
        self.assertEqual(match.cities["gujo"].owner, "F1")

    def test_own_cities_can_be_passed_without_stopping(self):
        match = ready({"build": one_army(RIDER)}, {})
        army = match.factions["F1"].armies[0]
        for owner, stop in (("F1", "gifu"), (None, "kiyosu")):
            match.cities["kiyosu"].owner = match.cities["nagashima"].owner = owner
            place(match, army, "nagashima")
            army.destination = "gifu"
            match.march(army)
            self.assertEqual(army.city, stop)

    def test_forced_march_is_faster_but_tiring(self):
        match = ready({"build": one_army(SPEAR)}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        match.apply_orders(faction, [{"type": "pace", "army": "F1-1", "pace": "forced"}, {"type": "move", "army": "F1-1", "to": "gujo"}])
        match.play_day()
        self.assertEqual(army.road["done"], 3 * realm.PACES["forced"]["speed"])
        self.assertEqual(army.squads[0].morale, army.squads[0].max_morale - realm.PACES["forced"]["morale"])

    def test_fog_of_war(self):
        seen = []

        def watch(state):
            seen.append([(a["id"], a["faction"]) for a in state["enemy_armies"]])
            return []
        ninja = {"unit": "ninja", "weapon": "katana", "soldiers": 50}
        match = ready({"build": one_army(SPEAR), "command": watch, **HOLD},
                      {"build": lambda i: {"doctrine": "shadow", "armies": [{"squads": [SPEAR]}, {"squads": [ninja]}]}, **HOLD})
        plain, stealth = match.factions["F2"].armies
        match.play_day()
        for spot in ("gujo", "suwa", "gifu"):       # 岐阜的鄰城 → 視野外 → 同一座城
            place(match, plain, spot)
            place(match, stealth, spot)
            match.play_day()
        self.assertEqual(seen, [[], [("F2-1", "F2")], [], [("F2-1", "F2"), ("F2-2", "F2")]])

    def test_ambush_needs_cover_and_surprises_the_enemy(self):
        for city, hidden in (("gujo", True), ("kiyosu", False)):            # 森林藏得住，平原藏不住
            asked = []
            match = ready({"build": one_army(dict(SPEAR, soldiers=300)), **FIGHT},
                          {"build": one_army(dict(SPEAR, soldiers=300)), "engage": lambda s: asked.append(1) or "hold"})
            hunter, prey = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
            place(match, hunter, city)
            hunter.pace = "ambush"
            place(match, prey, city)
            self.assertEqual(match.hidden(hunter), hidden)
            match.play_day()
            self.assertEqual(match.day_battles[0]["surprised"], ["F2"] if hidden else [])
            self.assertEqual(bool(asked), not hidden)                       # 沒發現埋伏的一方不會被詢問

    def test_a_garrison_notices_ambushers_inside_its_walls(self):
        """埋伏只對剛走進來的敵軍有效，不能一邊圍攻一邊讓守軍視而不見。"""
        asked = []
        match = ready({"build": one_army(SPEAR), **HOLD},
                      {"build": one_army(SPEAR), "engage": lambda s: asked.append(len(s["enemy_armies"])) or "attack"})
        siege, guard = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        give(match, "F2", "gujo")
        place(match, siege, "gujo")
        place(match, guard, "gujo")
        siege.pace = "ambush"
        self.assertTrue(match.hidden(siege))
        match.play_day()
        self.assertEqual((asked, len(match.day_battles)), ([1], 1))
        self.assertEqual(match.day_battles[0]["surprised"], [])

    def guests(self, kind, men=400, guard=300, city="gujo", **options):
        """F1 的部隊駐在 F2 的 gujo，今天盟約到期。kind 是 None 表示本來就沒有盟約。"""
        match = ready({"build": one_army(dict(SPEAR, soldiers=men)), **FIGHT}, {"build": one_army(dict(SPEAR, soldiers=max(10, guard))), **HOLD}, {**HOLD}, **options)
        give(match, "F2", "gujo")
        guest, host = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        place(match, guest, city)
        place(match, host, "gujo" if guard else match.factions["F2"].home)
        guest.siege_mode = "storm"
        if kind:
            for one, two in (("F1", "F2"), ("F2", "F1")):
                match.factions[one].pacts[two] = {"kind": kind, "until": match.day}
        return match, guest, match.cities["gujo"]

    def test_former_allies_are_already_inside_the_walls(self):
        """同盟結束時已在城裡的部隊不受城牆阻擋；停戰的、剛開到的都還在城外。"""
        for kind, inside in (("alliance", 1.0), ("truce", 0.0), (None, 0.0)):
            match, guest, city = self.guests(kind)
            match.play_day()
            self.assertEqual((guest.inside, match.day_battles[0]["wall"] == 0), (inside, inside == 1), kind)
            for _ in range(7):
                guest.food = 9
                match.play_day()
            self.assertEqual(city.owner, "F1" if inside else "F2", kind)
        for kind, unhurt in (("alliance", True), ("truce", False)):         # 強攻空城：不必爬牆就沒有損失，水堀與櫓也擋不到
            match, guest, city = self.guests(kind, guard=0)
            city.max_defense = city.defense = 10 ** 6
            city.buildings = ["moat", "yagura"]
            city.rebuild({})
            city.defense = city.max_defense = 10 ** 6
            match.play_day()
            self.assertEqual(guest.soldiers == 400, unhurt, kind)

    def test_only_those_inside_when_the_alliance_ends_count(self):
        match, guest, city = self.guests("alliance", city="gifu")           # 同盟結束時還在自己的城
        match.play_day()
        self.assertEqual(guest.inside, 0)
        match, guest, city = self.guests("alliance")
        city.max_defense = city.defense = 10 ** 6
        match.play_day()
        late = match.factions["F1"].new_army("援軍", "gyorin", "gujo")
        late.add(dict(SPEAR, soldiers=guest.soldiers * 3))
        match.locate()
        match.apply_orders(match.factions["F1"], [{"type": "merge", "army": guest.id, "to": late.id}])
        self.assertAlmostEqual(late.inside, 0.25)                           # 少數內應不能讓整支大軍都算在城內
        late.destination, late.pace = "gifu", "normal"
        match.march(late)
        self.assertEqual(late.inside, 0)

    def test_former_allies_can_surprise_the_garrison_only_on_the_day_they_part(self):
        for kind, surprised in (("alliance", ["F2"]), ("truce", [])):
            match, guest, _ = self.guests(kind)
            guest.pace = "ambush"
            for expected in (surprised, []):
                match.play_day()
                self.assertEqual(match.day_battles[0]["surprised"], expected, kind)
                for army in (guest, match.factions["F2"].armies[0]):        # 隔天重來一次：守軍已經有了防備
                    place(match, army, "gujo")
                    army.squads[0].soldiers, army.squads[0].morale, army.retreating = 400, 60, False
                guest.pace = "ambush"

    def camp(self, *parts, siege="encircle"):
        """F1 有幾支部隊進駐敵國的 gujo；parts 是每支的人數。"""
        match = ready({"build": lambda info: {"armies": [{"squads": [dict(SPEAR, soldiers=n)]} for n in parts]}, **HOLD}, {**HOLD}, {**HOLD})
        give(match, "F2", "gujo")
        for army in match.factions["F1"].armies:
            place(match, army, "gujo")
            army.siege_mode = siege
        return match, match.cities["gujo"]

    def test_a_handful_of_men_cannot_hold_a_city(self):
        least = catalog.RULES["harass"]
        for parts, held in (((10,), False), ((least - 10,), False), ((least,), True), ((least // 2, least // 2), True)):
            match, city = self.camp(*parts)
            two = match.factions["F2"]
            whole = city.income + match.cities[two.home].income
            self.assertEqual(match.income("F2"), whole - city.income * held, parts)
            if held:
                with self.assertRaisesRegex(RuleError, "他國部隊"):
                    match.supply_city(two, "gujo")
            else:
                self.assertIs(match.supply_city(two, "gujo"), city)
            self.assertEqual(match.besieged("gujo", "F2"), held)                # 行軍要不要停下也看這個
            match.play_day()
            self.assertEqual("gujo" in match.encircled, held)

    def test_a_handful_of_men_cannot_starve_out_a_city(self):
        taken = {}
        for men in (10, catalog.RULES["harass"]):
            match, city = self.camp(men)
            for _ in range(30):
                for army in match.factions["F1"].armies:
                    army.food = army.max_food
                match.play_day()
            taken[men] = city.owner
        self.assertEqual(taken, {10: "F2", catalog.RULES["harass"]: "F1"})

    def test_a_handful_of_men_neither_help_nor_block_persuasion(self):
        least, chance = catalog.RULES["harass"], {}
        for men in (10, least):
            match, city = self.camp(men)
            city.owner, city.loyalty = "F2", 20.0
            chance[men] = match.persuasion(match.factions["F1"], city)
            three = match.factions["F3"]
            three.gold = 10000
            match.cities[next(iter(city.neighbors))].owner = "F3"
            match.vision = lambda faction: set(match.cities)
            order = {"type": "plot", "act": "persuade", "city": "gujo"}
            if men < least:
                match.order_plot(three, order)
            else:
                with self.assertRaisesRegex(RuleError, "包圍"):
                    match.order_plot(three, order)
        self.assertAlmostEqual(chance[least] - chance[10], realm.PLOTS["persuade"]["siege"])

    def test_small_ambushes_barely_shake_a_large_army(self):
        """盟友派一小隊埋伏，不能讓對手整支大軍中伏。"""
        shaken = {}
        for men in (10, 300):
            match = ready({"build": one_army(dict(SPEAR, soldiers=1000)), **HOLD}, {"build": one_army(dict(SPEAR, soldiers=1000)), **FIGHT},
                          {"build": one_army(dict(SPEAR, soldiers=men)), **FIGHT})
            prey, main, lurker = (match.factions[f].armies[0] for f in ("F1", "F2", "F3"))
            for one, other in (("F2", "F3"), ("F3", "F2")):
                match.factions[one].pacts[other] = {"kind": "alliance", "until": 99}
            for army in (prey, main, lurker):
                place(match, army, "gujo")
            prey.moved = main.moved = True
            lurker.pace = "ambush"
            self.assertTrue(match.lurks([lurker], match.city_site(match.cities["gujo"])))
            seen, fight = {}, match.fight

            def watch(site, armies, hostile, surprised, *rest):
                seen.update(surprised)
                return fight(site, armies, hostile, surprised, *rest)
            match.fight = watch
            match.encounter(match.city_site(match.cities["gujo"]), match.garrison["gujo"])
            shaken[men] = seen["F1"]
        self.assertAlmostEqual(shaken[10], 0.04)
        self.assertEqual(shaken[300], 1.0)

    def test_raiders_share_one_days_loot(self):
        looted = []
        for parts in (1, 5):
            match = ready({"build": lambda i, n=parts: {"armies": [{"squads": [dict(SPEAR, soldiers=1000 // n)]} for _ in range(n)]}}, {})
            for army in match.factions["F1"].armies:
                place(match, army, "gujo")
                army.siege_mode = "raid"
            match.play_day()
            looted.append(match.factions["F1"].stats["looted"])
        self.assertGreater(looted[0], 0)
        self.assertAlmostEqual(*looted, delta=5)

    def test_flooding_is_not_diluted_by_other_armies(self):
        effects = []
        for helpers in (0, 3):
            match = ready({"build": lambda i, n=helpers: {"armies": [{"squads": [dict(SPEAR, soldiers=m)]} for m in [900] + [10] * n]}}, {})
            one, city = match.factions["F1"], next(c for c in match.cities.values() if c.castle == "water" and not c.owner)
            for army in one.armies:
                place(match, army, city.id)
                army.siege_mode = "raid"
            one.armies[0].siege_mode = "flood"
            city.dam = 1.0
            match.play_day()
            effects.append(city.defense)
        self.assertAlmostEqual(*effects)

    def test_beating_a_handful_teaches_little(self):
        gains = []
        for foes in (10, 700):
            match = ready({"build": one_army(dict(SPEAR, soldiers=1000)), **FIGHT}, {"build": one_army(dict(SPEAR, soldiers=foes)), **HOLD})
            army, prey = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
            before = army.squads[0].training
            place(match, army, "kiyosu")
            place(match, prey, "kiyosu")
            match.play_day()
            self.assertEqual(match.day_battles[0]["sides"]["F1"]["result"], "win")
            gains.append(army.squads[0].training - before)
        self.assertLess(gains[0], 0.1 * gains[1])

    def test_hostile_armies_meet_on_the_road(self):
        for choice, fights in ((FIGHT, True), (HOLD, False)):
            match = ready({"build": one_army(SPEAR), **choice}, {"build": one_army(SPEAR), **HOLD})
            one, two = (match.factions[f].armies[0] for f in ("F1", "F2"))
            on_road(match, one, "gujo", "kiso", 4)
            on_road(match, two, "kiso", "gujo", 4)
            match.play_day()
            self.assertEqual(len(match.day_battles), fights)
            if fights:
                battle = match.day_battles[0]
                self.assertEqual((battle["kind"], battle["city"], battle["terrain"]), ("field", None, "pass"))
                self.assertEqual(battle["road"]["kind"], "pass")
                self.assertTrue(one.road and two.road)

    def test_armies_marching_side_by_side_never_meet(self):
        """前後只差一點點、走得一樣快的兩支部隊：不會碰面，也不能讓計算出錯。"""
        for gap in (1e-5, 1e-8, 1e-3):
            match = ready({"build": one_army(SPEAR), **FIGHT}, {"build": one_army(SPEAR), **FIGHT})
            one, two = (match.factions[f].armies[0] for f in ("F1", "F2"))
            on_road(match, one, "gujo", "kiso", 1)
            on_road(match, two, "gujo", "kiso", 1 + gap)
            match.play_day()
            self.assertEqual(match.day_battles, [])

    def test_no_battle_unless_someone_attacks(self):
        for choice, fights in (("hold", False), ("avoid", False), ("attack", True), ({"F1": "attack"}, True),
                               ({"all": "hold"}, False)):
            match = ready({"build": one_army(SPEAR), **HOLD}, {"build": one_army(SPEAR), "engage": lambda s, c=choice: c})
            for faction in match.factions.values():
                place(match, faction.armies[0], "suwa")
            match.play_day()
            self.assertEqual(bool(match.day_battles), fights, choice)

    def test_common_enemy_makes_two_nations_fight_side_by_side(self):
        big = dict(SPEAR, soldiers=300)
        join = {"build": one_army(big), "engage": lambda s: {"F1": "attack", "all": "hold"}}
        match = ready({"build": one_army(big), **FIGHT}, join, join)
        for faction in match.factions.values():
            place(match, faction.armies[0], "suwa")
        match.play_day()
        self.assertEqual(len(match.day_battles), 1)
        battle = match.day_battles[0]
        self.assertEqual(sorted(battle["hostile"]), [["F1", "F2"], ["F1", "F3"]])
        self.assertEqual([battle["sides"][f]["result"] for f in ("F1", "F2", "F3")], ["lose", "win", "win"])

    def test_sea_voyage_uses_own_ships_then_hires(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=100)), "command": march_to("toba")}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        faction.ships = {"kobaya": 2}
        place(match, army, "nagashima")
        gold = faction.gold
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "toba"}])
        match.march(army)
        self.assertTrue(army.at_sea)
        self.assertEqual((army.ships, army.hired, faction.ships["kobaya"]), ({"kobaya": 2}, 20, 0))
        self.assertEqual(faction.gold, gold - round(20 * REALM["hire"]))
        match.march(army)
        self.assertEqual((army.city, army.ships, faction.ships["kobaya"]), ("toba", {}, 2))
        faction.gold, army.destination = 0, "nagashima"
        faction.ships = {}
        match.march(army)
        self.assertEqual(army.city, "toba")                                 # 付不起船資，留在港內
        self.assertIn("雇船", faction.errors[-1])

    def test_storms_sink_ships_and_good_ships_survive_better(self):
        lost = {}
        for ship in ("kobaya", "tekkosen"):
            match = ready({"build": one_army(dict(SPEAR, soldiers=900))}, {})
            army = match.factions["F1"].armies[0]
            army.ships = {ship: 30}
            on_road(match, army, "toba", "nagashima", 1)
            set_sky(match, "storm")
            match.rough_seas(army)
            lost[ship] = 900 - army.soldiers
        self.assertGreater(lost["kobaya"], lost["tekkosen"])
        self.assertGreater(lost["tekkosen"], 0)

    def test_sea_battle_is_fought_on_ships(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=300)), **FIGHT}, {"build": one_army(dict(SPEAR, soldiers=300)), **HOLD})
        one, two = (match.factions[f].armies[0] for f in ("F1", "F2"))
        on_road(match, one, "toba", "nagashima", 1)
        on_road(match, two, "nagashima", "toba", 1)
        one.ships, two.hired = {"atakebune": 3}, 300
        match.play_day()
        battle = match.day_battles[0]
        self.assertEqual((battle["kind"], battle["terrain"]), ("sea", "sea"))
        self.assertGreater(battle["sides"]["F1"]["kills"], battle["sides"]["F2"]["kills"])
        self.assertEqual(match.factions["F1"].stats["sea_battles"], 1)

    def test_land_route_avoids_the_sea(self):
        match = ready({"build": one_army(SPEAR)}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        place(match, army, "toba")
        match.apply_orders(faction, [{"type": "move", "army": "F1-1", "to": "nagashima", "route": "land"}])
        self.assertEqual(match.paths["land"][1]["toba"].get("nagashima"), None)
        self.assertIn("陸路", faction.errors[0])

    def test_garrison_slows_the_siege_until_it_holds(self):
        progress = {}
        for men in (0, 30, 120, 400):
            match = ready({"build": one_army(dict(SPEAR, soldiers=max(men, 10))), **HOLD}, {"build": one_army(SIEGE), **HOLD})
            city, foe = match.cities["gifu"], match.factions["F2"].armies[0]
            if not men:
                match.factions["F1"].armies = []
            place(match, foe, "gifu")
            before = foe.soldiers
            match.play_day()
            progress[men] = city.max_defense - city.defense
            self.assertEqual(before > foe.soldiers, men > 0)                # 守軍會放箭
            self.assertEqual(match.income("F1"), 0)                         # 城內有他國部隊時沒有收入
        self.assertGreater(progress[0], progress[30])
        self.assertGreater(progress[30], progress[120])
        self.assertEqual(progress[400], 0)

    def test_encirclement_starves_the_garrison(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=80)), **HOLD}, {"build": one_army(SIEGE), **HOLD})
        city, guard, foe = match.cities["gifu"], match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        place(match, foe, "gifu")
        foe.siege_mode, food = "encircle", guard.food
        match.play_day()
        self.assertEqual((city.stores, guard.food), (city.max_stores - 1, food - 1))

    def test_small_detachments_cannot_stop_a_siege(self):
        """小股部隊進城應戰，大軍當天照樣攻城。"""
        progress = {}
        for men in (0, 10, 300):
            match = ready({"build": one_army(dict(SPEAR, soldiers=max(men, 10))), "engage": lambda s: "hold"},
                          {"build": one_army(dict(SPEAR, soldiers=600)), "engage": lambda s: "attack"})
            city, foe = match.cities["gifu"], match.factions["F2"].armies[0]
            if not men:
                match.factions["F1"].armies = []
            place(match, foe, "gifu")
            match.play_day()
            self.assertEqual(len(match.day_battles), int(men > 0))
            progress[men] = city.max_defense - city.defense
        self.assertGreater(progress[10], 0.9 * progress[0])
        self.assertLess(progress[300], 0.6 * progress[0])

    def test_a_skirmish_does_not_move_an_army_on_another_road(self):
        """同一天在一段路上趕走小股敵軍、又在另一段路上與人對峙，位置仍要落在所在的那段路上。"""
        picky = {"engage": lambda state: {a["faction"]: "attack" if a["faction"] == "F2" else "hold" for a in state["enemy_armies"]}}
        for seed in range(1, 9):                    # 兩段路的結算順序由亂數決定
            match = ready({"build": one_army(dict(RIDER, soldiers=900)), **picky}, {"build": one_army(SPEAR), **HOLD},
                          {"build": one_army(dict(SPEAR, soldiers=600)), **HOLD}, homes=("yoshida", "kofu", "ueda"), seed=seed)
            give(match, "F1", "kiyosu", "okazaki")
            army, scouts, watchers = (match.factions[f].armies[0] for f in ("F1", "F2", "F3"))
            army.pace = "forced"
            on_road(match, scouts, "yoshida", "okazaki", 0.5)
            on_road(match, watchers, "okazaki", "kiyosu", 1)
            on_road(match, army, "kiyosu", "okazaki", 0.5)
            army.destination = "hamamatsu"
            match.play_day()
            self.assertIn(army.id, match.fought)
            self.assertLessEqual(army.road["done"], army.road["length"])

    def test_no_land_route_across_the_sea_even_past_the_end_of_a_road(self):
        match = ready({"build": one_army(SPEAR)}, {})
        one = match.factions["F1"]
        army = one.armies[0]
        for done in (-1, 0, 2, 4, 5):
            on_road(match, army, "kiyosu", "okazaki", done)
            army.destination, one.errors = "okazaki", []
            match.apply_orders(one, [{"type": "move", "army": army.id, "to": "toba", "route": "land"}])
            self.assertIn("陸路", one.errors[0])
            self.assertEqual(army.destination, "okazaki")

    def test_skirmishers_on_the_road_do_not_delay_an_army(self):
        done = {}
        for men in (10, 300):
            match = ready({"build": one_army(dict(SPEAR, soldiers=600)), "engage": lambda s: "attack"},
                          {"build": one_army(dict(SPEAR, soldiers=men)), "engage": lambda s: "hold"})
            army, foe = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
            start, end = "gifu", next(iter(match.cities["gifu"].neighbors))
            on_road(match, army, start, end)
            on_road(match, foe, end, start, match.cities[start].neighbors[end] - 1)
            army.road["length"] = foe.road["length"] = 99
            foe.road["done"] = 98
            match.play_day()
            self.assertEqual(len(match.day_battles), 1)
            done[men] = army.road["done"]
        self.assertAlmostEqual(done[10], army.speed)
        self.assertLess(done[300], done[10])

    def test_walls_protect_only_those_who_stay_inside(self):
        walls = {}
        for stance in ("hold", "attack"):
            match = ready({"build": one_army(dict(SPEAR, soldiers=300)), "engage": lambda s, stance=stance: stance},
                          {"build": one_army(dict(SPEAR, soldiers=300)), "engage": lambda s: "attack"})
            place(match, match.factions["F2"].armies[0], "gifu")
            match.play_day()
            walls[stance] = match.day_battles[0]["wall"]
        self.assertAlmostEqual(walls["hold"], match.cities["gifu"].wall, 2)
        self.assertEqual(walls["attack"], 0)

    def test_garrison_breaks_out_when_the_city_falls(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=60)), **HOLD}, {"build": one_army(SIEGE), **HOLD})
        give(match, "F1", *match.cities["gifu"].neighbors)
        guard, foe = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        place(match, foe, "gifu")
        match.cities["gifu"].defense = 1.0
        match.play_day()
        self.assertEqual(match.cities["gifu"].owner, "F2")
        self.assertEqual(guard.soldiers, 60 - round(60 * RULES["garrison"]["fallen"]))
        self.assertTrue(guard.retreating and guard.road["from"] == "gifu")
        self.assertEqual(len(events(match, "breakout")), 1)

    def test_avoiding_battle_costs_stragglers_and_morale(self):
        lost = {}
        for name, chaser in (("foot", SPEAR), ("horse", RIDER)):
            for seed in range(60):
                match = ready({"build": one_army(dict(SPEAR, soldiers=200)), "engage": lambda s: "avoid"},
                              {"build": one_army(dict(chaser, soldiers=200)), "engage": lambda s: "attack"}, seed=seed)
                army = match.factions["F1"].armies[0]
                place(match, match.factions["F2"].armies[0], "gifu")
                match.play_day()
                if events(match, "evaded"):
                    lost[name] = 200 - army.soldiers
                    self.assertLess(army.squads[0].morale, army.squads[0].max_morale)
                    break
        self.assertEqual(lost["foot"], round(200 * RULES["evade"]["loss"]))
        self.assertGreater(lost["horse"], 2 * lost["foot"])

    def test_the_beaten_army_leaves_its_baggage(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=100)), "engage": lambda s: "attack"},
                      {"build": one_army(dict(SPEAR, soldiers=600)), "engage": lambda s: "attack"})
        loser, winner = match.factions["F1"].armies[0], match.factions["F2"].armies[0]
        place(match, winner, "gifu")
        winner.food = 5
        food = loser.food
        match.encounter(match.city_site(match.cities["gifu"]), match.garrison["gifu"])
        self.assertEqual(winner.food, 5 + RULES["baggage"]["seized"])
        self.assertEqual(loser.food, int(food * (1 - RULES["baggage"]["lost"])))

    def test_siege_modes_trade_speed_for_losses(self):
        result = {}
        for mode in ("siege", "storm", "encircle", "raid"):
            match = ready({"build": one_army(dict(SIEGE, soldiers=300))}, {})
            faction, army, city = match.factions["F1"], match.factions["F1"].armies[0], match.cities["ueda"]
            place(match, army, "ueda")
            city.defense = city.max_defense = 10 ** 5
            army.siege_mode, gold = mode, faction.gold
            match.besiege(city)
            result[mode] = 10 ** 5 - city.defense, 300 - army.soldiers, faction.gold - gold
        self.assertAlmostEqual(result["storm"][0] / result["siege"][0], realm.SIEGES["storm"]["power"], delta=0.01)
        self.assertLess(result["encircle"][0], result["siege"][0])
        self.assertEqual([result[m][1] > 0 for m in ("siege", "storm", "encircle")], [False, True, False])
        self.assertEqual(result["raid"][0], 0)
        self.assertGreater(result["raid"][2], 0)

    def test_encircled_city_falls_when_stores_run_out(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=300, gear="hyoro"))}, {})
        army, city = match.factions["F1"].armies[0], match.cities["ueda"]
        place(match, army, "ueda")
        army.siege_mode, city.stores = "encircle", 2
        match.play_day()
        self.assertGreater(city.defense, 0.8 * city.max_defense)
        for _ in range(4):
            match.play_day()
        self.assertEqual(city.owner, "F1")

    def test_cannons_prefer_flat_castles(self):
        gun = {"unit": "ishibiya", "weapon": "ozutsu", "armor": "none", "gear": "none", "soldiers": 100, "row": "rear"}
        army = Army("F1-1", "F1", "x", "gyorin", "x")
        army.add(gun)
        powers = [army.siege(realm.CASTLES[c]["cannon"]) for c in ("mountain", "flat")]
        self.assertGreater(powers[1], powers[0] * 1.5)

    def test_strongest_besieger_takes_the_city(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=500)), **HOLD}, {"build": one_army(SIEGE), **HOLD})
        for faction in match.factions.values():
            place(match, faction.armies[0], "suwa")
        match.cities["suwa"].defense = 10
        match.play_day()
        self.assertEqual(match.cities["suwa"].owner, "F2")

    def test_capturing_a_city_loots_its_share(self):
        match = ready({"build": one_army(SIEGE), "command": march_to("ueda")}, {}, homes=("fukashi", "kofu"))
        victim, city = match.factions["F2"], match.cities["ueda"]
        give(match, "F2", "ueda")
        city.buildings, victim.gold = ["market"], 5001
        while city.owner == "F2":
            before = victim.gold
            match.play_day()
        event = events(match, "captured")[0]
        self.assertEqual((event["faction"], event["from"], event["loot"]), ("F1", "F2", before // 2))
        self.assertGreater(event["loot_rice"], 0)
        self.assertEqual(city.buildings, [])                                # 唯一的建築在攻城時焚毀
        self.assertLess(city.loyalty, REALM["loyalty"]["neutral"])


    # ---------------------------------------------------------------- 築陣、夜襲、積雪、水攻、坑道、支城、封鎖
    def test_digging_in_takes_days_and_is_lost_by_moving(self):
        match = ready({"build": one_army(SPEAR), **HOLD}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        match.apply_orders(faction, [{"type": "pace", "army": "F1-1", "pace": "fortify"}, {"type": "move", "army": "F1-1", "to": "gujo"}])
        for _ in range(3):
            match.play_day()
        self.assertEqual((army.city, army.works), ("gifu", 1.0))
        match.apply_orders(faction, [{"type": "pace", "army": "F1-1", "pace": "normal"}, {"type": "move", "army": "F1-1", "to": "gujo"}])
        match.play_day()
        self.assertEqual(army.works, 0)

    def test_night_raid_is_a_gamble(self):
        seen = []

        def raid(state):
            seen.append(state["night_chance"]["F2"])
            return "night"
        done = []
        for seed in range(12):
            match = ready({"build": one_army(dict(SPEAR, soldiers=200)), "engage": raid}, {"build": one_army(dict(SPEAR, soldiers=200)), **HOLD},
                          seed=seed)
            one, two = (match.factions[f].armies[0] for f in ("F1", "F2"))
            place(match, one, "kiyosu")
            place(match, two, "kiyosu")
            match.play_day()
            battle, night = match.day_battles[0], events(match, "night")[0]
            self.assertTrue(battle["night"])
            self.assertEqual(battle["surprised"], ["F2"] if night["success"] else ["F1"])
            done.append(night["success"])
        self.assertEqual(set(seen), {RULES["night"]["base"]})
        self.assertEqual(set(done), {True, False})
        match.climate.weather = dict.fromkeys(match.climate.regions, "fog")
        two.leader = Leader("schemer", "智")
        site = match.city_site(match.cities["kiyosu"])
        chance = match.night_chance("F1", [one], [two], site)
        self.assertAlmostEqual(chance, RULES["night"]["base"] + RULES["night"]["fog"] - RULES["night"]["cunning"])

    def test_snow_and_floods_slow_the_roads(self):
        match = ready({"build": one_army(SPEAR)}, {})
        army = match.factions["F1"].armies[0]

        def pace(start, end, **state):
            for name in ("snow", "swell"):
                setattr(match.climate, name, dict.fromkeys(match.climate.regions, state.get(name, 0)))
            on_road(match, army, start, end)
            return match.daily_pace(army)
        self.assertLess(pace("gujo", "kiso", snow=10), 0.7 * pace("gujo", "kiso"))
        self.assertGreater(pace("gifu", "kiyosu", snow=10) / pace("gifu", "kiyosu"), pace("gujo", "kiso", snow=10) / pace("gujo", "kiso"))
        self.assertLess(pace("kiyosu", "iwamura", swell=6), pace("kiyosu", "iwamura"))
        self.assertEqual(pace("gifu", "kiyosu", swell=6), pace("gifu", "kiyosu"))

        climate = Climate(match.climate.regions, random.Random(1))
        region = climate.regions[0]
        climate.weather[region], climate.temperature[region] = "blizzard", -5
        climate.settle()
        depth = climate.snow[region]
        self.assertGreater(depth, 0)
        climate.weather[region], climate.temperature[region] = "clear", 15
        climate.settle()
        self.assertLess(climate.snow[region], depth)

    def test_flooding_drowns_a_low_lying_castle(self):
        match = ready({"build": one_army(dict(SIEGE, soldiers=120)), **HOLD}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        match.apply_orders(faction, [{"type": "siege", "army": "F1-1", "mode": "flood"}])
        self.assertIn("土木普請", faction.errors[0])
        faction.techs += ["masonry", "civil"]
        faction.recount()
        faction.gold = 9999
        match.apply_orders(faction, [{"type": "siege", "army": "F1-1", "mode": "flood"}])
        city = match.cities["suwa"]
        place(match, army, "suwa")
        days = 0
        while city.dam < 1 and days < 30:
            self.assertEqual(city.defense, city.max_defense)
            gold, days = faction.gold, days + 1
            match.besiege(city)
            self.assertEqual(faction.gold, gold - REALM["flood"]["cost"])
        self.assertGreater(days, 1)
        stores = city.stores
        match.besiege(city)
        self.assertLess(city.defense, city.max_defense)
        self.assertLessEqual(city.stores, stores - 3)
        hill = match.cities["gifu"]                              # 山城淹不了
        place(match, army, "gujo")
        match.besiege(match.cities["gujo"])
        self.assertEqual((match.cities["gujo"].dam, hill.dam), (0, 0))

    def flooded(self, unit="ashigaru"):
        """F2 的部隊在諏訪（水城）被 F1 用水攻圍住，堤防還差一點。"""
        match = ready({"build": one_army(dict(SIEGE, soldiers=600)), **HOLD}, {"build": one_army(dict(SPEAR, unit=unit, soldiers=300)), **HOLD})
        faction, city = match.factions["F1"], match.cities["suwa"]
        give(match, "F2", "suwa")
        faction.techs += ["masonry", "civil"]
        faction.recount()
        faction.gold, city.dam, city.stores = 9999, 0.9, 20
        faction.armies[0].siege_mode = "flood"
        for fid in ("F1", "F2"):
            place(match, match.factions[fid].armies[0], "suwa")
            match.factions[fid].armies[0].moved = False
        return match, city, match.factions["F2"].armies[0]

    def test_a_flood_traps_the_garrison(self):
        match, city, army = self.flooded()
        self.assertFalse(match.marooned(army))
        match.besiege(city)
        self.assertEqual(city.dam, 1)
        self.assertLess(army.soldiers, 300)                      # 灌城那天淹死一部分
        self.assertLessEqual(city.stores, 7)                     # 存糧泡爛一半，再加上斷糧
        self.assertEqual(len(events(match, "deluge")), 1)
        men = army.soldiers
        match.besiege(city)
        self.assertEqual((army.soldiers, len(events(match, "deluge"))), (men, 1))
        army.destination = "kofu"
        match.march(army)
        self.assertEqual(army.city, "suwa")
        self.assertEqual(len(events(match, "marooned")), 1)
        fights = []
        match.fight = lambda *args, **kwargs: fights.append(args)
        match.ask = lambda name, states: {"F2": "attack", "F1": "hold"}
        match.encounter(match.city_site(city), match.garrison["suwa"])
        self.assertEqual(fights, [])                              # 出不了城，也就打不出來
        army.moved = True                                         # 當天才趕到的援軍可以進攻
        match.encounter(match.city_site(city), match.garrison["suwa"])
        self.assertEqual(len(fights), 1)

    def test_boats_leave_a_flooded_castle(self):
        match, city, army = self.flooded()
        for squad in army.squads:
            squad.unit = "suigun"
        match.besiege(city)
        self.assertFalse(match.marooned(army))

    def test_countermines_cancel_sappers(self):
        def dug(foes):
            match = ready({"build": one_army(dict(SIEGE, soldiers=100, gear="none")), **HOLD},
                          {"build": one_army(dict(SIEGE, soldiers=max(10, foes), gear="none")), **HOLD}, homes=("gifu", "takato"))
            city, army = match.cities["takato"], match.factions["F1"].armies[0]
            if not foes:
                match.factions["F2"].armies = []
            place(match, army, "takato")
            army.siege_mode = "mine"
            return match.undermine([army], city, 1.0, {army.id: 1.0}) / city.max_defense
        self.assertLessEqual(dug(0), REALM["mine"]["most"])       # 再多人也不能一天挖垮一座城
        self.assertGreater(dug(0), dug(80))
        self.assertEqual(dug(120), 0)

    def test_drifters_fill_only_half_the_levy(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=10)), **HOLD}, {})
        faction, city = match.factions["F1"], match.cities["gifu"]
        faction.gold, city.recruit_left = 99999, 100
        match.apply_orders(faction, [{"type": "raise", "city": "gifu", "squads": [dict(SPEAR, unit="ronin", soldiers=500)]}])
        self.assertEqual((faction.armies[-1].soldiers, city.recruit_left), (200, 0))

    def test_tunnels_ignore_the_walls_but_need_sappers(self):
        def progress(unit, mode, men=0):
            match = ready({"build": one_army(dict(SIEGE, unit=unit, soldiers=300, gear="none")), **HOLD},
                          {"build": one_army(dict(SPEAR, soldiers=max(10, men))), **HOLD}, homes=("gifu", "takato"))
            city, army = match.cities["takato"], match.factions["F1"].armies[0]
            if not men:
                match.factions["F2"].armies = []
            place(match, army, "takato")
            army.siege_mode = mode
            match.besiege(city)
            return city.max_defense - city.defense, 300 - army.soldiers
        self.assertEqual(progress("ashigaru", "mine")[0], 0)
        self.assertGreater(progress("engineer", "mine")[0], progress("engineer", "siege")[0])
        self.assertGreater(progress("engineer", "mine")[1], 0)
        self.assertGreater(progress("engineer", "mine", 150)[0], 0)
        self.assertEqual(progress("engineer", "siege", 150)[0], 0)

    def test_local_militia_holds_a_city_without_an_army(self):
        def progress(built):
            match = ready({"build": one_army(dict(SPEAR, soldiers=60)), **HOLD}, {})
            city, army = match.cities["kiyosu"], match.factions["F1"].armies[0]
            give(match, "F2", "kiyosu")
            city.buildings = ["shijo"] if built else []
            city.rebuild({})
            place(match, army, "kiyosu")
            match.besiege(city)
            return city.max_defense - city.defense
        self.assertLess(progress(True), progress(False))

    def test_blockade_takes_the_income_of_enemy_ports(self):
        match = ready({"build": one_army(dict(SPEAR, soldiers=300)), **HOLD}, {})
        faction, army = match.factions["F1"], match.factions["F1"].armies[0]
        give(match, "F2", "toba", "yoshida")
        free, mine = match.income("F2"), match.income("F1")
        match.apply_orders(faction, [{"type": "pace", "army": "F1-1", "pace": "patrol"}])
        on_road(match, army, "toba", "yoshida")
        army.ships = {"kobaya": 10}
        for _ in range(6):
            match.march(army)
        match.locate()
        self.assertEqual(army.road["done"], army.road["length"] / 2)                       # 停在航路中途
        ports = sum(match.cities[c].income for c in ("toba", "yoshida"))
        match.refresh_economy()
        self.assertAlmostEqual(match.income("F2"), free - ports * REALM["blockade"]["cut"], delta=2)
        self.assertGreater(match.income("F1"), mine)
        army.hired = 50                                                                    # 雇來的船不肯打仗
        self.assertEqual(match.blockades(), {})


class BattleTest(unittest.TestCase):
    def fight(self, one, two, orders_one=None, orders_two=None, seed=0, terrain="plain", weather="clear", owner=None, wall=0.0,
              forms=("gyorin", "gyorin"), surprised=None, setup=None, works=None, night=False):
        armies = {}
        for fid, squads, form in (("F1", one, forms[0]), ("F2", two, forms[1])):
            army = Army(f"{fid}-1", fid, fid, form, "x")
            army.moved = True
            for spec in squads:
                army.add({"armor": "none", "gear": "none", "row": "front", **spec})
            armies[fid] = [army]
        if setup:
            setup(armies)
        plans, notes = {"F1": orders_one, "F2": orders_two}, []
        battle = Battle(Site("測試", terrain, weather, defender=owner, wall=wall, night=night), armies, {"F1": {"F2"}, "F2": {"F1"}},
                        random.Random(seed), lambda states: {f: plans[f](s) for f, s in states.items() if plans[f]},
                        lambda fid, text: notes.append(text), surprised=surprised, works=works)
        return battle.run(), armies, battle, notes

    def losses(self, fid, *args, **kwargs):
        """十場平均的損失比例。"""
        rows = [self.fight(*args, seed=s, **kwargs)[0]["sides"][fid] for s in range(10)]
        return sum((r["before"] - r["after"]) / r["before"] for r in rows) / 10

    def test_outcome_depends_on_ratio_not_scale(self):
        def scaled(k):
            return [dict(SPEAR, soldiers=100 * k), dict(BOW, soldiers=80 * k)], [dict(RIDER, soldiers=90 * k)]
        small, huge = (self.losses("F1", *scaled(k)) for k in (10, 1000))
        self.assertAlmostEqual(small, huge, delta=0.15 * huge)

    def test_splitting_a_squad_gives_no_advantage(self):
        whole = [dict(SPEAR, soldiers=1200)]
        parts = [dict(SPEAR, soldiers=300, gear=g) for g in ("none", "hyoro", "kusuribako", "hashigo")]     # 不影響戰鬥的配件
        foe = [dict(SPEAR, soldiers=1200)]
        kills = [sum(self.fight(mine, foe, seed=s)[0]["sides"]["F1"]["kills"] for s in range(12)) for mine in (whole, parts)]
        self.assertLess(kills[1] / kills[0], 1.03)
        self.assertGreater(kills[1] / kills[0], 0.8)        # 先潰逃的小隊會動搖友軍，所以略為吃虧，但不至於崩盤

    def test_a_battlefield_only_holds_so_many_squads(self):
        def horde(armies):
            for i in range(9):
                extra = Army(f"F1-{i + 2}", "F1", "x", "gyorin", "x")
                extra.moved = True
                for j, gear in enumerate(("none", "hyoro", "kusuribako", "hashigo")):
                    extra.add(dict(SPEAR, soldiers=10 + i + j, gear=gear))
                armies["F1"].append(extra)
        room, seen = RULES["field"], []

        def look(state):
            seen.append((len(state["my_squads"]), len(state["enemy_squads"])))
            return {}
        for foe, result in ((1, "win"), (5000, "lose")):
            report, armies, battle, _ = self.fight([dict(SPEAR, soldiers=300)], [dict(SPEAR, soldiers=foe)], look, look, setup=horde)
            side = report["sides"]["F1"]
            self.assertEqual((len(side["roster"]), len(battle.spare["F1"]), side["result"]), (room["side"], 37 - room["side"], result))
            self.assertIn(300, [row[6] for row in side["roster"]])          # 主力先上場
            before, after = side["spare"]
            self.assertEqual(before, min(10 + i + j for i in range(9) for j in range(4)))
            self.assertTrue(after == before if result == "win" else after < before)
        self.assertLessEqual(max(max(pair) for pair in seen), room["side"])
        for nations, share in ((3, room["all"] // 3), (12, room["least"])):     # 多國混戰時各方分到的位置較少
            chosen = Battle.deploy({f"F{n}": armies["F1"] for n in range(nations)})[0]
            self.assertEqual({len(rows) for rows in chosen.values()}, {share})

    def test_army_wide_effect_needs_enough_carriers(self):
        def aura(drummers):
            army = Army("F1-1", "F1", "x", "gyorin", "x")
            army.add(dict(SPEAR, soldiers=1000 - drummers))
            army.add(dict(SPEAR, soldiers=drummers, gear="jindaiko"))
            return army.aura("army_morale", 1.0)
        full = catalog.GEARS["jindaiko"]["effects"]["army_morale"]
        self.assertGreater(aura(10), 0.98)
        self.assertAlmostEqual(aura(125), (1 + full) / 2)
        self.assertAlmostEqual(aura(250), full)
        self.assertAlmostEqual(aura(600), full)

    def test_narrow_ground_helps_the_smaller_army(self):
        few, many = [dict(SPEAR, soldiers=300)], [dict(SPEAR, soldiers=900)]
        plain, trail = (sum(self.fight(few, many, seed=s, terrain=t)[0]["sides"]["F1"]["kills"] for s in range(10))
                        for t in ("plain", "pass"))
        self.assertGreater(trail, plain * 1.3)

    def test_crowding_limits_attackers_per_target(self):
        _, _, battle, _ = self.fight([dict(SPEAR, soldiers=5000)], [SPEAR])
        battle.round = 2
        big, small = battle.fighters["F1"][0], battle.fighters["F2"][0]
        big.squad.soldiers, small.squad.soldiers, small.squad.morale = 5000, 100, 60
        big.status = small.status = "active"
        battle.refresh()
        big.do, big.target, big.aimed = "attack", small, True
        self.assertLessEqual(sum(b[3] for b in battle.allocate([big])), 100 * len(catalog.TERRAIN["plain"]["width"]))

    def test_guarding_spears_punish_charge(self):
        def charge(state):
            return {"all": "charge" if state["round"] == 1 else "guard"}
        seen = []

        def watch(state):
            seen.append(state["my_squads"][0]["disordered"])
            return charge(state)
        guard = self.losses("F1", [RIDER], [SPEAR], charge, lambda s: {"all": "guard"})
        idle = self.losses("F1", [RIDER], [SPEAR], charge, lambda s: {"all": "attack" if s["round"] > 1 else "shift"})
        self.assertGreater(guard, idle)
        self.fight([RIDER], [SPEAR], watch, lambda s: {"all": "guard"})
        self.assertEqual(seen[:3], [False, True, False])                    # 撞上槍陣後混亂一回合

    def counters(self, chargers, guard, seed=0):
        """第 1 回合 chargers 全部突擊堅守的 guard，回傳各筆反擊的（人數, 期望殺傷, 士氣打擊用的裝備效果）。"""
        _, _, battle, _ = self.fight(chargers, [guard], lambda s: {"all": "charge"}, lambda s: {"all": "guard"}, seed=seed)
        riders, wall = battle.fighters["F1"], battle.fighters["F2"][0]
        for f in battle.everyone:           # 把會戰還原到剛接敵的樣子，直接檢查反擊
            f.squad.soldiers, f.status, f.do, f.disordered, f.exposed = f.start, "active", "charge", False, 1.0
            f.stamina = 100.0
            f.settle()
        wall.do = "guard"
        battle.refresh()
        blows = [(f, wall, "charge", f.start, 0.0) for f in riders]
        battle.react(blows)
        return [(men, value, wall.pike.fx) for att, _, do, men, value in blows if do == "counter" and att is wall]

    def test_barricaded_gunners_counter_with_spears(self):
        def rate(unit, weapon, gear="bohosaku"):
            (men, value, fx), = self.counters([RIDER], {"unit": unit, "weapon": weapon, "gear": gear, "soldiers": 100})
            self.assertFalse(fx.get("shock"), weapon)                       # 沒有鐵砲、大砲的額外士氣打擊
            return value / men
        spears = rate("ashigaru", "yari", "none")
        for unit, weapon in (("ishibiya", "ozutsu"), ("ishibiya", "kunikuzushi"), ("gunner", "tanegashima"), ("archer", "yumi")):
            self.assertLess(rate(unit, weapon), spears, weapon)
        self.assertAlmostEqual(rate("ishibiya", "ozutsu"), rate("ishibiya", "kunikuzushi"))         # 與手上的砲無關

    def test_each_guard_counters_once_however_many_squads_charge(self):
        wall = dict(SPEAR, soldiers=100)
        whole, split = (self.counters([dict(RIDER, soldiers=300 // k, armor=a) for a in ("domaru", "none", "haraate")[:k]], wall) for k in (1, 3))
        self.assertEqual((len(whole), len(split)), (1, 3))
        for rows in (whole, split):
            self.assertAlmostEqual(sum(men for men, _, _ in rows), 100)

    def test_infantry_cannot_strike_in_first_round(self):
        report, _, _, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": "attack"}, lambda s: {"all": "attack"})
        self.assertEqual(report["series"]["F1"][:2], [100, 100])
        self.assertLess(report["series"]["F1"][2], 100)

    def test_rear_is_protected_while_front_can_screen_it(self):
        for rear, covered in ((100, True), (250, True), (400, False)):
            seen = []
            self.fight([SPEAR], [SPEAR, dict(BOW, soldiers=rear)],
                       lambda s: seen.append(s["my_squads"][0]["targets"]) if s["round"] == 2 else None,
                       lambda s: {"all": "guard"})
            self.assertEqual("F2-1-2" not in seen[0], covered, rear)

    def test_reserves_need_enough_men_in_front(self):
        for front, safe in ((100, True), (20, False)):
            seen, rested = [], []
            self.fight([dict(SPEAR, soldiers=300)], [dict(SPEAR, soldiers=front), dict(SPEAR, unit="samurai", soldiers=200, row="reserve")],
                       lambda s: seen.append(s["my_squads"][0]["targets"]) if s["round"] == 2 else {"all": "guard"},
                       lambda s: rested.append(s["my_squads"][-1]["morale"]) or {"all": "guard"},
                       setup=lambda armies: setattr(armies["F2"][0].squads[1], "morale", 40.0))
            self.assertEqual("F2-1-2" not in seen[0], safe, front)
            self.assertEqual(rested[1] >= 43, safe, front)                     # 會挨打的預備隊也沒辦法休息

    def test_hiding_the_main_force_in_reserve_does_not_work(self):
        """每回合只推十個人上前，不能讓躲在預備隊的主力毫髮無傷。"""
        gears = [dict(SPEAR, soldiers=10, gear=g, armor=a, row="reserve") for g in ("hyoro", "nobori", "kusuribako") for a in ("none", "haraate", "domaru")]

        def feed(state):
            few = [s["id"] for s in state["my_squads"] if s["row"] == "reserve" and s["soldiers"] <= 10]
            return {"all": "guard", **({few[0]: {"do": "shift", "row": "front"}} if few else {})}
        report = self.fight([dict(SPEAR, soldiers=10), *gears, dict(SPEAR, soldiers=1000, row="reserve")], [dict(SPEAR, soldiers=4000)], feed)[0]
        self.assertEqual(report["sides"]["F1"]["result"], "lose")
        self.assertLess(report["sides"]["F1"]["after"], 500)

    def test_rotating_a_thin_line_does_not_stall_a_huge_army(self):
        """前排人數剛好夠掩護自己人，但敵軍多到圍不下時，後面的主力一樣會被打到。"""
        gears = [dict(SPEAR, soldiers=80, gear=g, armor=a) for g in ("none", "hyoro", "nobori", "kusuribako") for a in ("none", "haraate", "domaru")]
        for back in ("rear", "reserve"):
            def rotate(state):
                rest = [s for s in state["my_squads"] if s["row"] == back]
                line = sum(s["soldiers"] for s in state["my_squads"]) - sum(s["soldiers"] for s in rest)
                left, orders = sum(s["soldiers"] for s in rest), {"all": "guard"}
                for squad in rest:
                    if line * 2.25 >= left:
                        break
                    orders[squad["id"]] = {"do": "shift", "row": "front"}
                    line, left = line + squad["soldiers"], left - squad["soldiers"]
                return orders
            squads = [dict(g, row="front" if i < 3 else back) for i, g in enumerate(gears)]
            report = self.fight(squads, [dict(SPEAR, soldiers=5000)], rotate)[0]["sides"]["F1"]
            self.assertEqual(report["result"], "lose", back)
            self.assertLess(report["after"], 480, back)

    def test_the_line_holds_until_it_is_overrun(self):
        """以少擊多時前排仍護得住後排，直到敵軍多到前排圍不下。"""
        for times, hidden in ((RULES["overrun"] - 1, True), (RULES["overrun"] + 1, False)):
            _, _, battle, _ = self.fight([dict(SPEAR, soldiers=100), dict(BOW, soldiers=100)], [dict(SPEAR, soldiers=100 * times)], lambda s: {}, lambda s: {})
            for f in battle.everyone:
                f.squad.soldiers, f.status = f.start, "active"
            battle.refresh()
            self.assertEqual(battle.fighters["F1"][1].hidden, hidden, times)

    def test_a_few_guards_do_not_protect_everyone(self):
        """堅守的人能擋多少迂迴、讓多少突擊者混亂，都看人數。"""
        def hits(guards):
            foe = [dict(SPEAR, unit="samurai", weapon="katana", soldiers=600), dict(SPEAR, soldiers=guards), dict(BOW, soldiers=600)]
            _, _, battle, _ = self.fight([dict(RIDER, soldiers=600)], foe, lambda s: {}, lambda s: {})
            for f in battle.everyone:
                f.squad.soldiers, f.status, f.do = f.start, "active", "attack"
                f.stumbled = False
            battle.refresh()
            rider, (_, wall, bows) = battle.fighters["F1"][0], battle.fighters["F2"]
            open_field = battle.per_man(rider, bows, "flank")
            wall.do, rider.do = "guard", "charge"
            crash = min(rider.start, 3 * wall.start)
            battle.react([(rider, wall, "charge", crash, 0.0)])
            return battle.per_man(rider, bows, "flank") / open_field, rider.stumbled
        few, many = hits(10), hits(200)
        self.assertAlmostEqual(few[0], 1 - 0.4 * 30 / 600)
        self.assertAlmostEqual(many[0], catalog.TACTICS["flank_blocked"])
        self.assertEqual((few[1], many[1]), (False, True))

    def test_a_few_men_on_the_wing_do_not_cut_the_retreat(self):
        def hunted(wing):
            rows = [self.fight([dict(SPEAR, soldiers=1000 - wing)] + [dict(SPEAR, soldiers=wing, row="wing")] * bool(wing), [dict(SPEAR, soldiers=600)], seed=s)
                    for s in range(20)]
            return sum(r[0]["sides"]["F2"]["hunted"] for r in rows)
        none, few, many = hunted(0), hunted(10), hunted(400)
        self.assertLess(few, none * 1.05)
        self.assertGreater(many, none * 1.1)

    def test_wings_envelop_an_unguarded_rear(self):
        riders, reached = dict(SPEAR, unit="samurai", row="wing"), {}
        for guard in (False, True):
            seen = []
            foe = [SPEAR, dict(BOW, soldiers=100)] + [dict(SPEAR, row="wing", soldiers=80)] * guard
            self.fight([SPEAR, riders], foe, lambda s: seen.append((s["enemy_outflanked"], s["my_squads"][1]["targets"])) if s["round"] == 2 else None,
                       lambda s: {"all": "guard"})
            reached[guard] = seen[0][0], "F2-1-2" in seen[0][1]
        self.assertEqual(reached, {False: (True, True), True: (False, False)})

    def test_rallying_in_pieces_gives_no_advantage(self):
        """鼓舞的效果看總人數，分成幾隊來喊不會疊加。"""
        spirits = []
        for gears in (["none"], ["none", "hyoro", "kusuribako"]):
            squads = [dict(SPEAR, soldiers=600)] + [dict(SPEAR, soldiers=600 // len(gears), row="reserve", gear=g) for g in gears]

            def tire(armies):
                armies["F1"][0].squads[0].morale = 20
            seen = []

            def cheer(state):
                seen.append(next(s["morale"] for s in state["my_squads"] if s["row"] == "front"))
                return {s["id"]: "rally" if s["row"] == "reserve" else "guard" for s in state["my_squads"]}
            self.fight(squads, [dict(SPEAR, soldiers=10)], cheer, lambda s: {"all": "guard"}, setup=tire)
            spirits.append(seen[1] - seen[0])
        self.assertGreaterEqual(spirits[0], TACTICS["rally"])
        self.assertAlmostEqual(*spirits, delta=0.1)

    def test_piling_everyone_on_the_wings_leaves_the_centre_hollow(self):
        wing, seen = dict(SPEAR, row="wing"), []
        hollow = self.losses("F1", [dict(SPEAR, soldiers=30), dict(wing, soldiers=170)], [dict(SPEAR, soldiers=200)],
                             lambda s: seen.append(s["hollow"]), lambda s: {"all": "attack"})
        even = self.losses("F1", [SPEAR, wing], [dict(SPEAR, soldiers=200)], lambda s: None, lambda s: {"all": "attack"})
        self.assertGreater(hollow, even)
        self.assertTrue(seen[0])

    def test_flankers_do_not_return_behind_the_line(self):
        rows = []
        self.fight([dict(SPEAR, soldiers=300), dict(RIDER, row="rear")], [dict(SPEAR, soldiers=300)],
                   lambda s: rows.append(s["my_squads"][1]["row"]) or {"F1-1-2": "flank"})
        self.assertEqual(rows[:2], ["rear", "wing"])

    def test_the_desperate_fight_harder_only_when_outnumbered(self):
        def gain(foes):
            """背水之陣第一次接戰的殺傷是方圓的幾倍。"""
            foe, killed = [dict(SPEAR, soldiers=foes)], {}
            for form in ("hoen", "haisui"):
                rows = [self.fight([SPEAR], foe, *[lambda s: {"all": "attack"}] * 2, seed=i, forms=(form, "gyorin"))[0]["series"]["F2"] for i in range(20)]
                killed[form] = sum(row[0] - row[2] for row in rows)
            return killed["haisui"] / killed["hoen"]
        self.assertGreater(gain(200), gain(100) * 1.15)

    def test_archers_drop_arrows_on_the_enemy_rear(self):
        def aim(unit):
            seen = []
            self.fight([SPEAR, dict(BOW, unit=unit)], [SPEAR, BOW], lambda s: seen.extend(x["targets"] for x in s["my_squads"][1:] if s["round"] == 1))
            return seen[0]["F2-1-2"] / seen[0]["F2-1-1"]
        self.assertAlmostEqual(aim("archer") / aim("ashigaru"), 1.6, delta=0.1)

    def test_reserves_rest_until_called(self):
        guard, seen = dict(SPEAR, unit="samurai", row="reserve"), []

        def call_up(state):
            seen.append({s["id"]: (s["row"], s["soldiers"]) for s in state["my_squads"]})
            return {"F1-1-2": {"do": "shift", "row": "front"}} if state["round"] == 3 else {}
        self.fight([dict(SPEAR, soldiers=300), guard], [dict(SPEAR, soldiers=300)], call_up)
        self.assertEqual([seen[i]["F1-1-2"] for i in range(3)], [("reserve", 100)] * 3)
        self.assertEqual(seen[3]["F1-1-2"][0], "front")

    def test_formation_counters_and_midbattle_change(self):
        self.assertGreater(self.losses("F2", [SPEAR], [SPEAR], forms=("gyorin", "kakuyoku")),
                           self.losses("F2", [SPEAR], [SPEAR], forms=("gyorin", "ganko")))
        _, armies, _, notes = self.fight([SPEAR], [SPEAR], lambda s: {"formation": "hoen" if s["round"] == 1 else "banana"})
        self.assertEqual(armies["F1"][0].formation, "hoen")
        self.assertTrue(any("變陣無效" in n for n in notes))

    def test_rain_silences_guns_unless_covered(self):
        gun = {"unit": "gunner", "weapon": "tanegashima", "row": "rear", "soldiers": 100}
        dry, wet = (self.losses("F2", [SPEAR, gun], [dict(SPEAR, soldiers=200)], weather=w) for w in ("clear", "rain"))
        covered = self.losses("F2", [SPEAR, dict(gun, gear="kappa")], [dict(SPEAR, soldiers=200)], weather="rain")
        self.assertGreater(dry, wet * 1.2)
        self.assertGreater(covered, wet * 1.2)

    def test_terrain_changes_what_is_strong(self):
        spears = [dict(SPEAR, soldiers=140)]
        self.assertGreater(self.losses("F2", [RIDER], spears, terrain="plain"), self.losses("F2", [RIDER], spears, terrain="marsh"))

    def test_fire_spreads_only_in_dry_weather(self):
        torch = {"unit": "archer", "weapon": "yumi", "gear": "hiya", "row": "rear", "soldiers": 100}
        burning = {}
        for weather in ("wind", "storm"):
            seen = []
            self.fight([SPEAR, torch], [dict(SPEAR, soldiers=150)], lambda s: {"F1-1-2": "fire"},
                       lambda s: seen.append(s["my_squads"][0]["burning"]), weather=weather)
            burning[weather] = any(seen)
        self.assertEqual(burning, {"wind": True, "storm": False})

    def test_feint_breaks_the_pursuers(self):
        seen = []
        self.fight([SPEAR], [SPEAR], lambda s: seen.append(s["my_squads"][0]["disordered"]) or {"all": "attack"},
                   lambda s: {"all": "feint" if s["round"] == 2 else "guard"})
        self.assertEqual(seen[:3], [False, False, True])

    def test_long_fights_exhaust_the_troops(self):
        def tired(squad):
            seen = []
            self.fight([dict(squad, soldiers=400)], [dict(SPEAR, soldiers=400)],
                       lambda s: seen.append(s["my_squads"][0]["stamina"]) or {"all": "attack"}, lambda s: {"all": "guard"})
            self.assertEqual(seen, sorted(seen, reverse=True))
            return seen[3]
        light, heavy = tired(SPEAR), tired(dict(SPEAR, unit="samurai", weapon="naginata", armor="oyoroi"))
        self.assertLess(heavy, light)
        self.assertLess(light, 100)

    def test_surprise_and_cunning_leaders(self):
        def wise(armies):
            armies["F2"][0].leader = Leader("schemer", "智")
        plain = self.losses("F2", [SPEAR], [SPEAR])
        caught, startled = (self.losses("F2", [SPEAR], [SPEAR], surprised={"F2": degree}) for degree in (1.0, 0.1))
        self.assertGreater(caught, startled)
        self.assertAlmostEqual(startled, plain, delta=0.02)                 # 小股伏兵嚇不倒大軍
        self.assertAlmostEqual(self.losses("F2", [SPEAR], [SPEAR], surprised={"F2": 1.0}, setup=wise), plain, delta=0.02)

    def test_retreat_gives_victory_to_other_side(self):
        report, armies, _, _ = self.fight([SPEAR], [SPEAR], lambda s: {"all": {"do": "retreat"}})
        self.assertEqual([report["sides"][f]["result"] for f in ("F1", "F2")], ["lose", "win"])
        self.assertGreater(armies["F1"][0].soldiers, 80)
        _, _, _, notes = self.fight([SPEAR], [SPEAR], lambda s: {"all": "retreat"}, forms=("haisui", "gyorin"))
        self.assertTrue(any("背水" in n for n in notes))

    def hunted(self, one, two, **kwargs):
        """F1 立刻全軍撤退時，十場平均被追擊的損失比例。"""
        rows = [self.fight(one, two, lambda s: {"all": "retreat"}, seed=s, **kwargs)[0]["sides"]["F1"] for s in range(10)]
        return sum(r["hunted"] / r["before"] for r in rows) / 10

    def test_pursuit_depends_on_numbers_speed_and_ground(self):
        foot = [dict(SPEAR, soldiers=300)]
        equal = self.hunted(foot, [dict(SPEAR, soldiers=300)])
        self.assertAlmostEqual(equal, TACTICS["pursuit_withdrawn"] * TERRAIN["plain"]["pursuit"], delta=0.03)
        self.assertGreater(self.hunted(foot, [dict(SPEAR, soldiers=600)]), 1.6 * equal)
        self.assertGreater(self.hunted(foot, [dict(RIDER, soldiers=300)]), 1.6 * equal)
        self.assertLess(self.hunted([dict(RIDER, soldiers=300)], [dict(SPEAR, soldiers=300)]), 0.6 * equal)
        self.assertLess(self.hunted(foot, [dict(SPEAR, soldiers=300)], terrain="forest", weather="fog"), 0.6 * equal)

    def test_rearguard_covers_the_retreat(self):
        army = [dict(SPEAR, soldiers=100), dict(SPEAR, weapon="nagae_yari", soldiers=300)]
        def staged(state):
            return {"F1-1-1": "guard" if state["round"] <= 2 else "retreat", "F1-1-2": "retreat"}
        alone = [self.fight(army, [dict(SPEAR, soldiers=400)], lambda s: {"all": "retreat"}, seed=s)[0] for s in range(10)]
        covered = [self.fight(army, [dict(SPEAR, soldiers=400)], staged, seed=s)[0] for s in range(10)]
        left = [sum(r["sides"]["F1"]["roster"][1][7] for r in rows) / 10 for rows in (alone, covered)]
        self.assertGreater(left[1], left[0] + 20)

    def test_losers_leave_their_wounded(self):
        report = self.fight([dict(SPEAR, soldiers=300)], [dict(SPEAR, soldiers=600)])[0]["sides"]
        self.assertEqual((report["F1"]["result"], report["F2"]["result"]), ("lose", "win"))
        self.assertGreater(RULES["wounded_return"]["win"], RULES["wounded_return"]["lose"])
        self.assertGreater(1 - report["F1"]["after"] / 300, 0.5)

    def test_walls_stop_a_slightly_larger_army(self):
        """攻者三倍：城牆越堅固，強襲需要的兵力越多。"""
        def wins(times, wall):
            one, two = [dict(SPEAR, soldiers=int(200 * times))], [dict(SPEAR, soldiers=200)]
            return sum(self.fight(one, two, seed=s, owner="F2", wall=wall)[0]["sides"]["F1"]["result"] == "win" for s in range(10))
        self.assertEqual((wins(1.5, 0), wins(1.5, 0.5), wins(3, 0.5)), (10, 0, 10))

    def test_walls_help_defender(self):
        def mirror(state):
            return {"all": "attack"}
        open_field = self.losses("F2", [SPEAR], [SPEAR], mirror, mirror)
        self.assertLess(self.losses("F2", [SPEAR], [SPEAR], mirror, mirror, owner="F2", wall=0.4), open_field)

    def test_invalid_orders_fall_back_to_default(self):
        _, _, _, notes = self.fight([BOW], [SPEAR], lambda s: {"F1-1-1": {"do": "charge"}, "Z": "attack"})
        self.assertTrue(any("近戰武器" in n for n in notes))
        self.assertTrue(any("沒有小隊" in n for n in notes))

    # ---------------------------------------------------------------- 築陣、夜戰、死守、一騎討
    def test_field_works_favour_the_side_that_digs_in(self):
        one, two = [dict(SPEAR, soldiers=300)], [dict(SPEAR, soldiers=300)]
        plain, dug = self.losses("F2", one, two), self.losses("F2", one, two, works={"F2-1": 1.0})
        self.assertLess(dug, plain * 0.9)
        self.assertGreater(self.losses("F1", one, two, works={"F2-1": 1.0}), self.losses("F1", one, two))

    def test_night_blinds_the_missiles_and_shortens_the_chase(self):
        bows, foe = [dict(SPEAR, soldiers=300), BOW], [dict(SPEAR, soldiers=600)]
        kills = [sum(self.fight(bows, foe, seed=s, night=n)[0]["sides"]["F1"]["roster"][1][10] for s in range(5)) for n in (False, True)]
        self.assertLess(kills[1], kills[0] * 0.9)
        self.assertLess(self.hunted([SPEAR], [dict(SPEAR, soldiers=400)], night=True), self.hunted([SPEAR], [dict(SPEAR, soldiers=400)]))

    def test_standing_troops_never_break_but_die_if_the_battle_is_lost(self):
        army = [dict(SPEAR, soldiers=100), dict(SPEAR, weapon="nagae_yari", soldiers=300)]
        foe = [dict(SPEAR, soldiers=500)]

        def leave(shield):
            return lambda state: {"F1-1-1": shield if state["round"] <= 2 else "attack", "F1-1-2": "retreat"}
        stand = [self.fight(army, foe, leave("stand"), seed=s)[0]["sides"]["F1"]["roster"] for s in range(10)]
        guard = [self.fight(army, foe, leave("guard"), seed=s)[0]["sides"]["F1"]["roster"] for s in range(10)]
        self.assertGreater(sum(r[1][7] for r in stand), sum(r[1][7] for r in guard))        # 主力活下來的更多
        self.assertLess(sum(r[0][7] for r in stand), 10 * 40)                               # 死守的人幾乎回不來
        self.assertTrue(all(r[0][9] != "routed" or r[0][8] == 0 for r in stand))

        notes = self.fight(army, foe, lambda s: {"F1-1-2": "stand"})[3]                      # 不能全軍都死守
        self.assertTrue(any("死守的人數" in n for n in notes))
        notes = self.fight(army, foe, lambda s: {"F1-1-1": "stand" if s["round"] == 1 else "retreat"})[3]
        self.assertTrue(any("不能離開" in n for n in notes))

    def test_a_rearguard_left_behind_does_not_win_the_field(self):
        """主力撤走後只剩少數殿軍撐到最後一回合，仍算敗北；但敵人先垮掉就算獲勝。"""
        def slip(state):
            return {"F1-1-1": "guard", "F1-1-2": "retreat"}
        army = [dict(SPEAR, soldiers=100), dict(SPEAR, weapon="nagae_yari", soldiers=300)]
        result = self.fight(army, [dict(SPEAR, soldiers=150)], slip, lambda s: {"all": "guard"})[0]["sides"]
        self.assertEqual((result["F1"]["result"], result["F2"]["result"]), ("lose", "win"))
        result = self.fight(army, [dict(SPEAR, soldiers=10)], slip)[0]["sides"]
        self.assertEqual(result["F1"]["result"], "win")

    def test_single_combat_is_decided_by_valor(self):
        def lead(armies):
            for fid in armies:
                armies[fid][0].leader = Leader("fierce", fid)

        def bout(kinds, seed, answer=None):
            def setup(armies):
                for fid, kind in zip(("F1", "F2"), kinds):
                    armies[fid][0].leader = Leader(kind, fid)
            return self.fight([SPEAR], [SPEAR], lambda s: {"duel": "F2-1"}, answer, seed=seed, setup=setup)
        fought = [bout(("fierce", "marksman"), s, lambda state: {"duel": "F1-1"})[0]["duels"] for s in range(40)]
        self.assertTrue(all(len(d) == 1 for d in fought))                                   # 每位大將一場只打一次
        wins = sum(d[0][5] == "won" for d in fought)
        self.assertGreater(wins, 25)
        self.assertLess(wins, 40)
        self.assertGreater(sum(d[0][6] for d in fought), 5)                                 # 有人陣亡
        once = [(lambda s, foe=foe: {"duel": foe} if s["round"] == 1 else {}) for foe in ("F2-1", "F1-1")]
        both = [self.fight([SPEAR], [SPEAR], *once, seed=s, setup=lead) for s in range(40)]
        self.assertTrue(any(b[0]["duels"][0][6] for b in both))                             # 同一回合互相叫陣，先打完的斬了對手，
        self.assertFalse(any(b[3] for b in both))                                           # 後一個挑戰也不算錯誤
        refused = [bout(("fierce", "marksman"), s)[0]["duels"][0][5] for s in range(40)]
        self.assertGreater(refused.count("refused"), 20)
        dared = [bout(("marksman", "fierce"), s)[0]["duels"][0][5] for s in range(10)]      # 對方比較勇武，不會拒絕
        self.assertNotIn("refused", dared)
        notes = self.fight([SPEAR], [SPEAR], lambda s: {"duel": "F2-1"})[3]
        self.assertTrue(any("一騎討" in n for n in notes))

    def test_a_tiny_squad_cannot_shake_an_army_by_dueling(self):
        """叫陣的士氣效果看雙方部隊的人數比例。"""
        rule, change = catalog.RULES["duel"], {}
        for men in (10, 1000):
            _, armies, battle, _ = self.fight([dict(SPEAR, soldiers=men)], [dict(SPEAR, soldiers=1000)], lambda s: {}, lambda s: {})
            for f in battle.everyone:
                f.squad.soldiers, f.squad.morale, f.status = f.start, 50.0, "active"
            battle.refresh()
            small, large = armies["F1"][0], armies["F2"][0]
            battle.cheer(large, -rule["lose"], small)
            battle.cheer(small, rule["win"], large)
            change[men] = large.squads[0].morale - 50, small.squads[0].morale - 50
        self.assertAlmostEqual(change[10][0], -rule["lose"] / 100)
        self.assertAlmostEqual(change[1000][0], -rule["lose"])
        self.assertAlmostEqual(change[10][1], rule["win"])                  # 小部隊贏了大部隊，自己照樣士氣大振

    def test_bandits_and_rearguard_generals_change_the_chase(self):
        band = {"unit": "nobushi", "weapon": "yari", "armor": "none", "gear": "none", "soldiers": 60, "row": "wing"}
        self.assertGreater(self.hunted([SPEAR], [SPEAR, band]), self.hunted([SPEAR], [SPEAR, dict(band, unit="ashigaru")]))

        def general(armies):
            armies["F1"][0].leader = Leader("rearguard", "殿")
        self.assertLess(self.hunted([SPEAR], [dict(SPEAR, soldiers=300)], setup=general), self.hunted([SPEAR], [dict(SPEAR, soldiers=300)]))


if __name__ == "__main__":
    unittest.main()
