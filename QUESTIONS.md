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
