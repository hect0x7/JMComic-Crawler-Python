<!-- 顶部标题 & 统计徽章 -->
<div align="center">
  <h1 style="margin-top: 0" align="center">Python API for JMComic</h1>

  <p align="center">
    <a href="../../README.md">简体中文</a> •
    <a href="./README-en.md">English</a> •
    <strong>日本語</strong> •
    <a href="./README-kr.md">한국어</a>
  </p>

  <p align="center">
  <strong>JMComicへアクセスするためのPython API（Web版＆モバイル版）を提供し、GitHub Actionsダウンローダーも統合しています🚀</strong>
  </p>

[![GitHub](https://img.shields.io/badge/-GitHub-181717?logo=github)](https://github.com/hect0x7)
[![Stars](https://img.shields.io/github/stars/hect0x7/JMComic-Crawler-Python?color=orange&label=stars&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/stargazers)
[![Forks](https://img.shields.io/github/forks/hect0x7/JMComic-Crawler-Python?color=green&label=forks&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/forks)
[![GitHub latest releases](https://img.shields.io/github/v/release/hect0x7/JMComic-Crawler-Python?color=blue&label=version)](https://github.com/hect0x7/JMComic-Crawler-Python/releases/latest)
[![PyPI - Downloads](https://img.shields.io/pypi/dm/jmcomic?style=flat&color=hotpink)](https://pepy.tech/projects/jmcomic)
[![Licence](https://img.shields.io/github/license/hect0x7/JMComic-Crawler-Python?color=red)](https://github.com/hect0x7/JMComic-Crawler-Python)
[![Used by](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fhect0x7%2Fhect0x7%2Fused-by%2Fmanifest.json&query=%24.public_dependents&label=used%20by&color=6f42c1&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents)

</div>




> 本プロジェクトは、JMのクローラー用のPython APIをカプセル化したものです。
>
> 数行のPythonコードだけで、JM上のアルバムをローカルへダウンロードすることができます。ダウンロードされた画像は完全に処理済みです。
>
> **🧭 クイックガイド**
> - [チュートリアル: GitHub Actionsを使ってダウンロードする](../docs/sources/tutorial/1_github_actions.md)
> - [チュートリアル: お気に入りのデータをエクスポートしてダウンロードする](../docs/sources/tutorial/10_export_favorites.md)
> - [チュートリアル: ダウンロード後に PDF / ZIP / 縦長画像 / メタデータへ出力する](../docs/sources/tutorial/13_export_and_feature.md)
> - [タワーブロードキャスト: 機長のみなさん、参加とコード提供を歓迎します](../../.github/CONTRIBUTING.md)
>
> **ご案内：JMのサーバー負荷を軽減するため、一度に大量のダウンロードは控えてください 🙏🙏🙏**


<div align="center">

https://github.com/user-attachments/assets/92069def-5d5b-468f-b8a7-bc7fbd2887a0

</div>

<details>
<summary>🗺️ <b>クリックで展開：JMComic 機能アーキテクチャ一覧図</b></summary>
<br>

![introduction.jpg](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-intro-main.png)
</details>

## プロジェクトの紹介

本プロジェクトはアルバムのダウンロード機能から始まり、現在は JMComic の Web 版・モバイル版における主要な機能を幅広くカバーし、同期（Sync）と非同期（Async）の 2 種類の Python API を提供しています。

![JMComic 機能一覧](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-features.png)

| モジュール | 主な機能 |
| --- | --- |
| **ダウンロード** | アルバム全体 / 単一チャプター / 一括ダウンロード、画像の復号・復元、フォーマット変換、[PDF / ZIP / 縦長画像 / メタデータの出力](../docs/sources/tutorial/13_export_and_feature.md) |
| **ディスカバリー** | アルバム・チャプター詳細、検索、人気タグ、カテゴリ別ランキング、今週のピックアップ、連載更新、ランダムおすすめ（[よく使うサンプル](../docs/sources/tutorial/0_common_usage.md)） |
| **コメント** | サイト全体・アルバムコメントの閲覧、投稿 / 返信 / 削除 |
| **アカウント** | [ログイン](../docs/sources/tutorial/17_login.md)、お気に入り管理、いいね、閲覧履歴、更新追跡、お気に入りタグ、ユーザー情報、デイリーチェックイン・補完チェックイン |
| **プラグイン** | [カラー進捗バー](../docs/sources/tutorial/15_download_progress.md)、[お気に入りエクスポート](../docs/sources/tutorial/10_export_favorites.md)、ブラウザ Cookie 自動ログイン、差分更新チェック、表紙ダウンロード、Calibre メタデータ、メール通知など [20 種類以上の内蔵プラグイン](../docs/sources/tutorial/6_plugin.md) |
| **利用形態** | 同期 & [非同期 API](../docs/sources/tutorial/14_async_usage.md)、Web 版 & モバイル版クライアント、[`jmcomic` / `jmv` コマンドライン](../docs/sources/tutorial/2_command_line.md)、[GitHub Actions](../docs/sources/tutorial/1_github_actions.md) |

## インストール手順

> ⚠ まだPythonをインストールしていない場合は、先に [公式のPythonページからダウンロード](https://www.python.org/downloads/) してインストールをお願いします。
> **Python 3.14の使用を推奨します**

* 公式 pip ソースからインストール（推奨。アップデートもこのコマンドを使用します）

  ```shell
  pip install jmcomic -U
  ```
* ソースコードからインストール

  ```shell
  pip install git+https://github.com/hect0x7/JMComic-Crawler-Python
  ```

## クイックスタート

### 1. アルバムのダウンロード方法

以下の簡単なコードを使用するだけで、アルバム `JM123` のすべてのチャプター画像をダウンロードできます。

```python
import jmcomic  # モジュールのインポート（事前にインストール必須）

jmcomic.download_album('123')  # ダウンロードしたいアルバムのIDを渡し、アルバム全体をローカルにダウンロード

# Async API も利用可能（詳細はチュートリアルを参照: https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/14_async_usage/）
import asyncio

asyncio.run(jmcomic.download_album_async('123'))
```

上記の `download_album` メソッドには `option` パラメータが用意されており、JMのドメイン名、ネットワークプロキシ、画像のフォーマット変換、プラグインなどのダウンロード設定を管理できます。

これらの設定項目が必要な場合は、設定ファイルから `option` オブジェクトを作成し、それを使用してアルバムをダウンロードすることをお勧めします。次の章をご参照ください。


### 2. Option 設定を利用してアルバムをダウンロード

1. まず、設定ファイルを作成します。ファイル名を `option.yml` と仮定します。

   このファイルには固有の記述形式があります。こちらのドキュメントを参照してください → [設定ファイルガイド](../docs/sources/option_file_syntax.md)

   以下は簡単なデモです。ダウンロードした画像を png 形式に変換したい場合、`option.yml` に以下のように書き込みます。

```yml
download:
  image:
    suffix: .png # ダウンロードした画像をpng形式に変換する設定
```

2. 続いて、以下の Python コードを実行します。

```python
import jmcomic

# 設定オブジェクトの作成
option = jmcomic.create_option_by_file('あなたの設定ファイルのパス、例: D:/option.yml')
# option オブジェクトを使用してアルバムをダウンロード
jmcomic.download_album(123, option)
# 等価の記述: option.download_album(123)
```

### 3. コマンドラインの使用

> [!TIP]
> 単にアルバムをダウンロードするだけなら、コマンドラインを使用する方が前述の方法よりもシンプルかつ直接的です。
>
> 例えば、Windowsでは `Win + R` キーを押して `jmcomic xxx` と入力するだけでダウンロードできます。

例：アルバム 123 をダウンロードするコマンド

```sh
jmcomic 123
```

アルバム 123 とチャプター 456 を同時にダウンロードするコマンド

```sh
jmcomic 123 p456
```

コマンドラインモードも独自の Option 設定をサポートしています。環境変数またはコマンドライン引数を利用できます。

a. コマンドライン引数 `--option` 経由で設定ファイルのパスを指定

```sh
jmcomic 123 --option="D:/a.yml"
```

b. コマンドはそのままで、環境変数 `JM_OPTION_PATH` にオプションファイルのパスを設定（推奨）

> [!TIP]
> 環境変数の設定方法は Google 等で検索してください。または PowerShell コマンド `setx JM_OPTION_PATH "D:/a.yml"` を実行してください（再起動後に反映されます）。

さらに、`jmcomic` には見やすい進捗バー機能が標準で組み込まれています（デフォルト有効）。追加依存パッケージ `pip install rich` をインストールすると次のように表示されます：

![jmcomic コマンドラインダウンロード進捗](../docs/sources/images/download_progress_terminal.png)

詳しい設定方法はドキュメントを参照してください：[ダウンロード進捗バーを有効にする](../docs/sources/tutorial/15_download_progress.md)

### 4. アルバムの詳細を確認する（jmv コマンド）

> [!NOTE]
> `jmv` コマンドは、ダウンロードせずにアルバムの詳細を素早く確認するために使用します。
>
> **利用シーン**: どこかのサイトで*謎の番号*を見かけ、それが何のアルバムかすぐに確認したい時。元のテキストをコピーし、`Win + R` を押して `jmv [貼り付けた内容]` と入力するだけです。
>
> 任意のテキストから数値を抽出し、それを番号として扱うことができるため、さまざまな形式の番号をそのまま貼り付けるのに便利です。

例：

```sh
# 番号を直接入力する
jmv 350234

# 混在したテキストから数値を抽出する (350234 を抽出)
jmv 350これ見たことない234

# Optionファイルを指定する (環境変数もサポート、使用法は上記と同様)
jmv 350234 --option="D:/a.yml"

# 複数の番号をまとめて検索可能。-y で Enter 確認をスキップ、--json で構造化 JSON を出力（全オプションは jmv -h を参照）
jmv 350234 JM438516 -y
jmv 350234 --json
```

出力イメージ：

```text
🔍 検索中... 禁漫番号 - [350234] の詳細

──────────────────────────────────────────────────
  📖 タイトル:  xxx
  🆔 ID:     JM350234
  🔗 リンク:   https://18comic.vip/album/350234/
  ✍️ 作者:    Author1, Author2
──────────────────────────────────────────────────
  📅 公開日:    2022-06-15
  📅 更新日:    2023-01-01
  📄 総ページ数: 50
  👀 閲覧数:    2M
  ❤️ いいね:    77K
  💬 コメント:  9801
──────────────────────────────────────────────────
  🏷️ タグ:       タグ1, タグ2, ...
  🎭 キャラクター: キャラA, キャラB, ...
  📚 作品:       作品1, 作品2, ...
──────────────────────────────────────────────────
  📑 チャプター (2):
     第1話  上  (id: 350234)
     第2話  下  (id: 350235)
──────────────────────────────────────────────────

[実行終了] Enterキーを押してウィンドウを閉じてください... (次回から -y パラメータを付けると確認をスキップできます)
```

## 高度な利用方法

ドキュメントのトップページをご覧ください → [jmcomic.readthedocs.io](https://jmcomic.readthedocs.io/zh-cn/latest)

または GitHub リポジトリ内のドキュメントを参照してください → [github-repo-docs](https://github.com/hect0x7/JMComic-Crawler-Python/blob/master/assets/docs/sources/tutorial/0_common_usage.md)

（ヒント: jmcomicは多数のダウンロード設定項目を提供しています。大部分のダウンロード要件については、関連する項目やプラグインを探すことで実現できる可能性が高いです。）

## プロジェクトの特色

- **Cloudflareのボット対策のバイパス機能**
- **JM APP インターフェースの最新暗号化アルゴリズムを実装 (1.6.3)**
- **Async** と **Sync** の2種類の API に対応
- 様々な利用方法のサポート：

  - GitHub Actions: Web上でアルバムIDを直接入力してダウンロード（[チュートリアル：GitHub Actions経由でのダウンロード](../docs/sources/tutorial/1_github_actions.md)）
  - コマンドライン: Pythonのコード不要、簡単操作（[チュートリアル：コマンドラインからのダウンロード](../docs/sources/tutorial/2_command_line.md)）
  - Pythonコード: 最も本質的かつ強力な利用法（一定のPythonプログラミング知識が必要です）
- **Web版**と**モバイル版**の2つのクライアントをサポートし、設定から簡単に切り替え可能（**モバイル版はIP制限がなく圧倒的な互換性を持ち、Web版はエリア制限があるものの高効率**）
- **自動再試行およびドメイン切り替えメカニズム**のサポート
- ダウンロードタスク単位での構造化ログ収集に対応
- **強力な設定オプション**

  - カスタマイズ無しでもシームレスに動作。
  - 設定ファイルからのOption生成・さまざまなフォーマットに対応。
  - 設定可能な要素一覧：`リクエストドメイン` `クライアントの実装` `ディスクキャッシュの利用状況` `同時にダウンロードするチャプター/画像の数` `画像フォーマット変換` `ダウンロードパスの規則構成` `メタ情報（headers, cookies, proxies）` `簡体字/繁体字（中国語）の変換` など。
- **強力な拡張性**

  - アルバム/チャプター/画像ダウンロード前後のコールバック関数のカスタムをサポート
  - 各種クラスのカスタマイズ対応: `Downloader（スケジューリング担当）` `Option（設定担当）` `Client（リクエスト担当）` `エンティティクラス` など
  - カスタムログ出力・例外リスナーの実装
  - **プラグインによる機能拡張に対応し、現在21個の便利なプラグインを内蔵**。`ダウンロード進捗表示`、`画像のPDF結合`、`縦長画像の結合`、`ZIP/7z圧縮`、`ブラウザCookieの取得`、`アルバム更新の購読`、`お気に入りのエクスポート`、`表紙のダウンロード`などが利用できます。

## ご利用上の注意点

* **Python 3.14**を推奨します。最小サポートバージョンは **Python 3.10** です。
  > [!NOTE]
  > Python 3.9 およびそれ以前のバージョンは公式サポートが終了 (EOL) しており、`2.7.16` 以降は Python 3.9 以前をサポート対象外としています。

* 個人のプロジェクトであるため、ドキュメントやサンプルコードの更新が遅れることがあります。ご不明な点はIssueにてご質問ください。

## ディレクトリ構造のご紹介

* `.github`: GitHub Actions 用の設定ファイル
* `assets`: コードやスクリプト以外のリソースファイル・画像類
  * `docs`: ドキュメントテキスト
  * `option`: オプションファイルのサンプル・テンプレート
* `src`: ソースコード本体
  * `jmcomic`: `jmcomic` パッケージ
* `tests`: テスト環境（`unittest`を利用した構成）
* `usage`: 使い方・使用例を実装したスクリプト類

## 参考プロジェクトへの謝辞

### 初期の画像分割アルゴリズム + モバイル版 API

<a href="https://github.com/tonquer/JMComic-qt">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt&theme=radical" />
    <source media="(prefers-color-scheme: light)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
    <img alt="Repo Card" src="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
  </picture>
</a>

## jmcomic を使用しているプロジェクト

<a href="https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ja-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ja-light.svg" />
    <img width="100%" alt="jmcomic を使用しているプロジェクト" src="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ja-light.svg" />
  </picture>
</a>

## 関連プロジェクト

`jmcomic` をベースに私が開発した3つの関連プロジェクト：**ローカル閲覧・AI連携・Android APKアーカイブ**

| プロジェクト | 概要 |
| :---: | :--- |
| <a href="https://github.com/hect0x7/jm-view-server"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /><img width="340" alt="jm-view-server" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /></picture></a> | **📖 ローカル閲覧ツール**<br>ダウンロードした漫画をブラウザで閲覧。<br>**縦スクロール / 単ページ / 見開き2ページ**表示と、**LAN経由でのスマホ閲覧**に対応。<br>🚀 `pip install jm-view-server && jms` |
| <a href="https://github.com/hect0x7/jmcomic-ai"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /><img width="340" alt="jmcomic-ai" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /></picture></a> | **🤖 Skills & MCP 連携**<br>**Skills + CLI** と **MCP** の2ルートで Claude Code / Codex 等に接続。<br>番号や設定を覚えなくても、自然言語で検索・コメント確認・PDF変換ダウンロードまで完結。<br>🚀 `pip install jmcomic-ai` · [導入ガイドを見る](https://github.com/hect0x7/jmcomic-ai) |
| <a href="https://github.com/hect0x7/JMComic-APK"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /><img width="340" alt="JMComic-APK" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /></picture></a> | **📱 公式モバイル版APK自動トラッカー**<br>`jmcomic` をベースに GitHub Actions で公式 Android クライアントを定期チェックし、<br>最新の公式 APK を Releases へ自動アーカイブ（iOS案内付き）。<br>🚀 [Releases から最新 APK をダウンロード](https://github.com/hect0x7/JMComic-APK/releases/latest) |

## Star History

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
  <img width="100%" alt="jmcomic エコシステム Star History" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
</picture>
