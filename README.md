# RGA Assistant

Ticket Tool連携のチケットリマインダーと講義スケジュール通知を行うDiscord Botです。
設定したDiscordカテゴリ内のチャンネルが作成されると、その作成日時を起点に
リマインダーを登録し、設定した時間が経過した後にチケットチャンネルや運営用
チャンネルへ1回送信します。講義予定はスラッシュコマンドから登録でき、開始前に
案内チャンネルへリマインダーを送信します。予定はPostgreSQLに保存され、Bot再起動後も
引き継がれます。また、サーバー内の活動量と告知へのリアクションを集計する
`/activity` コマンドと、運営向けのWebダッシュボード（`web/`）を提供します。

## セットアップ

1. Python 3.10以降をインストールします。
2. PostgreSQL 12以降を用意し、Bot用のデータベースとユーザーを作成します。
3. 仮想環境を作成・有効化し、`pip install -r requirements.txt` を実行します。
4. `.env.example` を `.env` に、`setting.example` を `.setting` にコピーして値を設定します
   （次節参照）。`.env` には Bot のトークンとPostgreSQLの接続文字列を記載します。
5. 監視対象カテゴリでBotに**チャンネルを見る**・**メッセージを送信**・
   **リンクを埋め込む**権限を付与します。運営用チャンネルへ送信する場合も同様に
   権限を付与します。講義案内を投稿するチャンネルにも同じ権限が必要です。
6. Botを招待する際は `bot` と `applications.commands` の両方のスコープを指定します
   （スラッシュコマンドの登録に必要です）。
7. [Discord Developer Portal](https://discord.com/developers/applications)で対象アプリを開き、
   **Bot** > **Privileged Gateway Intents** > **Message Content Intent**と
   **Server Members Intent**を有効にします。
8. リポジトリ直下で `python main.py` を実行します。

テーブルは起動時に自動作成されます。事前に手動でスキーマを流す必要はありません。

Message Content Intent・Server Members Intentを有効にせずに起動すると、
Discordが接続を拒否します。
有効化後も同じエラーが出る場合は、Botトークンが対象アプリのものか確認してから
Botを再起動してください。

## 環境変数

設定は2つのKEY=VALUE形式のファイルに分けて記載します。**トークンや接続文字列など
秘密情報は `.env` に、それ以外の設定は `.setting` に**書きます。どちらも `.gitignore`
対象のためリポジトリにはコミットしません。テンプレートは `.env.example` と
`.setting.example` です。`RGA_REMINDER_CANCEL_TRIGGER=image` のような既定値と同値の
行は、読みやすさのためテンプレートに入れていません。

- `.env`: `DISCORD_TOKEN` / `RGA_DATABASE_URL` / `RGA_TEST_DATABASE_URL` /
  `RGA_JEV_API_KEY` / `RGA_TODO_BASE_URL` / `RGA_TODO_LIST_TOKEN` /
  `RGA_TODO_WEBHOOK_SECRET` / `RGA_GITHUB_WEBHOOK_SECRET` / `RGA_GEMINI_API_KEY` /
  `RGA_ANALYTICS_DATABASE_URL`
- `.setting`: 上記以外のすべて

どちらかのファイルが無くても起動できます（無い設定は省略値のみで動作し、必須項目
が不足していれば起動時にエラーで終了します）。同名の変数を両方のファイルに書かない
でください。

※ 優先順: OSの環境変数 > `.setting` > `.env`

| 変数 | 必須 | 既定値 | 説明 |
|---|---|---|---|
| `DISCORD_TOKEN` | ○ | — | Botのトークン。 |
| `RGA_TICKET_CATEGORY_IDS` | ○ | — | 監視するDiscordカテゴリID（カンマ区切り）。 |
| `RGA_EXCLUDED_CHANNEL_IDS` | | 空 | 監視対象から除外するチャンネルID（カンマ区切り）。 |
| `RGA_REMINDER_CANCEL_TRIGGER` | | `image` | 未送信リマインダーのキャンセル条件。`image` / `keyword` から選択します（「キャンセル」節参照）。 |
| `RGA_REMINDER_TRIGGER_TEXT` | △ | — | `RGA_REMINDER_CANCEL_TRIGGER` が `keyword` のときのみ必須。未送信リマインダーをキャンセルするメッセージ本文。カンマ区切りで複数指定できます。 |
| `RGA_REMINDER_VALUE` | | `14` | リマインダーまでの時間。 |
| `RGA_REMINDER_UNIT` | | `days` | `seconds`/`minutes`/`hours`/`days`/`weeks`。 |
| `RGA_REMINDER_TARGET` | | `ticket` | 送信先。`ticket`/`operations`/`both`。 |
| `RGA_APPLICATION_STATUS_MODE` | | `simple` | 申請状況の判定方式。`simple`（Bot自前の判定・外部API不要）/ `jev`（Jev APIで多段階判定）から選択します（「申請状況の判定」節参照）。 |
| `RGA_OPERATIONS_CHANNEL_ID` | △ | 空 | 運営用チャンネルID。`operations`/`both`では必須。申請画像の即時通知・失敗通知先も兼ねます（即時通知は `RGA_APPLICATION_NOTIFY_CHANNELS` でカテゴリ別に上書きできます）。 |
| `RGA_APPLICATION_NOTIFY_CHANNELS` | | 空 | 申請画像の即時通知をカテゴリ別のチャンネルへ振り分ける設定。`カテゴリID:転送先チャンネルID` をカンマ区切りで指定します（例: `111:222,333:444`）。未指定のカテゴリは `RGA_OPERATIONS_CHANNEL_ID` へ通知します。 |
| `RGA_OPERATIONS_MENTION_ROLE_ID` | | 空 | 運営向け通知でメンションするロールID。 |
| `RGA_OPERATIONS_MENTION_USER_ID` | | 空 | 運営向け通知でメンションするユーザーID。`RGA_OPERATIONS_MENTION_ROLE_ID` とは併用できません。 |
| `RGA_RETRY_BASE_SECONDS` | | `60` | 送信失敗時の再試行間隔の基準（秒）。 |
| `RGA_RETRY_MAX_SECONDS` | | `21600` | 再試行間隔の上限（秒、既定6時間）。 |
| `RGA_RETRY_MAX_ATTEMPTS` | | `6` | この回数失敗すると`error`状態になります。 |
| `RGA_RETENTION_DAYS` | | `90` | 終了済みデータの保持日数。`python -m tools.purge` が使用します。 |
| `RGA_DATABASE_URL` | ○ | — | PostgreSQLの接続文字列（例: `postgresql://rga:password@localhost:5432/rga_assistant`）。 |
| `RGA_LECTURE_ROLE_IDS` | | 空 | 講義コマンドを実行できるロールID（カンマ区切り）。空の場合は管理者のみ。 |
| `RGA_LECTURE_REMINDER_MINUTES` | | `15` | 講義開始の何分前にリマインダーを送るか。 |
| `RGA_LECTURE_ANNOUNCE_CHANNEL_ID` | | 空 | 講義案内の既定投稿先チャンネル。`/lecture create` で個別指定も可能。 |
| `RGA_JEV_API_KEY` | △ | 空 | Jev APIキー。`RGA_APPLICATION_STATUS_MODE=jev` のとき必須。シークレットなので `.env` に記載します。 |
| `RGA_JEV_MODEL` | | `typesafe/jev-1.14` | Jev APIに渡すモデルID。 |
| `RGA_JEV_CONFIDENCE_THRESHOLD` | | `0.7` | この確信度未満のJev判定は「要人確認」として表示します。 |
| `RGA_JEV_HISTORY_LIMIT` | | `50` | Jevに渡すチャンネル履歴の最大件数。 |
| `RGA_JEV_EVALUATION_COOLDOWN_SECONDS` | | `600` | 同じチケットのJev再評価までの最短間隔（秒、クレジット節約用）。 |
| `RGA_TODO_BASE_URL` | △ | 空 | トドTODOのAPIのBase URL。`RGA_TODO_LIST_TOKEN` と**両方**設定すると連携が有効になります。秘密情報を含むため `.env` に記載します。 |
| `RGA_TODO_LIST_TOKEN` | △ | 空 | トドTODOのリストトークン（認可に使用）。ソース・ログ・チャットに出力しないこと。 |
| `RGA_TODO_WEBHOOK_SECRET` | △ | 空 | トドTODO Webhook の署名検証用共有シークレット。未設定の場合は署名検証を行わずに受信します（`RGA_TODO_WEBHOOK_PORT` のみで有効化可能）。 |
| `RGA_WEBHOOK_PORT` | △ | 空 | Webhookを受信するローカルポート（TodoTodo・GitHub共用、例: `8080`）。設定するとWebhook受信が有効になります。旧名 `RGA_TODO_WEBHOOK_PORT` も引き続き利用できます（両方あれば `RGA_WEBHOOK_PORT` を優先）。 |
| `RGA_TODO_WEBHOOK_PORT` | △ | 空 | 旧設定名。`RGA_WEBHOOK_PORT` と同じ意味です。 |
| `RGA_TODO_ROLE_IDS` | | 空 | `/todo decide` を実行できるロールID（カンマ区切り）。空の場合は管理者のみ。設定している場合はロール保持者の過半数（繰り上げ）の同意でTODOが決着します。 |
| `RGA_TODO_EXCLUDED_USER_IDS` | | 空 | `/todo decide` を実行できないユーザーID（カンマ区切り）。しきい値の分母からも除外されます。 |
| `RGA_TODO_DECIDE_CHANNELS` | | 空 | `/todo decide` を実行できる決着用チャンネルの設定。`カテゴリID:チャンネルID` をカンマ区切りで指定します（例: `111:222,333:444`）。未設定の場合 `/todo decide` はどこでも実行できません。 |
| `RGA_TODO_REMIND_CHANNEL_ID` | | 空 | トドTODOの期限リマインドを送るチャンネルID。未設定の場合リマインドは送られません。 |
| `RGA_TODO_REMIND_TIME` | | `19:00` | トドTODOの期限リマインドを毎日送る時刻（JST・`HH:MM`）。 |
| `RGA_GEMINI_API_KEY` | △ | 空 | Gemini APIキー。未設定の場合 `/meeting-log` は同期されません（「議事録作成」節参照）。シークレットなので `.env` に記載します。 |
| `RGA_GEMINI_MODEL` | | `gemini-2.5-flash` | Gemini APIに渡すモデル名。 |
| `RGA_MEETING_LOG_ROLE_IDS` | | 空 | `/meeting-log` を実行できるロールID（カンマ区切り）。空の場合は管理者のみ（コマンドは非管理者に非表示）。 |
| `RGA_MEETING_LOG_WINDOW_HOURS` | | `72` | 議事録の対象期間（時間）。正の整数で設定します。 |
| `RGA_MEETING_LOG_AUTO_SOURCE` | | 空 | 議事録を定期作成する収集元チャンネルID（カンマ区切りで複数指定可）。空の場合は定期作成しません。 |
| `RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID` | △ | 空 | 定期作成した議事録の投稿先チャンネルID（単一）。収集元を設定しているのに未設定の場合、定期実行はエラーとしてログを残し投稿しません。 |
| `RGA_MEETING_LOG_AUTO_CRON` | | `0 19 */3 * *` | 定期作成のスケジュール（5フィールドcron、JST）。`分 時 日 月 曜日` の順で指定します。既定は3日ごとの19:00です。起動前の予定時刻は遡って実行せず、起動後の次の予定時刻に実行します。 |
| `RGA_ANALYTICS_DATABASE_URL` | △ | 空 | 活動分析用データベース（Bot本体のPostgreSQLとは**別の**DB。Neonなど）の接続文字列。設定する場合は `RGA_ACTIVITY_GUILD_ID` も必須です。未設定の場合、活動分析機能と `/activity` は無効になります。シークレットなので `.env` に記載します。 |
| `RGA_ACTIVITY_GUILD_ID` | △ | 空 | 活動分析の対象ギルドID（単一）。`RGA_ANALYTICS_DATABASE_URL` を設定する場合に必須です。`/activity` はこのサーバー内でのみ実行できます。 |
| `RGA_ANNOUNCE_CHANNEL_ID` | | 空 | 告知（お知らせ）を投稿するチャンネルID。告知の記録とリアクション分析の対象になります。未設定の場合は告知の記録と `/activity announcements` が無効になります。 |
| `RGA_ACTIVITY_ROLE_IDS` | | 空 | `/activity` を実行できるロールID（カンマ区切り）。空の場合は管理者のみ。 |
| `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` | | 空 | 活動量の集計対象外にするチャンネルID（カンマ区切り）。スレッドは親チャンネルの指定にも従います。告知チャンネル本体の告知記録・リアクションには適用しません。 |
| `RGA_GITHUB_NOTIFY_CHANNEL_ID` | △ | 空 | GitHubのpush通知を送るDiscordチャンネルID。設定するとGitHub Webhookの受信と通知が有効になります（`RGA_WEBHOOK_PORT` も必要）。 |
| `RGA_GITHUB_WEBHOOK_SECRET` | △ | 空 | GitHub Webhookの署名検証用シークレット（`X-Hub-Signature-256`）。秘密情報なので `.env` に記載します。未設定の場合は署名検証を行わずに受信します。 |
| `RGA_GITHUB_REPOS` | | 空 | 通知対象のリポジトリ（`owner/repo` をカンマ区切り、例: `RhythmGamesAcademy/RGA_Assistant,other/repo`）。大文字・小文字は区別しません。空の場合はWebhookを受信したすべてのリポジトリを通知します。 |

旧設定 `RGA_TICKET_CATEGORY_ID`（単一カテゴリ）と `RGA_REMINDER_DAYS` も
引き続き利用できます。

Web ダッシュボード（`web/`）は Vercel の環境変数で設定します。一覧は
「活動分析・告知反応分析」節の「Vercelへのデプロイ」を参照してください。

### `.setting` のホットリロード

起動中のBotは `.setting` を約5秒間隔で確認し、変更があって内容が妥当であれば、
サービスを再起動せずに新しい設定へ切り替えます。対象は `.setting` だけで、`.env` と
OSの環境変数は起動時に一度だけ読み込みます。これらを変更した場合は再起動してください。
新しい設定の検証に失敗した場合は、以前の設定のまま動作を続け、ログへエラーを記録します。
ファイルを修正すると、次の確認で再試行されます。

接続や起動時の機能構成に使う次の設定はホットリロードの対象外です。変更すると再起動が
必要である旨の警告だけをログへ記録し、動作中の値は以前のまま維持します。

- `DISCORD_TOKEN`
- `RGA_DATABASE_URL`
- `RGA_ANALYTICS_DATABASE_URL`
- `RGA_ACTIVITY_GUILD_ID`
- `RGA_TODO_BASE_URL`
- `RGA_TODO_LIST_TOKEN`
- `RGA_WEBHOOK_PORT`（旧 `RGA_TODO_WEBHOOK_PORT` を含む）
- `RGA_GEMINI_API_KEY`

起動時に無効だった機能の設定も、動作中の再読み込みだけでは有効になりません。
TodoTodo連携、議事録作成、活動分析、GitHub Webhook通知のいずれかが起動時に無効だった場合、
その機能の設定を `.setting` で変更しても以前の値を維持し、再起動が必要である旨をログへ
記録します。これらを有効にする場合は `.setting` を編集してBotを再起動してください。

ホットリロードで変更できる例は、監視カテゴリや通知先チャンネル、ロールID、
リマインダーの日数と送信先、キャンセル条件、再試行設定、講義の通知設定、
有効になっている機能の定期実行スケジュールやモデル名などです。ただし、
リマインダーの日数と送信先は、設定変更後に登録されるチケットから新しい値が使われます。
既に登録済みの予定は変更されません。起動時に有効だったTodoTodo連携・議事録作成・活動分析の
各設定は、接続情報を除いて `.setting` の変更を再読み込みします。`.env` に置いたシークレット
（Webhookの署名シークレットを含む）は再読み込みしないため、変更には再起動が必要です。
`.setting` に書いた署名シークレットは、起動時に有効な機能のものであれば再読み込みで反映します。
GitHub通知が有効な場合は通知チャンネル・
対象リポジトリを変更でき、通知チャンネルを空にすると以降のpush通知は送信せずに成功として
受け取ります。

適用結果はログに `Reloaded .setting: changed=...` として出力され、再起動が必要な変更が
ある場合は `Some .setting changes require a service restart: ...` が出力されます。
ログには設定値そのものは出ません。ホットリロード機能自体を反映する最初の1回は、
Botの再起動が必要です。

## 動作

### リマインダーの登録

設定したカテゴリ内のテキストチャンネルについて、作成日時を起点にリマインダーを
自動登録します。登録のきっかけは次の3つです。

- Bot起動時の監視対象チャンネルスキャン
- 監視カテゴリ内でのチャンネル作成
- チャンネルが監視カテゴリへ移動したとき

定期再スキャンは行いません（`60秒ごとの再照合`は実装していません）。Bot停止中に
作成されたチャンネルは、次回起動時のスキャンで登録されます。

予定日時はチャンネル作成日時＋設定時間（既定14日）です。日時はUTCで保存し、
表示時に日本時間（JST）へ変換します。同じチャンネルを再確認しても既存の予定は
リセットされません。

### 送信先

`RGA_REMINDER_TARGET` で切り替えます。

- `ticket`（既定）：チケットチャンネルへ、申請者向けの文面で送信します。
- `operations`：運営用チャンネルへ、チケットへのリンクを含む運営向けの文面で送信します。
- `both`：両方へ、それぞれ別の文面で送信します。片方だけ成功しても送信済みの
  分は再送されません。

監視対象チケットに申請画像（MIME `image/*` の添付）が投稿されると、リマインダーの
状態に関係なく、`RGA_OPERATIONS_CHANNEL_ID` へチケットリンクと画像を即時通知します。
同じチケットでは最初の1件だけ通知します。運営用チャンネルが未設定または送信に失敗
した場合は、次の画像投稿で再試行されます。

送信先の設定は**予定の登録時点**で確定します。`RGA_REMINDER_TARGET` を変更すると、
以後に登録されるチケットから新しい設定が適用されます。

### キャンセル

`RGA_REMINDER_CANCEL_TRIGGER` でキャンセル条件を選びます（併用はできません）。

- `image`（既定）：監視カテゴリ内のチケットチャンネルに、**画像ファイルを添付した投稿**
  があると、そのチャンネルの未送信リマインダーをキャンセルします。
  （PNG/JPEG/GIF/WebPなど、添付ファイルのMIMEタイプが `image/*` のもの）
- `keyword`：`RGA_REMINDER_TRIGGER_TEXT` に列挙したキーワードのいずれかと完全に一致する
  メッセージが投稿されると、そのチャンネルの未送信リマインダーをキャンセルします
  （従来の動作）。このとき `RGA_REMINDER_TRIGGER_TEXT` は必須です。キーワードは
  カンマ区切りで複数指定でき、それぞれ**完全一致**で判定します。大文字・小文字は
  区別し、部分一致ではキャンセルしません（例: `終了, End`）。

共通の注意点:

- BotやWebhookが投稿したメッセージはキャンセル判定の対象外です。申請者本人の
  投稿のみが対象です。
- 画像URLを貼り付けた際に生成される埋め込みプレビューは、添付ファイルではないため
  対象外です。
- 設定値はモード変更後の判定から適用されます。既に登録済みの予定も、以後の判定では
  新しい設定が使われます。

再オープンは扱いません。閉じたチケットで再度やり取りしたい場合は、新しい
チケットを開いてもらう運用とします。

チャンネルが削除された場合は、その未送信リマインダーをキャンセルします。

### リマインダーの送信と再試行

予定の確認は5秒間隔で行うため、予定時刻から最大約5秒後に送信されます。

送信に失敗した場合は指数バックオフで再試行します。間隔は
`RGA_RETRY_BASE_SECONDS × 2^(失敗回数-1)` を `RGA_RETRY_MAX_SECONDS` で頭打ちに
した値です。`RGA_RETRY_MAX_ATTEMPTS` 回失敗すると `error` 状態で停止し、
ログに記録します。`RGA_OPERATIONS_CHANNEL_ID` が設定されていれば、運営用
チャンネルへも失敗を通知します。

権限不足（`Forbidden`）や送信先の不在など、再試行しても成功しないと判断できる
失敗は、バックオフせず即座に `error` 状態にします。チャンネルが取得できず
`NotFound` の場合は、チケットが閉じたとみなしてキャンセルします。

### 申請状況の判定

運営向けリマインダーの field には「申請の確認」を表示します。判定方式は
`RGA_APPLICATION_STATUS_MODE` で選択できます（併用はしません）。

- `simple`（既定）: 外部APIを使わず、Bot自前の添付画像検知
  （`RGA_REMINDER_CANCEL_TRIGGER=image` と同一基準、MIME `image/*`）で
  true / false を記録します。確実・無料です。
- `jev`: チャンネル履歴を JSON 化して Jev（TypeSafe AI の判断モデル）に渡し、
  「未申請 / 申請中 / 審査中 / 判断不能」の多段階状況と確率・確信度を取得します。
  `RGA_JEV_EVALUATION_COOLDOWN_SECONDS` 秒経過するまでは同じチケットを
  再評価しません。API key 未設定・通信失敗・Jev障害時は簡易判定に
  フォールバックします。確信度が `RGA_JEV_CONFIDENCE_THRESHOLD` 未満の結果は
  「要人確認」として表示します。

判定結果は DB（`ticket_application_status`）に記録され、リマインダーの
キャンセル済み・送信済みチケットも継続して判定し、再起動後も保持されます。

留意事項: Jevは画像を state に渡せないため、添付は MIME タイプ等のメタデータ
のみ送信します。申請者個人情報を含む会話を外部APIへ送るため、運用方針を確認
してから `jev` を有効化してください（既定は `simple`）。日本語精度は未検証のため
Jev Playground（https://thejevai.com/playground）で実チケット文面を検証してから
使用してください。Jevは早期アクセス（クレジット制・入力のみ課金）のため、
可用性と費用も確認してください。

## 送信失敗からの復旧

`error` 状態の送信は、Discordから次のコマンドで確認・再試行できます
（管理者または `RGA_LECTURE_ROLE_IDS` のロール保持者）。

- `/rga failures`：失敗状態の送信を一覧表示します。
- `/rga retry`：失敗状態の送信を再試行対象に戻します。`channel_id` を指定すると
  そのチャンネルだけを対象にします。

サーバー外（リポジトリ直下のCLI）から操作する場合は次のコマンドを使います。

```sh
python -m tools.retry            # すべての失敗を再試行対象に戻す
python -m tools.retry 1234567890 # 指定チャンネルのみ
python -m tools.retry --list     # 失敗状態を一覧表示
```

旧SQLiteデータの取り込みは `python -m tools.migrate_sqlite` で行います（「データベース」
の節を参照）。

## 講義スケジュール

`/lecture` コマンドで講義予定を登録し、開始前にリマインダーを送信します。
コマンドは起動時にグローバル同期されるため、反映まで数分かかることがあります。

### コマンド

| コマンド | 用途 | 実行権限 |
|---|---|---|
| `/lecture create` | 講義予定を登録し、案内チャンネルへ自動投稿します。 | `RGA_LECTURE_ROLE_IDS` のロール保持者または管理者 |
| `/lecture edit` | 講義予定を変更し、投稿済みメッセージを編集して変更通知を投稿します。 | 同上 |
| `/lecture cancel` | 講義予定を中止し、投稿済みメッセージを中止表示に更新して通知します。 | 同上 |
| `/lecture list` | 講義予定の一覧を表示します。 | 全利用者 |
| `/rga help` | Botの機能とコマンドの説明を表示します。 | 全利用者 |
| `/rga failures` | 送信に失敗したチケットリマインダーを一覧表示します。 | `RGA_LECTURE_ROLE_IDS` のロール保持者または管理者 |
| `/rga retry` | 失敗した送信を再試行対象に戻します。 | 同上 |
| `/todo decide` | チケットのTODOを決着させます（承認／却下を選択）。決着するチケットをパラメータで指定し、`RGA_TODO_DECIDE_CHANNELS` で設定したカテゴリ別の決着用チャンネルからのみ実行できます。 | `RGA_TODO_ROLE_IDS` のロール保持者または管理者 |
| `/todo link` | TodoユーザーとDiscordユーザーを紐付けます。`todo_user` にTodoユーザーの名前またはIDを指定し、`discord_user` を省略した場合は実行者を紐付けます。 | `RGA_TODO_ROLE_IDS` のロール保持者または管理者 |
| `/todo unlink` | TodoユーザーとDiscordユーザーの紐付けを解除します。 | `RGA_TODO_ROLE_IDS` のロール保持者または管理者 |
| `/todo mention` | TODO関連の通知（期限リマインド・新規TODO通知・更新通知）に運営メンションを付けるかを切り替えます。既定はオフです。 | `RGA_TODO_ROLE_IDS` のロール保持者または管理者 |

`RGA_LECTURE_ROLE_IDS` が空の場合、`create` / `edit` / `cancel` は管理者のみ
実行できます。

### 登録項目

講義名、開始日時（日本時間、`YYYY/MM/DD HH:MM`）、講師名、説明（任意）、
投稿先チャンネル（未指定なら `RGA_LECTURE_ANNOUNCE_CHANNEL_ID`）です。

登録時は案内メッセージを投稿先へ送信し、`/lecture list` で確認できる10文字の
講義IDを返します。

### リマインダー

開始の `RGA_LECTURE_REMINDER_MINUTES` 分前（既定15分前）に、登録した投稿先
チャンネルへリマインダーを送信します。送信状態はPostgreSQLに保存され、Bot再起動後も
復元されます。予定の確認は30秒間隔で行うため、送信は最大約30秒遅れます。

- 講義の開始時刻を過ぎた未送信リマインダーは送信せず、期限切れとして記録します。
- 送信に失敗した場合は1分間隔で開始時刻まで再試行します。権限不足やチャンネル
  不在など再試行しても成功しない失敗は期限切れにし、ログへ記録します。
- 変更時は投稿済みの案内メッセージ（送信済みリマインダーを含む）を編集し、
  変更通知を投稿先へ送信します。中止時は中止表示に更新し、中止通知を投稿します。

## トドTODO連携

運営が構築した共有TODOアプリ「トドTODO」と連携します。有効にするには `.env` に
`RGA_TODO_BASE_URL` と `RGA_TODO_LIST_TOKEN` を**両方**設定します（片方だけの設定は
起動時エラーになります）。Botはリスト内に `RGA Assistant` という名前で参加し、
TODO操作の履歴にはBotが操作者として記録されます。

- **TODO自動登録**: 監視カテゴリのチケットに申請画像（MIME `image/*` の添付ファイル）
  が投稿されると、チケットごとに初回のみTODOを自動登録します。タイトルはチャンネル名、
  説明にはチケットURLを記載します。登録は60秒間隔のループで再試行され、
  `RGA_RETRY_MAX_ATTEMPTS` 回失敗すると `error` で停止し、運営用チャンネルへ
  失敗を通知します。
- **API障害時の再試行**: APIが5xxを返した場合や通信エラーの場合は、
  指数バックオフで最大3回再試行します。
- **決着コマンド**: `RGA_TODO_DECIDE_CHANNELS`（`カテゴリID:チャンネルID` の
  カンマ区切り）で設定したカテゴリ別の決着用チャンネルから
  `/todo decide <チケットチャンネル> <承認/却下>` を実行します。
  チケット内からは実行できません。同時進行している別の申請と混同しないよう、
  決着対象のチケットはパラメータで指定し、応答・メモにも対象チケットを表示します。
  TODOを `status=done` に更新し、承認・却下の別、判断人数（判断した人数の合計）、
  実行者をメモに追記します。
  判断人数は判断した**人数**の合計です（同じ人が何回実行しても判断人数は変わりません）。
  - `RGA_TODO_ROLE_IDS` を設定している場合、ロール保持者数（`RGA_TODO_EXCLUDED_USER_IDS`
    を除く）の過半数（繰り上げ）に達した判断でTODOを `status=done` にします。
    承認と却下は別々に集計し、どちらか一方がしきい値に達した時点で決着します
    （賛反が割れている間は決着しません）。しきい値未達の間はTODOは `todo` のままです。
  - `RGA_TODO_ROLE_IDS` が空（管理者のみ運用）の場合は、最初の判断で即座に
    TODOを `status=done` にします。
  - `RGA_TODO_EXCLUDED_USER_IDS` に指定したユーザーは `/todo decide` を実行できず、
    しきい値の分母にも数えられません。
  - すでに同じ判断を記録した人が再実行すると「もう判定しました」と表示され、
    TODOの更新・メモ追記は行われません。
  - 前回と異なる判断（承認↔却下）を選ぶと「判断を変更しました」と表示され、
    新しい判断として上書きされ、変更内容がメモに追記されます。
    決着済みのTODOへの判断はメモ追記のみ行われます。
- `doing`（判断中）はBotが操作しません。モデレータがトドTODO側で手動運用します。
- **担当者の紐付け**: トドTODOの管理画面でメンバーごとにDiscordユーザーIDを設定するか、
  `/todo link <Todoユーザー> [Discordユーザー]` で紐付けます。解除は管理画面でIDを空にするか、
  `/todo unlink <Todoユーザー>` を実行します（紐付けはTodo側の `users.discord_user_id` に保存されます）。
- **担当者へのメンション**: トドTODOでTODOの担当者が割り当てられると、新たに追加された
  担当者のうちDiscordユーザーIDが紐付いている人へ、`RGA_TODO_REMIND_CHANNEL_ID` の
  チャンネル投稿内でメンションします（DMではありません）。`todo.updated` Webhook の
  差分（`addedAssigneeIds`）を使うため、以前から担当している人には再通知しません。
  TODO作成時に担当者が設定されている場合は、作成者自身も含め、紐付いた担当者全員を
  メンションします。更新時は操作者自身のDiscordアカウントとDiscord未紐付けの担当者は
  除外します。このメンションは `/todo mention` の運営メンション設定とは
  独立して動作します。
- **期限リマインド**: `RGA_TODO_REMIND_CHANNEL_ID` を設定すると、毎日
  `RGA_TODO_REMIND_TIME`（JST・既定19:00）に、期限の1日前の未決着TODOと
  期限切れの未決着TODOをまとめて1件通知します。通知は `@silent` 相当
  （通知音なし）で、`RGA_OPERATIONS_MENTION_ROLE_ID` / `RGA_OPERATIONS_MENTION_USER_ID`
  のメンション設定に従います。対象はトドTODO側の `deadline` が設定された
  未決着TODOです。各TODOには期限・担当者・状態を表示します（担当者が未設定の
  場合は「なし」、リストに居ない担当者IDは「不明なメンバー」と表示します）。
  決着（done）したTODOは対象外になります。
  メンションの有無は `/todo mention`（オン／オフ）で切り替えられます
  （既定はオフ。設定は PostgreSQL に保存され、再起動でも維持されます）。
- **新規TODOの通知・更新通知**: トドTODO側で `todo.created` Webhook を受信したとき、
  同じチャンネルに新規TODOを通知します（`@silent` 相当）。`todo.updated` Webhook を
  受信したときは、変更内容（担当者・タイトル・状態・優先度・期限）を更新通知として投稿します。
  受信には `RGA_WEBHOOK_PORT` と `RGA_TODO_WEBHOOK_SECRET` の設定が必要です
  （`POST /webhook/todotodo`、`X-Todo-Signature-256` で署名検証）。
  検知済みのTODOは PostgreSQL に記録されるため、再配達でも重複通知しません。
  Bot自身（`RGA Assistant`）による更新は通知・メンションの対象外です。

トドTODOのAPIトークンは秘密情報のため `.env` で管理し、ソース・ログ・チャットには
出力しません。Botはリスト削除・メンバー削除・TODO削除など、危険なエンドポイントを
呼び出しません。

## GitHubプッシュ通知

GitHubリポジトリへコミットがpushされたときに、DiscordチャンネルへEmbedで通知します。
GitHubのWebhook（`push` イベント）を `POST /webhook/github` で受信する方式です。

### 設定

1. `.setting` に通知先チャンネルと受信ポートを設定します（`.env` に書いても構いません）。

   ```sh
   RGA_GITHUB_NOTIFY_CHANNEL_ID=<通知先チャンネルID>
   RGA_WEBHOOK_PORT=8080   # 旧名 RGA_TODO_WEBHOOK_PORT も利用可
   ```

2. 通知対象を絞る場合は `.setting` の `RGA_GITHUB_REPOS` に `owner/repo` をカンマ区切りで
   指定します。空なら受信した全リポジトリを通知します。
3. `.env` に `RGA_GITHUB_WEBHOOK_SECRET` を設定します（推奨）。GitHubのWebhook設定画面の
   Secretと同じ値を指定してください。
4. GitHubの各リポジトリで **Settings > Webhooks > Add webhook** を開き、次を設定します。
   - Payload URL: `https://<Cloudflareトンネルのホスト>/webhook/github`
   - Content type: `application/json`
   - Secret: `RGA_GITHUB_WEBHOOK_SECRET` と同じ値
   - Which events would you like to trigger this webhook?: **Just the push event**
5. Botを再起動し、GitHubのWebhook設定画面で配信が成功（200）になることを確認します。

トンネルURLは `rga-tunnel` の再起動ごとに変わります。URLが変わった場合は各リポジトリの
Payload URLも更新してください（TodoTodoの `/webhook/todotodo` と同じホストを使います）。

### 動作

- `push` イベントのみ通知します。Webhook登録時の `ping` には `200 pong` を返し、通知しません。
  それ以外のイベントは `200` で無視します。
- 通知対象は `RGA_GITHUB_REPOS` に一致するリポジトリ（空ならすべて）の全ブランチ・タグです。
- Embedにはリポジトリ名、ブランチ、実行者、コミット一覧（最大8件、残りは「…他N件」）、
  GitHubへのリンク（compare URL）を表示します。ブランチ削除・新規ブランチ・force pushも
  区別して表示します。メンションは無効（`allowed_mentions=none`）で、通知音なしの
  サイレント投稿（`@silent` 相当）です。
- 署名検証は `X-Hub-Signature-256`（HMAC-SHA256）で行います。未設定の場合は署名検証を行わず
  受信するため、公開トンネルを使う場合は必ず設定してください。
- 同じ `X-GitHub-Delivery` の再配信はメモリ上で重複排除します（プロセス再起動でクリア）。
- Discordへの送信に失敗した場合は `500` を返し、GitHubからの再配信で再試行されます。
  送信に成功した配信は `200` を返します。
- 設定不備（通知先未設定・受信ポート未設定・リポジトリ指定の形式誤り）は起動時エラーになります。

## 議事録作成

`.env` に `RGA_GEMINI_API_KEY` を設定すると `/meeting-log` スラッシュコマンドが有効に
なります。実行したチャンネルの過去 `RGA_MEETING_LOG_WINDOW_HOURS` 時間
（既定72時間）の会話（bot投稿・空メッセージは除外）を
Gemini API に渡し、雑談・冗談・ネタ投稿などの「おふざけ」を除外した
真面目な話題（決定・進行・作業・予定・依頼）だけを抽出した議事録を生成し、
実行したチャンネルにEmbed 1通で投稿します。

- 対象は原則「過去 `RGA_MEETING_LOG_WINDOW_HOURS` 時間」（既定72時間）ですが、前回議事録が設定時間以内に存在する場合は
  その議事録がカバーした時点以降の差分のみを収集します。これにより連続実行でも
  同じ話題が二重に載りません。新しい話題が前回と似ている場合はGeminiの判定で
  前回議事録へのジャンプリンクをEmbedの末尾に付けます。
- 会話量が多い場合はメッセージ単位でチャンクに分割し、チャンクごとの抽出と
  最終的な統合の2段階でGeminiを呼び出します。どこかで失敗したら全体を破棄し、
  投稿も記録も行いません。真面目な話題が0件の場合も投稿・記録をしません
  （次回実行で同じ窓をもう一度カバーできます）。
- 出力は話題ごとの要約 + 決定事項・やること（全体で約500文字目標）です。
- 同じチャンネルでの同時実行は直列化されます（2実行目は完了を待ちます）。
- 権限は運営のみです。`RGA_MEETING_LOG_ROLE_IDS` が空の場合は管理者だけに
  コマンドが見えて、ロールIDを設定するとロール保持者にも見えて実行時に
  権限チェックが行われます。
- `RGA_MEETING_LOG_AUTO_SOURCE` に収集元チャンネルを設定すると、
  `RGA_MEETING_LOG_AUTO_CRON`（5フィールドcron、JST。既定
  `0 19 */3 * *`＝3日ごとの19:00）の予定時刻に定期作成し、
  `RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID` へ投稿します。前回議事録の
  投稿時刻からの経過時間ではなく、cronの予定時刻を基準にします。
  起動前に過ぎた予定時刻は遡らず、起動後の次の予定時刻に実行します。
  投稿先が未設定のまま定期実行時刻になると、エラーとしてログを残し
  投稿しません（収集元への投稿にはフォールバックしません）。
  コマンド実行時は従来どおり実行チャンネルが収集元・投稿先となります。
  定期作成でも記録は収集元チャンネル基準で行われるため、次回は前回分の
  続きから収集されます。失敗した定期実行は1時間以上あけて再試行します。
- 投稿済み議事録は `meeting_logs` テーブルに記録されます。記録は
  `python -m tools.purge` の保持期間削除の対象外です。
- Gemini APIキーは `x-goog-api-key` ヘッダで送り、ログやエラーメッセージに
  出力しません。失敗時は例外クラス名またはHTTPステータスのみをログに残します。

## 活動分析・告知反応分析

サーバー内のメッセージ活動量と、告知チャンネルに投稿された告知へのリアクションを
集計します。Bot の `/activity` コマンド（結果は実行者だけに表示）と、運営向けの
Web ダッシュボード（`web/`）から確認できます。分析用データは Bot 本体の
PostgreSQL とは**別の** PostgreSQL（Neon など）に保存します。

有効になる条件:

- `.env` の `RGA_ANALYTICS_DATABASE_URL` と `.setting` の `RGA_ACTIVITY_GUILD_ID` を
  **両方**設定します（URL だけ設定してギルドIDがない場合は起動時エラーになります）。
- 両方が設定されている場合のみイベント記録が開始され、`/activity` コマンドが同期されます。

### データの保存範囲

メッセージ本文は保存しません。保存するのは次のメタデータだけです。

- **メッセージ**（`messages`）: メッセージID・ギルドID・チャンネルID・ユーザーID・投稿日時
- **ユーザー表示名**（`users`）: ユーザーID・表示名・更新日時（表示名の変更はメンバー更新イベントで追従）
- **告知**（`announcements`）: 告知チャンネル本体に投稿されたメッセージのメッセージID・
  チャンネルID・投稿者ID・投稿者名・投稿日時・**本文の抜粋**。抜粋は最初の空でない行の
  空白を詰めた先頭120文字（超える場合は末尾を `…` に置換）です。削除された告知は
  `deleted_at` を立てて一覧・集計から除外します。
- **リアクション**（`announcement_reactions`）: 告知メッセージへの人間のリアクション
  （メッセージID・ユーザーID・絵文字）。カスタム絵文字は `名前:ID` 形式で記録します。

集計対象のルール:

- 活動量として数えるのは、対象ギルド内の通常メッセージ（通常投稿・返信・スレッド開始
  メッセージ）のうち **Bot・Webhook 以外の人間**による投稿です。Bot・Webhook の投稿は
  活動量に含めません。
- 告知の記録対象は `RGA_ANNOUNCE_CHANNEL_ID` に設定したチャンネル**本体**の
  メッセージです。Bot・Webhook の投稿も告知としては記録します。アナウンスチャンネル
  配下のスレッドは告知ではなく通常の活動量として扱います。
- リアクションは告知チャンネル本体の告知に対する**人間（Bot 以外）**のものだけを
  記録します。Bot のリアクションは含めません。
- `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` に指定したチャンネルと、そのチャンネル配下の
  スレッドは**活動量**の記録・集計から除外します。除外は活動量のみに適用され、
  告知チャンネル本体の告知記録・リアクション・削除検知・起動時同期は除外指定でも
  継続します（告知チャンネルを除外リストに含めても告知は追跡されます）。
- 日付の区切りはすべて日本時間（JST）です。

### 集計の定義

- **常連**: 直近30日（JST の今日を含む30日間）に10日以上発言したユーザー。
- **平均間隔の目安**: `30 ÷ 発言日数`（小数第1位に四捨五入）。発言日数が0の場合は `-` と表示します。
- サマリーの「最多日」は対象期間内でメッセージ数が最も多い日（同数の場合は古い日）です。

### セットアップ（分析用DBと過去履歴の取り込み）

1. Neon などで Bot 本体とは**別の**分析用 PostgreSQL データベースを作成します。
   スキーマ（`messages` / `users` / `announcements` / `announcement_reactions` と
   インデックス）は Bot またはバックフィルの起動時に自動作成されます。
2. Bot の `.env` に `RGA_ANALYTICS_DATABASE_URL`（分析用DBの接続文字列）を設定します。
3. `.setting` に `RGA_ACTIVITY_GUILD_ID` を設定し、必要に応じて
   `RGA_ANNOUNCE_CHANNEL_ID`・`RGA_ACTIVITY_ROLE_IDS`・
   `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` を設定します（`.setting.example` に項目があります）。
4. Bot を再起動すると、以降のメッセージ・リアクションの記録と `/activity` が有効に
   なります。起動時には直近30日分（最大1000件）の告知とリアクションを同期します。
   分析用DBへの接続・初期化に失敗した場合でも Bot 本体は起動し、分析機能のみ無効に
   なります（ログには例外クラス名だけを記録し、接続文字列は出力しません）。
5. 過去の履歴を取り込む場合は、リポジトリ直下で次を実行します（Bot の起動中でも
   実行できます）。

```sh
python -m tools.backfill_activity
```

バックフィルは Bot と同じ Discord トークン（`DISCORD_TOKEN`）を使い、対象ギルド
（`RGA_ACTIVITY_GUILD_ID`）の閲覧可能なテキストチャンネルとフォーラムのスレッド
（アクティブ・アーカイブ済み）を古い順に走査します。活動量の除外対象チャンネルと
スレッドは活動量としてスキップします（除外指定された告知チャンネル本体の告知は
取り込みます）。閲覧権限がないチャンネルはログを残して継続します。既存行は上書き
しないため**何度実行しても安全（冪等）**です。完了時はメッセージ件数・告知件数・
スキップしたチャンネル数を表示します。無効な設定や接続・初期化の失敗、DB書き込み
失敗が1件でもあった場合は失敗サマリーを表示して終了コード1で終了します（失敗分は
再実行で取り込めます）。

※ バックフィルには Message Content Intent と Server Members Intent、および対象
チャンネルの履歴を読む権限が必要です。

### コマンド（`/activity`）

`/activity` は分析機能が有効な場合のみ登録されます。実行できるのは、管理者または
`RGA_ACTIVITY_ROLE_IDS` のロール保持者です（未設定の場合は管理者のみ）。結果はすべて
実行者だけに表示（ephemeral）され、対象ギルド（`RGA_ACTIVITY_GUILD_ID`）以外や DM
では実行できません。

| コマンド | 内容 | 引数 |
|---|---|---|
| `/activity summary` | 期間内のメッセージ数・発言者数・常連数・最多日を表示します。 | `days`（1〜365、既定30） |
| `/activity day` | 指定日（JST）のメッセージ数・発言者数と、その日の告知一覧を表示します。 | `date`（`YYYY-MM-DD`、必須） |
| `/activity regulars` | 常連の一覧（発言日数・発言数・平均間隔の目安）を表示します。 | `limit`（1〜25、既定10） |
| `/activity announcements` | 告知の一覧（投稿者・抜粋・リアクション数と内訳・リンク）を表示します。 | `limit`（1〜25、既定10） |

- `/activity announcements` は `RGA_ANNOUNCE_CHANNEL_ID` が未設定の場合エラーになります。
- `/activity day` は `RGA_ANNOUNCE_CHANNEL_ID` が未設定の場合、告知欄を空
  （「告知はありません。」）で表示します。
- `days` や `limit` が範囲外、`date` が不正な形式の場合は ephemeral のエラーを返します。

### Web ダッシュボード（`web/`）

`web/` は Hono + Vercel Functions + Neon（`@neondatabase/serverless`）で動作する
運営向けの閲覧専用ダッシュボードです。Discord OAuth2 でログインし、
`DISCORD_ALLOWED_ROLE_IDS` に含まれるロールを持つメンバーだけが閲覧できます。
分析用DBへの接続には、可能な限り**読み取り専用ロール**の接続文字列を使用してください
（Web 側は SELECT のみ実行します）。

ページ:

- `/` 概要（期間別サマリー・常連数・日別推移・チャットのヒートマップ・最新告知）
- `/announcements` 告知分析（最大100件、`sort=newest` / `sort=reactions`、`lang=ja|en` で投稿チャンネルによる言語絞り込み。`1518532515353333862` が日本語、`1551601251626651649` が英語）
- `/regulars` 常連一覧
- `/daily` 日別データ
- 期間は `days=7|30|90|all` で切り替えます（既定は `30`。`all` は全期間）。
- `GET /healthz` は認証なしで `ok` を返すヘルスチェックです。

認証・セキュリティ:

- OAuth2 のスコープは `identify guilds.members.read` です。Discord Developer Portal の
  対象アプリで、OAuth2 > Redirects に `https://<本番ドメイン>/auth/callback` を追加します
  （ローカル開発では `http://localhost:3000/auth/callback` も追加）。
- コールバック時に `DISCORD_GUILD_ID` のメンバーロールを取得し、
  `DISCORD_ALLOWED_ROLE_IDS` のいずれかを持つ場合のみログインします。持たない場合は
  403「運営ロールが必要です」を表示します。
- ログイン状態は署名付き HttpOnly Cookie（SameSite=Lax、有効期限7日）で保持します。
  `APP_ORIGIN` が `https://` で始まる場合は `Secure` 属性を付けます。OAuth の `state` は
  10分間有効です。`state` とセッションは署名対象に用途を含めて分離しており、相互に
  流用できません。セッションに保存するユーザーIDは Discord の数値ID（17〜20桁）のみ
  受理します。
- 認証が必要なページは未ログイン時に `/auth/login` へリダイレクトし、
  `Cache-Control: no-store` を返します。コールバックの成功・失敗時はいずれも state
  Cookie を削除します。`web/vercel.json` でセキュリティヘッダ
  （`X-Content-Type-Options`・`X-Frame-Options`・`Referrer-Policy`・CSP）を設定しています。

#### ローカル開発とテスト

`web/` には独自の `package.json` があります（Node.js が必要です）。

```sh
cd web
npm install
```

`api/dev.ts` は環境変数を `process.env` から読み込みます（`.env.local` は自動では
読み込みません）。`web/.env.example` を参考に、下表の環境変数をシェルで設定してから
起動してください（ポートは `PORT`、既定 `3000`）。

```sh
npm run dev
```

テストと型チェック:

```sh
cd web
npm test          # vitest run
npm run typecheck # tsc --noEmit
```

#### Vercelへのデプロイ

1. Vercel でプロジェクトを作成し、**Root Directory** を `web/` に設定します。
   `web/vercel.json` の rewrites により、すべてのパスが `/api/index`
   （`web/api/index.ts`）へ転送されます。
2. Vercel の Environment Variables に下表の7項目を設定します（`APP_ORIGIN` は
   `https://<本番ドメイン>` の形式で末尾スラッシュなし）。
3. Discord Developer Portal の対象アプリで、OAuth2 > Redirects に
   `https://<本番ドメイン>/auth/callback` を追加します。
4. デプロイ後、`https://<本番ドメイン>/healthz` が `ok` を返すことを確認し、
   `/auth/login` から運営ロールを持つアカウントでログインできるか確認します。

| 変数 | 必須 | 説明 |
|---|---|---|
| `RGA_ANALYTICS_DATABASE_URL` | ○ | 分析用DBの接続文字列。可能な限り**読み取り専用ロール**のものを使用します。 |
| `DISCORD_CLIENT_ID` | ○ | Discord OAuth2 アプリの Client ID。 |
| `DISCORD_CLIENT_SECRET` | ○ | Discord OAuth2 アプリの Client Secret。秘密情報として扱います。 |
| `DISCORD_GUILD_ID` | ○ | ロール確認の対象サーバーID（`RGA_ACTIVITY_GUILD_ID` と同じ対象サーバー）。 |
| `DISCORD_ALLOWED_ROLE_IDS` | ○ | ログインを許可する運営ロールID（カンマ区切り、1つ以上必要）。 |
| `SESSION_SECRET` | ○ | セッション・state Cookie の署名用シークレット（32文字以上のランダム文字列）。 |
| `APP_ORIGIN` | ○ | 公開オリジン（例: `https://<本番ドメイン>`、末尾スラッシュなしの `http(s)://` オリジン）。OAuth の `redirect_uri` と `Secure` Cookie の判定に使います。 |

## 通知先チャンネルの設定

運営用チャンネルへ送信する場合は、`RGA_OPERATIONS_CHANNEL_ID` にチャンネルIDを
設定し、`RGA_REMINDER_TARGET` を `operations` または `both` にします。
メンションする場合は `RGA_OPERATIONS_MENTION_ROLE_ID`（ロール）または
`RGA_OPERATIONS_MENTION_USER_ID`（ユーザー）のどちらかを設定します。両方は
設定できません。メンションは運営向け通知にのみ付与されます。

### 申請画像の即時通知のカテゴリ別振り分け

申請方法が複数ある場合、`RGA_APPLICATION_NOTIFY_CHANNELS` でカテゴリごとに
転送先チャンネルを変えられます。`カテゴリID:転送先チャンネルID` をカンマ区切りで
指定します（例: `111:222,333:444`）。

- チケットのカテゴリが指定されていれば、そのチャンネルへ即時通知します。
- 指定のないカテゴリは `RGA_OPERATIONS_CHANNEL_ID` へ通知します（既存動作）。
- 振り分けの対象は**申請画像の即時通知のみ**です。14日後の運営向けリマインダーと
  失敗通知は従来どおり `RGA_OPERATIONS_CHANNEL_ID` へ送られます。
- 同じカテゴリを2回書くことはできません（起動時エラーになります）。

## Ticket Toolとの連携設定

現状はTicket Toolの公式Webhook/APIを使わず、Discordの**チャンネル作成・更新
イベント**でチケット開設を検知する方式です（Ticket ToolのWebhook/APIはPro
プラン以上の機能のため）。

キャンセル条件は `RGA_REMINDER_CANCEL_TRIGGER` の設定に従います。`image`
（既定）では、申請完了の合図として申請者がチケットチャンネルへ画像を**ファイル添付**
してもらう運用になります（URLの貼り付けやBotの投稿は対象外です）。`keyword` では、
申請完了時に申請者へ送ってもらうメッセージ本文と `RGA_REMINDER_TRIGGER_TEXT` の
キーワードが**完全一致**するようにしてください。文面が複数ある場合はカンマ区切りで
すべて指定してください。文面を変更するとキャンセルが効かなくなる点に注意して
ください。

## systemdによる運用

`deploy/rga-assistant.service` を用意しています。パス・ユーザーは環境に合わせて
編集してください。

```sh
sudo cp deploy/rga-assistant.service /etc/systemd/system/rga-assistant.service
sudo systemctl daemon-reload
sudo systemctl enable --now rga-assistant
```

停止・再起動・状態確認:

```sh
sudo systemctl stop rga-assistant
sudo systemctl restart rga-assistant
sudo systemctl status rga-assistant
```

`Restart=always` を設定しているため、異常終了時は自動で再起動します。

## ログの確認

systemdで運用している場合:

```sh
journalctl -u rga-assistant -f          # 追従表示
journalctl -u rga-assistant --since today
```

`python main.py` で直接起動している場合は、標準出力・標準エラーに出力されます。

## データベース

PostgreSQL（`RGA_DATABASE_URL`）にチケットの予定・送信状態と講義予定を保存します。
接続にはpsycopg3の非同期接続プールを使用します。

バックアップは `pg_dump` を利用してください。

```sh
pg_dump --format=custom "$RGA_DATABASE_URL" > backup.dump
```

### バックアップからの復旧

障害や誤操作でデータを失った場合は、`pg_restore` で復旧します。**Botを停止してから**
実行してください（起動中に書き込むと状態が競合します）。

```sh
sudo systemctl stop rga-assistant

# 既存の中身を空にしてから復元する（別DBに復旧する場合は不要）
psql "$RGA_DATABASE_URL" -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'

# custom形式のダンプを復元する
pg_restore --no-owner --no-privileges --dbname="$RGA_DATABASE_URL" backup.dump

sudo systemctl start rga-assistant
```

復旧後の確認手順:

1. `journalctl -u rga-assistant --since "5 min ago"` で起動ログにエラーがないか確認します。
2. `psql "$RGA_DATABASE_URL" -c "SELECT version FROM schema_version"` でスキーマ
   バージョンを確認します（起動時に自動で最新へ移行されます）。
3. `psql "$RGA_DATABASE_URL" -c "SELECT status, count(*) FROM ticket_reminders GROUP BY status"`
   で予定・送信済み・キャンセルの件数が想定どおりか確認します。
4. `python -m tools.retry --list` で失敗状態が残っていないか確認します（残っていれば
   `/rga retry` または `python -m tools.retry` で戻せます）。

### 保存期間と削除

終了したデータは自動では削除されないため、`python -m tools.purge` で定期的に
削除します。保持期間は `RGA_RETENTION_DAYS`（既定90日）で、更新からその日数を
過ぎた行が対象です。

- `ticket_reminders` の `sent` / `cancelled`（関連する `reminder_deliveries` も連鎖削除）
- 中止済み、またはリマインダーが `sent` / `expired` / `cancelled` の講義

`pending` や `error` の行は削除しないため、未送信のリマインダーが失われることは
ありません。cron等での定期実行を推奨します。

```sh
python -m tools.purge             # RGA_RETENTION_DAYS より古い終了分を削除
python -m tools.purge --days 30   # 保持期間を上書き
python -m tools.purge --dry-run   # 削除せず対象件数だけ表示
```

```sh
# cron例（毎日 04:00）
0 4 * * * cd /opt/rga-assistant && .venv/bin/python -m tools.purge
```

スキーマは `schema_version` テーブルで管理し、起動時にテーブル作成と必要な移行を
自動適用します。`psycopg` の接続先は `postgresql://ユーザー:パスワード@ホスト:ポート/データベース`
の形式で指定します。Windowsでは非同期接続のためにSelectorイベントループを使用します
（`main.py` が起動時に自動設定します）。

### SQLiteからの移行

旧バージョン（SQLite）の状態はPostgreSQLへ自動では引き継がれません。移行せずに起動
すると、監視カテゴリ内のチケットが再登録され、送信済みのチケットへ再度リマインダーが
送られることがあります。Botを停止した状態で、次のコマンドを一度実行してください。

```sh
python -m tools.migrate_sqlite                          # data/rga_assistant.sqlite3 から
python -m tools.migrate_sqlite path/to/legacy.sqlite3   # ファイルを指定する場合
```

`ticket_reminders` / `reminder_deliveries` / `lectures` をコピーします。既存の行は変更
しないため、再実行しても安全です。

## よくあるエラーと対処

| 症状 | 対処 |
|---|---|
| 起動時に `Message Content Intent と Server Members Intent を有効にしてください。` | Developer Portalで両方のIntentを有効化し、再起動します。 |
| `RGA_TICKET_CATEGORY_IDS ... must contain valid values.` | カテゴリIDが正の整数のカンマ区切りか確認します。 |
| `RGA_OPERATIONS_CHANNEL_ID is required ...` | `RGA_REMINDER_TARGET` が `operations`/`both` のときは運営チャンネルIDを設定します。 |
| `Set either RGA_OPERATIONS_MENTION_ROLE_ID or ...` | メンションはロールかユーザーのどちらか一方だけを設定します。 |
| リマインダーが送信されない | Botに「チャンネルを見る」「メッセージを送信」「リンクを埋め込む」権限があるか確認します。`error` 状態なら `python -m tools.retry` で復旧します。 |
| 画像やキーワードを送ったのに通知が来る | `RGA_REMINDER_CANCEL_TRIGGER` の設定と運用の合致を確認します。`image` なら、申請者の画像がファイルとして添付されているか（Bot/Webhook投稿やURLの埋め込みは対象外）を確認します。`keyword` なら、`RGA_REMINDER_TRIGGER_TEXT` が投稿本文と完全一致しているか確認します（複数ある場合はカンマ区切り）。 |
| データベースが大きくなってきた | `python -m tools.purge` で保存期間を過ぎた終了分を削除します（`RGA_RETENTION_DAYS`）。 |
| スラッシュコマンドが表示されない | Bot招待時に `applications.commands` スコープを指定したか確認します。グローバル同期の反映には数分かかることがあります。 |
| 講義コマンドで権限エラーになる | `RGA_LECTURE_ROLE_IDS` に対象ロールIDが設定されているか確認します。未設定の場合は管理者のみ実行できます。 |
| `/activity` コマンドが表示されない | `.env` の `RGA_ANALYTICS_DATABASE_URL` と `.setting` の `RGA_ACTIVITY_GUILD_ID` が両方設定されているか確認します（片方だけは起動時エラー）。分析用DBの接続・初期化に失敗した場合も Bot は起動しますが `/activity` は登録されないため、起動ログを確認します。コマンドはグローバル同期のため反映に数分かかることがあります。 |
| 活動分析の集計が失敗する | 分析用DB（`RGA_ANALYTICS_DATABASE_URL`）へ接続できるか、起動ログにエラーが出ていないか確認します。分析用DBは Bot 本体のDBとは別です。 |

## テスト

テストはリポジトリ直下で実行します。データベースを使うテストは
`RGA_TEST_DATABASE_URL` に接続先を設定した場合のみ実行され、未設定の場合はスキップ
されます（テスト用データベースを指定してください。テーブルは各テストで初期化されます）。

```sh
python -m unittest discover -s tests

# PostgreSQLを使うテストも含めて実行する場合（Linux/macOS）
RGA_TEST_DATABASE_URL=postgresql://rga:password@localhost:5432/rga_assistant_test \
  python -m unittest discover -s tests
```

```powershell
# PowerShellの場合
$env:RGA_TEST_DATABASE_URL = "postgresql://rga:password@localhost:5432/rga_assistant_test"
python -m unittest discover -s tests
```

活動分析用DBのテスト（`tests/test_analytics_database.py`）は
`RGA_TEST_ANALYTICS_DATABASE_URL` を設定した場合のみ実行され、未設定の場合は
スキップされます（Bot 本体用の `RGA_TEST_DATABASE_URL` とは別の、使い捨ての
分析用DBを指定してください）。

Web ダッシュボードのテストと型チェックは `web/` で実行します（「Web ダッシュボード」節参照）。

```sh
cd web
npm test
npm run typecheck
```
