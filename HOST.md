# 主辦者手冊

需要 Python 3.9 以上，不需安裝任何套件。玩家不需要這份文件，也不需要主程式。

## 舉辦一場聯賽

1. 產生玩家包並發給玩家（內含 `README.md`、範例檔、範例輸入）：

   ```bash
   python sengoku.py kit
   ```

2. 把玩家交回的 `.py` 檔放進 `players/`，逐一檢查。會列出編成、警告，並與四個陪練各試打一場：

   ```bash
   python sengoku.py check players/某玩家.py
   ```

3. 進行循環賽。每組對手每輪交換東西軍各打一場，勝 3 分、和 1 分，同分比分差。加上 `--bots` 可讓陪練一起參賽：

   ```bash
   python sengoku.py league --rounds 3
   ```

4. 開啟 `output/league/index.html` 看排名與每場回放。`log_玩家.txt` 是該玩家的錯誤與 `print` 紀錄，可交還本人檢討。每次執行 `league` 會覆蓋上一次的結果。

只打一場（`--seed` 相同時結果完全相同）：

```bash
python sengoku.py fight players/甲.py players/乙.py --seed 7
```

## 關於玩家程式的安全性

玩家程式在獨立行程中執行，並限制可用的模組與內建函式、每次呼叫的時間與記憶體（Windows 沒有記憶體限制）。這能防止作弊、無窮迴圈與意外，**但不是能抵擋惡意程式的安全沙箱**。只執行你信任的人交來的檔案；若要公開徵件，請在虛擬機或容器內執行。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `sengoku.py` | 主程式入口 |
| `sengoku_engine/catalog.py` | **所有道具、陣形、天候與規則數值** |
| `sengoku_engine/worldmap.py` | 地圖與城池特產 |
| `sengoku_engine/match.py` | 每日流程、指令、視野、行軍、攻城、勝負 |
| `sengoku_engine/battle.py` | 會戰結算與預設戰術 |
| `sengoku_engine/model.py` | 小隊、部隊與編成驗證 |
| `sengoku_engine/sandbox.py`、`worker.py` | 執行玩家程式 |
| `sengoku_engine/league.py`、`replay.py` | 循環賽與回放 |
| `sengoku_engine/docs.py` | 由道具目錄產生 README 數值表 |
| `README.md`、`examples/` | 給玩家的全部內容 |
| `bots/` | 陪練 AI（不發給玩家） |
| `tools/balance.py` | 平衡測試 |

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
python tools/balance.py 3000 60
```

```bash
python -m unittest discover tests
```

第一個指令更新 README 與範例輸入，第二個列出各種編成在同等花費下的勝率（新道具要先加進該檔的 `ARCHETYPES`），第三個確認規則書與程式一致。之後重新產生玩家包發給玩家。

要增加**全新種類的效果**，在 `EFFECTS` 登記名稱與說明文字，再到 `battle.py` 的 `expected()`（傷害類）或 `match.py`（行軍、攻城、補給類）使用它。
