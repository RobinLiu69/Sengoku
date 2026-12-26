# 主辦者手冊

需要 Python 3.9 以上，不需安裝任何套件。玩家不需要這份文件，也不需要主程式。

## 舉辦一場天下大戰

1. 產生玩家包並發給玩家（內含 `README.md`、範例檔、範例輸入）：

   ```bash
   python sengoku.py kit
   ```

2. 把玩家交回的 `.py` 檔放進 `players/`，逐一檢查。會列出開局編成與警告，並在中部練習地圖與陪練打四場，幾秒內完成：

   ```bash
   python sengoku.py check players/某玩家.py
   ```

3. 所有人同場開戰。玩家不足 24 國時由陪練補滿，日本全圖最多容納 48 國：

   ```bash
   python sengoku.py war --rounds 5
   ```

4. 開啟 `output/war/index.html` 看總排名與每場回放。把 `report_玩家檔名_場次.md`（戰報）和 `war_場次.html`（回放）交還玩家，他們就能檢討，再交新版本。

居城由種子抽籤分配，籤只看檔案裡的 `NAME` 與 `AUTHOR`，和檔名、交件順序無關。所以用同一個種子重打時，改檔名或交新版本都不會換居城；改了 `NAME`、`AUTHOR`，或換了參賽的人，就可能會換。

每次執行 `war` 會覆蓋上一次的結果，想保留請先把 `output/war` 整個資料夾複製走。

### 常用選項

| 選項 | 說明 |
|---|---|
| `--rounds 5` | 打幾場。每場重新分配居城，單場運氣成分不小，正式排名建議 5 場以上 |
| `--nations 40` | 總國數，不足由陪練補滿；`--nations 0` 表示不加陪練 |
| `--bots elite` | 陪練強度：`normal` 一般（預設）、`elite` 精銳、`mixed` 各半。玩家覺得陪練太弱時用；`check` 也能加 |
| `--map west` | 地圖：`japan` 日本全圖、`west` 西國、`east` 東國、`chubu` 中部。人少時用小地圖比較快接觸 |
| `--seed 7` | 亂數種子，相同種子與名單可完全重現。預設隨機產生，正式比賽不要自訂 |
| `--days 500` | 縮短天數上限，未統一時依城數排名（一年 120 天） |

一場 24 國的日本全圖大戰通常打 400～1000 天，每場約 20～30 秒（一場用一個核心，多場會同時進行）；6 國的中部地圖每場約 2 秒。實際取決於玩家程式的運算量。

回放檔是單一 `.html`，離線也能開：中部地圖約 0.2 MB，日本全圖約 2 MB。

## 積分

每場積分 = 排在自己後面的國家數，統一天下者再加總國數的一半。同分比平均名次。

## 關於玩家程式的安全性

玩家程式在獨立行程中執行，由外到內有四層防護：

1. **原始碼檢查**：只能用列出的模組與內建函式，不能存取通往系統的屬性。
2. **作業系統的鎖**：載入策略檔之後，核心就不再允許這個行程開檔、連網、產生行程或碰別的行程，記憶體上限 512 MB。就算第 1 層被繞過，也出不去。
3. **不信任回報**：回傳內容的大小、型別、深度與數值都由主程式檢查；運算時間由主程式直接向作業系統查，玩家程式無法謊報。
4. **遊戲規則**：部隊數、會戰小隊數、每日指令與遣使次數都有上限，不能靠海量的小部隊或訊息拖垮別人的程式。

第 2 層依作業系統而定，不是 `kernel` 時 `war` 會提醒：

| 作業系統 | 等級 | 說明 |
|---|---|---|
| Linux（x86_64、arm64） | `kernel` | 核心把關，建議用來辦正式比賽或公開徵件 |
| macOS | `limits` | 不能開檔、記憶體有上限（視系統版本），但沒有核心把關 |
| Windows | `none` | 只有第 1、3、4 層，**只執行你信任的人交來的檔案**，也沒有記憶體上限；可以改在 WSL 內執行 |

- **正式比賽不要自訂 `--seed`**。規則與亂數都是公開的，知道種子就能預知天候與每次擲骰；預設會隨機產生並印在最後，事後仍可重現。
- **每人只收一份策略**。同一個人交好幾份，可以互相結盟、送錢，程式分辨不出來。
- 沒有任何沙箱能保證百分之百安全。公開徵件時，請再加一層虛擬機或容器，並用沒有權限的帳號執行。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `sengoku.py` | 主程式入口 |
| `sengoku_engine/catalog.py` | **戰鬥相關數值**：兵種、武器、鎧甲、配件、陣形、天候、地形、基本規則 |
| `sengoku_engine/realm.py` | **國家相關數值**：四季、氣候、收成、道路、城格、特產、建築、文明樹、家風、大將、船、稅率、盟約、調略 |
| `sengoku_engine/worldmap.py`、`coastline.py` | 城池、道路、特產與居城分配；回放用的海岸線 |
| `sengoku_engine/match.py` | 每日流程、滅國與統一、給回放的紀錄 |
| `sengoku_engine/orders.py` | 玩家的每一種指令 |
| `sengoku_engine/campaign.py` | 行軍、海路、遭遇、會戰的安排、攻城 |
| `sengoku_engine/domestic.py` | 收入、補給、寒暑、民忠、建築、研究、外交、調略 |
| `sengoku_engine/climate.py` | 日曆、天候、氣溫、收成 |
| `sengoku_engine/sight.py` | 視野，以及送給玩家的 `state` |
| `sengoku_engine/battle.py` | 會戰結算與預設戰術 |
| `sengoku_engine/model.py` | 小隊、部隊、國家與編成驗證 |
| `sengoku_engine/sandbox.py`、`worker.py`、`lockdown.py` | 執行玩家程式：主程式端、玩家行程端、作業系統的鎖 |
| `sengoku_engine/war.py` | 多國大戰、陪練補滿、輪換居城與總排名 |
| `sengoku_engine/report.py` | 給玩家的戰報與自動診斷 |
| `sengoku_engine/replay.py`、`replay_template.html` | 回放與結果頁 |
| `sengoku_engine/lanes.py` | 回放裡海路繞著海岸走的畫法，由 `tools/draw_lanes.py` 產生；改了城池座標或道路後重新執行一次 |
| `sengoku_engine/describe.py`、`docs.py` | 把數值寫成中文說明；產生 README 數值表與範例輸入 |
| `README.md`、`examples/` | 給玩家的全部內容 |
| `bots/`、`bots/elite/` | 8 個一般陪練與 8 個精銳陪練（不發給玩家），由 `tools/make_bots.py` 產生 |
| `tools/bot_core.py`、`make_bots.py` | 陪練的共同核心，以及各流派的性格與裝備 |
| `tools/balance.py` | 各種編成的平衡測試 |
| `tests/` | `test_rules.py` 檢查規則，`test_system.py` 檢查整場比賽、回放、沙箱與文件 |

海岸線取自 Natural Earth（公眾領域）並簡化。城池位置依真實座標換算，收入、城防、道路與特產是遊戲設定。

## 擴充道具

在 `catalog.py` 對應的表格加一筆即可，例如一種要先研究鍛冶才能用的新武器：

```python
"sasumata": {"name": "刺股", "class": "polearm", "cost": 5, "attack": 8, "pierce": 0.1, "weight": 0,
             "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"shock": 2},
             "needs": ["tech:smithing"]},
```

`effects` 可用的鍵列在同檔案的 `EFFECTS`。`needs` 是取得條件，任一項成立即可：`tech:`、`trait:`、`castle:`、`region:`、`doctrine:`、`port`，用 `+` 相連表示要同時成立；省略則人人可用。

技術、建築、家風、船等在 `realm.py`，做法相同：技術的 `needs` 是前置技術，`effects` 可用的鍵列在 `BONUSES`；建築的在 `BUILDING_EFFECTS`。回放的文明樹與圖鑑會自動跟著更新。

改完依序執行：

```bash
python sengoku.py docs
```

```bash
python tools/balance.py 4000 40
```

```bash
python -m unittest discover tests
```

第一個指令更新 README 與範例輸入，第二個列出各種編成在同等花費下的勝率（新道具要先加進該檔的 `EARLY` 或 `LATE`），第三個確認規則書與程式一致。之後重新產生玩家包發給玩家。

要增加**全新種類的效果**，在 `EFFECTS` 登記名稱與說明文字，再到 `battle.py` 的 `base_rate()`（傷害類）、`campaign.py`（行軍、攻城類）或 `domestic.py`（補給、內政類）使用它。`base_rate()` 的結果會依 `per_man()` 組出的 key 快取，新效果若取決於 key 以外的條件（例如當下人數），要乘在 `per_man()` 裡，或把該條件加進 key。

## 擴充地圖

在 `worldmap.py` 的 `CITIES` 加一座城，並在 `ROADS` 加上至少兩條通往它的道路，種類見 `realm.py` 的 `ROUTES`（連到海路的城自動成為港口）。`MAPS` 以「地方」組合出不同大小的地圖。每國至少要有 3 座城的空間，所以城數決定了國家數上限。

## 調整陪練

不要直接改 `bots/`，請改 `tools/make_bots.py` 的 `STYLES`（性格、家風、研究順序、裝備）、`ELITE`（精銳陪練共同的改動）或 `tools/bot_core.py`（共同的判斷），再重新產生：

```bash
python tools/make_bots.py
```
