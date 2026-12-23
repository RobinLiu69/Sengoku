"""地圖資料：以真實座標繪製的戰國日本，轉成東西橫向的長條形（左為九州，右為蝦夷）。

CITIES：（id, 名稱, 地方, x, y, 每日收入, 城防, 每日徵兵上限, 地形, 城格, 特產）
ROADS ：（城, 城, 路程[, 種類[, 地名]]）種類見 realm.ROUTES，省略時為一般道路；sea 是海路
"""
from __future__ import annotations

import functools
import heapq

from .realm import CLIMATES

REGIONS = {key: climate["name"] for key, climate in CLIMATES.items()}

MAPS = {
    "japan": {"name": "日本全圖", "regions": list(REGIONS)},
    "west":  {"name": "西國", "regions": ["kyushu", "shikoku", "chugoku", "kinai"]},
    "east":  {"name": "東國", "regions": ["hokuriku", "tokai", "koshin", "kanto", "ou", "mutsu", "ezo"]},
    "chubu": {"name": "中部（練習用）", "regions": ["tokai", "koshin"]},
}
CITIES_PER_FACTION = 3          # 一張地圖最多容納 城池數 ÷ 3 個國家

CITIES = [
    # 九州
    ("kagoshima", "鹿兒島", "kyushu", 120, 596, 140, 160, 220, "coast", "flat", "market"),
    ("obi", "飫肥", "kyushu", 228, 688, 40, 80, 100, "forest", "mountain", None),
    ("sadowara", "佐土原", "kyushu", 302, 630, 60, 120, 150, "hills", "hilltop", "horse"),
    ("hitoyoshi", "人吉", "kyushu", 240, 523, 40, 200, 100, "forest", "fortress", "lumber"),
    ("izumi", "出水", "kyushu", 166, 491, 40, 80, 100, "plain", "manor", None),
    ("nobeoka", "延岡", "kyushu", 412, 572, 40, 80, 100, "river", "manor", "lumber"),
    ("kumamoto", "隈本", "kyushu", 322, 419, 90, 160, 220, "plain", "flat", None),
    ("hinoe", "日野江", "kyushu", 234, 385, 50, 80, 100, "hills", "port", "nanban"),
    ("oka", "岡城", "kyushu", 438, 479, 40, 200, 100, "mountain", "fortress", None),
    ("funai", "府內", "kyushu", 505, 459, 90, 160, 220, "river", "flat", "gunsmith"),
    ("saga", "佐嘉", "kyushu", 335, 297, 60, 120, 150, "marsh", "flat", "granary"),
    ("hirado", "平戶", "kyushu", 255, 199, 70, 120, 150, "coast", "port", "nanban"),
    ("yanagawa", "柳川", "kyushu", 332, 340, 60, 120, 150, "marsh", "water", None),
    ("hakata", "博多", "kyushu", 410, 256, 140, 160, 220, "coast", "flat", "market"),
    ("akizuki", "秋月", "kyushu", 423, 313, 40, 80, 100, "hills", "mountain", None),
    ("nakatsu", "中津", "kyushu", 501, 353, 40, 80, 100, "river", "water", "granary"),
    ("kokura", "小倉", "kyushu", 502, 269, 70, 120, 150, "coast", "port", None),
    # 四國
    ("yuzuki", "湯築", "shikoku", 751, 504, 60, 120, 150, "hills", "hilltop", None),
    ("uwajima", "宇和島", "shikoku", 628, 580, 50, 80, 100, "coast", "hilltop", None),
    ("nakamura", "中村", "shikoku", 641, 661, 40, 80, 100, "river", "manor", None),
    ("okou", "岡豐", "shikoku", 825, 648, 60, 120, 150, "hills", "mountain", "horse"),
    ("aki", "安藝", "shikoku", 846, 699, 40, 80, 100, "forest", "mountain", "lumber"),
    ("hakuchi", "白地", "shikoku", 912, 600, 40, 200, 100, "forest", "fortress", "lumber"),
    ("shozui", "勝瑞", "shikoku", 1023, 673, 60, 120, 150, "hills", "flat", None),
    ("takamatsu", "高松", "shikoku", 988, 589, 70, 120, 150, "coast", "water", None),
    ("amagiri", "天霧", "shikoku", 924, 560, 40, 80, 100, "hills", "mountain", None),
    # 中國
    ("yamaguchi", "山口", "chugoku", 630, 291, 90, 160, 220, "plain", "temple", "temple"),
    ("hagi", "萩", "chugoku", 654, 244, 40, 80, 100, "river", "manor", None),
    ("iwakuni", "岩國", "chugoku", 720, 379, 40, 80, 100, "river", "manor", "lumber"),
    ("hiroshima", "廣島", "chugoku", 792, 376, 70, 120, 150, "river", "hilltop", None),
    ("koriyama", "吉田郡山", "chugoku", 865, 363, 60, 240, 150, "mountain", "fortress", None),
    ("masuda", "益田", "chugoku", 755, 257, 40, 80, 100, "river", "mountain", None),
    ("yamabuki", "石見銀山", "chugoku", 895, 260, 100, 120, 150, "mountain", "mountain", "mine"),
    ("gassan", "月山富田", "chugoku", 1031, 309, 60, 240, 150, "mountain", "fortress", "shinobi"),
    ("mihara", "三原", "chugoku", 873, 452, 50, 80, 100, "coast", "water", None),
    ("kannabe", "神邊", "chugoku", 935, 464, 40, 80, 100, "hills", "manor", None),
    ("matsuyama", "備中松山", "chugoku", 1006, 451, 40, 200, 100, "mountain", "fortress", None),
    ("okayama", "岡山", "chugoku", 1027, 513, 90, 160, 220, "plain", "hilltop", "granary"),
    ("tsuyama", "津山", "chugoku", 1093, 457, 40, 80, 100, "mountain", "mountain", "lumber"),
    ("ueishi", "羽衣石", "chugoku", 1132, 376, 40, 80, 100, "mountain", "mountain", None),
    ("tottori", "鳥取", "chugoku", 1193, 414, 60, 120, 150, "plain", "flat", None),
    ("himeji", "姬路", "chugoku", 1151, 577, 90, 160, 220, "plain", "hilltop", None),
    # 近畿
    ("miki", "三木", "kinai", 1182, 622, 60, 120, 150, "hills", "hilltop", "granary"),
    ("takeda", "竹田", "kinai", 1238, 520, 80, 80, 100, "mountain", "mountain", "mine"),
    ("yakami", "八上", "kinai", 1255, 605, 40, 80, 100, "forest", "mountain", None),
    ("fukuchiyama", "福知山", "kinai", 1278, 557, 40, 80, 100, "river", "manor", None),
    ("miyazu", "宮津", "kinai", 1322, 525, 50, 80, 100, "coast", "mountain", None),
    ("obama", "小濱", "kinai", 1383, 604, 50, 80, 100, "coast", "port", None),
    ("nijo", "二條", "kinai", 1315, 680, 180, 200, 220, "plain", "capital", "capital"),
    ("ishiyama", "石山", "kinai", 1238, 705, 90, 160, 220, "river", "temple", "temple"),
    ("sakai", "堺", "kinai", 1211, 721, 60, 120, 150, "coast", "flat", "gunsmith"),
    ("sumoto", "洲本", "kinai", 1100, 682, 50, 80, 100, "coast", "port", None),
    ("saika", "雜賀", "kinai", 1122, 735, 60, 120, 150, "river", "flat", "gunsmith"),
    ("koya", "高野山", "kinai", 1174, 790, 40, 80, 100, "forest", "temple", "temple"),
    ("shingu", "新宮", "kinai", 1149, 911, 50, 80, 100, "coast", "port", "lumber"),
    ("nara", "多聞山", "kinai", 1278, 741, 60, 120, 150, "hills", "hilltop", "temple"),
    ("iga", "伊賀上野", "kinai", 1329, 765, 40, 80, 100, "forest", "mountain", "shinobi"),
    ("azuchi", "安土", "kinai", 1388, 705, 140, 160, 220, "hills", "hilltop", "market"),
    ("odani", "小谷", "kinai", 1453, 672, 60, 240, 150, "mountain", "fortress", None),
    # 東海
    ("ogawachi", "大河內", "tokai", 1344, 846, 60, 120, 150, "plain", "flat", None),
    ("toba", "鳥羽", "tokai", 1373, 900, 50, 80, 100, "coast", "water", None),
    ("nagashima", "長島", "tokai", 1451, 782, 60, 120, 150, "marsh", "temple", "temple"),
    ("kiyosu", "清洲", "tokai", 1496, 778, 140, 160, 220, "plain", "flat", "market"),
    ("gifu", "岐阜", "tokai", 1513, 731, 90, 280, 220, "mountain", "fortress", None),
    ("gujo", "郡上八幡", "tokai", 1586, 708, 40, 80, 100, "forest", "mountain", "lumber"),
    ("matsukura", "松倉", "tokai", 1680, 681, 40, 80, 100, "forest", "mountain", "lumber"),
    ("iwamura", "岩村", "tokai", 1591, 831, 40, 80, 100, "mountain", "mountain", None),
    ("okazaki", "岡崎", "tokai", 1493, 860, 60, 120, 150, "hills", "hilltop", "granary"),
    ("yoshida", "吉田", "tokai", 1494, 919, 50, 80, 100, "coast", "port", None),
    ("hamamatsu", "濱松", "tokai", 1533, 970, 60, 120, 150, "hills", "hilltop", None),
    ("kakegawa", "掛川", "tokai", 1577, 993, 40, 80, 100, "hills", "manor", None),
    ("sunpu", "駿府", "tokai", 1656, 1006, 90, 160, 220, "plain", "hilltop", None),
    ("kokokuji", "興國寺", "tokai", 1735, 1032, 40, 80, 100, "hills", "manor", None),
    # 北陸
    ("kanegasaki", "金崎", "hokuriku", 1455, 614, 50, 80, 100, "coast", "port", None),
    ("kitanosho", "北之庄", "hokuriku", 1535, 567, 90, 160, 220, "plain", "flat", "granary"),
    ("daishoji", "大聖寺", "hokuriku", 1585, 538, 40, 80, 100, "hills", "temple", "temple"),
    ("oyama", "尾山", "hokuriku", 1670, 539, 90, 160, 220, "hills", "hilltop", "temple"),
    ("nanao", "七尾", "hokuriku", 1774, 503, 70, 120, 150, "coast", "mountain", None),
    ("toyama", "富山", "hokuriku", 1760, 587, 60, 120, 150, "river", "flat", "granary"),
    ("uozu", "魚津", "hokuriku", 1804, 595, 50, 80, 100, "coast", "port", None),
    ("kasugayama", "春日山", "hokuriku", 1958, 638, 90, 160, 220, "mountain", "mountain", "shinobi"),
    ("sakado", "坂戶", "hokuriku", 2038, 731, 40, 80, 100, "mountain", "hilltop", None),
    ("tochio", "栃尾", "hokuriku", 2108, 675, 60, 120, 150, "forest", "mountain", None),
    ("shibata", "新發田", "hokuriku", 2226, 646, 60, 120, 150, "marsh", "water", "granary"),
    ("sado", "佐渡", "hokuriku", 2111, 518, 100, 120, 150, "mountain", "mountain", "mine"),
    ("honjo", "本庄", "hokuriku", 2290, 615, 40, 80, 100, "mountain", "mountain", None),
    # 甲信
    ("kofu", "甲府", "koshin", 1789, 916, 130, 160, 220, "mountain", "mountain", "mine"),
    ("iida", "飯田", "koshin", 1664, 853, 40, 80, 100, "forest", "mountain", "lumber"),
    ("takato", "高遠", "koshin", 1742, 830, 40, 200, 100, "mountain", "fortress", None),
    ("kiso", "木曾福島", "koshin", 1697, 781, 40, 80, 100, "forest", "mountain", "horse"),
    ("suwa", "諏訪", "koshin", 1780, 808, 40, 80, 100, "marsh", "water", "temple"),
    ("fukashi", "深志", "koshin", 1792, 752, 60, 120, 150, "plain", "flat", None),
    ("ueda", "上田", "koshin", 1853, 761, 60, 240, 150, "river", "fortress", None),
    ("kaizu", "海津", "koshin", 1874, 726, 60, 120, 150, "river", "flat", None),
    ("iiyama", "飯山", "koshin", 1935, 702, 40, 80, 100, "mountain", "mountain", "shinobi"),
    ("komoro", "小諸", "koshin", 1866, 800, 40, 80, 100, "hills", "manor", "horse"),
    # 關東
    ("shimoda", "下田", "kanto", 1686, 1122, 50, 80, 100, "coast", "port", None),
    ("odawara", "小田原", "kanto", 1798, 1057, 90, 280, 220, "hills", "fortress", None),
    ("tamanawa", "玉繩", "kanto", 1860, 1082, 40, 80, 100, "coast", "manor", "nanban"),
    ("hachioji", "八王子", "kanto", 1882, 1011, 60, 240, 150, "mountain", "fortress", None),
    ("edo", "江戶", "kanto", 1943, 1059, 90, 160, 220, "river", "flat", None),
    ("kawagoe", "河越", "kanto", 1943, 990, 60, 120, 150, "plain", "flat", "granary"),
    ("hachigata", "鉢形", "kanto", 1931, 922, 40, 80, 100, "forest", "mountain", "shinobi"),
    ("minowa", "箕輪", "kanto", 1942, 844, 60, 120, 150, "hills", "hilltop", None),
    ("numata", "沼田", "kanto", 1994, 817, 40, 200, 100, "mountain", "fortress", "lumber"),
    ("kanayama", "金山", "kanto", 1988, 914, 40, 80, 100, "hills", "manor", "gunsmith"),
    ("karasawa", "唐澤山", "kanto", 2030, 932, 40, 200, 100, "mountain", "fortress", None),
    ("koga", "古河", "kanto", 2011, 978, 60, 120, 150, "marsh", "water", "granary"),
    ("utsunomiya", "宇都宮", "kanto", 2091, 934, 60, 120, 150, "plain", "flat", None),
    ("oda", "小田", "kanto", 2059, 1029, 40, 80, 100, "plain", "flat", "granary"),
    ("mito", "水戶", "kanto", 2137, 1038, 60, 120, 150, "hills", "hilltop", None),
    ("ota", "太田", "kanto", 2176, 1014, 100, 120, 150, "mountain", "mountain", "mine"),
    ("sakura", "佐倉", "kanto", 2016, 1115, 60, 120, 150, "plain", "water", "horse"),
    ("kururi", "久留里", "kanto", 1927, 1166, 40, 80, 100, "forest", "mountain", None),
    ("tateyama", "館山", "kanto", 1856, 1187, 50, 80, 100, "coast", "port", None),
    # 奧羽
    ("shirakawa", "白河", "ou", 2220, 883, 60, 120, 150, "hills", "hilltop", "horse"),
    ("kurokawa", "黑川", "ou", 2238, 790, 90, 160, 220, "plain", "flat", None),
    ("nihonmatsu", "二本松", "ou", 2319, 832, 40, 80, 100, "forest", "mountain", None),
    ("iwaki", "磐城平", "ou", 2294, 975, 60, 120, 150, "hills", "hilltop", None),
    ("odaka", "小高", "ou", 2384, 905, 40, 80, 100, "hills", "manor", "horse"),
    ("yonezawa", "米澤", "ou", 2324, 743, 90, 160, 220, "plain", "hilltop", None),
    ("yamagata", "山形", "ou", 2407, 715, 90, 160, 220, "plain", "flat", "granary"),
    ("sendai", "千代", "ou", 2475, 781, 60, 120, 150, "hills", "hilltop", "granary"),
    ("oura", "大寶寺", "ou", 2412, 577, 60, 120, 150, "plain", "flat", "granary"),
    ("shinjo", "新庄", "ou", 2478, 630, 40, 80, 100, "forest", "mountain", None),
    ("myo", "名生", "ou", 2537, 733, 40, 80, 100, "plain", "manor", "granary"),
    ("teraike", "寺池", "ou", 2593, 762, 40, 80, 100, "marsh", "manor", None),
    # 陸奧
    ("yokote", "橫手", "mutsu", 2595, 573, 60, 120, 150, "mountain", "mountain", None),
    ("mizusawa", "水澤", "mutsu", 2646, 671, 40, 80, 100, "plain", "manor", "horse"),
    ("minato", "湊", "mutsu", 2597, 450, 70, 120, 150, "coast", "port", None),
    ("kakunodate", "角館", "mutsu", 2639, 526, 40, 80, 100, "forest", "mountain", "lumber"),
    ("hiyama", "檜山", "mutsu", 2667, 374, 40, 200, 100, "forest", "fortress", "lumber"),
    ("odate", "大館", "mutsu", 2740, 418, 80, 80, 100, "forest", "mountain", "mine"),
    ("morioka", "不來方", "mutsu", 2731, 582, 60, 120, 150, "hills", "hilltop", None),
    ("tono", "遠野", "mutsu", 2725, 688, 40, 80, 100, "forest", "mountain", "horse"),
    ("miyako", "宮古", "mutsu", 2825, 687, 50, 80, 100, "coast", "port", None),
    ("sannohe", "三戶", "mutsu", 2837, 490, 60, 120, 150, "mountain", "mountain", "horse"),
    ("hachinohe", "八戶", "mutsu", 2891, 492, 50, 80, 100, "coast", "port", None),
    ("hirosaki", "大浦", "mutsu", 2777, 352, 60, 120, 150, "plain", "flat", "granary"),
    ("aburakawa", "油川", "mutsu", 2841, 343, 50, 80, 100, "coast", "port", None),
    ("tosaminato", "十三湊", "mutsu", 2828, 270, 50, 80, 100, "marsh", "port", None),
    # 蝦夷
    ("matsumae", "松前", "ezo", 2861, 174, 70, 120, 150, "coast", "port", None),
    ("hakodate", "箱館", "ezo", 2996, 193, 50, 80, 100, "coast", "port", None),
    ("katsuyama", "勝山館", "ezo", 2917, 120, 40, 80, 100, "forest", "mountain", "lumber"),
]

ROADS = [
    ("kagoshima", "obi", 9), ("kagoshima", "izumi", 7), ("obi", "sadowara", 6, "forest"),
    ("sadowara", "hitoyoshi", 9, "pass", "米良街道"), ("sadowara", "nobeoka", 7, "river", "耳川"),
    ("hitoyoshi", "izumi", 5, "forest"), ("hitoyoshi", "kumamoto", 9, "forest"), ("nobeoka", "oka", 7, "pass"),
    ("kumamoto", "oka", 9), ("kumamoto", "yanagawa", 4, "highway"), ("oka", "funai", 5, "river"),
    ("funai", "nakatsu", 6), ("saga", "hirado", 8), ("saga", "yanagawa", 2, "highway"),
    ("saga", "hakata", 4, "highway"), ("saga", "akizuki", 6), ("yanagawa", "akizuki", 6), ("hakata", "akizuki", 4),
    ("hakata", "kokura", 4, "highway"), ("akizuki", "nakatsu", 6), ("akizuki", "kokura", 6),
    ("kokura", "yamaguchi", 5, "sea", "關門海峽"), ("yuzuki", "uwajima", 10), ("yuzuki", "okou", 11, "pass"),
    ("uwajima", "nakamura", 5), ("nakamura", "okou", 7, "sea", "土佐灣"), ("okou", "aki", 4),
    ("okou", "hakuchi", 8, "pass"), ("hakuchi", "takamatsu", 5), ("hakuchi", "amagiri", 3, "forest"),
    ("shozui", "takamatsu", 5), ("shozui", "sumoto", 3, "sea", "鳴門海峽"), ("takamatsu", "amagiri", 5),
    ("yamaguchi", "hagi", 3), ("yamaguchi", "iwakuni", 6, "highway"), ("hagi", "masuda", 6),
    ("iwakuni", "masuda", 7), ("hiroshima", "koriyama", 5, "river"), ("hiroshima", "masuda", 7),
    ("koriyama", "yamabuki", 9, "pass"), ("koriyama", "mihara", 6), ("masuda", "yamabuki", 9),
    ("yamabuki", "gassan", 11), ("gassan", "matsuyama", 12, "pass", "四十曲峠"), ("gassan", "ueishi", 9),
    ("mihara", "kannabe", 3, "highway"), ("kannabe", "matsuyama", 4, "highway"), ("matsuyama", "okayama", 4),
    ("matsuyama", "tsuyama", 6), ("okayama", "tsuyama", 6), ("okayama", "himeji", 6, "highway"),
    ("tsuyama", "ueishi", 8, "pass", "人形峠"), ("tsuyama", "tottori", 8, "pass", "志戶坂峠"), ("tsuyama", "himeji", 9),
    ("ueishi", "tottori", 5), ("tottori", "takeda", 8), ("himeji", "miki", 2, "highway"),
    ("himeji", "takeda", 8, "pass"), ("miki", "yakami", 5), ("miki", "ishiyama", 5, "highway"),
    ("miki", "sumoto", 4, "sea", "明石海峽"), ("takeda", "fukuchiyama", 4), ("yakami", "fukuchiyama", 4, "forest"),
    ("yakami", "nijo", 6, "forest"), ("yakami", "ishiyama", 7), ("fukuchiyama", "miyazu", 3, "river"),
    ("miyazu", "obama", 6), ("obama", "nijo", 6, "forest", "鯖街道"), ("obama", "azuchi", 6),
    ("obama", "kanegasaki", 4), ("nijo", "ishiyama", 4, "highway", "山崎"), ("nijo", "nara", 4),
    ("nijo", "iga", 6, "forest"), ("nijo", "azuchi", 4, "highway"), ("ishiyama", "sakai", 2, "highway"),
    ("ishiyama", "nara", 3, "river"), ("sakai", "saika", 5), ("sakai", "koya", 5), ("saika", "koya", 5),
    ("koya", "shingu", 9, "forest", "熊野古道"), ("shingu", "ogawachi", 15, "forest"), ("nara", "iga", 4),
    ("iga", "azuchi", 6), ("iga", "ogawachi", 5, "forest"), ("iga", "nagashima", 9, "pass", "鈴鹿峠"),
    ("azuchi", "odani", 4, "highway", "姉川"), ("azuchi", "nagashima", 7, "pass", "八風峠"),
    ("odani", "kanegasaki", 4, "road", "賤岳"), ("odani", "nagashima", 7, "river"),
    ("odani", "gifu", 5, "highway", "關原"), ("kanegasaki", "kitanosho", 6, "pass", "木之芽峠"),
    ("kitanosho", "daishoji", 3, "highway"), ("kitanosho", "gujo", 11, "pass", "油坂峠"),
    ("daishoji", "oyama", 5, "highway", "手取川"), ("oyama", "nanao", 7), ("oyama", "toyama", 7, "pass", "俱利伽羅峠"),
    ("oyama", "matsukura", 10, "pass"), ("toyama", "uozu", 2, "highway"), ("toyama", "matsukura", 9, "pass"),
    ("uozu", "kasugayama", 12, "pass", "親不知"), ("uozu", "fukashi", 10, "pass", "針木峠"),
    ("uozu", "kaizu", 10, "pass"), ("kasugayama", "sakado", 9, "forest"), ("kasugayama", "iiyama", 5),
    ("sakado", "tochio", 6, "river"), ("sakado", "iiyama", 8, "forest"), ("sakado", "numata", 8, "pass", "三國峠"),
    ("tochio", "shibata", 7, "river"), ("tochio", "kurokawa", 11, "pass", "八十里越"), ("shibata", "honjo", 5, "river"),
    ("shibata", "kurokawa", 9, "pass"), ("shibata", "yonezawa", 9, "pass"), ("honjo", "yonezawa", 10, "pass"),
    ("honjo", "oura", 8), ("ogawachi", "toba", 4), ("nagashima", "kiyosu", 2, "highway"),
    ("nagashima", "okazaki", 5, "river"), ("kiyosu", "gifu", 2, "highway"), ("kiyosu", "iwamura", 7, "river"),
    ("kiyosu", "okazaki", 4, "highway", "桶狹間"), ("gifu", "gujo", 6), ("gujo", "matsukura", 7, "forest"),
    ("gujo", "iwamura", 9, "forest"), ("gujo", "kiso", 11, "pass"), ("matsukura", "kiso", 8, "pass"),
    ("matsukura", "fukashi", 10, "pass", "野麥峠"), ("iwamura", "okazaki", 7), ("iwamura", "iida", 7, "pass", "神坂峠"),
    ("okazaki", "yoshida", 2, "highway"), ("yoshida", "hamamatsu", 3, "highway"),
    ("hamamatsu", "kakegawa", 2, "highway"), ("kakegawa", "sunpu", 4, "highway"), ("kakegawa", "iida", 12, "pass"),
    ("sunpu", "iida", 11, "pass", "青崩峠"), ("kokokuji", "kofu", 9, "pass"), ("kokokuji", "shimoda", 7),
    ("kokokuji", "odawara", 4, "pass", "箱根峠"), ("kofu", "takato", 7), ("kofu", "odawara", 10, "pass", "籠坂峠"),
    ("kofu", "hachioji", 11, "pass", "小佛峠"), ("kofu", "hachigata", 11, "pass", "雁坂峠"),
    ("iida", "takato", 7, "pass"), ("iida", "kiso", 6, "forest"), ("takato", "kiso", 5, "forest"),
    ("takato", "suwa", 3), ("kiso", "fukashi", 7, "forest", "木曾路"), ("suwa", "fukashi", 2, "highway"),
    ("suwa", "komoro", 7, "pass", "和田峠"), ("fukashi", "ueda", 4, "river"), ("ueda", "kaizu", 2, "highway"),
    ("ueda", "komoro", 2, "highway"), ("kaizu", "iiyama", 3, "highway", "川中島"), ("iiyama", "numata", 10, "pass"),
    ("komoro", "minowa", 7, "pass", "碓冰峠"), ("odawara", "tamanawa", 3, "highway"), ("tamanawa", "hachioji", 5),
    ("tamanawa", "edo", 4, "highway"), ("hachioji", "edo", 5), ("hachioji", "kawagoe", 4),
    ("edo", "kawagoe", 3, "highway"), ("edo", "oda", 7, "river"), ("edo", "sakura", 5, "river"),
    ("kawagoe", "hachigata", 4, "highway"), ("kawagoe", "koga", 3, "highway"),
    ("hachigata", "minowa", 5, "highway"), ("hachigata", "kanayama", 4), ("minowa", "numata", 4),
    ("minowa", "kanayama", 6), ("numata", "kanayama", 6), ("kanayama", "karasawa", 3), ("karasawa", "koga", 3),
    ("karasawa", "utsunomiya", 3, "highway"), ("koga", "oda", 3, "highway"), ("utsunomiya", "oda", 6),
    ("utsunomiya", "mito", 7), ("utsunomiya", "ota", 8), ("utsunomiya", "shirakawa", 6, "highway", "白河關"),
    ("oda", "mito", 5), ("oda", "sakura", 6, "river"), ("mito", "ota", 3), ("ota", "shirakawa", 9),
    ("ota", "iwaki", 8), ("sakura", "kururi", 7, "forest"), ("kururi", "tateyama", 5), ("shirakawa", "kurokawa", 6),
    ("shirakawa", "nihonmatsu", 6, "highway"), ("shirakawa", "iwaki", 7),
    ("kurokawa", "nihonmatsu", 7, "pass", "母成峠"), ("kurokawa", "yonezawa", 7, "pass", "檜原峠"),
    ("nihonmatsu", "odaka", 6), ("nihonmatsu", "yonezawa", 7, "pass", "板谷峠"),
    ("nihonmatsu", "sendai", 9, "highway", "人取橋"), ("iwaki", "odaka", 7), ("odaka", "sendai", 9),
    ("yonezawa", "yamagata", 5), ("yamagata", "sendai", 7, "pass", "笹谷峠"), ("yamagata", "shinjo", 7, "river"),
    ("sendai", "myo", 4, "highway"), ("oura", "shinjo", 6), ("shinjo", "myo", 9, "pass"),
    ("shinjo", "yokote", 10, "pass", "雄勝峠"), ("myo", "teraike", 4, "river"), ("teraike", "mizusawa", 6, "river"),
    ("yokote", "mizusawa", 8, "pass"), ("yokote", "kakunodate", 5), ("mizusawa", "morioka", 6, "highway"),
    ("mizusawa", "tono", 5, "forest"), ("minato", "kakunodate", 6, "river"), ("minato", "hiyama", 7),
    ("kakunodate", "odate", 12, "pass"), ("kakunodate", "morioka", 8, "pass", "仙岩峠"),
    ("hiyama", "odate", 6, "forest"), ("odate", "morioka", 12, "pass"), ("odate", "sannohe", 9, "forest"),
    ("odate", "hirosaki", 6, "pass", "矢立峠"), ("morioka", "tono", 7, "forest"), ("morioka", "sannohe", 7, "highway"),
    ("tono", "miyako", 7, "forest"), ("sannohe", "hachinohe", 3, "highway"), ("sannohe", "aburakawa", 10, "forest"),
    ("hirosaki", "aburakawa", 4), ("aburakawa", "tosaminato", 4), ("matsumae", "katsuyama", 6),
    ("hakodate", "katsuyama", 7), ("nakatsu", "yamaguchi", 6, "sea"), ("funai", "uwajima", 7, "sea", "豐後水道"),
    ("yuzuki", "hiroshima", 5, "sea"), ("yuzuki", "iwakuni", 5, "sea"), ("yuzuki", "mihara", 5, "sea", "來島海峽"),
    ("amagiri", "okayama", 4, "sea"), ("takamatsu", "okayama", 3, "sea", "備讚瀨戶"),
    ("sumoto", "sakai", 5, "sea", "大阪灣"), ("sumoto", "himeji", 4, "sea"), ("sumoto", "saika", 3, "sea", "紀淡海峽"),
    ("hirado", "hakata", 6, "sea", "玄界灘"), ("hinoe", "kumamoto", 4, "sea", "島原灣"), ("hinoe", "izumi", 5, "sea"),
    ("sado", "kasugayama", 7, "sea", "佐渡海峽"), ("sado", "shibata", 7, "sea"),
    ("aburakawa", "hakodate", 8, "sea", "津輕海峽"), ("tosaminato", "matsumae", 4, "sea", "津輕海峽西口"),
    ("toba", "yoshida", 5, "sea", "伊良湖水道"), ("sunpu", "kokokuji", 7, "pass", "薩埵峠"), ("odawara", "hachioji", 6),
    ("miyazu", "tottori", 10), ("miyako", "hachinohe", 8, "sea"), ("nobeoka", "funai", 9, "river", "戶次川"),
    ("kofu", "suwa", 7, "river"), ("izumi", "kumamoto", 7), ("kagoshima", "hitoyoshi", 10, "pass"),
    ("tateyama", "tamanawa", 4, "sea", "浦賀水道"), ("hirado", "hinoe", 7, "sea"), ("shimoda", "odawara", 9),
    ("aki", "shozui", 7, "sea"), ("hinoe", "yanagawa", 4, "sea", "有明海"), ("nanao", "uozu", 4, "sea", "富山灣"),
    ("obi", "nobeoka", 8, "sea", "日向灘"), ("funai", "kokura", 7, "sea"), ("kokura", "hagi", 6, "sea"),
    ("mihara", "takamatsu", 7, "sea", "鹽飽水道"), ("takamatsu", "sumoto", 6, "sea"),
    ("hiroshima", "iwakuni", 3, "sea", "嚴島"), ("hiroshima", "kokura", 12, "sea"), ("shozui", "saika", 4, "sea"),
    ("saika", "shingu", 7, "sea", "潮岬"), ("shingu", "toba", 9, "sea", "熊野灘"),
    ("toba", "nagashima", 5, "sea", "伊勢灣"), ("yoshida", "shimoda", 11, "sea", "遠州灘"),
    ("shimoda", "tateyama", 7, "sea", "相模灘"), ("tateyama", "iwaki", 19, "sea", "鹿島灘"),
    ("iwaki", "sendai", 10, "sea", "常磐沖"), ("teraike", "miyako", 9, "sea", "三陸沖"),
    ("hachinohe", "hakodate", 12, "sea"), ("hagi", "yamabuki", 9, "sea", "石見灘"), ("yamabuki", "tottori", 13, "sea"),
    ("tottori", "obama", 10, "sea", "若狹灣"), ("kanegasaki", "nanao", 13, "sea", "能登沖"), ("nanao", "sado", 13, "sea"),
    ("shibata", "oura", 8, "sea"), ("oura", "minato", 9, "sea"), ("minato", "tosaminato", 11, "sea", "男鹿沖"),
    ("matsumae", "hakodate", 5, "sea"), ("kagoshima", "nakamura", 20, "sea", "南海路"), ("okou", "shingu", 16, "sea"),
]


def load_map(map_id):
    """取出地圖範圍內的城池與道路。道路為（城, 城, 路程, 種類, 地名或 None）。"""
    regions = set(MAPS[map_id]["regions"])
    keys = ("name", "region", "x", "y", "income", "defense", "recruit", "terrain", "castle", "trait")
    cities = {row[0]: dict(zip(keys, row[1:])) for row in CITIES if row[2] in regions}
    for city in cities.values():
        city["trait"] = city["trait"] or "none"
    roads = [(*r[:3], r[3] if len(r) > 3 else "road", r[4] if len(r) > 4 else None)
             for r in ROADS if r[0] in cities and r[1] in cities]
    return {"id": map_id, "name": MAPS[map_id]["name"], "cities": cities, "roads": roads}


def shortest_paths(neighbors):
    """neighbors：{城: {鄰城: 路程}}。回傳（任兩城最短路程, 前往目的地的下一座城）。"""
    distance, step = {}, {}
    for start in neighbors:
        dist, first, queue = {start: 0}, {start: start}, [(0, start)]
        while queue:
            d, here = heapq.heappop(queue)
            if d > dist[here]:
                continue
            for nxt, length in neighbors[here].items():
                if d + length < dist.get(nxt, 1e9):
                    dist[nxt] = d + length
                    first[nxt] = nxt if here == start else first[here]
                    heapq.heappush(queue, (d + length, nxt))
        distance[start], step[start] = dist, first
    return distance, step


@functools.lru_cache(maxsize=None)
def routes(map_id, sea=True):
    """整張地圖的 shortest_paths()；sea=False 時只走陸路。同一張地圖只算一次，結果由所有對局共用，請勿修改。"""
    world = load_map(map_id)
    neighbors = {c: {} for c in world["cities"]}
    for a, b, length, kind, _ in world["roads"]:
        if sea or kind != "sea":
            neighbors[a][b] = neighbors[b][a] = length
    return shortest_paths(neighbors)


def pick_homes(world, distance, count, rng, tries=6, moves=260):
    """挑選各國居城，讓離每座居城最近的「勢力圈」收入盡量平均。結果由西往東排列。

    每次只搬動一座居城，所以勢力圈與擁擠程度都只重算受影響的部分。
    """
    ids = list(world["cities"])
    size = len(ids)
    income = [world["cities"][c]["income"] for c in ids]
    fair = sum(income) / count
    number = {c: i for i, c in enumerate(sorted(ids))}
    # claim[h] 依序是每座城到 h 的「距離 × 城數 + h 的編號」：比大小等於先比距離、再比名稱，取餘數就知道是哪座居城
    claim = {h: [distance[c][h] * size + number[h] for c in ids] for h in ids}
    close = {a: {b: 10 - distance[a][b] for b in ids if b != a and distance[a][b] < 10} for a in ids}
    nearby = {}

    def crowding(home, others):
        row = close[home]
        return sum([row[h] for h in others if h in row])

    def balance(homes, nearest, crowd):
        wealth = [0] * size
        for key, gold in zip(nearest, income):
            wealth[key % size] += gold
        wealth = [wealth[number[h]] for h in homes]
        # 最窮的國家最重要，其次是整體平均程度，並避免兩國居城緊鄰
        spread = sum([abs(w - fair) for w in wealth]) / (fair * count)
        return min(wealth) / fair - 0.3 * spread - 0.04 * crowd

    best = None
    for _ in range(tries):
        homes = [rng.choice(ids)]
        gap = dict(distance[homes[0]])
        while len(homes) < count:                   # 起始解：彼此盡量遠離
            spot = max(ids, key=lambda c: (gap[c], c))
            homes.append(spot)
            row = distance[spot]
            gap = {c: d if d < row[c] else row[c] for c, d in gap.items()}
        nearest = list(map(min, zip(*[claim[h] for h in homes])))
        crowd = sum(crowding(h, homes[i + 1:]) for i, h in enumerate(homes))
        score = balance(homes, nearest, crowd)
        for _ in range(moves):                      # 逐步把某座居城移到附近，變好才採用
            i = rng.randrange(count)
            old = homes[i]
            if old not in nearby:
                nearby[old] = sorted(ids, key=distance[old].get)[1:9]
            spot = rng.choice(nearby[old])
            if spot in homes:
                continue
            rest = homes[:i] + homes[i + 1:]
            trial = homes[:i] + [spot] + homes[i + 1:]
            left, others = number[old], [claim[h] for h in rest]
            reach = [min(new, *[row[c] for row in others]) if key % size == left else key if key < new else new
                     for c, (key, new) in enumerate(zip(nearest, claim[spot]))]
            jam = crowd - crowding(old, rest) + crowding(spot, rest)
            value = balance(trial, reach, jam)
            if value >= score:
                homes, nearest, crowd, score = trial, reach, jam, value
        if best is None or score > best[0]:
            best = (score, homes)
    return sorted(best[1], key=lambda c: (world["cities"][c]["x"], c))
