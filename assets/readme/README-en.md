<!-- 顶部标题 & 统计徽章 -->
<div align="center">
  <h1 style="margin-top: 0" align="center">Python API for JMComic</h1>

  <p align="center">
    <a href="../../README.md">简体中文</a> •
    <strong>English</strong> •
    <a href="./README-jp.md">日本語</a> •
    <a href="./README-kr.md">한국어</a>
  </p>

  <p align="center">
  <strong>Provide Python API to access JMComic (Web & Mobile), integrates GitHub Actions downloader🚀</strong>
  </p>

[![GitHub](https://img.shields.io/badge/-GitHub-181717?logo=github)](https://github.com/hect0x7)
[![Stars](https://img.shields.io/github/stars/hect0x7/JMComic-Crawler-Python?color=orange&label=stars&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/stargazers)
[![Forks](https://img.shields.io/github/forks/hect0x7/JMComic-Crawler-Python?color=green&label=forks&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/forks)
[![GitHub latest releases](https://img.shields.io/github/v/release/hect0x7/JMComic-Crawler-Python?color=blue&label=version)](https://github.com/hect0x7/JMComic-Crawler-Python/releases/latest)
[![PyPI - Downloads](https://img.shields.io/pypi/dm/jmcomic?style=flat&color=hotpink)](https://pepy.tech/projects/jmcomic)
[![Licence](https://img.shields.io/github/license/hect0x7/JMComic-Crawler-Python?color=red)](https://github.com/hect0x7/JMComic-Crawler-Python)
[![Used by](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fhect0x7%2Fhect0x7%2Fused-by%2Fmanifest.json&query=%24.public_dependents&label=used%20by&color=6f42c1&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents)

</div>




> This project encapsulates a Python API for crawling JM.
>
> With a few simple lines of Python code, you can download albums from JM to your local machine, with properly processed images.
>
> **🧭 Quick Guide**
> - [Tutorial: Downloading JM Albums using GitHub Actions](../docs/sources/tutorial/1_github_actions.md)
> - [Tutorial: Exporting and downloading your JM favorites data](../docs/sources/tutorial/10_export_favorites.md)
> - [Tutorial: Exporting downloaded albums to PDF / ZIP / Long Image / Metadata](../docs/sources/tutorial/13_export_and_feature.md)
> - [Tower Broadcast: Welcome captains to join and contribute code](../../.github/CONTRIBUTING.md)
>
> **Friendly Prompt: Cherish JM. In order to reduce the pressure on JM servers, please do not download too many albums at once 🙏🙏🙏.**


<div align="center">

https://github.com/user-attachments/assets/92069def-5d5b-468f-b8a7-bc7fbd2887a0

</div>

<details>
<summary>🗺️ <b>Expand: JMComic architecture at a glance</b></summary>
<br>

![introduction.jpg](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-intro-main.png)
</details>

## Introduction

Starting from album downloading, this project now covers most commonly used features of JMComic across both Web and Mobile clients, offering both synchronous and asynchronous Python APIs.

![JMComic Feature Overview](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-features.png)

| Module | Key Capabilities |
| --- | --- |
| **Download** | Full album / single chapter / batch downloads, automatic image decoding, format conversion, [export to PDF / ZIP / Long Image / Metadata](../docs/sources/tutorial/13_export_and_feature.md) |
| **Discovery** | Album & chapter details, search, hot tags, category filters & rankings, weekly picks, serialization updates, random recommendations ([Common Usage](../docs/sources/tutorial/0_common_usage.md)) |
| **Comments** | Browse site-wide & album comments, post / reply / delete comments |
| **Account** | [Login](../docs/sources/tutorial/17_login.md), favorites management, likes, watch history, album tracking, favorite tags, user profile, daily check-in & makeup check-in |
| **Plugins** | [Rich progress bar](../docs/sources/tutorial/15_download_progress.md), [favorites export](../docs/sources/tutorial/10_export_favorites.md), browser cookie auto-login, incremental update subscriptions, cover download, Calibre metadata, email notifications, and [20+ built-in plugins](../docs/sources/tutorial/6_plugin.md) |
| **Usage Modes** | Sync & [Async APIs](../docs/sources/tutorial/14_async_usage.md), Web & Mobile clients, [`jmcomic` / `jmv` CLI](../docs/sources/tutorial/2_command_line.md), [GitHub Actions](../docs/sources/tutorial/1_github_actions.md) |

## Installation Guide

> ⚠ If you have not installed Python, you must install Python before executing the following steps. [Download from Python Official Site](https://www.python.org/downloads/)
> **Python 3.14 is recommended.**

* Install via official pip source (recommended, the update command is identical)

  ```shell
  pip install jmcomic -U
  ```
* Install from source code

  ```shell
  pip install git+https://github.com/hect0x7/JMComic-Crawler-Python
  ```

## Quick Start

### 1. Downloading an album

All you need is the following code to download all chapter images of the album `JM123`:

```python
import jmcomic  # Import this module, you need to install it first.
jmcomic.download_album('123')  # Pass the ID of the album to download the entire album locally.

# You can also use the Async API (See Tutorial: https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/14_async_usage/)
import asyncio
asyncio.run(jmcomic.download_album_async('123'))
```

The `download_album` method above also accepts an `option` parameter to control the configuration, which includes JM domain names, network proxies, image format conversions, plugins, and more.

You might need these options. It is recommended to create an option instance from a configuration file and use it to download albums, as shown in the next section:

### 2. Using option for advanced downloading

1. First, create a configuration file, let's say `option.yml`

   This file uses a specific format, please refer to the documentation → [Configuration File Guide](../docs/sources/option_file_syntax.md)

   Here is a demonstration. Assuming you want to convert the downloaded images into `png` format, you should write the following into `option.yml`:

```yml
download:
  image:
    suffix: .png # This option converts the downloaded image to png format
```

2. Secondly, run the following Python code

```python
import jmcomic

# Create configuration object
option = jmcomic.create_option_by_file('Path to your configuration file, e.g. D:/option.yml')
# Download the album using the option configured
jmcomic.download_album(123, option)
# Equivalent to: option.download_album(123)
```

### 3. Using the Command Line

> [!TIP]
> If your only goal is to download albums, using the command line is simpler and more straightforward.
>
> For example, on Windows, press `Win + R`, enter `jmcomic xxx`, and you can download the album.

Example: command to download album 123:

```sh
jmcomic 123
```

Command to download album 123 and chapter 456 at the same time:

```sh
jmcomic 123 p456
```

The command-line mode also supports custom options. You can use environment variables or command-line arguments:

a. Specify the option file path via the `--option` argument

```sh
jmcomic 123 --option="D:/a.yml"
```

b. Keep the command unchanged and set the environment variable `JM_OPTION_PATH` to the option file path (recommended)

> [!TIP]
> Please search online for how to configure environment variables, or run the PowerShell command `setx JM_OPTION_PATH "D:/a.yml"` (takes effect after restart).

In addition, `jmcomic` provides a clean terminal progress bar that is enabled by default, requiring the extra dependency `pip install rich`. Preview:

![jmcomic CLI download progress](../docs/sources/images/download_progress_terminal.png)

See the guide for setup details: [Enable Download Progress Bar](../docs/sources/tutorial/15_download_progress.md)

### 4. View Album Details (jmv command)

> [!NOTE]
> The `jmv` command is used to quickly view album details without downloading.
>
> **Applicable scenarios**: When you see a *mysterious car number* on some websites and want to quickly see what album it is. Just copy the original text, press `Win + R`, and enter `jmv [pasted content]`.
>
> It supports extracting numbers as the album ID from any text, making it easy to paste IDs in various formats directly.

Examples:

```sh
# Directly enter the album ID
jmv 350234

# Extract numbers from mixed text (extracts 350234)
jmv 350whohasntseen234

# Specify option file (also supports environment variables, same usage as above)
jmv 350234 --option="D:/a.yml"

# Query multiple IDs at once, use -y to skip Enter confirmation, or --json for structured JSON output (see jmv -h for all options)
jmv 350234 JM438516 -y
jmv 350234 --json
```

Output effect:

```text
🔍 Querying details for JMComic car number - [350234]...

──────────────────────────────────────────────────
  📖 Title:  xxx
  🆔 ID:     JM350234
  🔗 Link:   https://18comic.vip/album/350234/
  ✍️ Author: Author1, Author2
──────────────────────────────────────────────────
  📅 Published: 2022-06-15
  📅 Updated:   2023-01-01
  📄 Pages:     50
  👀 Views:     2M
  ❤️ Likes:     77K
  💬 Comments:  9801
──────────────────────────────────────────────────
  🏷️ Tags:       Tag1, Tag2, ...
  🎭 Characters: CharA, CharB, ...
  📚 Works:      Work1, Work2, ...
──────────────────────────────────────────────────
  📑 Chapters (2):
     Episode 1  Part 1  (id: 350234)
     Episode 2  Part 2  (id: 350235)
──────────────────────────────────────────────────

[Execution Finished] Please press Enter to close the window... (You can append the -y parameter next time to skip confirmation)
```

## Advanced Usage

Please check the documentation homepage → [jmcomic.readthedocs.io (Chinese)](https://jmcomic.readthedocs.io/zh-cn/latest)

Or browse the documentation in the GitHub repository → [github-repo-docs](https://github.com/hect0x7/JMComic-Crawler-Python/blob/master/assets/docs/sources/tutorial/0_common_usage.md)

*(Tip: jmcomic provides many options. For most download requirements, you can find a corresponding configuration or plugin setup.)*

## Key Features

- **Bypass Cloudflare anti-bot mechanisms**
- **Implement the latest decryption logic for the JM APP API (1.6.3)**
- Supports **Async** and **Sync** APIs
- Multiple usages:

  - GitHub Actions: Enter the album ID directly on the webpage to download ([Tutorial: Download JM Albums using GitHub Actions](../docs/sources/tutorial/1_github_actions.md))
  - Command Line: No need to write Python code, easy to use ([Tutorial: Download JM Albums by Command Line](../docs/sources/tutorial/2_command_line.md))
  - Python Code: The most powerful usage, requiring basic Python programming knowledge
- Supports both **Web** and **Mobile** implementations, switchable via configuration (**Mobile is IP restriction-free and very compatible, Web restricts some IP regions but offers higher efficiency**)
- Built-in **auto-retry and domain switching** mechanisms
- Supports structured log collection by download task
- **Highly configurable**

  - Can work smoothly out of the box without configurations
  - Supported formats to generate `Option` instances
  - Configurable items include: `Domains` `Clients` `Disk Caching` `Concurrent chapters/images downloads` `Format Conversions` `Path rules` `Request Meta (headers, cookies, proxies)` `Simplified/Traditional Chinese Conversion`, etc.
- **Highly Extensible**

  - Supports custom callbacks before/after downloading albums/chapters/images
  - Customizable objects: `Downloader` `Option` `Client` `Entities`, etc.
  - Supports custom logging and exception listener mechanics
  - **Supports plugin extensions, with 21 useful built-in plugins**, including `download progress display`, `image-to-PDF conversion`, `long-image stitching`, `ZIP/7z compression`, `browser cookie extraction`, `album update subscriptions`, `favorites export`, and `cover downloads`.

## Prerequisites

* **Python 3.14** is recommended. Minimum supported version is **Python 3.10**.
  > [!NOTE]
  > Python 3.9 and earlier versions are no longer officially supported (EOL). Starting from `2.7.16`, Python 3.9 and below are no longer supported.

* Since this is a personal project, the documentation/examples may occasionally be out of sync. Please feel free to open an Issue for any clarifications.

## Directory Structure

* `.github`: GitHub Actions configuration files
* `assets`: Resources aside from pure code
  * `docs`: Documentation
  * `option`: Test/example configurations
* `src`: Main code base
  * `jmcomic`: Core `jmcomic` package
* `tests`: Unit tests relying on `unittest`
* `usage`: Examples of usage implementations

## Reference Project Credits

### Early Image Segmentation Algorithm + Mobile API

<a href="https://github.com/tonquer/JMComic-qt">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt&theme=radical" />
    <source media="(prefers-color-scheme: light)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
    <img alt="Repo Card" src="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
  </picture>
</a>

## Projects using jmcomic

<a href="https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/en-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/en-light.svg" />
    <img width="100%" alt="Projects using jmcomic" src="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/en-light.svg" />
  </picture>
</a>

## Companion Projects

Three companion projects I built on top of `jmcomic`: **local reading, AI interaction, and Android APK archiving**

| Project | Highlights |
| :---: | :--- |
| <a href="https://github.com/hect0x7/jm-view-server"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /><img width="340" alt="jm-view-server" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /></picture></a> | **📖 Local Manga Reader**<br>Read your downloaded albums in the browser.<br>Supports **vertical scroll / single-page / seamless double-page** reading and **reading on your phone over LAN**.<br>🚀 `pip install jm-view-server && jms` |
| <a href="https://github.com/hect0x7/jmcomic-ai"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /><img width="340" alt="jmcomic-ai" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /></picture></a> | **🤖 Skills & MCP Integration**<br>Connect to Claude Code / Codex, etc. via **Skills + CLI** or **MCP**.<br>No need to memorize album IDs or write configs: search, check comments, and download to PDF in natural language.<br>🚀 `pip install jmcomic-ai` · [Setup Guide](https://github.com/hect0x7/jmcomic-ai) |
| <a href="https://github.com/hect0x7/JMComic-APK"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /><img width="340" alt="JMComic-APK" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /></picture></a> | **📱 Official JM Mobile APK Tracker**<br>Built on `jmcomic`, GitHub Actions periodically checks the official JM Android client<br>and archives the latest official APK to Releases (with iOS installation guide).<br>🚀 [Download the latest APK from Releases](https://github.com/hect0x7/JMComic-APK/releases/latest) |

## Star History

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
  <img width="100%" alt="jmcomic Ecosystem Star History" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
</picture>
