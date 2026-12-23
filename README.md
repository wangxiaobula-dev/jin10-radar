# 金十快訊雷達（GitHub Pages 版）

金融市場策略雷達・躺平學習出品。四個分頁：快訊／產業／高手／未來事件。快訊為三家免費公開來源（金十、鉅亨網、新浪財經）交叉比對，
只留重要消息，結論先行，規則式利多／利空／中性標記，單一來源標「待佐證」。

- `index.html` — 頁面本體，讀同目錄 `data.json`，每 5 分鐘自動重讀。
- `fetch.py` — 純 Python 標準函式庫抓取腳本，產出 `data.json`；單一來源失敗不影響其他來源。
- `.github/workflows/update.yml` — GitHub Actions 每 15 分鐘跑一次 `fetch.py`，`data.json` 有變才 commit。
- `data.json` — 最新快訊資料（由排程自動更新，勿手改）。
- `events.json` — 未來事件（由 `fetch.py` 產生，勿手改）。
- `views.json` — 產業看法與高手訊號，**人工整理、非即時**：直接編輯此檔的
  `industry[]`／`experts[]`（欄位：id、date、title、summary、stance、source_name、
  source_url、evidence_level、price_confirmation、tags；高手另加 who、why 與
  indicator），更新 `updated_at` 與結論句後推送即可，頁面會自動讀取。
  高手分兩區：`indicator: "positive"` = 正向指標（跟著學、當參考），
  `indicator: "reverse"` = 反向指標（登記驗證、對照價格；目前僅巴逆逆，
  之後找到再補），未標記者預設正向。頁面先顯示正向區、再反向區，
  立場篩選同時作用兩區。
  排序規則：高手／產業卡片的 `date` = 該對象最新訊息／更新日期，頁面依 `date`
  新到舊排序，誰更新誰往前排（同日保持陣列順序，更新者放陣列前面）；
  未來事件維持近到遠，不受此規則影響。
  歷史訊息：每張高手／產業卡片有 `history` 陣列（每筆 date、title、summary、
  stance、source_url，新到舊）。卡片預設只顯示最新一筆，點「過去訊息（N）」
  下拉顯示其餘舊訊息，再點收合；只有一筆時不顯示按鈕。更新某人時：
  新訊息加到 `history` 最前面，同時把卡片的 date／title／summary／stance
  同步成最新一筆，舊訊息自然留在下拉裡，不會越積越長。
  驗證統計：每位高手有 `stats`（signals 總訊號、verified 已驗證、hit 命中、
  pending 待驗證），`history` 每筆有 `outcome`（hit／miss／pending）與
  `outcome_note` 依據。判定規則：訊號登記後以價格反應判定——偏多後上漲、
  偏空／防守後下跌或避開下跌 = 命中，反之未命中；判定須寫日期與依據，
  未滿觀察期或無價格結果證據一律 pending，不編造命中。命中率只在
  verified > 0 時顯示百分比並附樣本數（命中 X/Y），verified = 0 顯示
  「尚無已驗證訊號」，不顯示 0% 誤導。

## 上線步驟（一次性，約 5 分鐘）

1. 在 GitHub 新建一個 **public** repository（例如 `jin10-radar`），不要勾選自動建立 README。
2. 把這個資料夾的全部內容（含 `.github/` 隱藏資料夾）上傳到 repo 根目錄：
   - 網頁上傳：repo 頁面 → Add file → Upload files，拖入全部檔案後 Commit。
     注意 `.github/workflows/update.yml` 要保留路徑；網頁拖放若遺失隱藏資料夾，改用 git 指令上傳。
   - 或用 git：
     ```bash
     cd jin10-radar-site
     git init && git add -A && git commit -m "金十快訊雷達"
     git branch -M main
     git remote add origin https://github.com/<你的帳號>/jin10-radar.git
     git push -u origin main
     ```
3. 開啟 Pages：repo → Settings → Pages → Source 選 **Deploy from a branch**，
   Branch 選 `main`、資料夾選 `/ (root)`，按 Save。
4. 確認 Actions 權限：repo → Settings → Actions → General →
   Workflow permissions 選 **Read and write permissions**，按 Save。
   （workflow 已宣告 `contents: write`，這一步是 repo 層級開關。）
5. 手動跑第一次：repo → Actions →「Update flash news data」→ Run workflow。
   跑完後 `data.json` 會被更新 commit。
6. 等 1–2 分鐘，開啟 `https://<你的帳號>.github.io/jin10-radar/` 就是公開頁面，
   之後每 15 分鐘自動更新，完全不用點核准。

## 注意事項

- GitHub 排程 cron 可能延遲數分鐘，屬正常現象；repo 60 天無活動時排程會被自動停用，
  到 Actions 頁面按一下重新啟用即可（每 15 分鐘的自動 commit 本身就算活動）。
- 資料為免費公開層：金十 PLUS 付費快訊看不到，可能漏掉 PLUS 獨家消息。
- 利多／利空為關鍵字規則式標記，不是深度解讀；本頁非投資建議。
- 本機測試：`python3 fetch.py` 後用任何靜態伺服器開啟，例如 `python3 -m http.server`。
