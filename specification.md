# RGA Assistant 仕様書

**プロジェクト名：** RGA Assistant  
**対象組織：** Rhythm Games Academy（RGA）  
**バージョン：** 1.2.0  
**ステータス：** Phase 1〜7 実装済み

## 1. 概要

### 1.1. 目的

RGA Assistantは、Rhythm Games AcademyのDiscordサーバーにおける運営業務を支援する統合型Discord Botである。

Ticket Toolとの連携によるチケット管理支援、講義スケジュールの通知、お問い合わせの自動分類、運営用タスク管理ツールとの連携などを通じて、運営者・講師・受講生の利便性を向上させる。

### 1.2. 基本方針

- 運営業務の自動化により、手作業による確認や通知を削減する。
- 可能な限りDiscord内で操作を完結させる。
- 機能をモジュール化し、変更の影響範囲を限定する。
- 特定の開発者だけに運用知識が集中しないようにする。
- 一部機能の障害が、無関係な機能に波及しない構成を目指す。
- 既存サービスを活用し、自前で実装する機能を必要最小限にする。

## 2. システム構成

### 2.1. アーキテクチャ

RGA Assistantは、単一のDiscord Botを入口とし、内部機能をモジュール単位で管理する。

```text
Discord Server
      |
      v
 RGA Assistant
      |
      +-- Ticket Tool Integration
      |       +-- Ticket Event Detection
      |       +-- Two-Week Reminder
      |
      +-- Lecture Schedule Module
      |
      +-- Inquiry Classification Module
      |
      +-- Operations Integration Module
      |
      +-- Shared Services
              +-- Database
              +-- Logging
              +-- Configuration
              +-- Permission Management
```

### 2.2. プロセス構成

初期段階では、運用負荷を抑えるため、単一のBotプロセス内でモジュールを動作させる。

定期処理や外部サービス連携の負荷が大きくなった場合は、バックグラウンド処理の分離を検討する。分離を検討する目安は、次のいずれかに該当したときとする。

- リマインダー送信の遅延が運用上問題になる（例: 予定時刻から1分以上遅れる）。
- 定期処理がDiscordのレート制限やデータベース接続数で恒常的に失敗する。
- 新機能の追加で、単一プロセスのメモリ・CPU使用率が継続的に高止まりする。

Botのイベント受信は原則として1つのDiscord Gateway接続に集約する。

### 2.3. 障害対策

- 一機能の例外によってBot全体が停止しないようにする。
- 外部サービスの障害時にはエラーを記録する。
- 再起動後も必要な予定・状態を復元できるようにする。
- systemd等による自動起動・再起動を可能にする。
- 定期処理の重複実行を防止する。

## 3. 機能仕様

### 3.1. Ticket Tool連携・チケットリマインダー

**優先度：最優先**

#### 3.1.1. 目的

Ticket Toolをチケット管理の主体として利用し、RGA Assistantはチケットの開設を自動検知して、開設から2週間が経過したチケットについて運営へリマインダーを送信する。

RGA Assistant自身ではチケットの作成・クローズなどの管理機能を再実装せず、Ticket Toolとの連携に専念する。

#### 3.1.2. チケット開設の検知

Ticket Toolでチケットが開設された際、RGA Assistantはそのイベントを自動検知する。

検知方式は以下の優先順位で検討した。

1. Ticket Toolが提供するWebhookなどの公式連携機能
2. 公式APIなど、利用可能なイベント取得手段
3. 上記が利用できない場合、Discord上のチャンネル作成イベントなどを用いた補助的な検知

**採用方式：3. Discordのチャンネル作成・更新イベントによる検知**。Ticket Toolの
Webhook/APIはProプラン以上の機能であり、現行プランでは利用できないため。

監視対象カテゴリ内でチャンネルが作成されたとき、または監視対象カテゴリへ
チャンネルが移動したときにチケット開設とみなす。チケットと判断できないチャンネルは
登録しない。Bot起動時にも監視対象カテゴリ内のチャンネルを1回スキャンして登録する。

Webhookを利用できるようになった場合は、チケット開設イベントからチケットID・
チャンネルID・開設日時などを取得する方式へ移行できる。

#### 3.1.3. リマインダーの設定

チケット開設を検知した時点で、リマインダーの予定をデータベースに保存する。

**リマインダー実行日時：チケットの開設日時から14日後**

例：

- チケット開設：10月1日 15:00
- リマインダー予定：10月15日 15:00

日時の計算にはUTCなど一貫した基準を使用し、Discordへの表示時には日本時間（JST）に変換する。

リマインダーは、Botのメモリ上だけで管理せず、データベースに永続化する。

#### 3.1.4. リマインダーの送信先

送信先は設定で変更できるようにする。

以下のいずれかを選択可能とする。

- **運営用チャンネル：** 未対応チケットをまとめて確認できる。
- **対象チケットのチャンネル：** チケットごとに通知を残せる。

初期設定では運営用チャンネルへの通知を推奨する。利用者への不要なメンションを避け、運営が対応状況を確認できるようにする。

#### 3.1.5. 通知内容

通知には以下の情報を含める。

- チケット番号または識別子
- チケットのチャンネルへのリンク
- 開設日時
- 経過日数
- 対応状況の確認を促すメッセージ

通知例：

> **チケット確認リマインダー**
>
> チケット #123 の開設から14日が経過しました。
>
> 対応状況を確認してください。
>
> 開設日時：2026/10/01 15:00
>
> チケット：チャンネルへのリンク

チケット番号が取得できない場合は、チャンネル名などの識別情報を代わりに表示する。
現行実装ではDiscordのチャンネル作成イベントからチケット番号を取得できないため、
チャンネル名を識別情報として用いる（本節の許容範囲内）。

#### 3.1.6. クローズ済みチケットの扱い

リマインダーは、原則として開設から14日後の時点でチケットが開いている場合にのみ送信する。

- 14日以内にクローズされた場合：予定をキャンセルする。
- 14日後の時点で開いている場合：リマインダーを送信する。
- クローズ状態を確認できない場合：誤通知を避けるため、取得できた情報と失敗理由を記録する。

クローズは、設定したキャンセル条件の成立、またはチャンネルの削除で検知する。
キャンセル条件は次のいずれかを選択する（併用しない）。

- `image`（既定）：チケットチャンネルに画像ファイルを添付した投稿があった場合。
- `keyword`：設定したキーワード（カンマ区切り）のいずれかと**完全一致**するメッセージの投稿。

Bot・Webhookが投稿したメッセージ、およびURLを貼り付けた際に生成される埋め込みは
判定対象としない。文面の変更や添付漏れなどで条件に一致しない場合は検知できない。
チャンネルが取得できない（`NotFound`）場合は、閉じられたものとして予定を
キャンセルする。

再オープンは扱わない。クローズ後に再度やり取りが必要な場合は、新しいチケットを開いてもらう運用とする。

#### 3.1.7. 重複通知の防止

同じチケットに対して同じリマインダーが複数回送信されないようにする。

- チケットごとに一意の識別子を保存する。
- 通知予定と送信済み状態をデータベースで管理する。
- 通知処理が重複して実行されても、二重送信を防止する。
- 送信に失敗した場合はエラーを記録し、適切な条件で再試行する。

#### 3.1.8. 再起動後の復旧

Botの再起動後、データベースから未送信のリマインダーを読み込み、予定を復元する。

予定日時を過ぎていた場合は、チケットが引き続き開いているか確認したうえで通知する。

一時的な停止によってリマインダーが永久に失われないことを保証する。

#### 3.1.9. 保存データ

チケットリマインダー用のデータとして、以下を管理する。

| 項目 | 内容 |
|---|---|
| チケットID | Ticket Tool側の識別子。取得できない場合は代替キーを使用 |
| サーバーID | 対象Discordサーバー |
| チャンネルID | 対象チケットのチャンネル |
| 開設日時 | チケットの開設日時 |
| リマインダー予定日時 | 開設から14日後の日時 |
| 状態 | 予定・送信済み・キャンセル・エラーなど |
| 送信日時 | 実際に通知した日時 |
| 更新日時 | 最終更新日時 |

必要以上にチケット本文や個人情報を保存しない。

Ticket ToolのチケットIDは現行の検知方式では取得できないため、チャンネルID（主キー）を
チケットの代替キーとして保存する。チャンネル名・開設日時・サーバーIDも併せて保存する。

### 3.2. 講義スケジュール管理・通知

**優先度：中**

#### 目的

講師が講義予定を簡単に登録し、受講生への案内とリマインダーを自動化する。

#### 想定機能

- 講義予定の登録・変更・中止
- 講義予定の一覧表示
- 指定チャンネルへの自動投稿
- 講義開始前のリマインダー
- 通知済み状態の永続化

コマンド：

- `/lecture create`
- `/lecture edit`
- `/lecture cancel`
- `/lecture list`

登録項目は講義名、日時、講師、説明、投稿先などとする。

講義開始を実際に検知するのではなく、登録された日時を基準に通知する。

講師が別の専用ツールを操作しなくても、Discord内で登録から案内まで完結することを優先する。

### 3.3. お問い合わせ自動分類

**優先度：中・将来拡張**

#### 目的

お問い合わせを内容に応じて分類し、適切な担当者や運営チームへ振り分ける。

想定カテゴリ：

- 学務・履修関連
- 講義・講師関連
- 技術的な問題
- アカウント・権限関連
- その他

初期実装ではルールベースの分類を優先し、必要性が確認された場合にAIによる分類を検討する。

分類に失敗した場合は「その他」とし、運営が修正できるようにする。

### 3.4. 運営用タスク管理ツールとの連携

**優先度：中・将来拡張**

#### 目的

お問い合わせや運営上の課題から発生したタスクを、運営用タスク管理ツールと連携させる。

想定機能：

- Discordからのタスク作成
- チケットとタスクの関連付け
- タスクの状態や担当者の参照
- 更新内容の運営向け通知
- 運営メンバーのみが詳細を閲覧できる権限管理

連携先が決定した段階で、APIやWebhookなどの利用可能な方式を選択する。

### 3.5. 議事録作成（`/meeting-log`）

#### 目的

雑談と真面目な話が混在するチャンネルで、コマンド1発で「真面目な話だけ」を抽出した議事録を作る。おふざけ（冗談・雑談・ネタ投稿）を議事録に取り込まないことを最優先とし、判定は Gemini API に任せる。

#### 挙動

- コマンドを実行したチャンネルの会話を収集する。対象は原則 `RGA_MEETING_LOG_WINDOW_HOURS` で設定した時間（既定72時間）。ただし前回議事録が設定時間以内に存在する場合は、その議事録の `covered_until` 以降の差分のみを収集する
- 収集対象はユーザーメッセージのみ（bot・webhook・空メッセージは除外）。1メッセージの本文は先頭500文字に丸め、発言者表示名を含めて Gemini に渡す
- 全体が25,000文字を超える場合はメッセージ単位で約20,000文字のチャンクに分割し、チャンクごとの抽出呼び出しと最終的な統合呼び出しの2段階で Gemini を実行する。途中で1つでも失敗したら全体を破棄し、投稿もDBへの記録も行わない
- 出力は話題ごとの要約 + 決定事項・やること。全体で約500文字を目標とし、Embed 1通を実行チャンネルに公開投稿する
- 新しい話題が前回議事録と似ている場合（Gemini の `similar` 判定）、Embed の末尾に前回議事録メッセージへのジャンプリンクを付ける。違う話題の場合はリンクを付けない
- 真面目な話題が0件だった場合は ephemeral で通知して終了し、投稿もDBへの記録もしないため、次回実行は同じ対象窓をもう一度カバーできる
- 同じチャンネルでの同時実行はチャンネル単位のメモリ内ロックで直列化する
- コマンドの権限は運営のみ。`RGA_MEETING_LOG_ROLE_IDS` が空なら管理者のみ（コマンドは非管理者に非表示）、ロールIDが設定されている場合は実行時にロール所持をチェックする
- `RGA_GEMINI_API_KEY` が未設定の場合、コマンドは同期されない（起動しない）
- `RGA_MEETING_LOG_AUTO_SOURCE` に収集元チャンネルを設定すると、`RGA_MEETING_LOG_INTERVAL_HOURS`（既定72時間）ごとに定期作成し、`RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID` へ投稿する。各収集元は前回議事録の `created_at` から間隔が経過したら実行し、前回議事録がない場合は起動後の初回チェックで実行する。定期作成の記録は収集元チャンネル基準とし、前回議事録へのリンクは投稿先チャンネルのメッセージを指す。投稿先チャンネルが未設定の場合は定期実行をエラーとしてログを残し、投稿しない（収集元へはフォールバックしない）。失敗した定期実行は1時間以上あけて再試行する。コマンド実行時は従来どおり実行チャンネルが収集元・投稿先となる

#### 保存データ

`meeting_logs` テーブルに投稿済み議事録を記録する（`guild_id`・`channel_id`・`message_id`・`summary`・`covered_until`）。`summary` は次回実行時に Gemini への参照用として渡す。議事録は記録として残すため、保持期間の削除（`tools/purge`）の対象外とする。

#### 設定

| キー | ファイル | 既定 | 必須 | 説明 |
|---|---|---|---|---|
| `RGA_GEMINI_API_KEY` | `.env` | なし | 機能有効化に必要 | Gemini APIキー |
| `RGA_MEETING_LOG_ROLE_IDS` | `.setting` | 空 | いいえ | コマンド実行を許すロールID（カンマ区切り）。空=管理者のみ |
| `RGA_GEMINI_MODEL` | `.setting` | `gemini-2.5-flash` | いいえ | 使うGeminiモデル名 |
| `RGA_MEETING_LOG_WINDOW_HOURS` | `.setting` | `72` | いいえ | 議事録の対象期間（正の整数時間） |
| `RGA_MEETING_LOG_AUTO_SOURCE` | `.setting` | 空 | いいえ | 定期作成の収集元チャンネルID（カンマ区切りで複数可）。空=定期作成なし |
| `RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID` | `.setting` | 空 | いいえ | 定期作成した議事録の投稿先チャンネルID（単一）。収集元を設定しているのに未設定の場合、定期実行はエラー扱い |
| `RGA_MEETING_LOG_INTERVAL_HOURS` | `.setting` | `72` | いいえ | 定期作成の間隔（正の整数時間） |

### 3.6. 活動分析・告知反応分析（Phase 7）

#### 目的

サーバー内のメッセージ活動量と、告知チャンネルに投稿された告知へのリアクション傾向を可視化し、運営が活性度合い・発言数ランキング・告知の反応を確認できるようにする。Discord内では `/activity` コマンド、ブラウザからは `web/` の運営向けダッシュボードで閲覧する。分析用データは Bot 本体の PostgreSQL とは分離した別データベース（Neon 等）に保存する。

#### 構成

| ファイル | 役割 |
|---|---|
| `analytics.py` | `AnalyticsTracker`（メッセージ・リアクション・削除・表示名変更の記録、起動時の直近30日告知同期）、`ActivityCommands`（`/activity` グループ）、埋め込み生成、JST日付処理・抜粋生成・告知種別/言語判定などの純粋関数 |
| `analytics_database.py` | `AnalyticsDatabase`（分析用DBのスキーマ作成と読み書き。独立した `AsyncConnectionPool` を使用し、Bot本体のDBとは別接続） |
| `tools/backfill_activity.py` | 過去履歴取り込みCLI（`python -m tools.backfill_activity`） |
| `main.py` | 分析機能有効時に別接続プールを開き `AnalyticsTracker` を生成し `/activity` を登録。`on_message`・`on_raw_reaction_add/remove`・`on_raw_message_delete`・`on_member_update` から記録。`on_ready` で直近30日分の告知を同期 |
| `web/` | Hono + Vercel Functions + Neon（`@neondatabase/serverless`）のWebダッシュボード。Discord OAuth2 認証とロール制限 |

分析機能は `RGA_ANALYTICS_DATABASE_URL`（`.env`）と `RGA_ACTIVITY_GUILD_ID`（`.setting`）の両方が設定された場合のみ有効になる（URLのみの設定は起動時エラー）。分析用DBの接続・初期化に失敗した場合は例外クラス名のみログし、分析機能を無効のまま Bot 本体の起動を継続する（`/activity` は未登録）。記録処理の例外はログに残し、既存のBot機能を停止させない。

#### データモデル

分析用DB（Bot本体のDBとは別接続・別データベース）に次の4テーブルを作成する。タイムスタンプは `TIMESTAMPTZ`（UTC）で保存し、集計・表示はJSTで行う。

| テーブル | 主キー | 列 | 内容 |
|---|---|---|---|
| `messages` | `message_id` | `guild_id`, `channel_id`, `user_id`, `posted_at` | メッセージ本文は保存せず、メタデータのみ。`posted_at`・`(user_id, posted_at)`・`(channel_id, posted_at)` にインデックス。 |
| `users` | `user_id` | `display_name`, `avatar_url`, `updated_at` | 表示名・アバターURL（128px の Discord CDN URL）のキャッシュ。メンバー更新イベントで更新。 |
| `announcements` | `message_id` | `channel_id`, `author_id`, `author_name`, `posted_at`, `excerpt`, `deleted_at`, `kind`, `language` | 告知チャンネル・イベント告知チャンネル本体の投稿。`excerpt` は最初の非空行の空白を詰めた先頭120文字（超過時は末尾を `…` に置換）。`kind` は `announcement`（通常告知、既定）または `event`（イベント告知）。`language` は `ja`（既定）または `en`（`RGA_ENGLISH_CHANNEL_IDS` のチャンネル）。削除時は `deleted_at` を立て、一覧・集計から除外。 |
| `announcement_reactions` | `(message_id, user_id, emoji)` | `message_id` は `announcements.message_id` への外部キー（`ON DELETE CASCADE`） | 人間のリアクション。カスタム絵文字は `名前:ID`、Unicode絵文字はその文字列をキーにする。 |

保存範囲のルール:

- メッセージ本文は保存しない（`messages` はIDと日時のみ、`announcements` は抜粋のみ）。
- 活動量に計上するのは、対象ギルドの通常メッセージ（`default` / `reply` / `thread_starter_message`）のうち Bot・Webhook 以外の人間による投稿。Bot・Webhook の投稿は活動量に含めない。
- 告知は `RGA_ANNOUNCE_CHANNEL_IDS`（通常告知）と `RGA_EVENT_CHANNEL_IDS`（イベント告知）のチャンネル**本体**への投稿が対象。Bot・Webhook の投稿も告知としては記録する。両チャンネル配下のスレッドは告知ではなく活動量として扱う。通常告知は `kind='announcement'`、イベント告知は `kind='event'` として記録し、通常の告知集計（概要・日別・`/activity`）は `announcement` のみを対象とする。`RGA_ENGLISH_CHANNEL_IDS` に含まれる告知チャンネルは `language='en'`、それ以外は `'ja'` として記録する。
- **1時間以内の連続投稿の合算**: 同一チャンネル内で直前の投稿から60分以内の告知投稿は1件にまとめる。代表（最初の投稿）の日時・投稿者・抜粋・リンクを使い、リアクション数・ユニーク人数（グループ内distinct）・絵文字内訳を合算する。一覧の件数・並び替えもグループ単位。イベント告知にも適用。
- 集計開始は **2026-08-12 00:00 JST**。これより前の投稿は活動量・告知の記録・集計に含めず、バックフィルでもスキップする。期間集計（Discord・Web）も下限を 2026-08-12 に丸める。
- リアクションは告知チャンネル本体の告知に対する Bot 以外のユーザーのものだけを記録する。
- Bot・Webhook の投稿は**活動量**（`messages`・ランキング・発言者数・アバター）から除外する。告知チャンネル本体の告知記録には含めるが、リアクションは人間のみ集計する。
- `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` のチャンネルとその配下のスレッドは、**活動量**（`messages` の記録）から除外する。運営内・Lecturer's Room・講師審査/講義審査・研究棟・主事専用チャンネルなど特定の人しか閲覧できないチャンネルは既定で除外する。`RGA_ACTIVITY_EXCLUDED_CHANNEL_PREFIXES`（既定 `ticket-,closed-`）に一致するチャンネル名・親チャンネル名も除外する。除外は活動量のみに適用し、告知チャンネル本体の告知記録・リアクション・削除検知・起動時同期は除外指定でも継続する。

#### 集計定義

- 期間の日付境界はすべて JST。`posted_at >= 開始日 00:00 JST` かつ `posted_at < 翌日 00:00 JST` で絞り込む。下限は常に 2026-08-12 00:00 JST 以上とする。
- **常連**は廃止し、期間内の発言数ランキングに置き換える（`fetch_message_ranking` / `/activity ranking` / Web `/ranking`）。同数はユーザーID順。Web のランキングは `users.avatar_url` の Discord アバター画像を表示し、未登録・読み込み失敗時は表示名の頭文字を表示する。
- **活動量ヒートマップ**（Web 概要）: 曜日（月〜日）×3時間帯（JST）ごとの1日あたり平均メッセージ数（選択期間にその曜日が出現した日数で割る）。告知のリアクション数は使わない。
- **1日平均メッセージ数**（Web 概要）: 期間の合計メッセージ数 ÷ 期間日数（`all` は 2026-08-12〜今日）。
- 最多日は対象期間内でメッセージ数最大の日（同数は古い日）。
- 告知のリアクション集計は `unique_reactors`（グループ内の異なるユーザー数。同一ユーザーが複数絵文字を押しても1人）を主指標「リアクションした人数」として表示・並び替え（`reactions` は `unique_reactors DESC, reaction_count DESC`）に使う。`reaction_count` は延べリアクション行数（`COUNT(r.user_id)`）として補助表示し、絵文字別内訳も合算する。Discord 表示は「リアクションした人数: N人（延べM件） 内訳」。

#### コマンド（`/activity`）

分析機能が有効な場合のみ登録。実行権限は管理者または `RGA_ACTIVITY_ROLE_IDS` のロール保持者（空なら管理者のみ）。結果はすべて ephemeral。対象ギルド（`RGA_ACTIVITY_GUILD_ID`）以外のサーバーとDMでは実行不可。

| コマンド | 内容 | 引数 |
|---|---|---|
| `/activity summary` | 期間内のメッセージ数・発言者数・最多日を表示。 | `days`（1〜365、既定30） |
| `/activity day` | 指定日（JST）のメッセージ数・発言者数と、その日の告知一覧（通常告知のみ）を表示。`RGA_ANNOUNCE_CHANNEL_IDS` 未設定時は告知なしとして表示。 | `date`（`YYYY-MM-DD`、必須） |
| `/activity ranking` | 期間内の発言数ランキング（発言数順）を表示。 | `days`（1〜365、既定30）、`limit`（1〜25、既定10） |
| `/activity announcements` | 告知一覧（投稿日時・投稿者・抜粋・リアクションした人数/延べ件数/絵文字内訳・リンク、通常告知のみ、1時間以内の連続投稿は合算）を新しい順に表示。`RGA_ANNOUNCE_CHANNEL_IDS` 未設定時はエラー。 | `limit`（1〜25、既定10） |

#### Web ダッシュボード（`web/`）

- 構成: `web/src/app.ts`（Honoルーター）、`web/src/auth.ts`（OAuth URL・署名付きトークン・ロール判定）、`web/src/discord.ts`（Discord OAuth2/APIクライアント）、`web/src/config.ts`（環境変数の検証）、`web/src/db.ts`（Neon経由のSELECTと集計・1時間グループ化・ランキング）、`web/src/analytics.ts`（期間・JST変換・活動量ヒートマップ）、`web/src/views/*.ts`（HTMLビュー）、`web/api/index.ts`（Vercel Functions エントリ）、`web/api/dev.ts`（ローカル開発サーバー、`PORT` 既定3000）。
- ルート: `/healthz`（認証不要、`ok`）、`/auth/login`、`/auth/callback`、`POST /auth/logout`、`/`（概要: 活動量KPI・日別活動量・活動量ヒートマップ・発言数ランキング上位10人・最新告知）、`/announcements`（最大100件、`sort=newest|reactions`、`lang=ja|en` 既定ja、通常告知のみ）、`/events`（最大100件、`sort=newest|reactions`、`lang=ja|en`、イベント告知のみを別枠集計）、`/ranking`（期間別発言数ランキング）、`/daily`。期間は `days=7|30|90|all`（既定30、`all` は 2026-08-12 からの全期間。固定期間も 2026-08-12 を下限に丸める）。認証必須ページは未ログインで `/auth/login` へリダイレクトし、`Cache-Control: no-store` を返す。旧 `/regulars` は廃止。
- 認証: Discord OAuth2（スコープ `identify guilds.members.read`）。リダイレクトURIは `APP_ORIGIN/auth/callback`。コールバックで `DISCORD_GUILD_ID` のメンバーロールを取得し、`DISCORD_ALLOWED_ROLE_IDS` のいずれかを持つ場合のみセッションを発行（該当なしは403）。`state` は10分、セッションは7日有効の HMAC-SHA256 署名付き HttpOnly Cookie（SameSite=Lax、`APP_ORIGIN` が `https://` で始まる場合は `Secure`）。署名対象に用途（OAuth state / session）を含めてトークンを分離し、セッションのユーザーIDは Discord の数値ID（17〜20桁）のみ受理する。コールバックの成功・失敗時は state Cookie を削除する。
- 設定検証: `RGA_ANALYTICS_DATABASE_URL`, `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_GUILD_ID`, `DISCORD_ALLOWED_ROLE_IDS`, `SESSION_SECRET`, `APP_ORIGIN` の7つがすべて必須。不足時は変数名のみを列挙したエラーで起動失敗する。`DISCORD_ALLOWED_ROLE_IDS` は1つ以上のIDが必要。`SESSION_SECRET` は32文字以上、`APP_ORIGIN` は末尾スラッシュなしの `http(s)` オリジンが必要。値やシークレットはログ・エラーに出力しない。
- デプロイ: Vercel の Root Directory を `web/` に設定。`web/vercel.json` で全パスを `/api/index` へ rewrite し、`X-Content-Type-Options: nosniff`・`X-Frame-Options: DENY`・`Referrer-Policy: no-referrer`・CSP を付与する。Discord Developer Portal の Redirects に `https://<本番ドメイン>/auth/callback` を追加する。DB接続は可能な限り読み取り専用ロールを使用する。

#### バックフィル（`tools/backfill_activity.py`）

`python -m tools.backfill_activity` で過去履歴を取り込む（2026-08-12 00:00 JST より前のメッセージはスキップ）。`RGA_ANALYTICS_DATABASE_URL` と `RGA_ACTIVITY_GUILD_ID` が未設定なら終了コード1。対象ギルドの閲覧可能なテキストチャンネルとフォーラムのスレッド（アクティブ・アーカイブ済み）を古い順に走査し、活動量の除外チャンネル・スレッドは活動量としてスキップ、`Forbidden`/`HTTPException` のチャンネルはログを残して継続する。除外指定された告知・イベント告知チャンネル本体の告知は取り込む。`messages` / `announcements` は `ON CONFLICT DO NOTHING`、告知・イベント告知チャンネル本体は投稿ごとにリアクションを置き換えるため冪等。バックフィルは `AnalyticsTracker` の strict モード（`raise_on_error=True`）で書き込み失敗を検出し、失敗が1件でもあれば失敗サマリーを表示して終了コード1で終了する（接続・初期化失敗も例外クラス名のみログして終了コード1）。メッセージ本文・ユーザー名はログに出さない。

#### 設定

| キー | ファイル | 既定 | 必須 | 説明 |
|---|---|---|---|---|
| `RGA_ANALYTICS_DATABASE_URL` | `.env` | 空 | 機能利用時 | 分析用PostgreSQL（Bot本体とは別DB）の接続文字列。設定時は `RGA_ACTIVITY_GUILD_ID` 必須 |
| `RGA_ACTIVITY_GUILD_ID` | `.setting` | 空 | 機能利用時 | 分析対象ギルドID（単一） |
| `RGA_ANNOUNCE_CHANNEL_IDS` | `.setting` | 空 | いいえ | 告知チャンネルID（カンマ区切り、複数可）。未設定は告知を記録せず `/activity announcements` はエラー。旧 `RGA_ANNOUNCE_CHANNEL_ID` も読み込み |
| `RGA_EVENT_CHANNEL_IDS` | `.setting` | 空 | いいえ | イベント告知チャンネルID（カンマ区切り、複数可）。`kind='event'` として記録し Web `/events` で別枠表示。`RGA_ANNOUNCE_CHANNEL_IDS` との重複は設定エラー |
| `RGA_ENGLISH_CHANNEL_IDS` | `.setting` | 空 | いいえ | 英語の告知・イベント告知チャンネルID（カンマ区切り、複数可）。該当チャンネルを `language='en'`、それ以外を `'ja'` として記録。Web 告知/イベントページの言語タブに使用 |
| `RGA_ACTIVITY_ROLE_IDS` | `.setting` | 空 | いいえ | `/activity` 実行許可ロールID（カンマ区切り）。空は管理者のみ |
| `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` | `.setting` | 空 | いいえ | 活動量の対象外チャンネルID（カンマ区切り）。運営内・Lecturer's Room・講師審査/講義審査・研究棟・主事専用チャンネルなどの既定除外に追加して適用。告知チャンネル本体の告知記録には適用しない |
| `RGA_ACTIVITY_EXCLUDED_CHANNEL_PREFIXES` | `.setting` | `ticket-,closed-` | いいえ | 活動量の対象外にするチャンネル名の接頭辞（カンマ区切り）。親チャンネル名にも適用。空で無効 |

Web ダッシュボード（Vercel 環境変数）: `RGA_ANALYTICS_DATABASE_URL`, `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_GUILD_ID`, `DISCORD_ALLOWED_ROLE_IDS`, `SESSION_SECRET`, `APP_ORIGIN`（すべて必須）。

#### テスト

- Python: `tests/test_analytics.py`（純粋関数）、`tests/test_analytics_tracker.py`（記録対象の判定と例外隔離）、`tests/test_activity_commands.py`（コマンドの権限・引数・埋め込み）、`tests/test_backfill_activity.py`（バックフィル走査・冪等・設定無効時・書き込み失敗時の終了コード1）、`tests/test_analytics_database.py`（PostgreSQL接続テスト。`RGA_TEST_ANALYTICS_DATABASE_URL` 未設定時はスキップ）、`tests/test_config.py`（分析設定の読み込み）。
- Web: `web/src/*.test.ts`（`npm test` = vitest run、`npm run typecheck` = tsc --noEmit）。

## 4. コマンド設計

| コマンド | 用途 | 対象 |
|---|---|---|
| `/lecture create` | 講義予定の登録 | 講師・運営 |
| `/lecture edit` | 講義予定の変更 | 講師・運営 |
| `/lecture cancel` | 講義予定の中止 | 講師・運営 |
| `/lecture list` | 講義予定の一覧 | 利用権限を持つ利用者 |
| `/meeting-log` | 過去72時間（設定可）の会話から議事録を作成 | 管理者・運営 |
| `/rga help` | コマンドの説明 | 全利用者 |
| `/rga failures` | 失敗した送信の一覧 | 管理者・運営 |
| `/rga retry` | 失敗した送信の再試行 | 管理者・運営 |
| `/activity summary` | 期間内の活動サマリー（最多日を含む） | `RGA_ACTIVITY_ROLE_IDS` または管理者 |
| `/activity day` | 指定日（JST）の活動と告知一覧 | 同上 |
| `/activity ranking` | 期間内の発言数ランキング | 同上 |
| `/activity announcements` | 告知とリアクションの一覧 | 同上 |

チケットの作成・クローズなどはTicket Toolの機能を利用する。RGA Assistantはチケット管理用のコマンドを独自実装しない。運営向けの確認・再処理は `/rga failures`（一覧）と `/rga retry`（再試行）で行い、Discord外からはCLI（`python -m tools.retry`）でも実行できる。実行権限は管理者または `RGA_LECTURE_ROLE_IDS` のロール保持者とする。

## 5. データ管理

### 5.1. 基本方針

データベースには、リマインダーの予定や送信状態など、再起動後も保持する必要のある情報を保存する。

### 5.2. 共通要件

- データの整合性を維持する。
- 重複イベントを識別する。
- 必要な情報だけを保存する。
- 保存期間と削除手順を定める。終了済み（`sent`/`cancelled`/`expired` など）の行は、
  更新から90日（`RGA_RETENTION_DAYS`）を過ぎたら `python -m tools.purge` で定期削除する。
  未送信・失敗状態の行は削除せず、再試行の余地を残す。
- トークンやAPIキーをソースコードやログに記録しない。
- バックアップと復旧手順を用意する。`pg_dump` で取得し、`pg_restore` で復旧する手順と、
  復旧後の確認手順をREADMEに記載する。

## 6. セキュリティ

- Botトークンや外部APIの認証情報は、環境変数などで安全に管理する。
- コマンド実行時に必要な権限を検証する。
- 外部連携で取得・送信する情報を必要最小限にする。
- Webhookを受信する場合は、送信元を検証できる方式を優先する。
- 不正な入力や予期しないAPI応答を想定する。
- ログに個人情報や機密情報を必要以上に記録しない。

## 7. ログ・障害対応

記録対象：

- Botの起動・終了
- Ticket Tool連携イベントの受信
- チケットの登録・更新・クローズ検知
- リマインダーの予定登録・送信・キャンセル
- データベース接続エラー
- 外部API通信エラー
- 通知送信失敗

障害対応：

- 一時的な通信エラーは適切な間隔を空けて再試行する。
- 恒久的なエラーは記録し、必要に応じて運営へ通知する。
- 再起動後に未送信のリマインダーを復元する。
- 重複送信を防止する。
- systemd等で自動起動・再起動を設定する。

## 8. 開発・保守方針

### 8.1. 構成

機能追加の影響範囲を限定しつつ運用しやすさを優先し、現行実装はフラットなモジュール
構成を採用する。`main.py`（Bot本体・チケットリマインダー）、`lecture.py`
（講義スケジュール）、`analytics.py`（活動分析の記録・コマンド）、
`analytics_database.py`（分析用DBアクセス）、`database.py`（PostgreSQLアクセス）、
`config.py`（設定）、`embeds.py`（埋め込み表示の共通定義）に責務を分ける。
Webダッシュボードは `web/` に独立した Node.js プロジェクト（Hono + Vercel Functions +
Neon）として配置する。

```text
rga-assistant/
├── main.py            # エントリポイント、チケットリマインダー
├── lecture.py         # 講義スケジュール機能
├── analytics.py       # 活動分析の記録・/activity コマンド
├── analytics_database.py  # 分析用DB（別接続）アクセス層
├── embeds.py          # 埋め込み(Embed)と色の共通定義
├── config.py          # 環境変数の読み込み
├── database.py        # PostgreSQLアクセス層
├── tools/             # 運用CLI（retry / purge / migrate_sqlite / backfill_activity）
├── web/               # 運営向けWebダッシュボード（Hono + Vercel Functions + Neon）
├── deploy/            # systemdユニット
├── tests/
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

機能や責務が大きくなった場合は、`cogs/`・`services/`・`repositories/` へ分割する
構成への移行を検討する。現時点では依存関係の少ないフラット構成の方が見通しがよく、
`from main import ...` のようにトップレベルでimportする前提でテストしている。

### 8.2. 設定管理

チケットの対象サーバー、通知先チャンネル、リマインダーの日数、講義通知先などは設定値として管理する。

初期値としてリマインダー期間は14日とする。将来的に変更が必要になった場合、可能な限りソースコードを変更せずに対応できる構成を目指す。

### 8.3. README

READMEには以下を記載する。

- 開発環境の準備
- 環境変数の設定
- Botの起動・停止方法
- Ticket Toolとの連携設定
- 通知先チャンネルの設定
- データベースの準備
- デプロイ手順
- ログの確認方法
- よくあるエラーと対処方法

## 9. 非機能要件

| 項目 | 要件 |
|---|---|
| 可用性 | 異常終了後に自動復旧できること |
| 保守性 | 機能単位で変更・テストできること |
| 拡張性 | 新機能を既存機能から独立して追加できること |
| データ整合性 | 重複イベントや二重通知を防ぐこと |
| 永続性 | 再起動後もリマインダー予定を復元できること |
| セキュリティ | 権限検証と秘密情報の保護を実施すること |
| 監査性 | 重要な処理と失敗を追跡できること |
| 運用性 | READMEに基づいて起動・停止・障害調査ができること |

## 10. 開発ロードマップ

### Phase 1：基盤整備（実装済み）

- Botの基本構成
- 設定管理と秘密情報管理
- ログ・例外処理
- データベース接続
- systemdによる運用
- README作成

### Phase 2：Ticket Tool連携・2週間リマインダー（実装済み）

- Ticket Toolの連携方式を確定
- チケット開設イベントの検知
- チケット情報の永続化
- 14日後のリマインダー
- クローズ済みチケットの除外
- 重複通知の防止
- 再起動後の復旧
- 通知失敗時の再試行
- 実際のチケットを使った動作テスト

### Phase 3：講義スケジュール機能（実装済み）

- 講義予定の登録・変更・中止
- 予定の一覧表示
- 自動投稿
- リマインダー
- 再起動後の復旧

### Phase 4：申請画像の即時通知（実装済み）

- 監視カテゴリ内の申請画像（`image/*` 添付）の検知
- 運営チャンネルへのチケットリンク・画像の即時通知
- チケットごとの初回通知のみ送信
- Bot・Webhook投稿の除外

お問い合わせの自動分類は、チケット種別が多様化した時点で改めて設計する。

### Phase 5：トドTODO連携（実装済み）

- 共有TODOアプリ「トドTODO」（Hono + Neon + Vercel、`LIST_TOKEN` によるトークン認可）との連携
- Bot はリスト内に `RGA Assistant` として参加し、操作者帰属を明示する
- 申請画像の検知時の TODO 自動登録（タイトル: チャンネル名、説明: チケットURL、チケットごとに初回のみ）
- 決着 slash コマンド（`/todo decide`、承認／却下を選択）による `status=done` への更新とメモ追記（承認・却下の別、判断人数、実行者）
- API が 5xx を返した場合・通信エラーの場合の指数バックオフ再試行（最大3回）
- `doing`（判断中）は Bot が操作せず、モデレータがトドTODO 側で手動運用する
- 危険な操作（リスト削除・メンバー削除・TODO削除など）のエンドポイントは実装しない

### Phase 6：議事録作成（実装済み）

- slash コマンド `/meeting-log` で過去72時間（設定可）の会話から議事録を生成
- Gemini API によるおふざけ（雑談・冗談・ネタ投稿）の除外と話題抽出
- 前回議事録が対象期間以内なら差分収集+類似判定（類似なら前回へのジャンプリンク）
- 設定した収集元から定期作成し、設定した投稿先チャンネルへ投稿可能
- 大量メッセージ時は25,000文字しきい値でメッセージ単位に分割し、
  チャンク抽出→統合の2段階 Gemini 呼び出し
- 投稿済み議事録は `meeting_logs` テーブルに記録（`tools/purge` の対象外）

### Phase 7：活動分析・告知反応分析（実装済み）

- 分析用の別PostgreSQL（Neon等）にメッセージメタデータ・ユーザー表示名・告知抜粋・人間のリアクションを保存（本文は保存しない）
- `/activity` コマンド（`summary` / `day` / `ranking` / `announcements`）でサマリー・日別活動・発言数ランキング・告知反応を表示
- 告知は種別（通常/イベント）・言語（ja/en）別に管理し、同一チャンネル内で1時間以内の連続投稿はリアクションを合算
- Web 概要は活動量中心（メッセージ数・発言者数・1日平均・活発な時間帯・活動量ヒートマップ・発言数ランキング・最新告知）
- 告知はアナウンスチャンネル本体のみ（スレッド除外、Bot・Webhook投稿も告知には含め、リアクションは人間のみ）
- 過去履歴の冪等バックフィルCLI（`python -m tools.backfill_activity`）
- `web/` に運営向けWebダッシュボード（Hono + Vercel Functions + Neon、Discord OAuth2 とロール制限）

### Phase 8：運用改善

- 利用状況の確認
- 運営からのフィードバック収集
- 障害対応手順の改善
- 必要に応じたプロセス分離

## 11. 初期リリースの受け入れ条件

以下は 2026-10-25 時点の検証結果（Phase 2・3 実装済みコード・テスト・README に基づく静的確認）。DB 結合テストは `RGA_TEST_DATABASE_URL` 未設定のため本環境では未実行。

- [x] Botが正常に起動し、Discordへ接続できる。※静的確認のみ（`main.py` の `main()`/`setup_hook`/`on_ready`、README の起動手順）。実機環境での起動・Gateway接続確認が未実施。
- [x] Ticket Toolでチケットが開かれた際に自動検知できる。（`main.py`: `on_ready` スキャン・`on_guild_channel_create`・`on_guild_channel_update` → `is_monitored_channel`、`tests/test_trigger.py`）
- [x] チケット情報とリマインダー予定がデータベースに保存される。（`database.py`: `ticket_reminders`/`reminder_deliveries` スキーマと `register()`）
- [x] 開設から14日後に、対象チケットのリマインダーが送信される。（`config.py` 既定 `RGA_REMINDER_VALUE=14`+`days`、`main.py` `reminder_loop`→`claim_due`→`_send_delivery`、`tests/test_messages.py`）
- [x] 14日以内にクローズされたチケットにはリマインダーを送信しない（クローズは画像添付またはキーワード完全一致、チャンネル削除で検知。`RGA_REMINDER_CANCEL_TRIGGER` で選択する）。（`main.py` `is_reminder_cancel_message`/`on_guild_channel_delete`、`database.py` `cancel()`、`config.py` `parse_cancel_trigger`、`tests/test_trigger.py` で両モード確認）
- [x] 同じチケットに対して通知が二重送信されない。（`database.py` `claim_due` の `FOR UPDATE SKIP LOCKED`＋`pending→sending` 遷移、`register` の `ON CONFLICT DO NOTHING`、送信前の `is_sending` 再確認）
- [x] Botの再起動後も予定が保持される。（PostgreSQL 永続化、`database.py` `initialize()` が `sending→pending` を復元。`tests/test_database.py` に対応テストあり）
- [x] 通知失敗時に原因をログから確認できる。（`main.py` `_record_failure` の `logger.error`、`database.py` `fail_delivery` の `last_error` 保存、失敗通知と `/rga failures` 一覧）
- [x] チケット内の申請画像を運営へ即時通知できる。（`main.py` `on_message`、`database.py` `application_image_notifications`）
- [ ] 保存期間を過ぎた終了済みデータを `python -m tools.purge` で削除できる。※本環境からは接続先DBに到達できず `--dry-run` 実行確認が未達（接続タイムアウト）。構造は静的確認済み（`tools/purge.py`、`database.py` `purge_old`: `sent`/`cancelled` のみ削除、`reminder_deliveries` は CASCADE）。
- [x] 秘密情報がリポジトリに含まれていない。（`.gitignore` に `.env`/`.setting`/`data/`、`git ls-files` では `.env.example`/`.setting.example` のみ追跡、記載値はプレースホルダ）
- [x] READMEに連携設定・起動・停止方法、バックアップと復旧手順が記載されている。（README.md: 環境変数・「Ticket Toolとの連携設定」「systemdによる運用」「データベース」節の `pg_dump`/`pg_restore`/復旧後確認手順）

## 12. 未決定事項

| 項目 | 決定内容 |
|---|---|
| タスク管理連携 | 共有TODOアプリ「トドTODO」（Hono + Neon + Vercel、`LIST_TOKEN` によるトークン認可）と連携する（2026-10-25 決定） |
| お問い合わせ自動分類 | チケット種別が多様化した時点で分類カテゴリ・分類ルール・振り分け先を確定 |

データ保存期間は90日（`RGA_RETENTION_DAYS`）とし、`python -m tools.purge` で削除する
方針に確定した。

## 13. 設計上の結論

RGA Assistantは、既存のTicket Toolをチケット管理の主体として利用し、チケット開設の検知と14日後のリマインダーを最優先で実装する。

チケット情報と通知予定を永続化し、重複通知の防止、クローズ済みチケットの除外、再起動後の復旧を実現する。

その後、講義スケジュールの通知、お問い合わせ自動分類、運営用タスク管理ツールとの連携を順次追加する。

**目標は、既存サービスを活用しながら、運営が対応漏れを把握しやすく、少ない管理負担で継続的に運用できる仕組みを構築することである。**
