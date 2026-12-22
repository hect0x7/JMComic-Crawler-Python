<!-- 顶部标题 & 统计徽章 -->
<div align="center">
  <h1 style="margin-top: 0" align="center">Python API for JMComic</h1>

  <p align="center">
    <a href="../../README.md">简体中文</a> •
    <a href="./README-en.md">English</a> •
    <a href="./README-jp.md">日本語</a> •
    <strong>한국어</strong>
  </p>

  <p align="center">
  <strong>JMComic 접속을 위한 Python API(웹 및 모바일 지원), GitHub Actions 다운로더 통합 제공 🚀</strong>
  </p>

[![GitHub](https://img.shields.io/badge/-GitHub-181717?logo=github)](https://github.com/hect0x7)
[![Stars](https://img.shields.io/github/stars/hect0x7/JMComic-Crawler-Python?color=orange&label=stars&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/stargazers)
[![Forks](https://img.shields.io/github/forks/hect0x7/JMComic-Crawler-Python?color=green&label=forks&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/forks)
[![GitHub latest releases](https://img.shields.io/github/v/release/hect0x7/JMComic-Crawler-Python?color=blue&label=version)](https://github.com/hect0x7/JMComic-Crawler-Python/releases/latest)
[![PyPI - Downloads](https://img.shields.io/pypi/dm/jmcomic?style=flat&color=hotpink)](https://pepy.tech/projects/jmcomic)
[![Licence](https://img.shields.io/github/license/hect0x7/JMComic-Crawler-Python?color=red)](https://github.com/hect0x7/JMComic-Crawler-Python)
[![Used by](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fhect0x7%2Fhect0x7%2Fused-by%2Fmanifest.json&query=%24.public_dependents&label=used%20by&color=6f42c1&style=flat)](https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents)

</div>




> 이 프로젝트는 JM을 크롤링하기 위한 Python API를 캡슐화한 것입니다.
>
> 몇 줄의 간단한 Python 코드만으로 JM의 앨범을 로컬로 원활하게 다운로드할 수 있으며, 이미지 또한 모두 처리된 상태입니다.
>
> **🧭 빠른 가이드**
> - [튜토리얼: GitHub Actions를 사용하여 다운로드하기](../docs/sources/tutorial/1_github_actions.md)
> - [튜토리얼: 즐겨찾기 데이터를 내보내고 다운로드하기](../docs/sources/tutorial/10_export_favorites.md)
> - [튜토리얼: 다운로드 후 PDF / ZIP / 긴 이미지 / 메타데이터로 내보내기](../docs/sources/tutorial/13_export_and_feature.md)
> - [타워 브로드캐스트: 기장 여러분의 소스 코드 기여와 동참을 환영합니다](../../.github/CONTRIBUTING.md)
>
> **안내: JM 서버의 부하를 줄이기 위해 한 번에 너무 많은 앨범을 다운로드하지 말아주세요 🙏🙏🙏**


<div align="center">

https://github.com/user-attachments/assets/92069def-5d5b-468f-b8a7-bc7fbd2887a0

</div>

<details>
<summary>🗺️ <b>펼쳐 보기: JMComic 기능 아키텍처 한눈에 보기</b></summary>
<br>

![introduction.jpg](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-intro-main.png)
</details>

## 프로젝트 소개

본 프로젝트는 앨범 다운로드에서 출발하여 현재 JMComic 웹 및 모바일의 주요 기능을 대부분 지원하며, 동기(Sync)와 비동기(Async) 두 가지 Python API를 제공합니다.

![JMComic 기능 개요](https://raw.githubusercontent.com/hect0x7/hect0x7/master/images/jmcomic-features.png)

| 모듈 | 주요 기능 |
| --- | --- |
| **다운로드** | 전체 앨범 / 단일 챕터 / 일괄 다운로드, 이미지 복호화 복원, 포맷 변환, [PDF / ZIP / 긴 이미지 / 메타데이터 내보내기](../docs/sources/tutorial/13_export_and_feature.md) |
| **탐색** | 앨범·챕터 상세 정보, 검색, 인기 태그, 카테고리 랭킹 및 차트, 주간 추천, 연재 업데이트, 랜덤 추천 ([자주 쓰는 예제](../docs/sources/tutorial/0_common_usage.md)) |
| **댓글** | 전체 및 앨범 댓글 조회, 작성 / 답글 / 삭제 |
| **계정** | [로그인](../docs/sources/tutorial/17_login.md), 즐겨찾기 관리, 좋아요, 시청 기록, 업데이트 추적, 태그 즐겨찾기, 사용자 프로필, 일일 출석 및 보충 출석 |
| **플러그인** | [컬러 진행률 표시줄](../docs/sources/tutorial/15_download_progress.md), [즐겨찾기 내보내기](../docs/sources/tutorial/10_export_favorites.md), 브라우저 쿠키 자동 로그인, 증분 업데이트 구독, 표지 다운로드, Calibre 메타데이터, 이메일 알림 등 [20+ 내장 플러그인](../docs/sources/tutorial/6_plugin.md) |
| **사용 방식** | 동기 & [비동기 API](../docs/sources/tutorial/14_async_usage.md), 웹 & 모바일 클라이언트, [`jmcomic` / `jmv` 커맨드라인](../docs/sources/tutorial/2_command_line.md), [GitHub Actions](../docs/sources/tutorial/1_github_actions.md) |

## 설치 가이드

> ⚠ Python이 시스템에 설치되어 있지 않다면, 다음 단계를 진행하기 전에 먼저 [Python 공식 사이트](https://www.python.org/downloads/) 에서 다운로드하여 설치해주시기 바랍니다.
> **Python 3.14 사용을 권장합니다**

* 공식 pip 저장소를 통한 설치 (추천. 업데이트 명령어도 동일합니다)

  ```shell
  pip install jmcomic -U
  ```
* 소스코드를 이용한 설치

  ```shell
  pip install git+https://github.com/hect0x7/JMComic-Crawler-Python
  ```

## 빠른 시작

### 1. 앨범 다운로드하기

아래의 간단한 코드를 사용하면 `JM123` 앨범의 모든 챕터 이미지를 다운로드할 수 있습니다:

```python
import jmcomic  # 이 모듈을 임포트합니다. 사전 설치 필요.

jmcomic.download_album('123')  # 다운로드하려는 앨범의 ID를 함수에 넘겨 로컬에 저장합니다.

# Async API도 사용할 수 있습니다 (자세한 내용은 튜토리얼 참고: https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/14_async_usage/)
import asyncio

asyncio.run(jmcomic.download_album_async('123'))
```

위에 보이는 `download_album` 메서드는 구성 항목을 제어하는 부가적인 `option` 매개변수를 지원합니다. (예: JM 도메인, 네트워크 프록시, 이미지 포맷 변환, 플러그인 등)

사용자 환경에 맞게 이러한 구성 옵션이 필요할 수도 있습니다. 구성 파일로 옵션을 만들고 이를 사용하여 다운로드하는 것을 권장합니다. 아래의 챕터를 참고하세요:


### 2. Option 설정을 사용하여 앨범 다운로드

1. 먼저 구성 파일을 하나 만듭니다. 이름은 자율이며, 예시로 `option.yml`을 만들어보겠습니다.

   파일에는 특정한 구문 형식이 존재합니다. 문서를 참조해주세요 → [환경 설정 파일 안내](../docs/sources/option_file_syntax.md)

   한 가지 데모를 보여드리자면, 다운로드한 이미지를 png 포맷으로 변환하고 싶으시다면 `option.yml`안에 아래와 비슷한 내용을 기입하면 됩니다:

```yml
download:
  image:
    suffix: .png # 이 구성은 다운로드된 이미지를 png 로 변환하는데 쓰입니다.
```

2. 두 번째로, 아래의 Python 코드를 실행합니다.

```python
import jmcomic

# 환경 설정 객체를 생성합니다
option = jmcomic.create_option_by_file('내 설정 파일 경로, 예: D:/option.yml')
# 생성된 option 객체를 통해 앨범을 다운로드합니다
jmcomic.download_album(123, option)
# 동등한 사용법: option.download_album(123)
```

### 3. 커맨드라인 (명령줄) 사용법

> [!TIP]
> 앨범만 다운로드하려면 위 방법보다 커맨드라인을 사용하는 것이 훨씬 간단하고 직관적입니다.
>
> 예를 들어 Windows에서는 `Win + R`을 누르고 `jmcomic xxx`를 입력하면 바로 다운로드할 수 있습니다.

예시: 123번 앨범을 다운로드하는 명령어

```sh
jmcomic 123
```

123번 앨범과 456번 챕터를 동시에 다운로드하는 명령어

```sh
jmcomic 123 p456
```

커맨드라인 모드에서는 임의의 Option을 통한 커스텀 설정을 지원합니다. 환경변수나 명령어 인자를 설정할 수 있습니다:

a. 명령줄 매개변수 `--option`을 사용해 파일 경로를 지정

```sh
jmcomic 123 --option="D:/a.yml"
```

b. 명령어는 그대로 두고 환경 변수 `JM_OPTION_PATH`에 옵션 파일 경로를 설정 (권장)

> [!TIP]
> 환경 변수 설정 방법은 검색을 참고하거나 PowerShell에서 `setx JM_OPTION_PATH "D:/a.yml"`을 실행하세요 (재시작 후 적용됩니다).

또한 `jmcomic`은 깔끔한 터미널 진행률 표시줄을 기본 활성화 상태로 제공하며, 추가 의존성 `pip install rich`를 설치하면 아래와 같이 표시됩니다:

![jmcomic 커맨드라인 다운로드 진행률](../docs/sources/images/download_progress_terminal.png)

자세한 활성화 방법은 문서를 참고하세요: [다운로드 진행률 표시줄 활성화](../docs/sources/tutorial/15_download_progress.md)

### 4. 앨범 세부 정보 확인 (jmv 명령어)

> [!NOTE]
> `jmv` 명령어는 앨범을 다운로드하지 않고 세부 정보를 빠르게 확인할 때 사용합니다.
>
> **적용 시나리오**: 특정 웹사이트에서 *알 수 없는 작품 번호*를 발견하고 어떤 앨범인지 빠르게 확인하고 싶을 때. 원본 텍스트를 복사한 후 `Win + R`을 누르고 `jmv [붙여넣은 내용]`을 입력하면 됩니다.
>
> 임의의 텍스트에서 숫자만 추출하여 번호로 인식할 수 있어 다양한 형태의 텍스트를 바로 붙여넣기에 편리합니다.

예시:

```sh
# 번호를 직접 입력
jmv 350234

# 텍스트가 섞인 내용에서 숫자만 추출 (350234 추출)
jmv 350이거안본사람234

# option 파일 지정 (환경 변수도 지원, 사용법은 위와 동일)
jmv 350234 --option="D:/a.yml"

# 여러 번호를 한 번에 조회할 수 있으며, -y로 Enter 확인을 건너뛰고 --json으로 구조화된 JSON 출력 가능 (전체 옵션은 jmv -h 참고)
jmv 350234 JM438516 -y
jmv 350234 --json
```

출력 예시:

```text
🔍 검색 중... 작품 번호 - [350234] 세부 정보

──────────────────────────────────────────────────
  📖 제목:  xxx
  🆔 ID:     JM350234
  🔗 링크:   https://18comic.vip/album/350234/
  ✍️ 작가:   Author1, Author2
──────────────────────────────────────────────────
  📅 게시일:    2022-06-15
  📅 업데이트:  2023-01-01
  📄 총 페이지:  50
  👀 조회수:    2M
  ❤️ 좋아요:    77K
  💬 댓글:     9801
──────────────────────────────────────────────────
  🏷️ 태그:       태그1, 태그2, ...
  🎭 캐릭터:     캐릭터A, 캐릭터B, ...
  📚 작품:       작품1, 작품2, ...
──────────────────────────────────────────────────
  📑 챕터 (2):
     제1화  상  (id: 350234)
     제2화  하  (id: 350235)
──────────────────────────────────────────────────

[실행 종료] 창을 닫으려면 Enter 키를 누르세요... (다음 번에는 -y 매개변수를 추가하여 확인을 건너뛸 수 있습니다)
```

## 활용법

자세한 활용 문서를 원하시면 문서 사이트로 접속하세요 → [jmcomic.readthedocs.io](https://jmcomic.readthedocs.io/zh-cn/latest)

또는 GitHub 저장소의 문서를 확인하세요 → [github-repo-docs](https://github.com/hect0x7/JMComic-Crawler-Python/blob/master/assets/docs/sources/tutorial/0_common_usage.md)

(힌트: jmcomic은 다양한 다운로드 설정 항목을 제공합니다. 대부분의 다운로드 요구 사항과 관련된 구성 항목 및 플러그인을 쉽게 찾을 수 있을 것입니다.)

## 프로젝트의 특징

- **Cloudflare 크롤러 방지 수칙 우회**
- **금만(1.6.3) APP 인터페이스 최근의 암호화/복호화 알고리즘 완벽 지원**
- **Async** 및 **Sync** 두 가지 API 지원
- 다양한 사용 방법:

  - GitHub Actions: 웹페이지 내 바로 앨범 ID를 통하여 받을 수 있습니다. ([튜토리얼：GitHub Actions를 이용해 다운로드](../docs/sources/tutorial/1_github_actions.md))
  - 커맨드라인: 파이썬 코드를 짤 필요 없이 단순합니다. ([튜토리얼：명령줄을 이용해 다운로드](../docs/sources/tutorial/2_command_line.md))
  - Python 코드 구현: 가장 직관적이고 강력하며 최소한의 파이썬 기반 지식이 필요합니다.
- **웹 인터페이스** 및 **모바일 인터페이스** 지원. 간단한 구성을 통한 전환 지원. (**모바일 구동환경에서의 IP제한을 돌파하고 뛰어난 호환이 됩니다, 웹은 특정 지역에서 제약받지만 성능은 최고입니다.**)
- **자동 재접속(Retry) 및 도메인 전환 구조** 기본지원
- 다운로드 작업 단위의 구조화된 로그 수집 지원
- **강력한 구성 옵션**

  - 환경 구성 없이도 매우 편하게 즐길 수 있습니다.
  - 각종 파일 포맷 종류 지원
  - 구성 가능 요소: `요청된 도메인 네임` `클라이언트 구현체` `디스크 캐시 사용 여부` `동시에 다운로드 할 파일의 개수` `포맷 바꾸기` `규칙적으로 이미지 저장하기` `요청용 메타데이터정보들(headers, cookies, proxies)` `중국어 간체/번체 변환` 등등
- **자율성 확보 (Extensible)**

  - 챕터/이미지의 다운로드 전, 다운로드 후의 콜백 기능 및 커스텀 함수 동작.
  - 여러 사용자 정의 클래스를 구성하도록 개방: `Downloader (스케줄 관리)` `Option (구성 관리)` `Client (요청 관리)` `Entity 생성` 및 등등.
  - 사용자 맞춤형 로거, 에러 감지기 시스템 
  - **플러그인 확장을 지원하며, 현재 21개의 실용적인 플러그인을 내장하고 있습니다**. `다운로드 진행률 표시`, `이미지 PDF 병합`, `긴 이미지 이어 붙이기`, `ZIP/7z 압축`, `브라우저 쿠키 가져오기`, `앨범 업데이트 구독`, `즐겨찾기 내보내기`, `표지 다운로드` 등을 제공합니다.

## 사용 팁

* **Python 3.14**를 권장하며, 최소 지원 버전은 **Python 3.10**입니다.
  > [!NOTE]
  > Python 3.9 및 이전 버전은 모두 공식 지원이 종료(EOL)되었으며, `2.7.16`부터는 Python 3.9 이하 버전을 지원하지 않습니다.

* 여유 시간에 만들어 지는 프로젝트이기에 정보나 활용 코드의 늦은 갱신이 다분합니다. 이슈(Issue)페이지로 연락주시기 바랍니다!

## 프로젝트 폴더 안내

* `.github`: GitHub Actions 구성 파일
* `assets`: 코드가 아닌 관련 리소스
  * `docs`: 상세 가이드 및 관련 프로젝트 설명 문서
  * `option`: 설정 샘플 예제
* `src`: 실용 소스코드 폴더
  * `jmcomic`: `jmcomic` 핵심 모듈
* `tests`: 유닛 테스트 패키지 구조, 자동화 테스트
* `usage`: 실사용 시 참조하면 좋은 활용 구조

## 참고 프로젝트 감사

### 초기 이미지 분할 알고리즘 + 모바일 API

<a href="https://github.com/tonquer/JMComic-qt">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt&theme=radical" />
    <source media="(prefers-color-scheme: light)" srcset="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
    <img alt="Repo Card" src="https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=JMComic-qt" />
  </picture>
</a>

## jmcomic을 사용하는 프로젝트

<a href="https://github.com/hect0x7/JMComic-Crawler-Python/network/dependents">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ko-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ko-light.svg" />
    <img width="100%" alt="jmcomic을 사용하는 프로젝트" src="https://raw.githubusercontent.com/hect0x7/hect0x7/used-by/showcase/ko-light.svg" />
  </picture>
</a>

## 관련 프로젝트

`jmcomic`을 기반으로 제가 만든 3개의 관련 프로젝트: **로컬 감상, AI 연동, Android APK 아카이브**

| 프로젝트 | 소개 |
| :---: | :--- |
| <a href="https://github.com/hect0x7/jm-view-server"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /><img width="340" alt="jm-view-server" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jm-view-server.svg" /></picture></a> | **📖 로컬 만화 뷰어**<br>다운로드한 만화를 브라우저로 감상합니다.<br>**세로 스크롤 / 단면 / 연속 양면** 보기와 **LAN을 통한 스마트폰 감상**을 지원합니다.<br>🚀 `pip install jm-view-server && jms` |
| <a href="https://github.com/hect0x7/jmcomic-ai"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /><img width="340" alt="jmcomic-ai" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-jmcomic-ai.svg" /></picture></a> | **🤖 Skills & MCP 연동**<br>**Skills + CLI** 및 **MCP** 두 가지 경로로 Claude Code / Codex 등에 연결합니다.<br>번호나 설정을 외울 필요 없이 자연어로 검색, 댓글 확인, PDF 변환 다운로드까지 처리합니다.<br>🚀 `pip install jmcomic-ai` · [연동 가이드 보기](https://github.com/hect0x7/jmcomic-ai) |
| <a href="https://github.com/hect0x7/JMComic-APK"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /><img width="340" alt="JMComic-APK" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/pin-JMComic-APK.svg" /></picture></a> | **📱 공식 모바일 APK 자동 트래커**<br>`jmcomic` 기반으로 GitHub Actions가 공식 Android 클라이언트를 주기적으로 확인하고,<br>최신 공식 APK를 Releases에 자동 보관합니다 (iOS 설치 안내 포함).<br>🚀 [Releases에서 최신 APK 다운로드](https://github.com/hect0x7/JMComic-APK/releases/latest) |

## Star History

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
  <img width="100%" alt="jmcomic 생태계 Star History" src="https://raw.githubusercontent.com/hect0x7/hect0x7/output/profile/star-history.svg" />
</picture>
