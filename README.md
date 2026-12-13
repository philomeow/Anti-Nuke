# Discord Anti-Nuke & Moderation Bot
一個以 discord.py 與 python-dotenv 撰寫的 Discord 機器人，提供伺服器防炸群監控、可疑新機器人加入提醒、疑似洗版或詐騙訊息偵測，以及透過 /antinuke 斜線指令進行各伺服器獨立設定與資料儲存。
# 功能概述
 * 防炸群監控：監控審核日誌中的頻道建立/刪除、身分組建立/刪除、踢出、封鎖與建立 Webhook 行為，並在達標時執行處置與通知。
 * 緊急鎖群與解除：當大量刪除頻道或身分組觸發時，可將文字頻道的 @everyone 發言權限關閉，並透過 /antinuke unlock 手動解除。
 * 新機器人加入提醒：在機器人加入伺服器時檢查帳號建立時間並發送通知。
 * 洗版與關鍵字偵測：追蹤訊息內容與跨頻道發送頻率，偵測到符合條件時刪除訊息並處理，同時發送紀錄。
 * 伺服器獨立設定：各伺服器設定透過 storage.py 儲存於本機的 data/guilds.json。
環境需求與安裝
# 安裝相依套件：
**pip install -r requirements.txt**

# requirements.txt 內容：
discord.py>=2.7.1
python-dotenv>=1.2.4

# 設定方式
 * 建立 .env 檔案並填入你的機器人 Token：
**DISCORD_TOKEN=你的機器人Token**

 * 在 Discord Developer Portal 啟用所需的 Privileged Intents（包含 SERVER MEMBERS INTENT 與 MESSAGE CONTENT INTENT），並為機器人授予伺服器管理、審核日誌、頻道管理、訊息管理與成員踢除/封鎖等相應權限。
# 執行方式
**python app.py**

常用指令
需具備「管理伺服器」權限方可使用 /antinuke 群組指令：
 * /antinuke log_channel：設定通知頻道
 * /antinuke whitelist_add / /antinuke whitelist_remove：管理白名單成員
 * /antinuke whitelist_role_add：新增白名單身分組
 * /antinuke threshold：設定特定行為的次數與時間窗門檻
 * /antinuke keyword_add / /antinuke keyword_remove：管理偵測關鍵字
 * /antinuke new_bot_grace_days：設定新機器人帳號建立天數判斷標準
 * /antinuke show：檢視目前伺服器的設定
 * /antinuke reset：重設目前伺服器的設定
 * /antinuke unlock：解除文字頻道的鎖群狀態
# 注意事項
 * 請勿將包含真實 DISCORD_TOKEN 的 .env 檔案或敏感設定資料提交至公開儲存庫。
 * 執行前請確認 DEFAULT_CONFIG 中的各項門檻、洗版參數與關鍵字清單已依你的伺服器需求設定完成。
