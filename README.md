# BlindZhuyin 盲打注音容錯輸入助手

專為**無注音標示（無刻）外接鍵盤**（特別適合 60% / 65% 磁軸與機械鍵盤）打造的 Windows 全系統盲打容錯輸入工具。
免安裝、常駐系統匣，支援 LINE、Chrome、Word、VS Code、Discord 等所有桌面軟體。

---

## 快速下載（免裝 Python）

1. 前往本專案的 **[Releases 頁面](../../releases/latest)**，下載 **`BlindZhuyin-v1.0.0-Windows.zip`**。
2. 解壓縮後，雙擊 **`BlindZhuyin.exe`** 即可直接啟動（右下角系統匣會出現小圓點圖示）。
3. 若 Windows 出現 SmartScreen 藍框提示「Windows 已保護您的電腦」：因為這是免費開源的個人小工具、未購買付費程式碼簽章憑證，點選 **「其他資訊」→「仍要執行」** 即可（完整原始碼皆公開在本倉庫供檢視）。

> **建議設定**：在右鍵選單 →「設定與習慣分析...」中可勾選 **開機自動啟動**，重開機也會自動常駐。

---

## 核心特色

- **大千鍵位物理距離容錯引擎（純離線、低延遲）**
  - 內建 OpenVanilla 小麥注音詞庫（MIT 授權，16 萬+ 詞條與台灣常用口語語助詞：喔／哦／欸／啊／啦／嘛／耶／吧／捏／齁／蛤⋯⋯）。
  - 依照真實 ANSI / 60% 鍵盤交錯座標計算物理距離，自動修正按偏的鄰近鍵（例如把「插件」`t8 ru04` 誤打成 `t8 ru94` 仍能正確辨識）。
  - 支援亂序輸入、胖手指多按鄰近鍵，以及漏按一聲空白鍵的自動切分恢復。
- **100% 離線本機自學 AI**
  - 自動記錄個人按鍵偏移、左右手系統性漂移、常用詞彙與語助詞習慣，並結合 12 萬筆台灣常用詞雙字統計（bigrams）進行本機排序與優化。
  - **所有學習資料僅存於你的電腦本機**（`%APPDATA%\BlindZhuyin\user_profile.db`），預設**完全不上傳任何雲端**。
- **與 Windows 原生「中／英」完美同步**
  - 切到 **「中」**：右下角圖示與右側 `‹` 小箭頭亮**綠燈**，盲打注音自動接手。
  - 切到 **「英」**：燈號轉**灰**、100% 放行按鍵，直接順暢打英文，不與系統衝突。
- **外接鍵盤熱插拔自動啟用／暫停（<10 ms）**
  - 透過原生 Windows RawInput + CfgMgr32 即時偵測外接鍵盤（不開子程序、極低資源佔用），正確排除滑鼠附帶的 HID 介面與筆電內建 PS/2 鍵盤。
  - 插上外接鍵盤自動啟用、拔除自動暫停；內建 `AULA WIN 60 HE` 等常見鍵盤設定檔，支援磁軸防連點（Rapid Trigger debounce）。
- **專為無方向鍵 60% 鍵盤設計的選字體驗**
  - 沒有上下左右鍵也能輕鬆選字：`Tab` / `Shift+Tab`、`[` / `]` / `=`、`Alt+1~5` 直選，或直接滑鼠點擊圓角浮動候選列。
- **不擋畫面的右側可收合小箭頭 `‹`**
  - 預設收合貼在螢幕右緣，點開即可查看即時學習進度、常誤按鍵位、左右手偏移與本機 AI 狀態，也可上下拖曳位置。
- **選配外部 AI 語意校正**
  - 預設使用完全免費離線的「本機 AI」，也可於設定視窗自行切換為 **Gemini API**、**本機 Ollama** 或 **OpenAI 相容 API**。

---

## 操作快捷鍵

| 按鍵 | 功能 |
| :--- | :--- |
| Windows `中／英` 切換 | 同步自動啟用／暫停盲打注音（預設啟用） |
| `Ctrl + Alt + Z` | 全域手動啟用／暫停 |
| `Space` | 結束當前音節（一聲）；若無拼字中音節則送出目前候選詞 |
| `3` / `4` / `6` / `7` | 結束當前音節（三／四／二／輕聲） |
| `Enter` | 送出目前選取候選詞，並即時學習習慣 |
| `Shift + Enter` | 直接送出原始英文按鍵 |
| `Tab` / `Shift + Tab` | 進入選字模式並前後切換候選詞 |
| `[` / `]` / `=` | 無方向鍵 60% 專用候選詞切換 |
| `↑` / `↓` / `←` / `→` | 切換候選詞（有方向鍵時可用） |
| `1` ~ `5`（選字模式中） | 立即送出第 1 ~ 5 個候選詞 |
| `Alt + 1` ~ `Alt + 5` | 組字中直接送出第 1 ~ 5 個候選詞 |
| `Alt + A` | 觸發 AI 語意優化校正 |
| `Backspace` | 刪除上一個按鍵（並於重打時自動學習鄰近誤按習慣） |
| `Esc` | 清空當前組字 |
| `Shift + 標點` 或 `Ctrl + ,/.` | 先送出目前詞彙，再補上全形中文標點 |

---

## 隱私與資料說明

- 預設為 **100% 離線運作**，不會記錄或上傳你的輸入內容。
- 個人設定與學習資料保存於：`%APPDATA%\BlindZhuyin\`（`config.json`、`user_profile.db`、`keyboard_profiles.json`），刪除該資料夾即可完全重置。
- 若你自行填入第三方 API Key（如 Gemini / OpenAI 相容端點），Key 僅保存在你本機的 `config.json` 中，請勿上傳或分享自己的設定檔。

---

## 從原始碼執行與打包

需要 **Windows 10/11** 與 **Python 3.11+**：

```powershell
# 安裝依賴
pip install -r requirements.txt

# 啟動（含終端機訊息）
python run.py

# 無主控台背景啟動
pythonw run.pyw

# 啟動並直接開啟設定視窗
python run.py --settings

# 自我檢查與效能測試
python run.py --self-check

# 執行單元測試
python -m unittest discover -s tests -v
```

### 打包成獨立 `.exe`

```powershell
pip install pyinstaller
python -m PyInstaller --clean --noconfirm BlindZhuyin.spec
```

輸出檔案位於 `dist\BlindZhuyin.exe`。

### 重新下載與編譯詞庫

```powershell
python scripts/build_dict.py --force
```

---

## 授權與致謝

- 本專案程式碼以 **MIT License** 開源（詳見 [LICENSE](LICENSE)）。
- 內建注音詞庫與語料來自 [OpenVanilla McBopomofo（小麥注音）](https://github.com/openvanilla/McBopomofo)（MIT License，授權全文見 [data/LICENSE-McBopomofo.txt](data/LICENSE-McBopomofo.txt)）。
