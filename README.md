# ambient-walker

実在の街（熱海）・実時刻・実気象に同期して、AIの仮想歩行者が街を歩き続ける個人向けアンビエント観察アプリ。

コード側の決定的ステートマシンが徒歩グラフ上の移動・滞在・起床就寝・気象ルールを制御し、GitHub Actions（30分間隔）で `data` ブランチへ状態を保存、GitHub Pages（`docs/`）から静的に表示します。実行系は Python 標準ライブラリのみで動作し、POI は実店舗名を持たず種別表記のみに匿名化されています。

## ディレクトリ構成

```text
/
├─ engine/              # 歩行エンジン（walker.py, sim.py, graph.py, weather.py, verbalize.py）
├─ tools/               # 街パック生成（build_area.py）・ログ不変条件検証（verify_log.py）等
├─ areas/               # 街パック（atami/, manazuru-test/）
├─ docs/                # GitHub Pages 配信元フロントエンド
├─ .github/workflows/   # 定期歩行ジョブ（walker.yml）・保守雛形（maintenance.yml）
├─ ATTRIBUTION.md       # データ出典・ライセンス帰属表示
└─ design-v2.md         # 設計正本（§9 パッチ v2.1・§10 決定が優先）
```

## ブランチ構成

- `main`: エンジン・街パック・フロントエンド・ワークフロー定義
- `data`（orphan ブランチ）: 実行状態（`state.json`）および日次ログ（`logs/YYYY-MM-DD.jsonl`）。`walker.yml` ワークフローのみが更新

## ローカル実行・検証

```bash
# 追いつき実行（実時計）
python3 engine/walker.py --state live/state.json --out live/

# 加速シミュレーション（例：熱海1日分）
python3 engine/walker.py --area areas/atami --simulate 2026-11-28 --days 1 --tick 1min --out /tmp/atami-run

# ログ不変条件チェック（a〜e）
python3 tools/verify_log.py --area areas/atami --run-dir /tmp/atami-run --dates 2026-11-28
```

## ドキュメント

- 設計正本: [`design-v2.md`](design-v2.md)
- 作業引き継ぎロードマップ: [`handover/ROADMAP.md`](handover/ROADMAP.md)

## クレジット・ライセンス帰属

- 地図・道路・POIデータ: **© OpenStreetMap contributors**（ODbL）
- 気象データ: **Weather data by Open-Meteo.com**（CC BY 4.0）
- 詳細な帰属表示とライセンス条件は [`ATTRIBUTION.md`](ATTRIBUTION.md) を参照してください。
