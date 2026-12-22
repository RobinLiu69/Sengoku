"""地圖資料。左右鏡像對稱，確保東西兩軍公平。

cities: id -> 名稱、座標（寬 1000 × 高 300）、每日收入、城防、每日徵兵上限、地形、特產
roads : （城, 城, 路程）
"""

TRAITS = {
    "castle":   {"name": "本城", "desc": "失守即敗北"},
    "market":   {"name": "商都", "desc": "收入高（已計入收入欄）"},
    "horse":    {"name": "牧場", "desc": "在此徵募騎乘兵種，整隊費用 ×0.75", "discount": ("tag", "mounted", 0.75)},
    "gunsmith": {"name": "鐵砲鍛冶", "desc": "在此徵募持鐵砲的小隊，整隊費用 ×0.75", "discount": ("class", "gun", 0.75)},
    "temple":   {"name": "寺社", "desc": "在此徵募僧兵費用 ×0.75；我軍駐留時士氣每日回滿", "rest": 1000,
                 "discount": ("unit", "sohei", 0.75)},
    "crossing": {"name": "要衝", "desc": "四條道路交會"},
    "fort":     {"name": "要塞", "desc": "城防高（已計入城防欄）"},
}


def _city(name, x, y, income, defense, recruit, terrain, trait):
    return {"name": name, "x": x, "y": y, "income": income, "defense": defense,
            "recruit": recruit, "terrain": terrain, "trait": trait}


MAPS = {
    "tokaido": {
        "name": "東海道",
        "width": 1000,
        "height": 300,
        "capitals": {"west": "azuchi", "east": "odawara"},
        "cities": {
            "azuchi":       _city("安土", 50, 150, 60, 200, 120, "plain", "castle"),
            "kitanosho":    _city("北之庄", 185, 55, 25, 60, 60, "mountain", "horse"),
            "kiyosu":       _city("清洲", 185, 245, 40, 60, 60, "river", "market"),
            "gifu":         _city("岐阜", 290, 150, 30, 100, 60, "mountain", "fort"),
            "kasugayama":   _city("春日山", 500, 50, 25, 40, 40, "mountain", "temple"),
            "kawanakajima": _city("川中島", 500, 150, 20, 30, 40, "plain", "crossing"),
            "hamamatsu":    _city("濱松", 500, 250, 30, 40, 40, "river", "gunsmith"),
            "kofu":         _city("甲府", 710, 150, 30, 100, 60, "mountain", "fort"),
            "umayabashi":   _city("廐橋", 815, 55, 25, 60, 60, "mountain", "horse"),
            "sunpu":        _city("駿府", 815, 245, 40, 60, 60, "river", "market"),
            "odawara":      _city("小田原", 950, 150, 60, 200, 120, "plain", "castle"),
        },
        "roads": [
            ("azuchi", "kitanosho", 6), ("azuchi", "gifu", 6), ("azuchi", "kiyosu", 6),
            ("kitanosho", "gifu", 5), ("kiyosu", "gifu", 5),
            ("kitanosho", "kasugayama", 9), ("gifu", "kawanakajima", 7), ("kiyosu", "hamamatsu", 9),
            ("kasugayama", "kawanakajima", 5), ("kawanakajima", "hamamatsu", 5),
            ("odawara", "umayabashi", 6), ("odawara", "kofu", 6), ("odawara", "sunpu", 6),
            ("umayabashi", "kofu", 5), ("sunpu", "kofu", 5),
            ("umayabashi", "kasugayama", 9), ("kofu", "kawanakajima", 7), ("sunpu", "hamamatsu", 9),
        ],
    },
}
