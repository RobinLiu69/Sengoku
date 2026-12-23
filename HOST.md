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

4. 開啟 `output/war/index.html` 看總排名與每場回放。把 `report_玩家檔名_場次.md`（戰報）和 `war_場次.html`（回放）交還玩家，他們就能依 README 的「教學」和 AI 檢討，再交新版本。

每次執行 `war` 會覆蓋上一次的結果，想保留請先把 `output/war` 整個資料夾複製走。

### 常用選項

| 選項 | 說明 |
|---|---|
| `--rounds 5` | 打幾場。每場重新分配居城，單場運氣成分不小，正式排名建議 5 場以上 |
| `--nations 40` | 總國數，不足由陪練補滿；`--nations 0` 表示不加陪練 |
| `--map west` | 地圖：`japan` 日本全圖、`west` 西國、`east` 東國、`chubu` 中部。人少時用小地圖比較快接觸 |
| `--seed 7` | 亂數種子，相同種子與名單可完全重現 |
| `--days 500` | 縮短天數上限，未統一時依城數排名 |

執行時間參考：4 核心電腦上，24 國 3 場約 25 秒，48 國 2 場約 30 秒，實際取決於玩家程式的運算量。

## 積分

每場積分 = 排在自己後面的國家數，統一天下者再加總國數的一半。同分比平均名次。

## 關於玩家程式的安全性

玩家程式在獨立行程中執行，並限制可用的模組與內建函式、每次呼叫的時間、整場累計運算時間與記憶體（Windows 沒有記憶體限制）。這能防止作弊、無窮迴圈與意外，**但不是能抵擋惡意程式的安全沙箱**。只執行你信任的人交來的檔案；若要公開徵件，請在虛擬機或容器內執行。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `sengoku.py` | 主程式入口 |
| `sengoku_engine/catalog.py` | **所有道具、陣形、天候與規則數值** |
| `sengoku_engine/worldmap.py`、`coastline.py` | 城池、道路、特產與居城分配；回放用的海岸線 |
| `sengoku_engine/match.py` | 每日流程、指令、視野、行軍、遭遇、攻城、滅國與統一 |
| `sengoku_engine/battle.py` | 會戰結算與預設戰術 |
| `sengoku_engine/model.py` | 小隊、部隊、國家與編成驗證 |
| `sengoku_engine/sandbox.py`、`worker.py` | 執行玩家程式 |
| `sengoku_engine/war.py` | 多國大戰、陪練補滿、輪換居城與總排名 |
| `sengoku_engine/report.py` | 給玩家的戰報與自動診斷 |
| `sengoku_engine/replay.py`、`replay_template.html` | 回放與結果頁 |
| `sengoku_engine/docs.py` | 由道具目錄產生 README 數值表 |
| `README.md`、`examples/` | 給玩家的全部內容 |
| `bots/` | 陪練 AI（不發給玩家） |
| `tools/balance.py` | 平衡測試 |

海岸線取自 Natural Earth（公眾領域）並簡化。城池位置依真實座標換算，收入、城防、道路與特產是遊戲設定。

## 擴充道具

在 `catalog.py` 對應的表格加一筆即可，例如新武器：

```python
"kusarigama": {"name": "鎖鎌", "class": "blade", "cost": 5, "attack": 8, "pierce": 0.0, "weight": 0,
               "rear_power": 0, "vs_rear": 0, "reload": 1, "siege": 0, "effects": {"shock": 2}},
```

`effects` 可用的鍵列在同檔案的 `EFFECTS`。接著依序執行：

```bash
python sengoku.py docs
```

```bash
python tools/balance.py 4000 40
```

```bash
python -m unittest discover tests
```

第一個指令更新 README 與範例輸入，第二個列出各種編成在同等花費下的勝率（新道具要先加進該檔的 `ARCHETYPES`），第三個確認規則書與程式一致。之後重新產生玩家包發給玩家。

要增加**全新種類的效果**，在 `EFFECTS` 登記名稱與說明文字，再到 `battle.py` 的 `base_rate()`（傷害類）或 `match.py`（行軍、攻城、補給類）使用它。`base_rate()` 的結果會依 `per_man()` 組出的 key 快取，新效果若取決於 key 以外的條件（例如當下人數），要乘在 `per_man()` 裡，或把該條件加進 key。

## 擴充地圖

在 `worldmap.py` 的 `CITIES` 加一座城，並在 `ROADS` 加上至少兩條通往它的道路。`MAPS` 以「地方」組合出不同大小的地圖。每國至少要有 3 座城的空間，所以城數決定了國家數上限。
