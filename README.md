# Panasonic cuble API

[![CI](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml/badge.svg?event=pull_request)](https://github.com/msageha/panasonic-cuble-api/actions/workflows/ci.yaml)

Panasonic のドラム式洗濯機 **cuble** を HTTP で監視・操作する REST サーバーと、ブラウザで使う web UI です。
今は骨格だけで、サーバーが応答できるかを返す `GET /api/health` と、その結果を表示する web UI があります。洗濯機との通信は未実装です。

```mermaid
flowchart LR
    browser["ブラウザ (web UI)"] -- "HTTP /static/*・/api/*" --> server["このサーバー"]
    client["クライアント<br>(curl・Home Assistant など)"] -- "HTTP /api/*" --> server
    server -. 未実装 .-> unit["cuble"]
```

## 起動

[mise](https://mise.jdx.dev/) を使います。このリポジトリを clone し、そのディレクトリで次を実行します。

```sh
mise trust     # 初回だけ。このディレクトリの mise.toml を信頼する
mise install   # ツールと Python・web UI の依存を入れ、git hooks を登録する
```

| 起動方法                          | コマンド                                     | アクセスできる範囲                            |
| --------------------------------- | -------------------------------------------- | --------------------------------------------- |
| ソースから (ソースの変更で再起動) | `mise run build-web` の後に `mise run dev`   | 起動したマシンだけ (`127.0.0.1`)              |
| Docker (Docker が必要)            | `mise run run-image` (image の build も行う) | LAN 内のほかの機器からも (ホストの port 8000) |

起動したら http://127.0.0.1:8000/ で web UI を開けます。http://127.0.0.1:8000/docs (Swagger UI) では全 endpoint を試せます。Swagger UI の画面は jsDelivr (CDN) から読み込むので、ブラウザがインターネットに出られる必要があります。

```sh
curl http://127.0.0.1:8000/api/health
```

```json
{ "status": "ok" }
```

## 注意

- 認証はありません。Docker で起動したこのサーバーは、LAN 内の誰でも呼び出せます。LAN の外に公開するときは、認証を持つ reverse proxy を手前に置き、このサーバーの port には proxy からしか届かないようにしてください。web UI は `/static/` と `/api/` をホストの直下に置く前提なので、proxy ではパスを前置せずに公開してください。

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

Docker イメージを build し、root filesystem を read-only にして capability をすべて外した状態で port 8000 で起動する
<!-- /mise-tasks -->
<!-- dprint-ignore-end -->
