# 開発環境と運用

このリポジトリを変更する人向けに、コードの構成、使っているツール、依存の更新、CI、GitHub の設定をまとめます。

## コードの構成

API サーバー (Python) は `api/` の下に、web UI は `web/` の下にあります。mise のタスクは、`api/` を扱うものに名前だけ、`web/` を扱うものに `-web` を付けています (`lint`・`lint-web` など)。`api/src/` の下のモジュールは `from api import ...` のようにトップレベルの名前で import します (`src.` は付けません)。パッケージとしてはビルドしません。

```
api/
  pyproject.toml   依存とツール (ruff・ty・import-linter) の設定
  uv.lock
  .python-version
  src/
    cuble/       Panasonic のクラウドを通して洗濯機の情報を読み、設定を変えるクライアント (FastAPI に依存しない)
      auth.py      Auth0 でのログインと token の更新
      client.py    クラウドの API の呼び出し
      status.py    property の値の解読と運転の状態の判定
      courses.py   コースの一覧と、運転の開始・予約等の操作の組み立て
      my_home.py   わが家流コースの運転の細かい設定の検査と表示
      supplies.py  洗剤・柔軟剤の銘柄の一覧と、自動投入の設定の組み立て
      epc.py       状態の解読と操作・設定の組み立てで共有する property の番号と値
      models.py    クラウドとやりとりするデータと、このサーバーが返す形
      settings.py  環境変数 (CUBLE_USER_ID・CUBLE_PASSWORD)
      errors.py    例外 (main.py が HTTP status に変換する)
    metrics/     Prometheus のメトリクスの定義と、Prometheus から読む洗濯の記録 (FastAPI に依存しない)
      exposition.py  メトリクスの名前と意味、状態から text format への変換 (/api/metrics)
      client.py      PrometheusClient (記録の sample を読み、運転ごとにまとめる。/api/appliances/{id}/runs)
      models.py      記録の応答モデル (Runs) と、Prometheus の query の応答の形
      settings.py    環境変数 (PROMETHEUS_URL)
      errors.py      例外 (main.py が HTTP status に変換する)
    api/         FastAPI 層
      routes.py    endpoint
      web.py       web UI のビルド結果 (static/) の配信
      settings.py  環境変数 (ALLOWED_HOSTS)
    main.py      FastAPI アプリと、Host の検査・セキュリティヘッダの middleware
web/             web UI (Astro + React + Tailwind CSS)。静的ファイルにビルドする
  src/
    api/           API の呼び出し。呼ぶ関数と型は API の OpenAPI から生成し (generated.ts)、fetcher.ts で送る
    components/    画面の部品と、状態やコースの一覧を読む hook・運転の操作や設定の変更を送る hook
    lib/           表示の文言と書式、予約で選べる終わる時刻の規則 (API と同じ)、お知らせの本文 (HTML) を文字とリンクに分ける処理
    pages/         ページと、API の /docs (Swagger UI) が読む swagger-ui-dist の配布物 (swagger-ui/[file].ts)
```

```mermaid
flowchart TB
    main[main.py] --> api
    subgraph api [api]
        routes
        web
        settings
    end
    api --> metrics[metrics]
    api --> cuble[cuble]
    metrics --> cuble
```

`api` → `metrics` → `cuble` の向き、`api`・`metrics`・`cuble` が `main` を import しないこと、fastapi・starlette を直接 import できるのが `api` だけであることは、`mise run lint` が `api/pyproject.toml` の `[tool.importlinter]` に従って検査します。`main.py` 自身の import は検査されません。

### web UI

web UI は静的ファイルにビルドし、API と同じサーバーが `/static/` で配信します (`/` は `/static/` へ移る)。ビルド結果は git で追跡せず、次の 2 つが `api/src/api/static/` に置きます。

| ビルドする場所 | 方法                                                                                 |
| -------------- | ------------------------------------------------------------------------------------ |
| 手元           | `mise run build-web` (`mise run dev` で配信する前に実行する)                         |
| Docker         | `Dockerfile` の `web` stage でビルドし、image の `/app/src/api/static/` に COPY する |

画面を変えながら確かめるときは、`mise run dev` と `mise run dev-web` を並べて起動し、http://127.0.0.1:4321/static/ を開きます。`dev-web` はソースの変更を即座に反映し、`/api` への要求を `dev` のサーバーへ送ります。

web が API を呼ぶ関数と型 (`web/src/api/generated.ts`。追跡しない) は、`mise run openapi-client` が API の OpenAPI から [orval](https://orval.dev/) で生成します。期限・中断と失敗の応答の扱いは、生成した関数が使う `web/src/api/fetcher.ts` にあります。`mise run lint-web`・`build-web`・`dev-web` が先に生成し直すので、API の応答や要求の形を変えると、合わなくなった web のコードを型検査が検出します。Docker の build も、`builder` stage が出した OpenAPI から同じ設定 (`web/orval.config.ts`) で生成します。

### Docker イメージ

| 項目           | 内容                                                                                                                                        |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| ランナー       | `gcr.io/distroless/cc-debian13:nonroot` (shell とパッケージマネージャが無い)                                                                |
| Python         | distroless に Python 3.14 のイメージが無いので、ビルダで uv が配布する Python を入れ、使わないファイル (tcl/tk・pip・ヘッダ等) を除いて写す |
| 中身           | その Python と依存を入れた `.venv`、`api/src` のソース、build した web UI                                                                   |
| 実行ユーザー   | UID 65532 (非 root)                                                                                                                         |
| ベースイメージ | tag と digest で固定する (Renovate が更新する)                                                                                              |

root filesystem を read-only にし、capability をすべて外しても動きます。`mise run run-image` はその設定で起動します。

| `docker run`                       | docker compose                           |
| ---------------------------------- | ---------------------------------------- |
| `--read-only`                      | `read_only: true`                        |
| `--cap-drop ALL`                   | `cap_drop: [ALL]`                        |
| `--security-opt no-new-privileges` | `security_opt: [no-new-privileges:true]` |

shell が無いので、`docker exec <container> sh` で入れず、shell を前提にしたコマンド (compose の healthcheck の `CMD-SHELL`、`command` の中のパイプや変数展開等) も動きません。
中を調べるときは `docker run --rm --entrypoint python panasonic-cuble-api:latest -c '<code>'` で起動します。

## ツール

ツールの版は `mise.toml` と `mise.lock` で、Python の依存 (ruff・ty・import-linter を含む) の版は `api/uv.lock` で、web の依存の版は `web/pnpm-lock.yaml` で固定しています。CI も同じ版を使います。

| ツール                                                 | 用途                                                                                |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------- |
| uv                                                     | Python 本体 (`api/.python-version`) と依存の管理                                    |
| ruff / ty / import-linter                              | lint と整形 / 型検査 / 層の依存の検査 (`mise run lint`)                             |
| Node.js / pnpm                                         | web UI のビルドと依存の管理                                                         |
| astro check / [Biome](https://biomejs.dev/)            | web UI の型検査 / lint と整形 (`mise run lint-web`)                                 |
| [prek](https://github.com/j178/prek)                   | git hooks の実行 (`.pre-commit-config.yaml`)                                        |
| [dprint](https://dprint.dev/)                          | json / yaml / markdown / toml / Dockerfile の整形                                   |
| [arbitre](https://github.com/jdx/arbitre) + shellcheck | workflow の検査                                                                     |
| [zizmor](https://docs.zizmor.sh/)                      | workflow と `.pre-commit-config.yaml` のセキュリティ監査                            |
| [hadolint](https://github.com/hadolint/hadolint)       | Dockerfile の検査                                                                   |
| [typos](https://github.com/crate-ci/typos)             | 英単語の typo 検査 (綴りは米国英語)                                                 |
| [gitleaks](https://github.com/gitleaks/gitleaks)       | secret の検出                                                                       |
| [commitlint](https://commitlint.js.org/)               | commit message の Conventional Commits の検査 (hook と CI の `pr-title / pr-title`) |

### 検査の除外

lint の指摘は原因を直します。直せない誤検知だけを、理由を添えて次の場所で除外します。

| ツール          | 除外の書き方                                                                      |
| --------------- | --------------------------------------------------------------------------------- |
| ruff / ty       | 規則名付きの `# noqa: <code>`・`# ty: ignore[<rule>]`                             |
| Biome           | `web/biome.jsonc` で規則を外す (理由をコメントに書く)                             |
| hadolint        | `.hadolint.yaml` の `ignored` (Dockerfile 内の `# hadolint ignore=` は拒否される) |
| typos           | `typos.toml`                                                                      |
| arbitre・zizmor | 理由を添えた ignore コメントか `.github/arbitre.yaml`                             |

Dockerfile に `LABEL` を足すときは、`.hadolint.yaml` の `label-schema` にも足します (schema に無い label は拒否される)。

### git hooks

`mise install` が `prek install` で hook を登録します。`.pre-commit-config.yaml` を変えたら `mise exec -- prek install` で登録し直します。

| タイミング       | 実行するもの                                                                                                                    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| commit           | commit するファイルの整形 (ruff・Biome・dprint)、README のタスク一覧の同期、`mise run lint`・`mise run lint-web`、gitleaks など |
| commit message   | commitlint (Conventional Commits の検査)                                                                                        |
| main への commit | `no-commit-to-branch` が止める                                                                                                  |

commit 時の hook がファイルを書き換えると commit は失敗します。差分を確かめて stage し直し、commit し直します。CI では git hooks を登録しません。

hook の zizmor と arbitre は offline の検査だけを行い、online の検査 (impostor-commit など) は CI の `actions-lint` job が token を渡して行います。ローカルで CI と同じ範囲を監査するには次を実行します。

```sh
ZIZMOR_GITHUB_TOKEN=$(gh auth token) mise exec zizmor -- zizmor --persona auditor --strict-collection .
GITHUB_TOKEN=$(gh auth token) mise exec arbitre shellcheck -- arbitre --strict-exit --online=strict
```

### その他の決まり

- コメントと文書は日本語で書き、技術用語と識別子は原語のまま書きます。
- `.gitignore` はホワイトリスト方式です。新しいファイルを追跡するときは、対応する `!` の行を足します。
- Python の依存は `https://pypi.flatt.tech/simple/` から取得します (`api/pyproject.toml` の `[[tool.uv.index]]`)。`UV_DEFAULT_INDEX`・`UV_INDEX`・`UV_EXTRA_INDEX_URL` などで別の index を指定すると `api/uv.lock` と食い違うので、設定しないでください。

## secret

Panasonic のアカウントのメールアドレス `CUBLE_USER_ID` とパスワード `CUBLE_PASSWORD` は、[fnox](https://fnox.jdx.dev/) の設定 `fnox.toml` に [age](https://age-encryption.org/) で暗号化して置いています。暗号化には `fnox.toml` の `recipients` の公開鍵を使い、復号には 1Password の `Private` vault にある `age-identity` の秘密鍵を使います。公開リポジトリに置いても、その秘密鍵を持つ人しか復号できません。

サーバーは、クラウドの API を最初に呼ぶ要求のときと refresh token の失効時に、この 2 つでログインします。`mise run dev`・`mise run run-image` は `fnox exec` で環境変数として渡します。

ログインの要求は、ブラウザの User-Agent を付けて送ります。Auth0 の Bot Detection は、httpx の既定の User-Agent からのログインに CAPTCHA を求めて拒否します。ブラウザの User-Agent でも、Auth0 が危険と判定すれば CAPTCHA を求め、ログインは失敗します。

復号には、1Password CLI (`op`) が `PATH` にあり、`Private` vault を読めるアカウントでサインインしていることが要ります (`mise install` は `op` を入れません)。

| 操作                 | コマンド                                                                                                   |
| -------------------- | ---------------------------------------------------------------------------------------------------------- |
| 値を入れる・入れ直す | `mise exec fnox -- fnox set <KEY> -p age` (値は画面に出さない入力欄で尋ねられる)                           |
| 値を確かめる         | `mise exec fnox -- fnox get <KEY>` (`op` が鍵を読むときに、1Password の認証の状態によって承認を求められる) |
| コマンドに渡す       | `mise exec fnox -- fnox exec -- <command>` (環境変数として渡る)                                            |

復号した値は fnox の daemon が保持し、操作が無いまま 12 時間たつか、`fnox.toml` が変わると破棄します。

## 依存関係の更新 (Renovate)

`.github/renovate.json` は [msageha/.github の preset](https://github.com/msageha/.github/blob/main/renovate-preset.json) を版を固定して参照し、このリポジトリ固有の設定だけを足しています。共通の挙動 (PR を作る時間帯・公開から 7 日の猶予・自動 merge の範囲) は [msageha/.github の README](https://github.com/msageha/.github#renovate-preset) にあります。

更新の PR は毎週日曜 9 時から月曜 9 時 (Asia/Tokyo) に作られ、版の更新は公開から 7 日たってから PR になります。major 以外の版の更新 (node・pnpm と Docker Hub のイメージを含む) は 1 つの PR にまとめ、CI が通れば Renovate が自動で merge します (`platformAutomerge: false`。GitHub の auto-merge は使いません)。脆弱性の alert による更新は 7 日を待たずに PR になり、人手でレビューして merge します。major は個別の PR で人手でレビューします。

このリポジトリで足している設定です。

- `api/uv.lock` と `web/pnpm-lock.yaml` の間接依存の作り直し (`lockFileMaintenance`)。7 日の猶予は `api/pyproject.toml` の `exclude-newer` と `web/pnpm-workspace.yaml` の `minimumReleaseAge` が守り、CI が通れば自動で merge します。
- 人手でレビューする PR (`non-major dependencies to review`) に分ける更新:
  - 版の変わらない digest の更新と pin。tag を別の commit や image に付け替えたとき (乗っ取られた action やイメージの公開を含む) にも起きるため。
  - GCR のベースイメージ (distroless)。Renovate の docker datasource が公開日時を取得できず、7 日の猶予を置けないため。
  - GitHub の tag で版を判定する更新 (workflow の action)。release も annotated tag も無い tag では tag が指す commit の日時を公開日時とみなし、古い commit に後から付けた tag が 7 日の猶予を満たしたとみなされるため。
- workflow の runner (`ubuntu-<版>` と `ubuntu-<版>-arm`) を x64 と arm64 で同じ版にそろえて更新する `customManagers`。
- `typescript` を 7 未満に留める (`astro check` が typescript 7 に対応していないため)。

次は Renovate の対象外で、手で書き換えます。

- Python の minor version (`api/.python-version`)。依存とツールが新しい minor に対応したのを確かめてから上げます (pyenv manager を無効にしています)。
- distroless の Debian の世代 (`Dockerfile` の `cc-debian13` のイメージ名)。

## CI

`.github/workflows/ci.yaml` と `pr-title.yaml` は pull request で次の job を並列に実行します。job の `name` が required status check の名前になり、[msageha/.github](https://github.com/msageha/.github) の reusable workflow を呼ぶ job は `<呼び出し側の job の name> / <本体の job の name>` になります。

- `prek`: `mise run pre-commit` で全ファイルに commit 時の hook (commit message と `no-commit-to-branch` を除く) を実行します。`lint` hook は `uv run --locked` で動くため、`api/uv.lock` と `api/pyproject.toml` の不整合もここで失敗します。
- `actions-lint / zizmor`・`actions-lint / arbitre`: zizmor と arbitre を online の検査込みで実行します (`reusable-actions-lint.yaml`)。
- `gitleaks / gitleaks`: コミット履歴全体のシークレットスキャン (`reusable-gitleaks.yaml`)。
- `pr-title / pr-title`: PR タイトルと、squash merge で付く ` (#<番号>)` を足したタイトルを、`.config/commitlint.config.mjs` の規則で検査します (`reusable-pr-title.yaml`)。
- `image (amd64)` / `image (arm64)`: 各 arch の runner で `mise run check-image` を実行し、Docker イメージを build して read-only・capability なしで、ID とパスワードが無ければ起動に失敗することと、架空の ID とパスワードで起動したときに `/api/health` と web UI (`/static/`) が応答することと、知らないホスト名の要求を断ることを確かめます (CI には Panasonic のアカウントを渡さず、これらの endpoint はログインしないため)。

main への push では実行しません (main は PR 必須で、変更は PR の CI で検証してから merge されます)。workflow の外部依存 (`uses:`) は commit SHA で固定し、バージョンをコメントで併記します。CI が使う mise 本体の版は、各 job の `jdx/mise-action` の `version` (と reusable workflow の `mise-version`) で固定し、直前の `# renovate: depName=jdx/mise` を目印に Renovate が更新します。mise は `mise.toml` の `[tool_config] locked = true` により、`mise.lock` に無い版を入れません。

`.github/workflows/claude.yaml` (`@claude` のメンションへの応答) と `claude-sweep.yaml` (週次の差分レビュー) は、リポジトリの secret `CLAUDE_CODE_OAUTH_TOKEN` を使います。`claude setup-token` で発行した token を `gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo msageha/panasonic-cuble-api` で設定します (token は発行から 1 年で失効します)。

## GitHub リポジトリ設定

ファイルで管理できない設定で、[dope-corp/template の README](https://github.com/dope-corp/template#github-リポジトリ設定) の設定に、このリポジトリの job を足したものです。リポジトリの管理者が最初に一度だけ実行します (ruleset の `POST` は新規作成なので、既存の ruleset を変えるときは GitHub の画面か ruleset の ID を指定した `PUT` で行う)。issue・PR の雛形と `SECURITY.md` は、アカウントの既定 ([msageha/.github](https://github.com/msageha/.github)) を使います。

CI の job を足したり名前を変えたりしたら、ruleset の required status check と `.github/arbitre.yaml` の `required-checks` を job の名前に追従させます。登録は、その job を足した PR で check が成功したのを見てから、その PR を merge する前に行います (GitHub は、直近 7 日にリポジトリで成功した check を required checks の条件にする)。

```sh
REPO=msageha/panasonic-cuble-api

# merge 方式: squash のみ / squash の commit title は PR タイトル / merge 後にブランチを削除 / wiki off
gh api -X PATCH "repos/$REPO" --input - <<'JSON'
{
  "allow_merge_commit": false,
  "allow_rebase_merge": false,
  "allow_squash_merge": true,
  "squash_merge_commit_title": "PR_TITLE",
  "squash_merge_commit_message": "COMMIT_MESSAGES",
  "delete_branch_on_merge": true,
  "has_wiki": false
}
JSON

# main を PR 必須・CI 必須・squash merge 限定・force push / 削除禁止・linear history にする。
# リポジトリの管理者 (actor_id 5) は、PR の merge に限って条件を bypass できる
gh api -X POST "repos/$REPO/rulesets" --input - <<'JSON'
{
  "name": "Protect main",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}],
  "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "required_linear_history"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 0,
      "dismiss_stale_reviews_on_push": false,
      "require_code_owner_review": false,
      "require_last_push_approval": false,
      "required_review_thread_resolution": false,
      "allowed_merge_methods": ["squash"]
    }},
    {"type": "required_status_checks", "parameters": {
      "do_not_enforce_on_create": false,
      "strict_required_status_checks_policy": false,
      "required_status_checks": [
        {"context": "prek", "integration_id": 15368},
        {"context": "actions-lint / zizmor", "integration_id": 15368},
        {"context": "actions-lint / arbitre", "integration_id": 15368},
        {"context": "gitleaks / gitleaks", "integration_id": 15368},
        {"context": "pr-title / pr-title", "integration_id": 15368},
        {"context": "image (amd64)", "integration_id": 15368},
        {"context": "image (arm64)", "integration_id": 15368}
      ]
    }}
  ]
}
JSON

# secret scanning と push protection を有効にし、脆弱性を非公開で報告してもらう
gh api -X PATCH "repos/$REPO" --input - <<'JSON'
{
  "security_and_analysis": {
    "secret_scanning": {"status": "enabled"},
    "secret_scanning_push_protection": {"status": "enabled"}
  }
}
JSON
gh api -X PUT "repos/$REPO/private-vulnerability-reporting"

# Actions: GitHub 公式・verified creator と、jdx/mise-action・anthropics/claude-code-action・msageha/.github の reusable workflow だけを許可し、SHA pin を必須にする
gh api -X PUT "repos/$REPO/actions/permissions" --input - <<'JSON'
{"enabled": true, "allowed_actions": "selected", "sha_pinning_required": true}
JSON
gh api -X PUT "repos/$REPO/actions/permissions/selected-actions" --input - <<'JSON'
{"github_owned_allowed": true, "verified_allowed": true, "patterns_allowed": ["jdx/mise-action@*", "anthropics/claude-code-action@*", "msageha/.github/.github/workflows/reusable-*@*"]}
JSON

# Dependabot: 脆弱性の alert だけを有効にする (Renovate が alert から 7 日を待たずに更新の PR を作る。security updates は使わない)
gh api -X PUT "repos/$REPO/vulnerability-alerts"
gh api -X DELETE "repos/$REPO/automated-security-fixes"
```
