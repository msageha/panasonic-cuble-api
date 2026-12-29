# Panasonic cuble API

[![CI](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml/badge.svg?event=pull_request)](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml)

Panasonic のドラム式洗濯機 **cuble** の状態 (運転の状態・工程・コース・残り時間・扉・洗剤の残量など) を HTTP で読む REST サーバーと、ブラウザで使う web UI です。運転の開始・予約、わが家流コースの登録、洗剤・柔軟剤の自動投入の設定 (銘柄・量・すすぎの回数) も、web UI と API からできます。Prometheus に記録させると、いつ・どのコースを・どれだけ運転したかの記録も見られます。

洗濯機は LAN に API を開いておらず、Panasonic のクラウドとだけ通信します。このサーバーは、公式アプリ「スマホで洗濯」が使うクラウドの API から、アプリと同じ Panasonic のアカウント (CLUB Panasonic) で状態を読み、設定を変えます。洗濯機を「スマホで洗濯」アプリに登録してあることが前提です。

```mermaid
flowchart LR
    browser["ブラウザ (web UI)"] -- "HTTP /static/*・/api/*" --> server["このサーバー"]
    client["クライアント<br>(curl・Home Assistant など)"] -- "HTTP /api/*" --> server
    server -- HTTPS --> cloud["Panasonic のクラウド"]
    unit["cuble"] -- 状態 --> cloud
    cloud -- 運転の操作・設定 --> unit
    prometheus["Prometheus (任意)"] -- "GET /api/metrics" --> server
    server -- "GET /api/v1/query (洗濯の記録)" --> prometheus
```

## 起動

[mise](https://mise.jdx.dev/) を使います。このリポジトリを clone し、そのディレクトリで次を実行します。

```sh
mise trust     # 初回だけ。このディレクトリの mise.toml を信頼する
mise install   # ツールと Python・web UI の依存を入れ、git hooks を登録する
```

### ログイン

サーバーは、`fnox.toml` に暗号化して置いた Panasonic のアカウントのメールアドレスとパスワード (`CUBLE_USER_ID`・`CUBLE_PASSWORD`) で、クラウドの API を最初に呼ぶ要求のときにログインし、得た token をメモリにだけ持ちます。`mise run dev` と `mise run run-image` は、fnox で復号した値を環境変数で渡します (復号に要るものと値の入れ方は [docs/development.md の「secret」](docs/development.md#secret))。ほかの方法で起動するときは、この 2 つの環境変数を渡します。

値が無いときは、サーバーは起動に失敗して終了します。ログインしてみるまで値の誤りは分からないので、起動の後に `GET /api/appliances` などで確かめてください。

ログインした後は、access token の期限が近づくと refresh token で更新し、refresh token が失効していればログインし直します。どちらも終わるのを待たずに今の access token を期限まで使うので、遅れたり失敗したりしても、期限までの要求には影響しません。更新が一時的な理由で失敗したら、次に試すまで 1 分空けます。その間に token の期限が切れていれば 503 を返し、`Retry-After` に次に試すまでの秒数を入れます。

クラウドが期限の前に access token を拒否 (401) したときは、同じように更新して、同じ要求を 1 回だけ送り直します (次に更新を試すまで空けている間なら、送り直さずに 503 を返します)。得て 5 分たたない token が拒否されたときは、更新しても直らないとみて、更新せずに 502 を返します。

ログインは、要求が集中しても一度に 1 回だけ行います。ログインの失敗が続くと Auth0 がアカウントをブロックするので、失敗したら次のように試行を抑えます。

- Auth0 がログインを拒否したとき (値が誤っている・パスワードが変わった、CAPTCHA を求めた等): API は 500 を返し、以後はログインを試さずに 500 を返し続けます。値を直してサーバーを起動し直してください。
- ログインが一時的な理由で失敗したとき (Auth0 につながらない・429 などのエラーを返した・期限までに応答しない): API は 502 か 504 を返します。次にログインを試すまで 1 分空け、その間の要求には Auth0 に送らずに 503 を返し、`Retry-After` に次に試すまでの秒数を入れます。失敗が続くたびに間隔を倍にし、最大 1 時間まで延ばします。

どの失敗も、理由をサーバーの標準エラー出力に記録します。503 を返す間の応答には理由が入らないので、ログで確かめてください。

### サーバーの起動

| 起動方法                          | コマンド                                     | アクセスできる範囲                            |
| --------------------------------- | -------------------------------------------- | --------------------------------------------- |
| ソースから (ソースの変更で再起動) | `mise run build-web` の後に `mise run dev`   | 起動したマシンだけ (`127.0.0.1`)              |
| Docker (Docker が必要)            | `mise run run-image` (image の build も行う) | LAN 内のほかの機器からも (ホストの port 8000) |

起動したら http://127.0.0.1:8000/ で web UI を開けます。http://127.0.0.1:8000/docs (Swagger UI) では全 endpoint を試せます。

IP アドレスと `localhost` 以外の名前 (`cuble.local` や、ほかのコンテナから見たコンテナ名など) で接続するなら、その名前を環境変数 `ALLOWED_HOSTS` に `,` 区切りで書きます (port と scheme は付けない)。設定していない名前の要求には 400 を返します (理由は「[注意](#注意)」)。`mise run dev`・`mise run run-image` は、起動した環境の `ALLOWED_HOSTS` をそのまま渡します。

### endpoint

| endpoint                                                                                         | 内容                                                                                        |
| ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| `GET /api/health`                                                                                | サーバーが応答できること (クラウドには問い合わせない)                                       |
| `GET /api/appliances`                                                                            | アカウントに登録した洗濯機の一覧 (ID・名前・品番・購入情報・機能)                           |
| `GET /api/appliances/{appliance_id}/status`                                                      | 今の状態の要約と、機器が返したすべての property の値と意味 (`live=true` で機器から直接読む) |
| `GET /api/appliances/{appliance_id}/model`                                                       | 機種の仕様 (扱う property と、その値の意味)                                                 |
| `GET /api/appliances/{appliance_id}/runs`                                                        | 洗濯の記録 (`range` の期間の運転の開始・終了・時間・コース。「[洗濯の記録](#洗濯の記録)」)  |
| `GET /api/metrics`                                                                               | 洗濯機ごとの運転中かとそのコース (Prometheus の text format)                                |
| `GET /api/appliances/{appliance_id}/notices`                                                     | アプリの「お知らせ」(`offset`・`limit` で範囲を指定する)                                    |
| `POST /api/appliances/{appliance_id}/notices/read`                                               | お知らせを既読にする                                                                        |
| `GET /api/appliances/{appliance_id}/courses`                                                     | コースの一覧 (アプリから始められるか・予約で空ける時間・わが家流の設定を指定できるか)       |
| `POST /api/appliances/{appliance_id}/operation`                                                  | 運転の開始・予約、予約した運転の即時の開始、予約の取り消しと終了時刻の変更                  |
| `GET /api/appliances/{appliance_id}/courses/{course_code}/my-home-options`                       | わが家流の設定 (洗い・すすぎ・脱水・乾燥等) で選べる項目と値                                |
| `GET`・`POST /api/appliances/{appliance_id}/courses/{course_code}/my-home-courses`               | 登録したわが家流コースの一覧・登録                                                          |
| `PUT`・`DELETE /api/appliances/{appliance_id}/courses/{course_code}/my-home-courses/{course_id}` | わが家流コースの変更・削除                                                                  |
| `GET /api/supply-brands`                                                                         | 洗剤・柔軟剤の自動投入に設定できる銘柄の一覧                                                |
| `POST /api/appliances/{appliance_id}/supply-settings`                                            | 洗剤・柔軟剤の自動投入の銘柄と量、すすぎの回数を変える                                      |

`appliance_id` は `/`・`+`・`=` を含みうるので、パスに入れるときは URL encode します。

```sh
curl -s http://127.0.0.1:8000/api/appliances   # appliance_id を確かめる
curl -s "http://127.0.0.1:8000/api/appliances/<URL encode した appliance_id>/status"
```

`status` の要約の例 (乾燥の運転中。`properties` は省略):

```json
{
  "state": "running",
  "stage": "運転中・乾燥・送風工程",
  "progress": "乾燥中",
  "course_code": "A1",
  "course": "おまかせ",
  "course_kind": "drying",
  "remaining_minutes": 58,
  "washing_remaining_minutes": 58,
  "drying_remaining_minutes": 58,
  "step_remaining_minutes": 58,
  "rinse_times": 1,
  "door_open": false,
  "remote_control_allowed": false,
  "child_lock": false,
  "error_code": null,
  "reservation_start_in_minutes": null,
  "reservation_finish_in_minutes": null,
  "detergent": {
    "mode": "標準",
    "brand": "アタックゼロ ジドウトウニュウ",
    "brand_id": null,
    "amount_ml": 6,
    "tank_low": false
  },
  "softener": {
    "mode": "標準",
    "brand": "ハミング消臭実感 自動投入専用",
    "brand_id": "10351",
    "amount_ml": 5,
    "tank_low": false
  }
}
```

`state` は `off`・`unavailable`・`error`・`running`・`paused`・`finished`・`reserved`・`waiting`・`unknown` のいずれかです。機器は運転していないときも最後のコース・工程・残り時間を返し続けるので、要約では、電源が切れている・通信できない (`off`・`unavailable`) ときはコースと工程を、運転中 (`running`) でないときは `progress` を、運転中・一時停止中 (`paused`) でないときは残り時間を `null` にします。`properties` には、機器が値を返した ECHONET Lite 形式の property (番号・名前・16 進の値・値の意味) がすべて入ります。名前と値の意味は、クラウドが返す機種の仕様から引くので、仕様に無い property では `null` です。要約は、機器が想定と違う形式の値を返した項目も `null` にするので、元の値は `properties` で確かめます。

`detergent`・`softener` の `brand` は、銘柄の一覧 (`GET /api/supply-brands`) にある銘柄ならその商品名、無ければ本体の表示のままです。クラウドから一覧を読めないときも本体の表示のまま返し、`brand_id` を `null` にします。

### 運転を始める・予約する

`POST /api/appliances/{appliance_id}/operation` の `action` で操作を選びます。運転の開始・予約は、本体で遠隔操作を許可している (本体の「遠隔」が点灯している) ときだけ受け付けます。

```sh
# コースの code を確かめる
curl -s "http://127.0.0.1:8000/api/appliances/<URL encode した appliance_id>/courses"
# おまかせ (洗濯～乾燥) を予約する (終了時刻は、今から 24 時間後より前にする)
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"action": "start", "course_code": "21", "finish_at": "2026-12-23T07:00:00+09:00"}' \
  "http://127.0.0.1:8000/api/appliances/<URL encode した appliance_id>/operation"
```

操作の種類、受け付ける機器の状態、予約の終了時刻の規則、わが家流コースの使い方は [docs/operation.md](docs/operation.md) にあります。

### 洗剤・柔軟剤の設定を変える

銘柄は `GET /api/supply-brands` の一覧 (Panasonic のクラウドが返す、公式アプリと同じ一覧) から `id` で選びます。量は銘柄ごとに決まっていて、`amount_adjustable` が `true` の「その他」の銘柄にだけ `amount_ml` (3〜30 ml) を指定できます。省いた項目 (`detergent`・`softener`・`rinse_times`) は今の設定のまま変えません。

```sh
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"detergent": {"brand_id": "290981", "amount_ml": 12}, "rinse_times": 1}' \
  "http://127.0.0.1:8000/api/appliances/<URL encode した appliance_id>/supply-settings"
```

機器が設定を受け付けると 204 を返します。銘柄を変えると、公式アプリと同じく投入モードも変わります (「未設定」なら手動投入、ほかの銘柄なら設定した量での自動投入)。本体で選べる銘柄の一部は一覧に無いので、本体で設定した銘柄は、この API で同じ銘柄に設定し直せないことがあります。一覧に無い銘柄・量を指定できない銘柄への量の指定・機種が書けない設定には、機器へ送らずに 422 を返します。504 のときは機器に設定が届いたかが分からないので、`status` で確かめます。

クラウドの API がエラーを返したときや、つながらないときは 502、期限までに応答しないときは 504 を返します。クラウドに問い合わせる endpoint は、問い合わせが何回続いても 25 秒で打ち切って 504 を返します。打ち切った後も、その要求が始めた token の更新とログインは最後まで行い、その結果 (ログインの拒否や、次に試すまでの間隔を含む) を後の要求に使います。

### 洗濯の記録

このサーバーは記録を保存しません。`/api/metrics` が洗濯機ごとの今の運転の様子を Prometheus の text format で返すので、Prometheus にそれを scrape させ、その Prometheus の URL を環境変数 `PROMETHEUS_URL` (例: `http://prometheus:9090`) に設定すると、`/api/appliances/{appliance_id}/runs` と web UI の「洗濯の記録」がその記録から運転を読みます。`PROMETHEUS_URL` が無ければ `runs` は 404 を返し、web UI は記録の欄を出しません (ほかの機能はそのまま使えます)。`mise run dev`・`mise run run-image` は、起動した環境の `PROMETHEUS_URL` をそのまま渡します。

```yaml
# Prometheus の scrape の設定の例
scrape_configs:
  - job_name: cuble
    scrape_interval: 1m
    metrics_path: /api/metrics
    static_configs:
      # このサーバー。名前で指すなら、その名前を ALLOWED_HOSTS に書く
      - targets: ["192.168.1.10:8000"]
```

| メトリクス        | 内容                                                                                                                                                                                                                                                                                                                                          |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `cuble_operating` | 運転中 (一時停止中を含む) なら 1 で、ラベル `course_code`・`course`・`course_kind` にコースを持つ。運転していなければ 0。どちらもラベル `appliance_id` で洗濯機を示す。通信できない・運転の状態が分からない・異常が起きている (`status` の `state` が `unavailable`・`unknown`・`error`) ときは、運転が続いているかを判定できないので出さない |

scrape のたびに、アカウントの洗濯機の一覧と各洗濯機の状態をクラウドから読みます。クラウドから読めないときは `/api/metrics` が 5xx を返すので、その scrape は失敗します (Prometheus の `up` が 0 になる)。

`runs?range=7d` (`range` は `24h`・`7d`・`30d`) は、その期間に運転していた運転を始まりの新しい順に返します。運転は、運転中と記録した sample の連なりで、時刻は scrape した時刻なので、実際の開始・終了より最大で scrape の間隔だけ遅れます。scrape の間隔は 10 分より短くしてください。sample が 10 分以上空くと、その間は記録が途切れたものとして運転を区切ります。異常で止まった間も sample を出さないので、運転の途中で異常が起きても、その前後の運転中の sample の間が 10 分より短ければ 1 回の運転のままで、10 分以上空くと、終わりの分からない運転と復帰した後の運転に分かれます。

```json
{
  "course_code": "21",
  "course": "おまかせ",
  "course_kind": "washing_and_drying",
  "started_at": "2026-12-22T09:01:00Z",
  "ended_at": "2026-12-22T11:47:00Z",
  "ongoing": false,
  "duration_minutes": 166
}
```

`ended_at` は運転していないか、別のコースで運転中と記録した最初の時刻です。今も運転中 (`ongoing` が `true`) のときと、運転中のまま記録が途切れて終わりが分からないときは `null` で、`duration_minutes` (分単位で切り捨て) は運転中と記録した最後の時刻までの長さです。運転はラベル `appliance_id` だけで探し、job などほかのラベルを区別しないので、scrape の設定を変えても記録がつながります。遡れる期間は Prometheus の保持期間までで、期間の始まりの 12 時間より前に始まった運転は、その時刻からの運転として扱います。

`runs` の 502 / 504 は、Panasonic のクラウドではなく Prometheus の失敗です (502 はエラーの応答・一部の記録を読めなかった応答 (`warnings` 付きの応答)・解釈できない応答、504 は接続できないか期限までに応答しない)。`PROMETHEUS_URL` と Prometheus の状態を確かめてください。応答の `detail` には、`PROMETHEUS_URL` に置いた認証情報を出さないよう Prometheus のエラーの文を入れず、サーバーの標準エラー出力に記録します。

## 注意

- 認証はありません。Docker で起動したこのサーバーは、LAN 内の誰でも呼び出せ、洗濯機の状態と、アプリで登録した購入情報・届いたお知らせを読み、運転を始め・予約し、わが家流コースと洗剤・柔軟剤の自動投入の設定を変えられます。本体で遠隔操作を許可している間は、洗濯機が LAN 内からの要求で動き出すことを前提に置き場所と運用を決めてください。LAN の外に公開するときは、認証を持つ reverse proxy を手前に置き、このサーバーの port には proxy からしか届かないようにしてください。web UI は `/static/` と `/api/` をホストの直下に置く前提なので、proxy ではパスを前置せずに公開してください。
- IP アドレス・`localhost`・`ALLOWED_HOSTS` のどれでもないホスト名の要求を断るのは、DNS rebinding (攻撃者のドメインをこのサーバーの IP アドレスに向け、LAN 内のブラウザで開いた攻撃者のページから、このサーバーを同じ origin として操作する攻撃) を防ぐためです。reverse proxy を置くときは、`Host` をブラウザが送ったまま転送し (nginx なら `proxy_set_header Host $http_host;`)、その公開名を `ALLOWED_HOSTS` に書いてください。proxy が `Host` を upstream の名前や IP アドレスに書き換えると (nginx の既定)、このサーバーは、攻撃者のドメインで proxy に届いた要求を見分けられません。

## 開発

作業は main から切ったブランチで行い、PR で merge します。commit message は [Conventional Commits](https://www.conventionalcommits.org/) で書きます。コードの構成・ツール・CI・依存の更新・GitHub の設定は [docs/development.md](docs/development.md) にあります。

検査は `mise run <task>` で実行します。タスクの一覧は末尾の「[タスク](#タスク)」にあります。

## 免責 / Disclaimer

本プロジェクトは**パナソニック非公式**で、パナソニック株式会社とは関係ありません。

- 自分が管理する機器にだけ使ってください。
- 本ソフトウェアは現状有姿 (AS IS) で提供し、いかなる保証もありません。

## License

Copyright (C) 2026 Mizuki Sango (msageha)

[AGPL-3.0-only](LICENSE) で公開しています。配布するときは、著作権表示 (Web UI の権利の表示を含む) を残し、受け取る人にソースコードを同じライセンスで提供する必要があります。改変版をネットワーク越しに使わせるときも、使う人にソースコードを同じように提供する必要があります。

## タスク

`mise run <task>` で実行します。

<!-- 次のタスク一覧は mise.toml のタスクの定義から mise run docs が生成する (commit 時の hook も実行する)。手で編集しない -->
<!-- dprint-ignore-start -->
<!-- mise-tasks -->
## `build-image`

- **Usage:** `build-image`

Docker イメージ panasonic-cuble-api:latest を build する

## `build-web`

- Depends: openapi-client

- **Usage:** `build-web`

web UI をビルドし、API が /static/ で配信する api/src/api/static に置く

## `check-image`

- Depends: build-image

- **Usage:** `check-image`

Docker イメージを build し、read-only・capability なしで、ID とパスワードが無ければ起動に失敗することと、/api/health と web UI が応答することと、知らないホスト名の要求を断ることを確かめる (CI の image job と同じ)。Panasonic のクラウドには接続しない

## `clean`

- **Usage:** `clean`

キャッシュを削除する

## `dev`

- **Usage:** `dev`

API の開発サーバーを http://127.0.0.1:8000 で起動する。ソースを変えると自動で再起動する

## `dev-web`

- Depends: openapi-client

- **Usage:** `dev-web`

web UI の開発サーバーを http://127.0.0.1:4321/static/ で起動する。/api への要求は mise run dev のサーバーへ送る

## `docs`

- **Usage:** `docs`

README.md のタスク一覧を mise.toml から生成し直す

## `format`

- **Usage:** `format`

API の Python のファイルを整形し、import を並べ替える

## `format-web`

- Depends: install-web

- **Usage:** `format-web`

web UI のファイルを整形し、import と CSS のプロパティを並べ替える

## `install-web`

- **Usage:** `install-web`

web UI の依存を web/pnpm-lock.yaml どおりに入れる。web UI のタスクが先に実行する

## `lint`

- **Usage:** `lint`

API の Python の lint と整形 (ruff)、モジュール間の依存の向き (import-linter)、型 (ty) を検査する

## `lint-web`

- Depends: openapi-client

- **Usage:** `lint-web`

web UI の型 (astro check)、lint と整形 (biome) を検査する

## `openapi-client`

- Depends: install-web

- **Usage:** `openapi-client`

API の OpenAPI から、web UI が API を呼ぶ関数と型 (web/src/api/generated.ts) を orval で生成する。web UI の検査・build・開発サーバーが先に実行する

## `pre-commit`

- **Usage:** `pre-commit`

全ファイルに pre-commit の hook を実行する (CI の prek job と同じ検査)

## `run-image`

- Depends: build-image

- **Usage:** `run-image`

Docker イメージを build し、root filesystem を read-only にして capability をすべて外した状態で port 8000 で起動する。環境変数 PROMETHEUS_URL・ALLOWED_HOSTS を設定していれば渡す
<!-- /mise-tasks -->
<!-- dprint-ignore-end -->
