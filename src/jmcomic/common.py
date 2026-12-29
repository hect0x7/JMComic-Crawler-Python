import copy
import hashlib
import json
import os
import re
import time
import warnings
from threading import Thread
from typing import (
    Any, Callable, Dict, Iterable, List,
    Optional, Set, Tuple, Type, Union,
)
from urllib.parse import urlsplit

import yaml
try:
    from yaml import CDumper as YamlDumper, CSafeDumper as YamlSafeDumper, CSafeLoader as YamlSafeLoader
except ImportError:
    from yaml import Dumper as YamlDumper, SafeDumper as YamlSafeDumper, SafeLoader as YamlSafeLoader

__all__ = [
    'time_stamp',
    'field_cache',
    'process_single_arg_to_args_and_kwargs',
    'fix_windir_name',
    'shorten_dir_name',
    'fix_filepath',
    'fix_suffix',
    'mkdir_if_not_exists',
    'get_file_name',
    'get_file_suffix',
    'suffix_not_equal',
    'files_of_dir',
    'parse_unicode_escape_text',
    'str_to_line_iter',
    'str_to_list',
    'str_to_set',
    'AdvancedDict',
    'PackerUtil',
    'multi_thread_launcher',
    'ProxyBuilder',
    'Postman',
    'SessionPostman',
    'CurlCffiPostman',
    'CurlCffiSessionPostman',
    'Postmans',
]

_win_forbid_char = set('\\/:*?"<>|\n\t\r')


# ==================== 时间、装饰器与参数工具 ====================

def time_stamp(as_int=True) -> Union[int, float]:
    return int(time.time()) if as_int else time.time()


def field_cache(field_name=None, sentinel=None, obj=None):
    def wrapper(func):
        nonlocal field_name
        if field_name is None:
            field_name = f'__cache_{func.__name__}__'

        def func_exec(*args, **kwargs):
            target = args[0] if obj is None else obj
            attr = getattr(target, field_name, sentinel)
            if attr is not sentinel:
                return attr

            attr = func(*args, **kwargs)
            setattr(target, field_name, attr)
            return attr

        return func_exec

    return wrapper


def process_single_arg_to_args_and_kwargs(obj) -> Tuple[tuple, dict]:
    def to_tuple(args) -> tuple:
        if args is None:
            return ()
        return args if isinstance(args, (tuple, list)) else (args,)

    if isinstance(obj, list):
        args, kwargs = obj
        return to_tuple(args), kwargs or {}
    if isinstance(obj, dict):
        return (), obj
    return to_tuple(obj), {}


# ==================== 文件、路径与文本工具 ====================

def fix_windir_name(dn: str, attr_char='_') -> str:
    name = ''.join(attr_char if c in _win_forbid_char else c for c in dn)
    if name.endswith('.'):
        name = name.rstrip('.')
    return name


# 单个路径组件在常见文件系统上的字节上限（ext4/NTFS 均为 255 字节）
_MAX_COMPONENT_BYTES = 255


def shorten_dir_name(name: str, limit: int = 100) -> str:
    """
    将单个路径组件缩短到 ``limit`` 个字符以内（同时不超过 255 字节）。

    超长时保留前缀并追加原名的短哈希后缀：
    - 确定性：同一原名永远得到同一结果，且缩短后的名字满足上限，直接返回（幂等），
      保证 ``ensure_exists=True/False`` 两种方式算出的路径一致，不会建出
      一个“幽灵”空文件夹；
    - 防碰撞：仅在结尾区分的标题（如 “…有修正” / “…无修正”）哈希不同，
      不会像直接按字符截断那样被压成同一个文件夹导致图片互相覆盖。
    """
    name = str(name)
    try:
        char_limit = int(limit)
    except (TypeError, ValueError):
        char_limit = 100
    if char_limit <= 0:
        char_limit = 100
    char_limit = min(char_limit, _MAX_COMPONENT_BYTES)

    if len(name) <= char_limit and len(name.encode('utf-8')) <= _MAX_COMPONENT_BYTES:
        return name

    digest = hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]
    suffix = f'_{digest}'
    char_budget = char_limit - len(suffix)
    if char_budget <= 0:
        return digest

    byte_budget = _MAX_COMPONENT_BYTES - len(suffix.encode('utf-8'))
    prefix = name[:char_budget]
    while prefix and len(prefix.encode('utf-8')) > byte_budget:
        prefix = prefix[:-1]
    prefix = prefix.rstrip('. ')
    if not prefix:
        return digest
    return prefix + suffix


def fix_filepath(filepath: str, *_args, **_kwargs) -> str:
    filepath = filepath.replace("\\", '/').replace("//", '/')
    if os.path.isdir(filepath):
        return filepath if filepath.endswith('/') else filepath + '/'
    return filepath


def fix_suffix(suffix: str) -> str:
    return suffix if suffix.startswith('.') else f'.{suffix}'


def mkdir_if_not_exists(dirpath: str):
    if dirpath and not os.path.exists(dirpath):
        os.makedirs(dirpath, exist_ok=True)


def _extract_path(filepath) -> str:
    filepath = os.fspath(filepath)
    return urlsplit(filepath).path if isinstance(filepath, str) and '://' in filepath else filepath


def get_file_name(filepath: str, trim_suffix=False) -> str:
    name = os.path.basename(_extract_path(filepath))
    return os.path.splitext(name)[0] if trim_suffix else name


def get_file_suffix(filepath: str, trim_dot=False) -> str:
    ext = os.path.splitext(_extract_path(filepath))[1]
    return ext.lstrip('.') if trim_dot else ext


def suffix_not_equal(fp1: str, fp2: str) -> bool:
    return get_file_suffix(fp1).lower() != get_file_suffix(fp2).lower()


def files_of_dir(abs_dir_path: str) -> List[str]:
    abs_dir_path = fix_filepath(os.path.abspath(abs_dir_path))
    return [f'{abs_dir_path}{f_or_d}' for f_or_d in sorted(os.listdir(abs_dir_path))]


def parse_unicode_escape_text(text: str) -> str:
    def decode(raw: re.Match):
        return raw.group(0).encode('utf-8').decode('unicode_escape')

    return re.sub(r"\\u\w{4}", decode, text).replace(r"\/", "/")


def str_to_line_iter(lines: str):
    for line in lines.strip().splitlines():
        line = line.strip()
        if line != '':
            yield line


def str_to_list(lines: str) -> List[str]:
    return list(str_to_line_iter(lines))


def str_to_set(lines: str) -> Set[str]:
    return set(str_to_line_iter(lines))


# ==================== 数据容器与序列化 (AdvancedDict / PackerUtil) ====================

class AdvancedDict:
    """
    功能增强版 Dict，支持属性读写 (obj.key) 与字典下标读写 (obj[key])。
    """

    def __init__(self, data: dict):
        if not isinstance(data, dict):
            raise AssertionError('初始化参数必须是dict类型')
        self._data = data

    @classmethod
    def wrap(cls, data):
        if isinstance(data, dict):
            return cls(data)
        if isinstance(data, cls):
            return cls(data.src_dict)
        raise NotImplementedError(f'unsupported type: {type(data)}')

    def __getattr__(self, item):
        return self.wrap_value(self._data[item])

    def __setattr__(self, key, value):
        if key == '_data':
            return super().__setattr__(key, value)
        self._data[key] = value

    def __str__(self):
        return str(self._data)

    def __repr__(self):
        return repr(self._data)

    def __setitem__(self, key, value):
        self._data[key] = value

    @classmethod
    def wrap_value(cls, v):
        if isinstance(v, (list, tuple)):
            return [cls(e) if isinstance(e, dict) else e for e in v]
        if isinstance(v, dict):
            return cls(v)
        return v

    @property
    def src_dict(self):
        return self._data

    def __contains__(self, item):
        return item in self._data

    def __getitem__(self, item):
        return self.wrap_value(self._data[item])

    def get(self, *args, **kwargs):
        return self._data.get(*args, **kwargs)

    def items(self):
        return self._data.items()

    def values(self):
        return self._data.values()

    def keys(self):
        return self._data.keys()

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def __bool__(self):
        return bool(self._data)

    def __delitem__(self, key):
        del self._data[key]

    def setdefault(self, k, v):
        return self._data.setdefault(k, v)

    def pop(self, k, dv=None):
        return self._data.pop(k, dv)

    def to_file(self, filepath):
        PackerUtil.pack(self._data, filepath)

    def copy(self):
        return self.__class__(copy.deepcopy(self._data))

    __copy__ = copy


class PackerUtil:
    mode_yml = 'yml'
    mode_json = 'json'
    mode_py_pickle = 'pickle'

    @classmethod
    def decide_mode(cls, filepath: str) -> str:
        suffix = get_file_suffix(filepath, trim_dot=True)
        return cls.mode_yml if suffix == 'yaml' else suffix

    @classmethod
    def pack(cls, obj: object, filepath: str, packer=None):
        if packer is not None:
            return packer.pack(obj, filepath)

        mode = cls.decide_mode(filepath)
        if mode == cls.mode_yml:
            with open(filepath, 'w', encoding='utf-8') as f:
                yaml.dump(obj, f, Dumper=YamlDumper, allow_unicode=True, sort_keys=False, indent=2)
        elif mode == cls.mode_json:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(cls.to_dict(obj), f, ensure_ascii=False, indent=2)
        elif mode == cls.mode_py_pickle:
            import pickle
            with open(filepath, 'wb') as f:
                pickle.dump(obj, f)
        else:
            raise AssertionError(f"unknown mode: '{mode}'")

    @classmethod
    def unpack(cls, filepath: str, clazz: Optional[Type] = None, packer=None) -> Tuple[Any, Any]:
        if packer is not None:
            return packer.unpack(filepath, clazz), packer

        mode = cls.decide_mode(filepath)
        if mode == cls.mode_yml:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = yaml.load(f, Loader=YamlSafeLoader)
        elif mode == cls.mode_json:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if clazz is not None:
                obj = clazz()
                obj.__dict__.update(data)
                data = obj
        elif mode == cls.mode_py_pickle:
            import pickle
            with open(filepath, 'rb') as f:
                data = pickle.load(f)
        else:
            raise AssertionError(f"unknown mode: '{mode}'")

        return data, None

    @classmethod
    def unpack_by_str(cls, text: str, mode: str = mode_yml, clazz: Optional[Type] = None) -> Tuple[Any, Any]:
        if mode in (cls.mode_yml, 'yaml'):
            data = yaml.load(text, Loader=YamlSafeLoader)
        elif mode == cls.mode_json:
            data = json.loads(text)
            if clazz is not None:
                obj = clazz()
                obj.__dict__.update(data)
                data = obj
        else:
            raise AssertionError(f"unknown mode: '{mode}'")

        return data, None

    @classmethod
    def to_dict(cls, obj):
        if hasattr(obj, "__dict__"):
            d = dict(obj.__dict__)
            for key, value in d.items():
                if hasattr(value, "__dict__"):
                    d[key] = cls.to_dict(value)
            return d
        if isinstance(obj, list):
            return [cls.to_dict(item) for item in obj]
        return obj


# ==================== 多线程与并发任务启动器 ====================

def multi_thread_launcher(iter_objs: Iterable,
                          apply_each_obj_func: Callable,
                          wait_finish: bool = True,
                          ) -> List[Thread]:
    thread_list: List[Thread] = []
    for obj in iter_objs:
        args, kwargs = process_single_arg_to_args_and_kwargs(obj)
        t = Thread(target=apply_each_obj_func, args=args, kwargs=kwargs, daemon=True)
        t.start()
        thread_list.append(t)

    if wait_finish:
        for t in thread_list:
            t.join()

    return thread_list


# ==================== 网络代理与 HTTP Postman ====================

class ProxyBuilder:
    proxy_protocols = ['https', 'http']
    addr_f = '{}:{}'

    @classmethod
    def build_proxy(cls, address):
        return {protocol: address for protocol in cls.proxy_protocols}

    @classmethod
    def clash_proxy(cls, ip='127.0.0.1', port='7890'):
        return cls.build_proxy(cls.addr_f.format(ip, port))

    @classmethod
    def v2ray_proxy(cls, ip='127.0.0.1', port='10809'):
        return cls.build_proxy(cls.addr_f.format(ip, port))

    @classmethod
    def fiddler_proxy(cls, ip='127.0.0.1', port='8888'):
        return cls.build_proxy(cls.addr_f.format(ip, port))

    @classmethod
    def system_proxy(cls):
        import urllib.request
        proxies: dict = urllib.request.getproxies()
        if len(proxies) == 0:
            return {}

        addr = proxies.get('http') or proxies.get('https')
        if addr is None:
            socks_addr = proxies.get('socks')
            if socks_addr:
                # Python <=3.13 在 macOS (_scproxy) 下会将系统 SOCKS 代理返回为 http://host:port；
                # 操作系统未显式区分时默认采用 socks5h:// 让代理端执行远端 DNS 解析
                for bad_prefix in ('http://', 'https://', 'socks://'):
                    if socks_addr.startswith(bad_prefix):
                        socks_addr = 'socks5h://' + socks_addr[len(bad_prefix):]
                        break
                else:
                    if '://' not in socks_addr:
                        socks_addr = 'socks5h://' + socks_addr
                addr = socks_addr
            else:
                addr = proxies.get('all')

        if not addr:
            return {}

        return cls.build_proxy(addr)

    @classmethod
    def build_by_str(cls, text):
        proxy = getattr(cls, text + '_proxy', None)
        if proxy is None:
            return cls.build_proxy(text)
        return proxy()

    v2Ray_proxy = v2ray_proxy


class Postman:
    """
    HTTP 传输层基类。

    自定义传输实现只需继承本类：
    1. 定义 ``postman_key``，实现 ``get(url, **kwargs)`` 与 ``post(url, **kwargs)``，
       在发起请求前通过 ``self.before_request(kwargs)`` 合并 ``self.meta_data``；
    2. ``self.meta_data``（支持 ``headers`` / ``proxies`` / ``timeout`` / ``impersonate`` /
       ``cookies``，其中 ``cookies`` 为扁平 ``dict``）、``get_meta_data``、``[]`` 读写与
       ``copy`` 均由基类提供，无需覆写；
    3. 上层客户端调用时可能传入 ``headers``、``params``、``data``、``cookies``、
       ``allow_redirects`` 等关键字参数；
    4. 通过 ``Postmans.register(CustomPostman)`` 注册后，在配置中将
       ``client.postman.type`` 设为对应的 ``postman_key`` 即可启用；
    5. 响应对象需满足最小契约：``status_code: int``、``url``（可 ``str()``）、``text``、
       ``content``、``json()``、``headers.get('Location')``、``cookies``（可 ``dict()``）、
       ``redirect_count: int``。
    """
    postman_key = 'abstract'

    @classmethod
    def create(cls, **kwargs):
        return cls(kwargs)

    def __init__(self, meta_data: Optional[dict] = None) -> None:
        if meta_data is None:
            meta_data = {}
        elif not isinstance(meta_data, dict):
            raise AssertionError('meta_data is not a dict')
        self.meta_data: dict = meta_data

    def before_request(self, kwargs: dict) -> dict:
        ret = self.meta_data.copy()
        for k, v in kwargs.items():
            if v is not None:
                ret[k] = v
        return ret

    def get(self, url: str, **kwargs):
        raise NotImplementedError

    def post(self, url: str, **kwargs):
        raise NotImplementedError

    def get_meta_data(self, key=None, dv=None) -> Any:
        if key is None:
            return self.meta_data
        return self.meta_data.get(key, dv)

    def __getitem__(self, item):
        return self.get_meta_data()[item]

    def __setitem__(self, key, value):
        self.get_meta_data()[key] = value

    def copy(self) -> 'Postman':
        return self.__class__(self.meta_data.copy())


class SessionPostman(Postman):
    postman_key = 'abstract-session'
    _per_request_only_keys = ('cookies', 'headers', 'proxies', 'params')

    def __init__(self, meta_data: Optional[dict] = None) -> None:
        super().__init__(meta_data)
        session_kwargs = {
            k: v for k, v in self.meta_data.items()
            if k not in self._per_request_only_keys
        }
        self.session = self.create_session(session_kwargs)

    def create_session(self, kwargs: dict):
        raise NotImplementedError

    def get(self, url: str, **kwargs):
        return self.session.get(url, **self.before_request(kwargs))

    def post(self, url: str, **kwargs):
        return self.session.post(url, **self.before_request(kwargs))


class CurlCffiPostman(Postman):
    postman_key = 'curl_cffi'

    def get(self, url: str, **kwargs):
        from curl_cffi import requests
        return requests.get(url, **self.before_request(kwargs))

    def post(self, url: str, **kwargs):
        from curl_cffi import requests
        return requests.post(url, **self.before_request(kwargs))


class CurlCffiSessionPostman(SessionPostman):
    postman_key = 'curl_cffi_session'
    # curl_cffi Session.__init__ 接受但 Session.request() 不接受的参数
    _session_init_only_keys = (
        'thread', 'use_thread_local_curl', 'base_url', 'trust_env', 'retry',
        'curl_options', 'curl_infos', 'debug', 'response_class',
        'raise_for_status', 'cache', 'discard_cookies', 'curl',
    )

    def create_session(self, kwargs: dict):
        from curl_cffi import requests
        session_kwargs = {k: v for k, v in kwargs.items() if k != 'discard_cookies'}
        return requests.Session(discard_cookies=True, **session_kwargs)

    def before_request(self, kwargs: dict) -> dict:
        req_kwargs = super().before_request(kwargs)
        for k in self._session_init_only_keys:
            req_kwargs.pop(k, None)
        return req_kwargs


class Postmans:
    impl_clazz_dict: Dict[str, Type[Postman]] = {
        CurlCffiPostman.postman_key: CurlCffiPostman,
        CurlCffiSessionPostman.postman_key: CurlCffiSessionPostman,
        'cffi': CurlCffiPostman,
    }
    _legacy_fallback_map: Dict[str, str] = {
        'requests': CurlCffiPostman.postman_key,
        'requests-session': CurlCffiSessionPostman.postman_key,
    }

    @classmethod
    def register(cls, clazz: Type[Postman], key: Optional[str] = None):
        cls.impl_clazz_dict[key or clazz.postman_key] = clazz

    @classmethod
    def get_impl_clazz(cls, key: str) -> Type[Postman]:
        clazz = cls.impl_clazz_dict.get(key, None)
        if clazz is None:
            fallback_key = cls._legacy_fallback_map.get(key)
            if fallback_key is not None:
                warnings.warn(
                    f'postman "{key}" 已在 2.7.15 移除，已自动兼容回退到 "{fallback_key}"，建议将配置改为 "{fallback_key}"',
                    UserWarning,
                    stacklevel=2,
                )
                return cls.impl_clazz_dict[fallback_key]
            raise AssertionError(f'key "{key}" not found in registry of {Postman}')
        return clazz

    @classmethod
    def _normalize_kwargs(cls, kwargs: dict) -> dict:
        proxies = kwargs.get('proxies', None)
        if proxies is not None and not isinstance(proxies, dict):
            kwargs['proxies'] = ProxyBuilder.build_by_str(proxies)
        return kwargs

    @classmethod
    def new_session(cls, **kwargs) -> Postman:
        return cls.get_impl_clazz('curl_cffi_session').create(**cls._normalize_kwargs(kwargs))

    @classmethod
    def new_postman(cls, **kwargs) -> Postman:
        return cls.get_impl_clazz('curl_cffi').create(**cls._normalize_kwargs(kwargs))

    @classmethod
    def create(cls, filepath='./postman.yml', data: Optional[dict] = None) -> Postman:
        if data is None:
            data = PackerUtil.unpack(filepath)[0]
            if data is None:
                raise AssertionError(f'空配置文件: {filepath}')

        if 'metadata' in data:
            data.setdefault('meta_data', data['metadata'])

        meta_data = data.setdefault('meta_data', {})
        proxies = meta_data.get('proxies', None)
        if proxies is not None and not isinstance(proxies, dict):
            meta_data['proxies'] = ProxyBuilder.build_by_str(proxies)

        impl_type = data.get('type', 'curl_cffi')

        clazz = cls.get_impl_clazz(impl_type)
        return clazz(meta_data)
