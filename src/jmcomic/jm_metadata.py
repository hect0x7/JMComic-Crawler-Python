"""
本子/章节元数据构建、序列化、落盘与读取工具。

面向用户的目标（targets）：
- jms：给 jm-view-server 及本地阅读使用（默认写出 meta_jm.yml，可在插件中切换 jms_format='json'）
- comicinfo：ComicInfo.xml（Komga / Kavita / Mihon 等漫画阅读器通用）
- calibre：metadata.opf（优先使用 jmcomic-calibre，未安装时自动使用内置实现，供 Calibre 导入）
"""
from __future__ import annotations

import datetime
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import yaml

from .common import YamlSafeDumper, YamlSafeLoader

METADATA_SCHEMA_VERSION = 1

DUBLIN_CORE_ELEMENTS: frozenset[str] = frozenset({
    'title', 'creator', 'subject', 'description', 'publisher',
    'contributor', 'date', 'type', 'format', 'identifier',
    'source', 'language', 'relation', 'coverage', 'rights',
})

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
    METADATA_FORMAT_YAML: 'meta_jm.yml',
    METADATA_FORMAT_JSON: 'meta_jm.json',
    METADATA_FORMAT_COMICINFO: 'ComicInfo.xml',
    METADATA_FORMAT_OPF: 'metadata.opf',
}

METADATA_READ_PRIORITY: tuple[str, ...] = (
    METADATA_FORMAT_YAML,
    METADATA_FORMAT_JSON,
    METADATA_FORMAT_COMICINFO,
    METADATA_FORMAT_OPF,
)

KNOWN_METADATA_FILENAMES = frozenset(DEFAULT_METADATA_FILENAME_MAP.values())

# 仅匹配文档头部 XML 声明内的 encoding 属性，避免误命中正文中的 encoding="..."
_XML_ENCODING_RE = re.compile(r'^\s*<\?xml\b[^?]*?\bencoding\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_XML_DECL_ENCODING_RE = re.compile(r'^(<\?xml\b[^?]*?)\bencoding\s*=\s*["\'][^"\']+["\']', re.IGNORECASE)
_WEB_ALBUM_ID_RE = re.compile(r'/album/(\d+)')
# 匹配 Calibre/OPF 中带 jmcomic: 或 jm: 前缀的 identifier 值
_OPF_JM_PREFIX_RE = re.compile(r'^(?:jmcomic|jm)\s*:\s*', re.IGNORECASE)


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
        'downloaded_at': timestamp,
    }


def serialize_metadata_yaml(data: dict[str, Any]) -> str:
    return yaml.dump(
        data,
        Dumper=YamlSafeDumper,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        indent=2,
    )


def parse_metadata_yaml(text: str) -> dict[str, Any]:
    """
    解析 YAML 元数据文本；非映射根节点返回空字典，语法错误向上抛出。
    """
    data = yaml.load(text, Loader=YamlSafeLoader)
    return data if isinstance(data, dict) else {}


def serialize_metadata_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def parse_metadata_json(text: str) -> dict[str, Any]:
    """
    解析 JSON 元数据文本；非对象根节点返回空字典，语法错误向上抛出 JSONDecodeError。
    """
    data = json.loads(text)
    return data if isinstance(data, dict) else {}


def _local_xml_tag(tag: str) -> str:
    """去除 XML 标签名或属性名中的命名空间前缀 `{ns}`。"""
    return tag.rsplit('}', 1)[-1]


def _split_csv(value: str | None) -> list[str]:
    """按逗号切分并去重保序，过滤空白项。"""
    if not value:
        return []
    items: list[str] = []
    seen: set[str] = set()
    for part in value.split(','):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


def _parse_notes_kv(notes: str) -> dict[str, str]:
    """解析 ComicInfo Notes 中形如 `source=jmcomic; album_id=123; photo_id=456` 的键值片段。"""
    parsed: dict[str, str] = {}
    if not notes:
        return parsed
    for segment in notes.split(';'):
        if '=' not in segment:
            continue
        k, v = segment.split('=', 1)
        key = k.strip().lower()
        val = v.strip()
        if key and val:
            parsed[key] = val
    return parsed


def _parse_xml_root(text: str, label: str) -> ET.Element | None:
    """解析 XML 文本返回根节点；空白文本返回 None，畸形 XML 抛出 ValueError。"""
    stripped = text.lstrip('\ufeff').strip()
    if not stripped:
        return None
    # 已解码为 str 后若头部声明 encoding="utf-16" 等非 UTF-8 编码，先移除声明中的 encoding 属性再交给 Expat
    normalized = _XML_DECL_ENCODING_RE.sub(r'\1', stripped, count=1)
    try:
        return ET.fromstring(normalized)
    except ET.ParseError as e:
        raise ValueError(f'{label} XML 解析失败: {e}') from e


def _format_ymd(year: str, month: str, day: str) -> str:
    """将 ComicInfo 的 Year/Month/Day 拼装为 ISO 风格日期字符串。"""
    if not (year and year.isdigit()):
        return ''
    y = f'{int(year):04d}'
    if month and month.isdigit():
        m = f'{int(month):02d}'
        if day and day.isdigit():
            return f'{y}-{m}-{int(day):02d}'
        return f'{y}-{m}'
    return y


def parse_metadata_comicinfo(text: str) -> dict[str, Any]:
    """
    解析 ComicInfo.xml 文本并归一化为与 meta_jm.yml 对齐的字典结构。

    - 空白文本或根节点非 `<ComicInfo>` 返回空字典 `{}`；
    - 畸形 XML 抛出 `ValueError`（由 `read_metadata_file` / `read_dir_metadata` 负责安全跳过损坏文件）。
    """
    root = _parse_xml_root(text, 'ComicInfo.xml')
    if root is None or _local_xml_tag(root.tag).lower() != 'comicinfo':
        return {}

    fields: dict[str, str] = {}
    for child in root:
        tag = _local_xml_tag(child.tag)
        val = (child.text or '').strip()
        if val and tag not in fields:
            fields[tag] = val
    if not fields:
        return {}

    title = fields.get('Title', '')
    series = fields.get('Series', '')
    number_raw = fields.get('Number', '')
    count_raw = fields.get('Count', '')
    web = fields.get('Web', '')
    notes = fields.get('Notes', '')
    notes_kv = _parse_notes_kv(notes)

    source = notes_kv.get('source') or (
        'jmcomic' if ('18comic' in web.lower() or 'jmcomic' in web.lower()) else METADATA_FORMAT_COMICINFO
    )
    album_id = notes_kv.get('album_id', '')
    if not album_id and web:
        match = _WEB_ALBUM_ID_RE.search(web)
        if match:
            album_id = match.group(1)
    photo_id = notes_kv.get('photo_id', '')

    is_multi = bool(series and (number_raw or count_raw))
    if is_multi:
        name = series
        photo_title = title or series
        works: list[str] = []
    else:
        name = title or series
        photo_title = title or series
        works = _split_csv(series) if (series and title and series != title) else []

    page_count = _safe_int(fields.get('PageCount'), 0)
    count_val = _safe_int(count_raw, 0)
    photo_index = _safe_int(number_raw, 1) if number_raw else 1

    return {
        'format': METADATA_FORMAT_COMICINFO,
        'source': source,
        'album_id': album_id,
        'name': name,
        'authors': _split_csv(fields.get('Writer') or fields.get('Author') or fields.get('Penciller')),
        'tags': _split_csv(fields.get('Tags') or fields.get('Genre')),
        'actors': _split_csv(fields.get('Characters')),
        'works': works,
        'description': fields.get('Summary', ''),
        'pub_date': _format_ymd(fields.get('Year', ''), fields.get('Month', ''), fields.get('Day', '')),
        'page_count': page_count,
        'episodes_count': count_val,
        'count': count_val,
        'web': web,
        'notes': notes,
        'photo': {
            'photo_id': photo_id,
            'index': photo_index,
            'title': photo_title,
            'page_count': page_count,
        },
    }


def parse_metadata_opf(text: str) -> dict[str, Any]:
    """
    解析 Calibre / OPF（metadata.opf）中的 Dublin Core 元素并归一化为标准字典结构。

    - 空白文本或缺少 `<metadata>` 节点返回空字典 `{}`；
    - 畸形 XML 抛出 `ValueError`（由 `read_metadata_file` / `read_dir_metadata` 负责安全跳过损坏文件）。
    """
    root = _parse_xml_root(text, 'metadata.opf')
    if root is None:
        return {}

    root_tag = _local_xml_tag(root.tag).lower()
    if root_tag == 'metadata':
        meta_el = root
    elif root_tag == 'package':
        meta_el = next(
            (child for child in root if _local_xml_tag(child.tag).lower() == 'metadata'),
            None,
        )
    else:
        return {}

    if meta_el is None:
        return {}

    name = ''
    authors: list[str] = []
    tags: list[str] = []
    description = ''
    pub_date = ''
    web = ''
    album_id = ''
    fallback_numeric_id = ''
    source_hint = ''
    publisher = ''
    language = ''
    has_jm_scheme = False
    has_any_field = False

    def _append_unique(target: list[str], value: str) -> None:
        if value and value not in target:
            target.append(value)

    for child in meta_el:
        tag = _local_xml_tag(child.tag).lower()
        val = (child.text or '').strip()
        if not val:
            continue

        if tag == 'title':
            has_any_field = True
            if not name:
                name = val
        elif tag == 'creator':
            has_any_field = True
            _append_unique(authors, val)
        elif tag == 'subject':
            has_any_field = True
            _append_unique(tags, val)
        elif tag == 'description':
            has_any_field = True
            if not description:
                description = val
        elif tag == 'date':
            has_any_field = True
            if not pub_date:
                pub_date = val
        elif tag == 'publisher':
            has_any_field = True
            if not publisher:
                publisher = val
        elif tag == 'language':
            has_any_field = True
            if not language:
                language = val
        elif tag == 'source':
            has_any_field = True
            if val.startswith(('http://', 'https://')):
                if not web:
                    web = val
            elif not source_hint:
                source_hint = val
        elif tag == 'identifier':
            has_any_field = True
            scheme = ''
            for attr_k, attr_v in child.attrib.items():
                if _local_xml_tag(attr_k).lower() == 'scheme':
                    scheme = str(attr_v or '').strip().lower()
                    break
            prefixed_match = _OPF_JM_PREFIX_RE.match(val)
            if scheme in ('jm', 'jmcomic', 'album_id', 'jm_id') or prefixed_match:
                has_jm_scheme = True
                if not album_id:
                    candidate = val[prefixed_match.end():].strip() if prefixed_match else val
                    if candidate:
                        album_id = candidate
            elif val.startswith(('http://', 'https://')):
                if not web:
                    web = val
            elif val.isdigit() and not fallback_numeric_id:
                fallback_numeric_id = val

    if not has_any_field:
        return {}

    if not album_id and web:
        match = _WEB_ALBUM_ID_RE.search(web)
        if match:
            album_id = match.group(1)
    if not album_id and fallback_numeric_id:
        album_id = fallback_numeric_id

    if (
        has_jm_scheme
        or '18comic' in web.lower()
        or 'jmcomic' in web.lower()
        or publisher.lower() == 'jmcomic'
        or source_hint.lower() == 'jmcomic'
    ):
        source = 'jmcomic'
    elif source_hint:
        source = source_hint
    else:
        source = METADATA_FORMAT_OPF

    result: dict[str, Any] = {
        'format': METADATA_FORMAT_OPF,
        'source': source,
        'album_id': album_id,
        'name': name,
        'authors': authors,
        'tags': tags,
        'description': description,
        'pub_date': pub_date,
        'web': web,
    }
    if publisher:
        result['publisher'] = publisher
    if language:
        result['language'] = language
    return result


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
    notes_parts = ['source=jmcomic']
    if album_id:
        notes_parts.append(f'album_id={album_id}')
    if photo_id:
        notes_parts.append(f'photo_id={photo_id}')
    add_text('Notes', '; '.join(notes_parts))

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


def _detect_metadata_format(filepath: str) -> str | None:
    """根据文件名或扩展名推断元数据格式，无法识别时返回 None。"""
    basename = os.path.basename(filepath).lower()
    for fmt, known_name in DEFAULT_METADATA_FILENAME_MAP.items():
        if basename == known_name.lower():
            return fmt
    _, ext = os.path.splitext(basename)
    if ext in ('.yml', '.yaml'):
        return METADATA_FORMAT_YAML
    if ext == '.json':
        return METADATA_FORMAT_JSON
    if ext == '.xml':
        return METADATA_FORMAT_COMICINFO
    if ext == '.opf':
        return METADATA_FORMAT_OPF
    return None


def _decode_metadata_bytes(raw: bytes, fmt: str) -> str:
    """
    解码元数据文件字节流，兼容 UTF-8、UTF-8 BOM、UTF-16（含/不含 BOM）以及 XML 声明编码。
    """
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw.decode('utf-8-sig')
    if fmt in (METADATA_FORMAT_COMICINFO, METADATA_FORMAT_OPF):
        if len(raw) >= 4 and (raw[:4] == b'<\x00?\x00' or raw[:2] == b'<\x00'):
            return raw.decode('utf-16-le')
        if len(raw) >= 4 and (raw[:4] == b'\x00<\x00?' or raw[:2] == b'\x00<'):
            return raw.decode('utf-16-be')
        head = raw[:200].decode('ascii', errors='ignore')
        match = _XML_ENCODING_RE.search(head)
        if match:
            enc = match.group(1).strip()
            if enc:
                return raw.decode(enc)
    return raw.decode('utf-8')


def read_metadata_file(filepath: str) -> dict[str, Any]:
    """
    读取单个元数据文件并分发到对应的 `parse_metadata_*` 解析函数。

    - 支持 `meta_jm.yml` / `meta_jm.json` / `ComicInfo.xml` / `metadata.opf` 及同扩展名文件；
    - 自动处理 UTF-8 / UTF-8-SIG / UTF-16 XML 编码；
    - 成功解析非空字典时，附加 `format`、`source`、`filepath`、`filename` 字段；
    - 文件不存在、无法读取、格式不支持、内容为空或损坏时安全返回空字典 `{}`。
    """
    if not filepath or not os.path.isfile(filepath):
        return {}
    fmt = _detect_metadata_format(filepath)
    if fmt is None:
        return {}

    try:
        with open(filepath, 'rb') as handle:
            raw = handle.read()
        text = _decode_metadata_bytes(raw, fmt)
    except (OSError, UnicodeError, LookupError):
        return {}

    try:
        if fmt == METADATA_FORMAT_YAML:
            try:
                parsed = parse_metadata_yaml(text)
            except yaml.YAMLError:
                return {}
        elif fmt == METADATA_FORMAT_JSON:
            parsed = parse_metadata_json(text)
        elif fmt == METADATA_FORMAT_COMICINFO:
            parsed = parse_metadata_comicinfo(text)
        elif fmt == METADATA_FORMAT_OPF:
            parsed = parse_metadata_opf(text)
        else:
            return {}
    except ValueError:
        return {}

    if not parsed:
        return {}

    abs_path = os.path.abspath(filepath)
    result = dict(parsed)
    result['format'] = fmt
    result.setdefault('source', fmt)
    result['filepath'] = abs_path
    result['filename'] = os.path.basename(abs_path)
    return result


def find_metadata_files(dirpath: str) -> list[str]:
    """
    查找目录下存在的已知元数据文件，按读取优先级返回绝对路径列表：
    meta_jm.yml > meta_jm.json > ComicInfo.xml > metadata.opf。
    """
    if not dirpath or not os.path.isdir(dirpath):
        return []
    found: list[str] = []
    for fmt in METADATA_READ_PRIORITY:
        candidate = os.path.abspath(os.path.join(dirpath, DEFAULT_METADATA_FILENAME_MAP[fmt]))
        if os.path.isfile(candidate):
            found.append(candidate)
    return found


def read_dir_metadata(dirpath: str) -> dict[str, Any] | None:
    """
    按 `find_metadata_files(dirpath)` 的优先级依次读取目录元数据，
    返回首个成功解析的非空元数据字典；自动跳过损坏或无法读取的文件，全部失败时返回 None。
    """
    for path in find_metadata_files(dirpath):
        data = read_metadata_file(path)
        if data:
            return data
    return None


def serialize_metadata_opf(
    album,
    *,
    fields: dict[str, Any] | None = None,
    include_cover: bool = False,
    cover_filename: str = 'cover.jpg',
    identifier_scheme: str = 'JMCOMIC',
    on_ignored: Callable[[str, frozenset[str]], None] | None = None,
) -> str:
    """将本子对象序列化为 Calibre 可识别的 OPF 2.0 XML 文本（内置零依赖兜底实现）。"""
    extra_fields = dict(fields or {})
    title = str(extra_fields.pop('title', album.name or album.id))
    authors = [str(a).strip() for a in (album.authors or []) if str(a).strip()]
    if not authors and album.author:
        authors = [str(album.author).strip()]
    if 'author' in extra_fields:
        authors = [str(extra_fields.pop('author'))]
    if not authors:
        authors = ['JMComic']

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uuid_id">',
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">',
    ]
    written: set[str] = set()

    def add(tag: str, text: Any, attr: str = '') -> None:
        if text in (None, ''):
            return
        lines.append(f'    <dc:{tag}{attr}>{escape(str(text))}</dc:{tag}>')
        written.add(tag)

    add('title', title)
    for author in authors:
        add('creator', author, ' opf:role="aut"')
    for tag in (album.tags or []):
        if tag:
            add('subject', tag)
    add('description', album.description or '')
    add('date', album.pub_date or '')
    add('identifier', f'jmcomic:{album.id}', f' id="uuid_id" opf:scheme={quoteattr(str(identifier_scheme))}')

    for key in sorted(extra_fields, key=str):
        key_str = str(key)
        if key_str not in DUBLIN_CORE_ELEMENTS:
            if on_ignored is not None:
                on_ignored(key_str, DUBLIN_CORE_ELEMENTS)
            continue
        if key_str in written:
            continue
        add(key_str, extra_fields[key])

    if include_cover and cover_filename:
        lines.append('    <meta name="cover" content="cover-image"/>')

    lines.append('  </metadata>')

    if include_cover and cover_filename:
        lines.append('  <manifest>')
        lines.append(
            f'    <item id="cover-image" href={quoteattr(cover_filename)} media-type="image/jpeg"/>'
        )
        lines.append('  </manifest>')

    lines.append('</package>')
    return '\n'.join(lines) + '\n'


def export_album_opf(
    album,
    opf_path: str,
    *,
    fields: dict[str, Any] | None = None,
    include_cover: bool = False,
    on_ignored: Callable[[str, frozenset[str]], None] | None = None,
) -> str:
    """
    导出 Calibre metadata.opf：优先调用已安装的 jmcomic-calibre，未安装时自动回落内置实现。
    """
    try:
        import jmcomic_calibre
    except ImportError:
        xml = serialize_metadata_opf(
            album,
            fields=fields,
            include_cover=include_cover,
            on_ignored=on_ignored,
        )
        atomic_write_text(opf_path, xml)
        return opf_path

    jmcomic_calibre.export_opf(
        album=album,
        opf_path=opf_path,
        fields=fields,
        include_cover=include_cover,
        on_ignored=on_ignored,
    )
    return opf_path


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
            atomic_write_text(filepath, serializer(base_meta))
            written.append((fmt, filepath))

        elif fmt == METADATA_FORMAT_COMICINFO:
            atomic_write_text(filepath, serialize_metadata_comicinfo(base_meta))
            written.append((fmt, filepath))

        elif fmt == METADATA_FORMAT_OPF:
            if album_obj is None:
                if on_warning:
                    on_warning(f'metadata[calibre]: 缺少 album 信息，跳过为 photo-{photo.photo_id} 生成 metadata.opf')
                continue
            include_cover = bool(calibre_include_cover)
            cover_path = os.path.join(os.path.dirname(filepath), 'cover.jpg')
            if download_cover and include_cover and downloader is not None and downloader.client is not None:
                if not os.path.exists(cover_path):
                    downloader.client.download_album_cover(album_obj.id, cover_path, '')
            export_album_opf(
                album=album_obj,
                opf_path=filepath,
                fields=calibre_fields,
                include_cover=include_cover,
                on_ignored=on_opf_ignored,
            )
            if include_cover and downloader is not None and os.path.isfile(cover_path):
                downloader.record_metadata_filepath(photo, cover_path)
            written.append((fmt, filepath))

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
