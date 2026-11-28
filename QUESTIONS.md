# QUESTIONS（仕様確認バッチ）

`handover/ROADMAP.md` §6 に従い、作業中に生じた仕様上の確認事項と採用した保守的解釈を記録します。

---

## A1-Q1: リポジトリの公開範囲（現在 Private / 設計・指示書は Public）

- **質問**: `handover/antigravity-brief.md` A1 作業内容1 および `design-v2.md` §6・§8 では `ambient-walker` を Public リポジトリとすることが前提ですが、事前作成済みの `imim100913-cell/ambient-walker` は現在 `PRIVATE` 設定になっています。公開切り替えは所有者側で行われますでしょうか。
- **採用した保守的な解釈**: 既存リポジトリの可視性変更は影響の大きい管理操作のためエージェント側では変更せず、現状（Private）のままブランチ・ワークフローの構築を進めました（根拠：ROADMAP §6 優先順位④ 一般的な安全側）。
- **影響範囲**: Private の間は `raw.githubusercontent.com` のトークンなし取得や無料枠での GitHub Pages 公開、Actions 無料枠（月2,000分上限）に影響するため、フロントエンド実データ接続・常時稼働開始までに所有者側での Public 化が必要です。

## A1-Q2: `runs/` 配下の初期コミット済みファイル群の扱い

- **質問**: `handover/antigravity-brief.md` A1 作業内容1 では「`runs/` の大きな中間ファイルは含めず、`runs/test1/logs/` と `runs/atami-test1/logs/` の基準ログだけ残す」とありますが、所有者の初期コミット（`cec732c`）には `runs/test1/viewer.html`（79KB）、`runs/atami-test1/mapillary-coverage.json`（22KB）、各 `state.json`（約0.8KB）が含まれており、`design-v2.md` §10・`ROADMAP.md` §2/§8・`handover/codex-brief.md` B2 がこれらを検収・参考資産として参照しています。現状のまま保持してよいでしょうか。
- **採用した保守的な解釈**: 数MB級の大きな中間ファイルは既に除外されており、コミット済みのファイルはいずれも設計書§10・ROADMAP・トラックB指示書が明示参照する資産であるため、削除せずそのまま保持しました（根拠：優先順位① 設計書§10、③ 既存資産の維持）。
- **影響範囲**: `runs/test1/` および `runs/atami-test1/`（計約102KB）。トラックB（B2）が `runs/test1/viewer.html` をそのまま参照できます。

## A1-Q3: `walker.yml` 実行時の `--state` モードと A1/A2 の責務境界

- **質問**: `design-v2.md` §3-3 の `walker.yml` は `python engine/walker.py --state live/state.json --out live/`（`--area` 指定なし）を起動しますが、既存の `engine/walker.py` はステップ1の `--simulate` 専用でした。A1 時点での既定エリア解決と天気プロバイダの扱いは以下でよいでしょうか。
- **採用した保守的な解釈**: `state.json` の `area_id`（初期値は §10 決定に従い `"atami"`）から `areas/<area_id>/` を解決し、`area.json` のタイムゾーン（`Asia/Tokyo`, `+09:00`）の実時計で `run_until` を進める `--state` モードを実装しました。Open-Meteo hourly 取得（`past_days=3`＋障害フォールバック）は A2 の明示スコープであるため、A1 時点では既存の `FixtureWeather`（標準ライブラリのみ）を使用しています。既存の `--simulate` モードの出力は変更していません（根拠：優先順位① 設計書§9・§10、② 設計書§3-3/§4-1、③ 既存コードの挙動）。
- **影響範囲**: `engine/walker.py`、`engine/sim.py`、`engine/weather.py`、および `data` ブランチの初期 `state.json`。A2 では天気プロバイダを差し替えるだけで実気象へ移行できます。

## A1-Q4: §3-1 ディレクトリ構成における `docs/` の扱い

- **質問**: A1 完了条件に「main 側のファイル構成が §3-1 と一致する」とある一方、`ROADMAP.md` §4 および `antigravity-brief.md` 冒頭で「フロント（`docs/`）はトラックBの担当なので触らない」と規定されています。A1 では `docs/` を未作成のままにしてよいでしょうか。
- **採用した保守的な解釈**: トラック分担の境界ルールに従い、`docs/` には一切触れずトラックB（B1）での作成に委ねました（根拠：ROADMAP §4 トラック分担）。
- **影響範囲**: `docs/` のみ。トラックBのブランチとマージ競合しません。

## A1-Q5: `agent/a1` マージ前の GitHub Actions `workflow_dispatch` 実行制約

- **質問**: `ROADMAP.md` §5 では「`main` と `data` へ直接 push しない。成果は PR で `main` に戻す」と定められていますが、GitHub Actions の仕様上、新規ワークフロー（`.github/workflows/walker.yml`）がデフォルトブランチ（`main`）に一度も存在しない状態では `/actions/workflows` に登録されず（`total_count: 0`）、`workflow_dispatch` を API／UI から起動できません。PR マージ後に手動実行確認を行う手順でよいでしょうか。
- **採用した保守的な解釈**: ブランチ規律（`main` 直接 push 禁止・PR 経由）を優先して `main` は変更せず、同一構成の Ubuntu 24.04 + Python 3.12（`-I -S` 純粋標準ライブラリ）環境上で `walker.yml` と同一の2クローン構成（本体＋`live/` に `data` ブランチ）を用いた連続実行リハーサルで動作を検証しました（根拠：ROADMAP §5 ブランチ規律、§6 優先順位④ 一般的な安全側）。
- **影響範囲**: PR（`agent/a1` → `main`）のマージ直後に GitHub 上で `walker.yml` が有効化され、`workflow_dispatch` 2回連続実行および cron 定期実行が稼働可能になります。

---

## A2-Q1: 26時間停止→再開時の `gap` 発火条件（`steps < 200` と時間幅の関係）

- **質問**: `handover/antigravity-brief.md` A2 の完了条件に「26時間分の停止を挟んだ再開テストで、未来イベントの先出しがなく、gap が記録され、simulated_until が現在時刻に一致する」とある一方、設計書 §9 P4・§5-1・A2 作業内容1では追いつきループ条件が `while next_boundary <= now and steps < 200`（かつ §9 P4 で数日停止からの再開を賄うため Open-Meteo `past_days=3`）と定義されています。境界イベント駆動では1日あたり約30〜35境界のため、既定値 `MAX_STEPS=200` では26時間停止（約32〜40境界）は1サイクルで全期間を追いつき切り、`gap` に到達するのは約6日超の停止時となります。時間ベースの別上限（例：24時間）を追加すべきか、`steps < 200` のみを上限とすべきか。
- **採用した保守的な解釈**: 優先順位①（設計書 §9 P4 の `while next_boundary <= now and steps < 200` および `past_days=3` による数日停止の追いつき仕様）・②（§5-1 の `if steps == 200 に達した: 残り期間は gap`）・③（既存 `engine/walker.py` の `MAX_STEPS = 200`）に従い、既定の追いつき上限は `steps < 200` のみとし、時間ベースの別上限は追加しません（追加すると `past_days=3` で数日分を追いつく設計と矛盾し、行動ルールの数値不変更方針にも触れるため）。自己検証では CLI に検証用 `--max-steps` を用意し、(1) 既定 `MAX_STEPS=200` での26時間停止→再開（`past_days=3` 天気で全追いつき・未来先出しなし）、(2) 26時間停止＋ステップ上限到達時の `gap` 記録と次サイクル再開、(3) 既定 `MAX_STEPS=200` での長期停止（200境界超）→ `gap` 記録と次サイクル再開、の3通り全てを検証しました。
- **影響範囲**: `engine/walker.py`（`run_until`・`--max-steps`）、`engine/sim.py`（`make_gap`）。

## A2-Q2: 実時間モードと加速モードのタイムスタンプ表記（タイムゾーンオフセットの有無）

- **質問**: 設計書 §4-1 / §4-2 の例では `2026-11-28T12:30:00+09:00` のようにタイムゾーンオフセット付き ISO8601 表記となっている一方、既存の加速シミュレーション出力（`runs/test1/`、`runs/atami-test1/`）はオフセットなし（`2026-11-28T06:53:00`）であり、A2 完了条件で `runs/test1/` のハッシュ一致が求められています。両モードの時刻表記をどう統一・使い分けるべきか。
- **採用した保守的な解釈**: 優先順位②（設計書 §4-1 / §4-2 のオフセット付き表記および `area.json` の `timezone: "Asia/Tokyo"`）と③（既存コードと基準ログのハッシュ互換、および A1 の `data` ブランチ初期 `state.json`）を両立させるため、実時間モードでは街パックの `timezone`（`Asia/Tokyo` → `+09:00`）付き ISO8601 を出力し（入力 `state.json` にオフセットなし時刻があった場合も同タイムゾーンとして正規化して読み込む）、`--simulate` 加速モードでは既存のオフセットなし表記を維持して `runs/test1/`・`runs/atami-test1/` の決定性ハッシュを完全保持します。
- **影響範囲**: `engine/walker.py`、`engine/sim.py`、実時間稼働時の `state.json` および `logs/YYYY-MM-DD.jsonl`。

## A2-Q3: 実時間モード初回起動時の初期状態と、初回天気API障害時のフォールバック値

- **質問**: (1) `state.json` 未作成時、または §4-1 の最小フィールドのみを持つ初期 `state.json`（内部補助キー `boundary_at` 等が未設定）から実時間モードを起動した場合の初期境界をどう設定するか。(2) 初回起動時（`data` ブランチ初期状態のように `state.weather_now` が `null`）に Open-Meteo API が到達不能だった場合、§5-1「前回値の継続（天気）」の対象が存在しないがどの値へフォールバックすべきか。
- **採用した保守的な解釈**: 優先順位②（§5-1「state を読む（なければ初期状態＝自宅で就寝中）」）・③（既存 `Sim.new_state`・A1 の `data` ブランチ初期 `state.json`・`FixtureWeather`）・④（安全側）に従い、(1) `state.json` 未作成時は当日 `00:00:00+09:00` の自宅就寝状態から現在時刻まで追いつき、既存 `state.json` に内部補助キーが欠けている場合は `simulated_until` と `status` から安全側に補完します。(2) 天気API失敗時は `state.weather_now` が有効なら前回値を継続し、`null` の初回のみ既存の `FixtureWeather`（時間帯別固定プロファイル）へフォールバックして終了コード `0` で完走させます。
- **影響範囲**: `engine/walker.py`（`normalize_input_state`・`run_realtime`）、`engine/weather.py`（`OpenMeteoWeather`）。

## A2-Q4: `home_node` と同一ノードにスナップされた POI からの帰宅処理

- **質問**: 熱海パック（`areas/atami/poi.json`）には `home_node`（`"3593847018"`）と同一のグラフノードにスナップされた POI が3件（薬局・食堂・小さな店）存在します。外出先からそれらに立ち寄った後に帰宅が選ばれた場合、従来の `_plan_leg_home` は `distance_m: 0.0`・所要時間1秒（実効速度 `0.000 km/h`）の `depart` を出力し、`verify_log.py` の速度整合チェック b（3.5〜4.5 km/h）およびフロントの2点以上 `route` 前提に違反します。どう扱うべきでしょうか。
- **採用した保守的な解釈**: 外出候補選択の重みや数値は変更せず（既存の熱海初日・真鶴3日分のハッシュを完全保持するため）、`w["node_id"] == home_node` の状態で帰宅する際は距離0mの移動レグを作らず即座に `home` イベントを発火して在宅状態へ遷移させます（根拠：優先順位② 設計書§7 不変条件 a〜e の維持、③ 既存基準ログの決定性ハッシュ維持）。
- **影響範囲**: `engine/sim.py`（`_plan_leg_home`）。`verify_log.py` の a〜e および `docs/walk-map.js` の `traceLog` と整合します。
