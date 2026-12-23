"""地圖資料：以真實座標繪製的戰國日本，轉成東西橫向的長條形（左為九州，右為蝦夷）。

CITIES：（id, 名稱, 地方, x, y, 每日收入, 城防, 每日徵兵上限, 地形, 特產）
ROADS ：（城, 城, 路程[, 是否為海路]）海路只影響回放畫法，規則相同
"""
from __future__ import annotations

import functools
import heapq

TRAITS = {
    "market":   {"name": "商都", "desc": "收入高"},
    "mine":     {"name": "金銀山", "desc": "收入高"},
    "port":     {"name": "港", "desc": "收入略高"},
    "capital":  {"name": "京", "desc": "全國收入最高的城；我軍駐留時士氣每日回滿", "rest": 1000},
    "horse":    {"name": "牧場", "desc": "在此徵募騎乘兵種，整隊費用 ×0.75", "discount": ("tag", "mounted", 0.75)},
    "gunsmith": {"name": "鐵砲鍛冶", "desc": "在此徵募持鐵砲的小隊，整隊費用 ×0.75", "discount": ("class", "gun", 0.75)},
    "temple":   {"name": "寺社", "desc": "在此徵募僧兵費用 ×0.75；我軍駐留時士氣每日回滿", "rest": 1000,
                 "discount": ("unit", "sohei", 0.75)},
    "fort":     {"name": "要塞", "desc": "城防高"},
    "none":     {"name": "無", "desc": "—"},
}

REGIONS = {"kyushu": "九州", "shikoku": "四國", "chugoku": "中國", "kinai": "近畿", "hokuriku": "北陸",
           "tokai": "東海", "koshin": "甲信", "kanto": "關東", "ou": "奧羽", "mutsu": "陸奧", "ezo": "蝦夷"}

MAPS = {
    "japan": {"name": "日本全圖", "regions": list(REGIONS)},
    "west":  {"name": "西國", "regions": ["kyushu", "shikoku", "chugoku", "kinai"]},
    "east":  {"name": "東國", "regions": ["hokuriku", "tokai", "koshin", "kanto", "ou", "mutsu", "ezo"]},
    "chubu": {"name": "中部（練習用）", "regions": ["tokai", "koshin"]},
}
CITIES_PER_FACTION = 3          # 一張地圖最多容納 城池數 ÷ 3 個國家

CITIES = [
    # 九州
    ("kagoshima", "鹿兒島", "kyushu", 120, 596, 140, 160, 220, "plain", "market"),
    ("obi", "飫肥", "kyushu", 228, 688, 40, 80, 100, "mountain", None),
    ("sadowara", "佐土原", "kyushu", 302, 630, 60, 120, 150, "plain", "horse"),
    ("hitoyoshi", "人吉", "kyushu", 240, 523, 40, 200, 100, "mountain", "fort"),
    ("izumi", "出水", "kyushu", 166, 491, 40, 80, 100, "plain", None),
    ("nobeoka", "延岡", "kyushu", 412, 572, 40, 80, 100, "river", None),
    ("kumamoto", "隈本", "kyushu", 322, 419, 90, 160, 220, "plain", None),
    ("hinoe", "日野江", "kyushu", 234, 385, 50, 80, 100, "mountain", "port"),
    ("oka", "岡城", "kyushu", 438, 479, 40, 200, 100, "mountain", "fort"),
    ("funai", "府內", "kyushu", 505, 459, 90, 160, 220, "river", "gunsmith"),
    ("saga", "佐嘉", "kyushu", 335, 297, 60, 120, 150, "plain", None),
    ("hirado", "平戶", "kyushu", 255, 199, 70, 120, 150, "mountain", "port"),
    ("yanagawa", "柳川", "kyushu", 332, 340, 60, 120, 150, "river", None),
    ("hakata", "博多", "kyushu", 410, 256, 140, 160, 220, "plain", "market"),
    ("akizuki", "秋月", "kyushu", 423, 313, 40, 80, 100, "mountain", None),
    ("nakatsu", "中津", "kyushu", 501, 353, 40, 80, 100, "river", None),
    ("kokura", "小倉", "kyushu", 502, 269, 70, 120, 150, "plain", "port"),
    # 四國
    ("yuzuki", "湯築", "shikoku", 751, 504, 60, 120, 150, "plain", None),
    ("uwajima", "宇和島", "shikoku", 628, 580, 50, 80, 100, "mountain", "port"),
    ("nakamura", "中村", "shikoku", 641, 661, 40, 80, 100, "river", None),
    ("okou", "岡豐", "shikoku", 825, 648, 60, 120, 150, "plain", "horse"),
    ("aki", "安藝", "shikoku", 846, 699, 40, 80, 100, "mountain", None),
    ("hakuchi", "白地", "shikoku", 912, 600, 40, 200, 100, "mountain", "fort"),
    ("shozui", "勝瑞", "shikoku", 1023, 673, 60, 120, 150, "river", None),
    ("takamatsu", "高松", "shikoku", 988, 589, 70, 120, 150, "plain", "port"),
    ("amagiri", "天霧", "shikoku", 924, 560, 40, 80, 100, "mountain", None),
    # 中國
    ("yamaguchi", "山口", "chugoku", 630, 291, 90, 160, 220, "plain", "temple"),
    ("hagi", "萩", "chugoku", 654, 244, 40, 80, 100, "river", None),
    ("iwakuni", "岩國", "chugoku", 720, 379, 40, 80, 100, "river", None),
    ("hiroshima", "廣島", "chugoku", 792, 376, 70, 120, 150, "river", "port"),
    ("koriyama", "吉田郡山", "chugoku", 865, 363, 60, 240, 150, "mountain", "fort"),
    ("masuda", "益田", "chugoku", 755, 257, 40, 80, 100, "river", None),
    ("yamabuki", "石見銀山", "chugoku", 895, 260, 100, 120, 150, "mountain", "mine"),
    ("gassan", "月山富田", "chugoku", 1031, 309, 60, 240, 150, "mountain", "fort"),
    ("mihara", "三原", "chugoku", 873, 452, 50, 80, 100, "plain", "port"),
    ("kannabe", "神邊", "chugoku", 935, 464, 40, 80, 100, "plain", None),
    ("matsuyama", "備中松山", "chugoku", 1006, 451, 40, 200, 100, "mountain", "fort"),
    ("okayama", "岡山", "chugoku", 1027, 513, 90, 160, 220, "plain", None),
    ("tsuyama", "津山", "chugoku", 1093, 457, 40, 80, 100, "mountain", None),
    ("ueishi", "羽衣石", "chugoku", 1132, 376, 40, 80, 100, "mountain", None),
    ("tottori", "鳥取", "chugoku", 1193, 414, 60, 120, 150, "plain", None),
    ("himeji", "姬路", "chugoku", 1151, 577, 90, 160, 220, "plain", None),
    # 近畿
    ("miki", "三木", "kinai", 1182, 622, 60, 120, 150, "river", None),
    ("takeda", "竹田", "kinai", 1238, 520, 80, 80, 100, "mountain", "mine"),
    ("yakami", "八上", "kinai", 1255, 605, 40, 80, 100, "mountain", None),
    ("fukuchiyama", "福知山", "kinai", 1278, 557, 40, 80, 100, "river", None),
    ("miyazu", "宮津", "kinai", 1322, 525, 50, 80, 100, "plain", "port"),
    ("obama", "小濱", "kinai", 1383, 604, 50, 80, 100, "plain", "port"),
    ("nijo", "二條", "kinai", 1315, 680, 180, 200, 220, "plain", "capital"),
    ("ishiyama", "石山", "kinai", 1238, 705, 90, 160, 220, "river", "temple"),
    ("sakai", "堺", "kinai", 1211, 721, 60, 120, 150, "plain", "gunsmith"),
    ("sumoto", "洲本", "kinai", 1100, 682, 50, 80, 100, "plain", "port"),
    ("saika", "雜賀", "kinai", 1122, 735, 60, 120, 150, "river", "gunsmith"),
    ("koya", "高野山", "kinai", 1174, 790, 40, 80, 100, "mountain", "temple"),
    ("shingu", "新宮", "kinai", 1149, 911, 50, 80, 100, "mountain", "port"),
    ("nara", "多聞山", "kinai", 1278, 741, 60, 120, 150, "plain", "temple"),
    ("iga", "伊賀上野", "kinai", 1329, 765, 40, 80, 100, "mountain", None),
    ("azuchi", "安土", "kinai", 1388, 705, 140, 160, 220, "plain", "market"),
    ("odani", "小谷", "kinai", 1453, 672, 60, 240, 150, "mountain", "fort"),
    # 東海
    ("ogawachi", "大河內", "tokai", 1344, 846, 60, 120, 150, "plain", None),
    ("toba", "鳥羽", "tokai", 1373, 900, 50, 80, 100, "mountain", "port"),
    ("nagashima", "長島", "tokai", 1451, 782, 60, 120, 150, "river", "temple"),
    ("kiyosu", "清洲", "tokai", 1496, 778, 140, 160, 220, "plain", "market"),
    ("gifu", "岐阜", "tokai", 1513, 731, 90, 280, 220, "mountain", "fort"),
    ("gujo", "郡上八幡", "tokai", 1586, 708, 40, 80, 100, "mountain", None),
    ("matsukura", "松倉", "tokai", 1680, 681, 40, 80, 100, "mountain", None),
    ("iwamura", "岩村", "tokai", 1591, 831, 40, 80, 100, "mountain", None),
    ("okazaki", "岡崎", "tokai", 1493, 860, 60, 120, 150, "plain", None),
    ("yoshida", "吉田", "tokai", 1494, 919, 50, 80, 100, "river", "port"),
    ("hamamatsu", "濱松", "tokai", 1533, 970, 60, 120, 150, "plain", None),
    ("kakegawa", "掛川", "tokai", 1577, 993, 40, 80, 100, "plain", None),
    ("sunpu", "駿府", "tokai", 1656, 1006, 90, 160, 220, "plain", None),
    ("kokokuji", "興國寺", "tokai", 1735, 1032, 40, 80, 100, "plain", None),
    # 北陸
    ("kanegasaki", "金崎", "hokuriku", 1455, 614, 50, 80, 100, "plain", "port"),
    ("kitanosho", "北之庄", "hokuriku", 1535, 567, 90, 160, 220, "plain", None),
    ("daishoji", "大聖寺", "hokuriku", 1585, 538, 40, 80, 100, "mountain", "temple"),
    ("oyama", "尾山", "hokuriku", 1670, 539, 90, 160, 220, "plain", "temple"),
    ("nanao", "七尾", "hokuriku", 1774, 503, 70, 120, 150, "mountain", "port"),
    ("toyama", "富山", "hokuriku", 1760, 587, 60, 120, 150, "river", None),
    ("uozu", "魚津", "hokuriku", 1804, 595, 50, 80, 100, "plain", "port"),
    ("kasugayama", "春日山", "hokuriku", 1958, 638, 90, 160, 220, "mountain", None),
    ("sakado", "坂戶", "hokuriku", 2038, 731, 40, 80, 100, "mountain", None),
    ("tochio", "栃尾", "hokuriku", 2108, 675, 60, 120, 150, "river", None),
    ("shibata", "新發田", "hokuriku", 2226, 646, 60, 120, 150, "plain", None),
    ("sado", "佐渡", "hokuriku", 2111, 518, 100, 120, 150, "mountain", "mine"),
    ("honjo", "本庄", "hokuriku", 2290, 615, 40, 80, 100, "mountain", None),
    # 甲信
    ("kofu", "甲府", "koshin", 1789, 916, 130, 160, 220, "mountain", "mine"),
    ("iida", "飯田", "koshin", 1664, 853, 40, 80, 100, "mountain", None),
    ("takato", "高遠", "koshin", 1742, 830, 40, 200, 100, "mountain", "fort"),
    ("kiso", "木曾福島", "koshin", 1697, 781, 40, 80, 100, "mountain", "horse"),
    ("suwa", "諏訪", "koshin", 1780, 808, 40, 80, 100, "plain", "temple"),
    ("fukashi", "深志", "koshin", 1792, 752, 60, 120, 150, "plain", None),
    ("ueda", "上田", "koshin", 1853, 761, 60, 240, 150, "river", "fort"),
    ("kaizu", "海津", "koshin", 1874, 726, 60, 120, 150, "river", None),
    ("iiyama", "飯山", "koshin", 1935, 702, 40, 80, 100, "mountain", None),
    ("komoro", "小諸", "koshin", 1866, 800, 40, 80, 100, "mountain", "horse"),
    # 關東
    ("shimoda", "下田", "kanto", 1686, 1122, 50, 80, 100, "mountain", "port"),
    ("odawara", "小田原", "kanto", 1798, 1057, 90, 280, 220, "plain", "fort"),
    ("tamanawa", "玉繩", "kanto", 1860, 1082, 40, 80, 100, "plain", None),
    ("hachioji", "八王子", "kanto", 1882, 1011, 60, 240, 150, "mountain", "fort"),
    ("edo", "江戶", "kanto", 1943, 1059, 90, 160, 220, "river", None),
    ("kawagoe", "河越", "kanto", 1943, 990, 60, 120, 150, "plain", None),
    ("hachigata", "鉢形", "kanto", 1931, 922, 40, 80, 100, "mountain", None),
    ("minowa", "箕輪", "kanto", 1942, 844, 60, 120, 150, "mountain", None),
    ("numata", "沼田", "kanto", 1994, 817, 40, 200, 100, "mountain", "fort"),
    ("kanayama", "金山", "kanto", 1988, 914, 40, 80, 100, "plain", "gunsmith"),
    ("karasawa", "唐澤山", "kanto", 2030, 932, 40, 200, 100, "mountain", "fort"),
    ("koga", "古河", "kanto", 2011, 978, 60, 120, 150, "river", None),
    ("utsunomiya", "宇都宮", "kanto", 2091, 934, 60, 120, 150, "plain", None),
    ("oda", "小田", "kanto", 2059, 1029, 40, 80, 100, "plain", None),
    ("mito", "水戶", "kanto", 2137, 1038, 60, 120, 150, "plain", None),
    ("ota", "太田", "kanto", 2176, 1014, 100, 120, 150, "mountain", "mine"),
    ("sakura", "佐倉", "kanto", 2016, 1115, 60, 120, 150, "plain", "horse"),
    ("kururi", "久留里", "kanto", 1927, 1166, 40, 80, 100, "mountain", None),
    ("tateyama", "館山", "kanto", 1856, 1187, 50, 80, 100, "plain", "port"),
    # 奧羽
    ("shirakawa", "白河", "ou", 2220, 883, 60, 120, 150, "plain", "horse"),
    ("kurokawa", "黑川", "ou", 2238, 790, 90, 160, 220, "plain", None),
    ("nihonmatsu", "二本松", "ou", 2319, 832, 40, 80, 100, "mountain", None),
    ("iwaki", "磐城平", "ou", 2294, 975, 60, 120, 150, "plain", None),
    ("odaka", "小高", "ou", 2384, 905, 40, 80, 100, "plain", "horse"),
    ("yonezawa", "米澤", "ou", 2324, 743, 90, 160, 220, "plain", None),
    ("yamagata", "山形", "ou", 2407, 715, 90, 160, 220, "plain", None),
    ("sendai", "千代", "ou", 2475, 781, 60, 120, 150, "river", None),
    ("oura", "大寶寺", "ou", 2412, 577, 60, 120, 150, "plain", None),
    ("shinjo", "新庄", "ou", 2478, 630, 40, 80, 100, "mountain", None),
    ("myo", "名生", "ou", 2537, 733, 40, 80, 100, "plain", None),
    ("teraike", "寺池", "ou", 2593, 762, 40, 80, 100, "river", None),
    # 陸奧
    ("yokote", "橫手", "mutsu", 2595, 573, 60, 120, 150, "mountain", None),
    ("mizusawa", "水澤", "mutsu", 2646, 671, 40, 80, 100, "plain", "horse"),
    ("minato", "湊", "mutsu", 2597, 450, 70, 120, 150, "plain", "port"),
    ("kakunodate", "角館", "mutsu", 2639, 526, 40, 80, 100, "mountain", None),
    ("hiyama", "檜山", "mutsu", 2667, 374, 40, 200, 100, "mountain", "fort"),
    ("odate", "大館", "mutsu", 2740, 418, 80, 80, 100, "mountain", "mine"),
    ("morioka", "不來方", "mutsu", 2731, 582, 60, 120, 150, "plain", None),
    ("tono", "遠野", "mutsu", 2725, 688, 40, 80, 100, "mountain", "horse"),
    ("miyako", "宮古", "mutsu", 2825, 687, 50, 80, 100, "mountain", "port"),
    ("sannohe", "三戶", "mutsu", 2837, 490, 60, 120, 150, "mountain", "horse"),
    ("hachinohe", "八戶", "mutsu", 2891, 492, 50, 80, 100, "plain", "port"),
    ("hirosaki", "大浦", "mutsu", 2777, 352, 60, 120, 150, "plain", None),
    ("aburakawa", "油川", "mutsu", 2841, 343, 50, 80, 100, "plain", "port"),
    ("tosaminato", "十三湊", "mutsu", 2828, 270, 50, 80, 100, "plain", "port"),
    # 蝦夷
    ("matsumae", "松前", "ezo", 2861, 174, 70, 120, 150, "mountain", "port"),
    ("hakodate", "箱館", "ezo", 2996, 193, 50, 80, 100, "plain", "port"),
    ("katsuyama", "勝山館", "ezo", 2917, 120, 40, 80, 100, "mountain", None),
]

ROADS = [
    ("kagoshima", "obi", 9), ("kagoshima", "izumi", 7), ("obi", "sadowara", 6), ("sadowara", "hitoyoshi", 8),
    ("sadowara", "nobeoka", 7), ("hitoyoshi", "izumi", 5), ("hitoyoshi", "kumamoto", 9), ("nobeoka", "oka", 6),
    ("kumamoto", "oka", 9), ("kumamoto", "yanagawa", 5), ("oka", "funai", 5), ("funai", "nakatsu", 6),
    ("saga", "hirado", 8), ("saga", "yanagawa", 3), ("saga", "hakata", 5), ("saga", "akizuki", 6),
    ("yanagawa", "akizuki", 6), ("hakata", "akizuki", 4), ("hakata", "kokura", 5), ("akizuki", "nakatsu", 6),
    ("akizuki", "kokura", 6), ("kokura", "yamaguchi", 8), ("yuzuki", "uwajima", 10), ("yuzuki", "okou", 10),
    ("uwajima", "nakamura", 5), ("nakamura", "okou", 11), ("okou", "aki", 4), ("okou", "hakuchi", 7),
    ("hakuchi", "takamatsu", 5), ("hakuchi", "amagiri", 3), ("shozui", "takamatsu", 5), ("shozui", "sumoto", 5),
    ("takamatsu", "amagiri", 5), ("yamaguchi", "hagi", 3), ("yamaguchi", "iwakuni", 7), ("hagi", "masuda", 6),
    ("iwakuni", "masuda", 7), ("hiroshima", "koriyama", 5), ("hiroshima", "masuda", 7), ("koriyama", "yamabuki", 8),
    ("koriyama", "mihara", 6), ("masuda", "yamabuki", 9), ("yamabuki", "gassan", 11), ("gassan", "matsuyama", 11),
    ("gassan", "ueishi", 9), ("mihara", "kannabe", 4), ("kannabe", "matsuyama", 5), ("matsuyama", "okayama", 4),
    ("matsuyama", "tsuyama", 6), ("okayama", "tsuyama", 6), ("okayama", "himeji", 8), ("tsuyama", "ueishi", 7),
    ("tsuyama", "tottori", 7), ("tsuyama", "himeji", 9), ("ueishi", "tottori", 5), ("tottori", "takeda", 8),
    ("himeji", "miki", 3), ("himeji", "takeda", 7), ("miki", "yakami", 5), ("miki", "ishiyama", 6),
    ("miki", "sumoto", 6), ("takeda", "fukuchiyama", 4), ("yakami", "fukuchiyama", 4), ("yakami", "nijo", 6),
    ("yakami", "ishiyama", 7), ("fukuchiyama", "miyazu", 3), ("miyazu", "obama", 6), ("obama", "nijo", 6),
    ("obama", "azuchi", 6), ("obama", "kanegasaki", 4), ("nijo", "ishiyama", 5), ("nijo", "nara", 4),
    ("nijo", "iga", 6), ("nijo", "azuchi", 5), ("ishiyama", "sakai", 3), ("ishiyama", "nara", 3),
    ("sakai", "saika", 5), ("sakai", "koya", 5), ("saika", "koya", 5), ("koya", "shingu", 9),
    ("shingu", "ogawachi", 14), ("nara", "iga", 4), ("iga", "azuchi", 6), ("iga", "ogawachi", 5),
    ("iga", "nagashima", 8), ("azuchi", "odani", 5), ("azuchi", "nagashima", 6), ("odani", "kanegasaki", 4),
    ("odani", "nagashima", 7), ("odani", "gifu", 6), ("kanegasaki", "kitanosho", 5), ("kitanosho", "daishoji", 4),
    ("kitanosho", "gujo", 10), ("daishoji", "oyama", 6), ("oyama", "nanao", 7), ("oyama", "toyama", 6),
    ("oyama", "matsukura", 9), ("toyama", "uozu", 3), ("toyama", "matsukura", 8), ("uozu", "kasugayama", 11),
    ("uozu", "fukashi", 9), ("uozu", "kaizu", 9), ("kasugayama", "sakado", 9), ("kasugayama", "iiyama", 5),
    ("sakado", "tochio", 6), ("sakado", "iiyama", 8), ("sakado", "numata", 7), ("tochio", "shibata", 7),
    ("tochio", "kurokawa", 10), ("shibata", "honjo", 5), ("shibata", "kurokawa", 8), ("shibata", "yonezawa", 8),
    ("honjo", "yonezawa", 9), ("honjo", "oura", 8), ("ogawachi", "toba", 4), ("nagashima", "kiyosu", 3),
    ("nagashima", "okazaki", 5), ("kiyosu", "gifu", 3), ("kiyosu", "iwamura", 7), ("kiyosu", "okazaki", 5),
    ("gifu", "gujo", 6), ("gujo", "matsukura", 7), ("gujo", "iwamura", 9), ("gujo", "kiso", 10),
    ("matsukura", "kiso", 7), ("matsukura", "fukashi", 9), ("iwamura", "okazaki", 7), ("iwamura", "iida", 6),
    ("okazaki", "yoshida", 3), ("yoshida", "hamamatsu", 4), ("hamamatsu", "kakegawa", 3), ("kakegawa", "sunpu", 5),
    ("kakegawa", "iida", 11), ("sunpu", "iida", 10), ("kokokuji", "kofu", 8), ("kokokuji", "shimoda", 7),
    ("kokokuji", "odawara", 4), ("kofu", "takato", 7), ("kofu", "odawara", 9), ("kofu", "hachioji", 10),
    ("kofu", "hachigata", 10), ("iida", "takato", 6), ("iida", "kiso", 6), ("takato", "kiso", 5),
    ("takato", "suwa", 3), ("kiso", "fukashi", 7), ("suwa", "fukashi", 3), ("suwa", "komoro", 6),
    ("fukashi", "ueda", 4), ("ueda", "kaizu", 3), ("ueda", "komoro", 3), ("kaizu", "iiyama", 4),
    ("iiyama", "numata", 9), ("komoro", "minowa", 6), ("odawara", "tamanawa", 4), ("tamanawa", "hachioji", 5),
    ("tamanawa", "edo", 5), ("hachioji", "edo", 5), ("hachioji", "kawagoe", 4), ("edo", "kawagoe", 4),
    ("edo", "oda", 7), ("edo", "sakura", 5), ("kawagoe", "hachigata", 5), ("kawagoe", "koga", 4),
    ("hachigata", "minowa", 6), ("hachigata", "kanayama", 4), ("minowa", "numata", 4), ("minowa", "kanayama", 6),
    ("numata", "kanayama", 6), ("kanayama", "karasawa", 3), ("karasawa", "koga", 3), ("karasawa", "utsunomiya", 4),
    ("koga", "oda", 4), ("utsunomiya", "oda", 6), ("utsunomiya", "mito", 7), ("utsunomiya", "ota", 8),
    ("utsunomiya", "shirakawa", 8), ("oda", "mito", 5), ("oda", "sakura", 6), ("mito", "ota", 3),
    ("ota", "shirakawa", 9), ("ota", "iwaki", 8), ("sakura", "kururi", 7), ("kururi", "tateyama", 5),
    ("shirakawa", "kurokawa", 6), ("shirakawa", "nihonmatsu", 7), ("shirakawa", "iwaki", 7),
    ("kurokawa", "nihonmatsu", 6), ("kurokawa", "yonezawa", 6), ("nihonmatsu", "odaka", 6),
    ("nihonmatsu", "yonezawa", 6), ("nihonmatsu", "sendai", 11), ("iwaki", "odaka", 7), ("odaka", "sendai", 9),
    ("yonezawa", "yamagata", 5), ("yamagata", "sendai", 6), ("yamagata", "shinjo", 7), ("sendai", "myo", 5),
    ("oura", "shinjo", 6), ("shinjo", "myo", 8), ("shinjo", "yokote", 9), ("myo", "teraike", 4),
    ("teraike", "mizusawa", 6), ("yokote", "mizusawa", 7), ("yokote", "kakunodate", 5), ("mizusawa", "morioka", 7),
    ("mizusawa", "tono", 5), ("minato", "kakunodate", 6), ("minato", "hiyama", 7), ("kakunodate", "odate", 11),
    ("kakunodate", "morioka", 7), ("hiyama", "odate", 6), ("odate", "morioka", 11), ("odate", "sannohe", 9),
    ("odate", "hirosaki", 5), ("morioka", "tono", 7), ("morioka", "sannohe", 9), ("tono", "miyako", 7),
    ("sannohe", "hachinohe", 4), ("sannohe", "aburakawa", 10), ("hirosaki", "aburakawa", 4),
    ("aburakawa", "tosaminato", 4), ("matsumae", "katsuyama", 6), ("hakodate", "katsuyama", 7),
    ("nakatsu", "yamaguchi", 10, True), ("funai", "uwajima", 13, True), ("yuzuki", "hiroshima", 9, True),
    ("yuzuki", "iwakuni", 9, True), ("yuzuki", "mihara", 9, True), ("amagiri", "okayama", 9, True),
    ("takamatsu", "okayama", 6, True), ("sumoto", "sakai", 8, True), ("sumoto", "himeji", 8, True),
    ("sumoto", "saika", 4, True), ("hirado", "hakata", 11), ("hinoe", "kumamoto", 7, True),
    ("hinoe", "izumi", 10, True), ("sado", "kasugayama", 16, True), ("sado", "shibata", 13, True),
    ("aburakawa", "hakodate", 15, True), ("tosaminato", "matsumae", 8, True), ("toba", "yoshida", 9, True),
    ("sunpu", "kokokuji", 6, True), ("odawara", "hachioji", 6), ("miyazu", "tottori", 10),
    ("miyako", "hachinohe", 14), ("nobeoka", "funai", 9), ("kofu", "suwa", 7), ("izumi", "kumamoto", 12, True),
    ("kagoshima", "hitoyoshi", 9), ("tateyama", "tamanawa", 7, True), ("hirado", "hinoe", 14),
    ("shimoda", "odawara", 9), ("aki", "shozui", 12), ("hinoe", "yanagawa", 8, True), ("nanao", "uozu", 7, True),
]


def load_map(map_id):
    """取出地圖範圍內的城池與道路。"""
    regions = set(MAPS[map_id]["regions"])
    keys = ("name", "region", "x", "y", "income", "defense", "recruit", "terrain", "trait")
    cities = {row[0]: dict(zip(keys, row[1:])) for row in CITIES if row[2] in regions}
    for city in cities.values():
        city["trait"] = city["trait"] or "none"
    roads = [(r[0], r[1], r[2], len(r) > 3) for r in ROADS if r[0] in cities and r[1] in cities]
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
def routes(map_id):
    """整張地圖的 shortest_paths()。同一張地圖只算一次，結果由所有對局共用，請勿修改。"""
    world = load_map(map_id)
    neighbors = {c: {} for c in world["cities"]}
    for a, b, length, _ in world["roads"]:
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
