# Panasonic cuble API

[![CI](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml/badge.svg?event=pull_request)](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml)

Panasonic のドラム式洗濯機 **cuble** の状態 (運転の状態・工程・コース・残り時間・扉・洗剤の残量など) を HTTP で読む REST サーバーと、ブラウザで使う web UI です。洗濯機の状態を変える操作はできません。

洗濯機は LAN に API を開いておらず、Panasonic のクラウドとだけ通信します。このサーバーは、公式アプリ「スマホで洗濯」が使うクラウドの API から、アプリと同じ Panasonic のアカウント (CLUB Panasonic) で状態を読みます。洗濯機を「スマホで洗濯」アプリに登録してあることが前提です。

```mermaid
flowchart LR
    browser["ブラウザ (web UI)"] -- "HTTP /static/*・/api/*" --> server["このサーバー"]
    client["クライアント<br>(curl・Home Assistant など)"] -- "HTTP /api/*" --> server
    server -- HTTPS --> cloud["Panasonic のクラウド"]
    unit["cuble"] -- 状態 --> cloud
```

## 起動

[mise](https://mise.jdx.dev/) を使います。このリポジトリを clone し、そのディレクトリで次を実行します。

```sh
mise trust     # 初回だけ。このディレクトリの mise.toml を信頼する
mise install   # ツールと Python・web UI の依存を入れ、git hooks を登録する
```

### ログイン

サーバーを起動する前に、1 回だけブラウザで Panasonic のアカウントにログインします。ログイン画面は CAPTCHA を求めることがあるので、サーバーが ID とパスワードで自動でログインすることはできません。

```sh
mise run login
```

表示された URL を、開発者ツールの Console を開いたブラウザで開いてログインします。ログインの後、ブラウザは公式アプリ向けの `auth0://` の URL を開けずに止まり、Console にその URL が出ます (Chrome では `Failed to launch 'auth0://...?code=...&state=...'`)。その行をそのまま貼り付けます。

token は環境変数 `CUBLE_TOKEN_FILE` のファイル (mise では `~/.local/state/panasonic-cuble-api/token.json`) に保存します。サーバーは起動時にこの変数を必須とし、access token の期限が近づくと refresh token で取り直して、同じファイルに書き戻します。refresh token が失効したときや、ファイルが無いときは、API が 503 を返すので、`mise run login` をやり直します。

`mise run run-image` は、このファイルのディレクトリをコンテナの `/data` に書き込める形で mount し、`mise run login` を実行したユーザーの UID・GID でコンテナを動かします。ほかの方法でコンテナを動かすときも、token のファイルを所有するユーザーで動かしてください (ファイルの権限は 0600 です)。

### サーバーの起動

| 起動方法                          | コマンド                                     | アクセスできる範囲                            |
| --------------------------------- | -------------------------------------------- | --------------------------------------------- |
| ソースから (ソースの変更で再起動) | `mise run build-web` の後に `mise run dev`   | 起動したマシンだけ (`127.0.0.1`)              |
| Docker (Docker が必要)            | `mise run run-image` (image の build も行う) | LAN 内のほかの機器からも (ホストの port 8000) |

起動したら http://127.0.0.1:8000/ で web UI を開けます。http://127.0.0.1:8000/docs (Swagger UI) では全 endpoint を試せます。Swagger UI の画面は jsDelivr (CDN) から読み込むので、ブラウザがインターネットに出られる必要があります。

### endpoint

| endpoint                                     | 返すもの                                                          |
| -------------------------------------------- | ----------------------------------------------------------------- |
| `GET /api/health`                            | サーバーが応答できること (クラウドには問い合わせない)             |
| `GET /api/appliances`                        | アカウントに登録した洗濯機の一覧 (ID・名前・品番・購入情報・機能) |
| `GET /api/appliances/{appliance_id}/status`  | 今の状態の要約と、機器が返したすべての property の値と意味        |
| `GET /api/appliances/{appliance_id}/model`   | 機種の仕様 (扱う property と、その値の意味)                       |
| `GET /api/appliances/{appliance_id}/notices` | アプリの「お知らせ」(`offset`・`limit` で範囲を指定する)          |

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
  "door_open": false,
  "remote_control_allowed": false,
  "child_lock": false,
  "error_code": null,
  "reservation_start_in_minutes": null,
  "reservation_finish_in_minutes": null,
  "detergent": {
    "mode": "標準",
    "brand": "アタックゼロ\nジドウトウニュウ",
    "tank_low": false
  },
  "softener": {
    "mode": "標準",
    "brand": "ハミング ショウ\nシュウ ジドウ",
    "tank_low": false
  }
}
```

`state` は `off`・`unavailable`・`error`・`running`・`paused`・`finished`・`reserved`・`waiting`・`unknown` のいずれかです。`properties` には、機器が返した ECHONET Lite 形式の property (番号・名前・16 進の値・値の意味) がすべて入ります。名前と値の意味は、クラウドが返す機種の仕様から引くので、仕様に無い property では `null` です。

クラウドの API がエラーを返したときや、つながらないときは 502、期限までに応答しないときは 504 を返します。クラウドに問い合わせる endpoint は、問い合わせが何回続いても 25 秒で打ち切って 504 を返します。

## 注意

- 認証はありません。Docker で起動したこのサーバーは、LAN 内の誰でも呼び出せ、洗濯機の状態と、アプリで登録した購入情報・届いたお知らせを読めます。LAN の外に公開するときは、認証を持つ reverse proxy を手前に置き、このサーバーの port には proxy からしか届かないようにしてください。web UI は `/static/` と `/api/` をホストの直下に置く前提なので、proxy ではパスを前置せずに公開してください。

## 開発

作業は main から切ったブランチで行い、PR で merge します。commit message は [Conventional Commits](https://www.conventionalcommits.org/) で書きます。コードの構成・ツール・CI・依存の更新・GitHub の設定は [docs/development.md](docs/development.md) にあります。

検査は `mise run <task>` で実行します。タスクの一覧は末尾の「[タスク](#タスク)」にあります。

## 免責 / Disclaimer

本プロジェクトは**パナソニック非公式**で、パナソニック株式会社とは関係ありません。

- 自分が管理する機器にだけ使ってください。
- 本ソフトウェアは現状有姿 (AS IS) で提供し、いかなる保証もありません。

## License

[MIT](LICENSE)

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

Docker イメージを build し、read-only・capability なしで起動して /api/health と web UI が応答するかを確かめる (CI の image job と同じ)。本体には接続しない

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

## `login`

- **Usage:** `login`

ブラウザで Panasonic のアカウントにログインし、API サーバーが使う token を CUBLE_TOKEN_FILE に保存する

## `openapi-client`

- Depends: install-web

- **Usage:** `openapi-client`

API の OpenAPI から、web UI が API を呼ぶ関数と型 (web/src/api/generated.ts) を orval で生成する。web UI の検査・build・開発サーバーが先に実行する

## `pre-commit`

- **Usage:** `pre-commit`

全ファイルに pre-commit の hook を実行する (CI の prek job のうち online の検査を除く部分)

## `run-image`

- Depends: build-image

- **Usage:** `run-image`

Docker イメージを build し、root filesystem を read-only にして capability をすべて外した状態で port 8000 で起動する。CUBLE_TOKEN_FILE のディレクトリを mount する
<!-- /mise-tasks -->
<!-- dprint-ignore-end -->
