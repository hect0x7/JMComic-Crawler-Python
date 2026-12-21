"""
本子/章节元数据构建、序列化、落盘与读取工具。

面向用户的目标（targets）：
- jms：给 jm-view-server 及本地阅读使用（默认写出 .meta_jm.yaml，可在插件中切换 jms_format='json'）
- comicinfo：ComicInfo.xml（Komga / Kavita / Mihon 等漫画阅读器通用）
- calibre：metadata.opf（委托 jmcomic-calibre 生成，供 Calibre 导入）
"""
from __future__ import annotations

import datetime
import json
import os
import tempfile
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

_METADATA_WRITE_LOCK = threading.Lock()

METADATA_SCHEMA_VERSION = 1

METADATA_TARGET_JMS = 'jms'
METADATA_TARGET_COMICINFO = 'comicinfo'
METADATA_TARGET_CALIBRE = 'calibre'
METADATA_TARGETS: tuple[str, ...] = (
    METADATA_TARGET_JMS,
    METADATA_TARGET_COMICINFO,
    METADATA_TARGET_CALIBRE,
)

METADATA_FORMAT_YAML = 'yaml'
METADATA_FORMAT_JSON = 'json'
METADATA_FORMAT_COMICINFO = 'comicinfo'
METADATA_FORMAT_OPF = 'opf'
METADATA_JMS_FORMATS: tuple[str, ...] = (
    METADATA_FORMAT_YAML,
    METADATA_FORMAT_JSON,
)

DEFAULT_METADATA_FILENAME_MAP: dict[str, str] = {
    METADATA_FORMAT_YAML: '.meta_jm.yaml',
    METADATA_FORMAT_JSON: '.meta_jm.json',
    METADATA_FORMAT_COMICINFO: 'ComicInfo.xml',
    METADATA_FORMAT_OPF: 'metadata.opf',
}

KNOWN_METADATA_FILENAMES = frozenset(DEFAULT_METADATA_FILENAME_MAP.values())


def get_yaml_safe_loader():
    import yaml
    return getattr(yaml, 'CSafeLoader', yaml.SafeLoader)


def get_yaml_safe_dumper():
    import yaml
    return getattr(yaml, 'CSafeDumper', yaml.SafeDumper)


def normalize_metadata_target_name(raw_target: Any) -> str:
    if not isinstance(raw_target, str) or not raw_target.strip():
        raise ValueError(f'无效的元数据目标: {raw_target!r}')
    key = raw_target.strip().lower()
    if key in METADATA_TARGETS:
        return key
    supported = ', '.join(METADATA_TARGETS)
    raise ValueError(
        f'不支持的元数据目标: {raw_target!r}，可选: {supported}'
        '（若需切换 jms 的 yaml/json 格式或配置 calibre 参数，请使用 metadata 插件）'
    )


def normalize_jms_format(raw_format: Any = METADATA_FORMAT_YAML) -> str:
    if not isinstance(raw_format, str) or not raw_format.strip():
        raise ValueError(f'无效的 jms_format: {raw_format!r}，可选: yaml, json')
    key = raw_format.strip().lower()
    if key in METADATA_JMS_FORMATS:
        return key
    raise ValueError(f'不支持的 jms_format: {raw_format!r}，可选: yaml, json')


def normalize_metadata_targets(raw: Any) -> list[str]:
    """
    将 download.metadata / MetadataPlugin.targets 参数归一化为去重后的目标名称列表：
    - None / False / [] -> []
    - True -> ['jms']
    - 'jms' -> ['jms']
    - ['jms', 'comicinfo', 'calibre'] -> ['jms', 'comicinfo', 'calibre']
    """
    if raw is None or raw is False:
        return []
    if raw is True:
        return [METADATA_TARGET_JMS]
    if isinstance(raw, str):
        return [normalize_metadata_target_name(raw)]
    if isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        raise ValueError(
            f'metadata 配置类型无效，预期 bool / str / list[str]，实际为 {type(raw).__name__}'
        )

    normalized: list[str] = []
    seen = set()
    for item in items:
        target = normalize_metadata_target_name(item)
        if target in seen:
            continue
        seen.add(target)
        normalized.append(target)
    return normalized


def resolve_metadata_specs(
    targets: Any,
    jms_format: str = METADATA_FORMAT_YAML,
) -> list[tuple[str, str]]:
    """
    将用户目标列表与 jms_format 解析为内部 (format, filename) 列表。
    """
    target_list = normalize_metadata_targets(targets)
    if not target_list:
        return []
    resolved_jms_fmt = normalize_jms_format(jms_format)
    specs: list[tuple[str, str]] = []
    for target in target_list:
        if target == METADATA_TARGET_JMS:
            fmt = resolved_jms_fmt
        elif target == METADATA_TARGET_COMICINFO:
            fmt = METADATA_FORMAT_COMICINFO
        else:
            fmt = METADATA_FORMAT_OPF
        specs.append((fmt, DEFAULT_METADATA_FILENAME_MAP[fmt]))
    return specs


def _now_iso_local() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _stringify_list(values: Any) -> list[str]:
    if not values:
        return []
    return [str(v).strip() for v in values if v is not None and str(v).strip()]


def build_photo_metadata(
    photo,
    album=None,
    downloaded_at: str | None = None,
) -> dict[str, Any]:
    """
    从 JmPhotoDetail（及其关联 JmAlbumDetail）构建可移植的标准化元数据字典。
    严禁写入账号状态（is_favorite/liked）、凭据或本机绝对路径。
    """
    album_obj = album if album is not None else photo.from_album
    timestamp = downloaded_at or _now_iso_local()

    photo_id = str(photo.photo_id)
    photo_index = _safe_int(photo.album_index, 1)
    photo_title = str(photo.name or '').strip()
    photo_page_count = len(photo.page_arr) if photo.page_arr is not None else 0
    photo_entry: dict[str, Any] = {
        'photo_id': photo_id,
        'index': photo_index,
        'title': photo_title,
        'page_count': photo_page_count,
    }

    if album_obj is not None:
        episodes = []
        for ep in (album_obj.episode_list or []):
            if len(ep) >= 3:
                episodes.append({
                    'photo_id': str(ep[0]),
                    'index': _safe_int(ep[1], 1),
                    'title': str(ep[2] or '').strip(),
                })
        if not episodes:
            episodes = [dict(photo_entry)]

        page_count = _safe_int(album_obj.page_count, 0)
        if page_count <= 0 and photo.page_arr:
            page_count = len(photo.page_arr)

        return {
            'schema_version': METADATA_SCHEMA_VERSION,
            'source': 'jmcomic',
            'scope': 'album',
            'album_id': str(album_obj.album_id),
            'series_id': str(album_obj.series_id or '0'),
            'name': str(album_obj.name or '').strip(),
            'authors': _stringify_list(album_obj.authors),
            'tags': _stringify_list(album_obj.tags),
            'works': _stringify_list(album_obj.works),
            'actors': _stringify_list(album_obj.actors),
            'description': str(album_obj.description or '').strip(),
            'page_count': page_count,
            'pub_date': str(album_obj.pub_date or '').strip(),
            'update_date': str(album_obj.update_date or '').strip(),
            'stats': {
                'likes': str(album_obj.likes or '').strip(),
                'views': str(album_obj.views or '').strip(),
                'comment_count': _safe_int(album_obj.comment_count, 0),
            },
            'episodes': episodes,
            'photo': dict(photo_entry),
            'photos': [dict(photo_entry)],
            'downloaded_at': timestamp,
        }

    # 直接 download_photo 且未关联 JmAlbumDetail 时，零额外请求写出精简元数据
    author_val = str(photo.author or '').strip()
    authors = [author_val] if author_val else []

    return {
        'schema_version': METADATA_SCHEMA_VERSION,
        'source': 'jmcomic',
        'scope': 'photo',
        'album_id': str(photo.album_id),
        'series_id': str(photo._series_id or '0'),
        'name': photo_title,
        'authors': authors,
        'tags': _stringify_list(photo.tags),
        'works': [],
        'actors': [],
        'description': '',
        'page_count': photo_page_count,
        'pub_date': '',
        'update_date': '',
        'stats': {},
        'episodes': [dict(photo_entry)],
        'photo': dict(photo_entry),
        'photos': [dict(photo_entry)],
        'downloaded_at': timestamp,
    }


def merge_same_dir_photo_metadata(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> dict[str, Any]:
    """
    当多章被拍平下载到同一个目录（如 Bd / Aid）时，合并同一本子的 photos 列表，
    保留所有已落盘章节条目，同时用最新元数据刷新本子主体字段。
    """
    if not isinstance(existing, dict):
        return incoming
    if str(existing.get('album_id', '')) != str(incoming.get('album_id', '')):
        return incoming

    merged = dict(incoming)
    existing_entries = existing.get('photos') or (
        [existing['photo']] if isinstance(existing.get('photo'), dict) else []
    )
    by_pid: dict[str, dict[str, Any]] = {}
    for entry in [*existing_entries, *(incoming.get('photos') or [])]:
        if isinstance(entry, dict) and entry.get('photo_id'):
            item = {
                'photo_id': str(entry['photo_id']),
                'index': _safe_int(entry.get('index', 1), 1),
                'title': str(entry.get('title', '') or ''),
            }
            if 'page_count' in entry:
                item['page_count'] = _safe_int(entry.get('page_count', 0), 0)
            by_pid[item['photo_id']] = item

    merged['photos'] = sorted(by_pid.values(), key=lambda item: (item['index'], item['photo_id']))
    return merged


def serialize_metadata_yaml(data: dict[str, Any]) -> str:
    import yaml
    dumper = get_yaml_safe_dumper()
    return yaml.dump(
        data,
        Dumper=dumper,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        indent=2,
    )


def parse_metadata_yaml(text: str) -> dict[str, Any]:
    import yaml
    loader = get_yaml_safe_loader()
    data = yaml.load(text, Loader=loader)
    return data if isinstance(data, dict) else {}


def serialize_metadata_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def _parse_date_ymd(date_str: str) -> tuple[str | None, str | None, str | None]:
    if not date_str:
        return None, None, None
    parts = date_str.split(' ')[0].split('-')
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return parts[0], str(int(parts[1])), str(int(parts[2]))
    return None, None, None


def serialize_metadata_comicinfo(data: dict[str, Any]) -> str:
    root = ET.Element('ComicInfo')
    root.set('xmlns:xsd', 'http://www.w3.org/2001/XMLSchema')
    root.set('xmlns:xsi', 'http://www.w3.org/2001/XMLSchema-instance')

    def add_text(tag: str, value: str | None):
        if value is not None and str(value).strip() != '':
            el = ET.SubElement(root, tag)
            el.text = str(value).strip()

    photo = data.get('photo') or {}
    album_name = data.get('name') or ''
    photo_title = photo.get('title') or album_name
    episodes = data.get('episodes') or []
    is_multi = len(episodes) > 1

    add_text('Title', photo_title if is_multi else album_name)
    if is_multi:
        add_text('Series', album_name)
        add_text('Number', str(photo.get('index', '')))
        add_text('Count', str(len(episodes)))
    elif data.get('works'):
        add_text('Series', ', '.join(data['works']))

    if data.get('description'):
        add_text('Summary', data['description'])
    if data.get('authors'):
        add_text('Writer', ', '.join(data['authors']))
    if data.get('tags'):
        add_text('Tags', ', '.join(data['tags']))
    if data.get('actors'):
        add_text('Characters', ', '.join(data['actors']))
    xml_page_count = (photo.get('page_count') or data.get('page_count')) if is_multi else (data.get('page_count') or photo.get('page_count'))
    if xml_page_count:
        add_text('PageCount', str(xml_page_count))

    year, month, day = _parse_date_ymd(str(data.get('pub_date') or ''))
    if year:
        add_text('Year', year)
        add_text('Month', month)
        add_text('Day', day)

    album_id = str(data.get('album_id') or '')
    photo_id = str(photo.get('photo_id') or '')
    if album_id:
        add_text('Web', f'https://18comic.vip/album/{album_id}/')
    notes_parts = [f'source=jmcomic']
    if album_id:
        notes_parts.append(f'album_id={album_id}')
    if photo_id:
        notes_parts.append(f'photo_id={photo_id}')
    add_text('Notes', '; '.join(notes_parts))

    if hasattr(ET, 'indent'):
        ET.indent(root, space='  ')
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding='unicode') + '\n'


def atomic_write_text(filepath: str, content: str) -> None:
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            newline='\n',
            dir=parent,
            prefix='.tmp_jm_meta_',
            delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, filepath)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _read_existing_structured_meta(filepath: str, fmt: str) -> dict[str, Any] | None:
    if not os.path.isfile(filepath):
        return None
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            text = f.read()
        if fmt == METADATA_FORMAT_YAML:
            return parse_metadata_yaml(text)
        if fmt == METADATA_FORMAT_JSON:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None
    return None


def write_photo_metadata_entries(
    target_dir: str,
    photo,
    album=None,
    targets: Any = METADATA_TARGET_JMS,
    jms_format: str = METADATA_FORMAT_YAML,
    calibre_include_cover: bool = False,
    calibre_fields: dict[str, Any] | None = None,
    downloader=None,
    download_cover: bool = True,
    on_opf_ignored=None,
    on_warning=None,
    on_written: Callable[[str, str], None] | None = None,
) -> list[tuple[str, str]]:
    """
    将指定目标的元数据写入 photo 所在目录，返回实际写出的 (format, abs_filepath) 列表。
    """
    specs = resolve_metadata_specs(targets, jms_format=jms_format)
    if not specs:
        return []

    os.makedirs(target_dir, exist_ok=True)
    base_meta = build_photo_metadata(photo, album=album)
    album_obj = album if album is not None else photo.from_album
    written: list[tuple[str, str]] = []

    for fmt, filename in specs:
        filepath = os.path.abspath(os.path.join(target_dir, filename))

        if fmt in (METADATA_FORMAT_YAML, METADATA_FORMAT_JSON):
            serializer = serialize_metadata_yaml if fmt == METADATA_FORMAT_YAML else serialize_metadata_json
            with _METADATA_WRITE_LOCK:
                existing = _read_existing_structured_meta(filepath, fmt)
                data = merge_same_dir_photo_metadata(existing, base_meta)
                atomic_write_text(filepath, serializer(data))
            written.append((fmt, filepath))
            if on_written is not None:
                on_written(fmt, filepath)

        elif fmt == METADATA_FORMAT_COMICINFO:
            with _METADATA_WRITE_LOCK:
                atomic_write_text(filepath, serialize_metadata_comicinfo(base_meta))
            written.append((fmt, filepath))
            if on_written is not None:
                on_written(fmt, filepath)

        elif fmt == METADATA_FORMAT_OPF:
            if album_obj is None:
                if on_warning:
                    on_warning(f'metadata[calibre]: 缺少 album 信息，跳过为 photo-{photo.photo_id} 生成 metadata.opf')
                continue
            import jmcomic_calibre
            include_cover = bool(calibre_include_cover)
            cover_path = os.path.join(os.path.dirname(filepath), 'cover.jpg')
            if download_cover and include_cover and downloader is not None and downloader.client is not None:
                if not os.path.exists(cover_path):
                    downloader.client.download_album_cover(album_obj.id, cover_path, '')
            with _METADATA_WRITE_LOCK:
                jmcomic_calibre.export_opf(
                    album=album_obj,
                    opf_path=filepath,
                    fields=calibre_fields,
                    include_cover=include_cover,
                    on_ignored=on_opf_ignored,
                )
            if include_cover and downloader is not None and os.path.isfile(cover_path):
                downloader.record_metadata_filepath(photo, cover_path)
            written.append((fmt, filepath))
            if on_written is not None:
                on_written(fmt, filepath)

    return written


def write_photo_metadata_files(
    target_dir: str,
    photo,
    album=None,
    targets: Any = METADATA_TARGET_JMS,
    jms_format: str = METADATA_FORMAT_YAML,
    calibre_include_cover: bool = False,
    calibre_fields: dict[str, Any] | None = None,
    downloader=None,
    on_opf_ignored=None,
    on_warning=None,
) -> list[str]:
    """
    将指定目标的元数据写入 photo 所在目录，返回实际写出的文件绝对路径列表。
    """
    return [
        path for _, path in write_photo_metadata_entries(
            target_dir=target_dir,
            photo=photo,
            album=album,
            targets=targets,
            jms_format=jms_format,
            calibre_include_cover=calibre_include_cover,
            calibre_fields=calibre_fields,
            downloader=downloader,
            on_opf_ignored=on_opf_ignored,
            on_warning=on_warning,
        )
    ]
