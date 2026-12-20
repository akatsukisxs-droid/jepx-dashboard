# JEPX スポット市場ダッシュボード

日本卸電力取引所（JEPX）のスポット市場の取引結果を毎日取得し、価格とエリア間の値差を見える化する個人用ツールです。

## 仕組み

- `scripts/fetch_jepx.py`：JEPXサイトで公開されているスポット市場と非化石価値取引市場の年度別CSVを取得し、`data/raw/` にUTF-8で保存します。あわせてダッシュボード用の `docs/data/daily.json`（日別平均の全期間）と `docs/data/recent.json`（直近60日の30分値）を作ります。
- `.github/workflows/update.yml`：毎日11:00 JSTに上のスクリプトを実行し、変更があればコミットします。手動実行もできます。
- `scripts/fetch_occto_flow.js`：電力広域的運営推進機関（OCCTO）系統情報サービスの「情報ダウンロード」画面から、東北-東京間連系線（相馬双葉幹線）の連系線潮流実績（5分値）をヘッドレスChromeで取得し、`data/raw/occto_flow_tohoku_tokyo.csv` に追記します。画面の作りが変わると取得が止まることがあります（その場合もJEPXの更新は続きます）。
- `scripts/build_occto.py`：上のCSVから使用率（潮流実績÷運用容量）などを集計し、`docs/data/tie_flow.json` を作ります。
- `docs/`：GitHub Pagesで公開するダッシュボードです。

## 手元で動かす

```
python scripts/fetch_jepx.py        # 当年度だけ更新
python scripts/fetch_jepx.py --all  # 全年度を取り直す（初回のみ）
```

Python 3.10以上の標準ライブラリだけで動きます。OCCTOの取得にはNode.js 20以上とGoogle Chromeが必要です。

```
npm ci
node scripts/fetch_occto_flow.js                          # 前回の続きから昨日まで
node scripts/fetch_occto_flow.js 2025-04-01 2025-04-30    # 期間を指定
python scripts/build_occto.py
```

## 出典

データの出典：一般社団法人日本卸電力取引所（JEPX）<https://www.jepx.jp/>、電力広域的運営推進機関（OCCTO）系統情報サービス <https://www.occto.or.jp/>
JEPXサイトの[免責事項・著作権](https://www.jepx.jp/disclaimer/)に従い、出所を明示して利用しています。サイトへの負担を避けるため、取得は1日1回です。OCCTOは系統情報サービスへの過度なアクセスを控えるよう告知しているため、期間を分けて取得するときも間隔を空けています。
