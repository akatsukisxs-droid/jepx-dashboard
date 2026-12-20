# JEPX スポット市場ダッシュボード

日本卸電力取引所（JEPX）のスポット市場の取引結果を毎日取得し、価格とエリア間の値差を見える化する個人用ツールです。

## 仕組み

- `scripts/fetch_jepx.py`：JEPXサイトで公開されている年度別CSVを取得し、`data/raw/` にUTF-8で保存します。あわせてダッシュボード用の `docs/data/daily.json`（日別平均の全期間）と `docs/data/recent.json`（直近60日の30分値）を作ります。
- `.github/workflows/update.yml`：毎日11:00 JSTに上のスクリプトを実行し、変更があればコミットします。手動実行もできます。
- `docs/`：GitHub Pagesで公開するダッシュボードです。

## 手元で動かす

```
python scripts/fetch_jepx.py        # 当年度だけ更新
python scripts/fetch_jepx.py --all  # 全年度を取り直す（初回のみ）
```

Python 3.10以上の標準ライブラリだけで動きます。

## 出典

データの出典：一般社団法人日本卸電力取引所（JEPX）<https://www.jepx.jp/>
JEPXサイトの[免責事項・著作権](https://www.jepx.jp/disclaimer/)に従い、出所を明示して利用しています。サイトへの負担を避けるため、取得は1日1回です。
