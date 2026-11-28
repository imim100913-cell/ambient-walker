"""文章化層（設計書 §5-3）。

verbalize(event) -> str のテンプレート実装。ステップ1ではこれが唯一の実装で、
文体の基準（グラウンドトゥルース）になる。短く乾いた文だけを出す。
入力は確定済みイベント（時刻・場所種別・天気・距離）のみ。

KIND_LABELS が種別→表示名の唯一の辞書。ログの place 表記は
この辞書と「自宅」からしか生成されない（verify_log.py の構造チェック対象）。
"""

KIND_LABELS = {
    "cafe": "喫茶店",
    "restaurant": "食堂",
    "fast_food": "ファストフード店",
    "bakery": "パン屋",
    "bookstore": "本屋",
    "convenience_store": "コンビニ",
    "supermarket": "スーパー",
    "vending_machine": "自販機",
    "bench": "ベンチ",
    "park": "公園",
    "shrine": "神社",
    "temple": "寺",
    "library": "図書館",
    "post_office": "郵便局",
    "pharmacy": "薬局",
    "station": "駅",
    "viewpoint": "展望スポット",
    "harbor": "港",
    "beach": "海岸",
    "shop": "小さな店",
}

HOME_LABEL = "自宅"


def label_for(kind):
    if kind == "home":
        return HOME_LABEL
    return KIND_LABELS[kind]


def _hhmm(ts):
    return ts[11:16]


def verbalize(event):
    t = _hhmm(event["ts"])
    etype = event["type"]
    if etype == "wake":
        return f"{t} 起きた。"
    if etype == "depart":
        return f"{t} {event['from']}を出た。{event['to']}まで歩く。"
    if etype == "arrive":
        return f"{t} {event['place']}に着いた。"
    if etype == "home":
        return f"{t} 自宅に戻った。"
    if etype == "sleep":
        return f"{t} 就寝。"
    if etype == "gap":
        return f"{event['from_ts'][11:16]}から{t}まで記録なし。"
    return f"{t} {etype}。"
