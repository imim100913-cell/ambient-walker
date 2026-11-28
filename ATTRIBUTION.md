# 帰属表示・ライセンス（Attribution）

本プロジェクト（`ambient-walker`）は、以下のオープンデータおよび外部サービスを利用しています。

## 1. 地図・道路網・POI データ

**© [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors**

- 本リポジトリの `areas/` 配下に収録されている街パックデータ（`graph.json`、`roads.svg`、`poi.json`、`map_meta.json` 等）は、OpenStreetMap のデータから抽出・加工した派生データベースであり、[Open Data Commons Open Database License (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/) の下で提供されます。
- 匿名化およびプライバシー配慮のため、OpenStreetMap 由来の固有名詞（`name` タグ等）は街パック生成時に完全削除しており、施設種別（`cafe`、`park`、`bench` 等）と座標・徒歩ネットワークのみを保持しています。

## 2. 気象データ

**[Weather data by Open-Meteo.com](https://open-meteo.com/)**

- 気象データ（気温・天気コード・降水量・風速）は [Open-Meteo](https://open-meteo.com/) API により提供され、[Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/) ライセンスの下で利用しています。
