from .jm_client_impl import *


class CacheRegistry:
    REGISTRY = {}

    @classmethod
    def level_option(cls, option, _client):
        registry = cls.REGISTRY
        registry.setdefault(option, {})
        return registry[option]

    @classmethod
    def level_client(cls, _option, client):
        registry = cls.REGISTRY
        registry.setdefault(client, {})
        return registry[client]

    @classmethod
    def enable_client_cache_on_condition(cls,
                                         option: 'JmOption',
                                         client: JmcomicClient,
                                         cache: Union[None, bool, str, Callable],
                                         ):
        """
        cache parameter

        if None: no cache

        if bool:
          true: level_option

          false: no cache

        if str:
          (invoke corresponding Cache class method)

        :param option: JmOption
        :param client: JmcomicClient
        :param cache: config dsl
        """
        if cache is None:
            return

        elif isinstance(cache, bool):
            if not cache:
                return
            else:
                cache = cls.level_option

        elif isinstance(cache, str):
            func = getattr(cls, cache, None)
            ExceptionTool.require_true(func is not None, f'未实现的cache配置名: {cache}')
            cache = func

        cache: Callable
        client.set_cache_dict(cache(option, client))


class DirRule:
    RULE_BASE_DIR = 'Bd'

    def __init__(self, rule: str, base_dir=None, normalize_zh=None, replace: dict[str, str] | None = None):
        """
        :param rule: DSL rule
        :param base_dir: base directory
        :param normalize_zh: 'zh-cn'|'zh-tw'| or None. 控制是否以及如何进行繁简体归一化，默认 None
        :param replace: dict[str, str] | None. 目录名文本替换映射，如 {'旧词': '新词'}
        """
        base_dir = JmcomicText.parse_to_abspath(base_dir)
        self.base_dir = base_dir
        self.rule_dsl = rule
        self.normalize_zh = normalize_zh
        self.replace: dict[str, str] | None = dict(replace) if replace else None
        self.parser_list: List[Tuple[str, Callable]] = self.get_rule_parser_list(rule)

    def decide_image_save_dir(self,
                              album: JmAlbumDetail,
                              photo: JmPhotoDetail,
                              ) -> str:
        return self.apply_rule_to_path(album, photo)

    def decide_album_root_dir(self, album: JmAlbumDetail) -> str:
        return self.apply_rule_to_path(album, None, True)

    @classmethod
    def _is_photo_rule_segment(cls, rule: str, parser: Callable) -> bool:
        if parser == cls.parse_detail_rule:
            return not rule.startswith('A')

        if parser == cls.parse_f_string_rule:
            from string import Formatter
            for _, field_name, format_spec, _ in Formatter().parse(rule):
                if field_name and field_name.startswith('P'):
                    return True
                if format_spec and cls._is_photo_rule_segment(format_spec, parser):
                    return True
            return False

        return False

    def has_album_unique_segment(self) -> bool:
        """判断在进入章节层之前，是否存在能唯一区分不同本子的目录层（如 Aid / Atitle / Aname）。"""
        unique_keys = ('Aid', 'Atitle', 'Aname', 'Aalbum_id')
        from string import Formatter
        for rule, parser in self.parser_list:
            if parser == self.parse_bd_rule:
                continue
            if self._is_photo_rule_segment(rule, parser):
                break
            if parser == self.parse_detail_rule and rule in unique_keys:
                return True
            if parser == self.parse_f_string_rule and any(
                field_name in unique_keys for _, field_name, _, _ in Formatter().parse(rule)
            ):
                return True
        return False

    def apply_rule_to_path(self, album, photo, only_album_rules=False) -> str:
        path_ls = []
        for rule, parser in self.parser_list:
            if only_album_rules and parser != self.parse_bd_rule and self._is_photo_rule_segment(rule, parser):
                break

            try:
                path = parser(album, photo, rule)
            except BaseException as e:
                # noinspection PyUnboundLocalVariable
                jm_log('dir_rule', f'路径规则"{rule}"的解析出错: {e}, album={album}, photo={photo}', e)
                raise e
            if parser != self.parse_bd_rule:
                # 根据配置 normalize_zh 进行繁简体统一，再应用文本替换
                conv_path = JmcomicText.to_zh(str(path), self.normalize_zh)
                if self.replace:
                    for old_str, new_str in self.replace.items():
                        conv_path = conv_path.replace(old_str, new_str)
                path = fix_windir_name(conv_path).strip()

            path_ls.append(path)

        return fix_filepath('/'.join(path_ls))

    def get_rule_parser_list(self, rule_dsl: str):
        """
        解析下载路径dsl，得到一个路径规则解析列表
        """

        rule_list = self.split_rule_dsl(rule_dsl)
        parser_list: list = []

        for rule in rule_list:
            if rule == self.RULE_BASE_DIR:
                parser_list.append((rule, self.parse_bd_rule))
                continue

            parser = self.get_rule_parser(rule)
            if parser is None:
                ExceptionTool.raises(f'不支持的dsl: "{rule}" in "{rule_dsl}"')

            parser_list.append((rule, parser))

        return parser_list

    # noinspection PyUnusedLocal
    def parse_bd_rule(self, album, photo, rule):
        return self.base_dir

    @classmethod
    def parse_f_string_rule(cls, album, photo, rule: str):
        properties = {}
        if album is not None:
            properties.update(album.get_properties_dict())
        if photo is not None:
            properties.update(photo.get_properties_dict())
        return rule.format(**properties)

    @classmethod
    def parse_detail_rule(cls, album, photo, rule: str):
        detail = album if rule.startswith('A') else photo
        return str(DetailEntity.get_dirname(detail, rule[1:]))

    # noinspection PyMethodMayBeStatic
    def split_rule_dsl(self, rule_dsl: str) -> List[str]:
        if '/' in rule_dsl:
            rule_list = rule_dsl.split('/')
        elif '_' in rule_dsl:
            rule_list = rule_dsl.split('_')
        else:
            rule_list = [rule_dsl]

        for i, e in enumerate(rule_list):
            rule_list[i] = e.strip()

        if rule_list[0] != self.RULE_BASE_DIR:
            rule_list.insert(0, self.RULE_BASE_DIR)

        return rule_list

    @classmethod
    def get_rule_parser(cls, rule: str):
        if '{' in rule:
            return cls.parse_f_string_rule

        if rule.startswith(('A', 'P')):
            return cls.parse_detail_rule

        return cls.parse_f_string_rule
        # ExceptionTool.raises(f'不支持的rule配置: "{rule}"')

    @classmethod
    def apply_rule_to_filename(cls, album, photo, rule: str) -> str:
        if album is None:
            album = photo.from_album
        # noinspection PyArgumentList
        return fix_windir_name(cls.get_rule_parser(rule)(album, photo, rule)).strip()


class JmOption:

    def __init__(self,
                 dir_rule: Dict,
                 download: Dict,
                 client: Dict,
                 plugins: Dict,
                 filepath=None,
                 call_after_init_plugin=True,
                 auth: Optional[Dict] = None,
                 ):
        from threading import RLock
        # 路径规则配置
        self.dir_rule = DirRule(**dir_rule)
        # 客户端配置
        self.client = AdvancedDict(client)
        # 下载配置
        self.download = AdvancedDict(download)
        # 插件配置
        self.plugins = AdvancedDict(plugins)
        # 认证配置
        # 仅在未传入时新建，传入空 dict 也直接引用，保证 copy_option 出来的副本与原 option 共享同一 auth
        self.auth = AdvancedDict(auth if auth is not None else {})
        self.resolve_auth_env()
        self._auth_sync_lock = RLock()
        self._auth_async_lock = None
        self._auth_async_lock_loop = None

        # 其他配置
        self.filepath = filepath

        # 需要主线程等待完成的插件
        self.need_wait_plugins = []

        # 将旧版内联规则插件（replace_path_string / image_suffix_filter）反向吸收到常规配置并丢弃旧插件项
        self._absorb_legacy_inline_plugins()

        # 依赖策略预检/处理
        self.check_plugins_dependencies()

        if call_after_init_plugin:
            self.call_all_plugin('after_init', safe=True)

    def _absorb_legacy_inline_plugins(self):
        """
        兼容旧版 after_init 规则插件配置：
        - replace_path_string -> 写入 dir_rule.replace 并从 plugins.after_init 移除
        - image_suffix_filter -> 写入 download.image.allowed_suffix 并从 plugins.after_init 移除
        显式新配置优先于旧插件配置。
        """
        raw_after_init = self.plugins.src_dict.get('after_init')
        if not isinstance(raw_after_init, list):
            return

        remaining = []
        absorbed = False
        legacy_replace: dict[str, str] = {}
        for pinfo in raw_after_init:
            if not isinstance(pinfo, dict):
                remaining.append(pinfo)
                continue

            key = pinfo.get('plugin')
            kwargs = pinfo.get('kwargs') or {}
            if key == 'replace_path_string' and isinstance(kwargs, dict):
                rep = kwargs.get('replace')
                if isinstance(rep, dict) and rep:
                    legacy_replace.update(rep)
                absorbed = True
                continue

            if key == 'image_suffix_filter' and isinstance(kwargs, dict):
                allowed = kwargs.get('allowed_orig_suffix')
                if allowed is not None and self.download.image.get('allowed_suffix', None) is None:
                    self.download.image['allowed_suffix'] = list(allowed)
                absorbed = True
                continue

            remaining.append(pinfo)

        if legacy_replace:
            if self.dir_rule.replace:
                legacy_replace.update(self.dir_rule.replace)
            self.dir_rule.replace = legacy_replace

        if absorbed:
            if remaining:
                self.plugins.src_dict['after_init'] = remaining
            else:
                self.plugins.src_dict.pop('after_init', None)

    def resolve_auth_env(self):
        """
        把 auth 中形如 ${ENV_NAME} 的字符串替换为环境变量的值；环境变量未设置时置为 None，不报错。
        支持 auth 下的字符串字段和 auth.cookies 下的字符串值。
        """
        data = self.auth.src_dict
        for k, v in list(data.items()):
            if isinstance(v, str):
                data[k] = JmcomicText.parse_dsl_text_optional(v)

        cookies = data.get('cookies')
        if isinstance(cookies, dict):
            for k, v in list(cookies.items()):
                if isinstance(v, str):
                    resolved = JmcomicText.parse_dsl_text_optional(v)
                    if resolved is None:
                        cookies.pop(k, None)
                    else:
                        cookies[k] = resolved
            if not cookies:
                data['cookies'] = None

    def deconstruct_auth(self) -> dict:
        """
        导出 auth：不包含运行时登录态（cookies、user_id、jwt_token）。
        """
        return {
            k: v
            for k, v in self.auth.src_dict.items()
            if k not in ('cookies', 'user_id', 'jwt_token')
        }

    def copy_option(self):
        from copy import deepcopy
        return self.__class__(
            dir_rule={
                'rule': self.dir_rule.rule_dsl,
                'base_dir': self.dir_rule.base_dir,
                'normalize_zh': self.dir_rule.normalize_zh,
                'replace': deepcopy(self.dir_rule.replace),
            },
            download=deepcopy(self.download.src_dict),
            client=deepcopy(self.client.src_dict),
            plugins=deepcopy(self.plugins.src_dict),
            filepath=self.filepath,
            call_after_init_plugin=False,
            auth=self.auth.src_dict,
        )

    """
    下面是decide系列方法，为了支持重写和增加程序动态性。
    """

    # noinspection PyUnusedLocal
    def decide_image_batch_count(self, photo: JmPhotoDetail):
        return self.download.threading.image

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def decide_photo_batch_count(self, album: JmAlbumDetail):
        return self.download.threading.photo

    # noinspection PyMethodMayBeStatic
    def decide_image_filename(self, image: JmImageDetail) -> str:
        """
        返回图片的文件名，不包含后缀
        默认返回禁漫的图片文件名，例如：00001 (.jpg)
        """
        return image.filename_without_suffix

    def decide_image_suffix(self, image: JmImageDetail) -> str:
        """
        返回图片的后缀，如果返回的后缀和原后缀不一致，则会进行图片格式转换
        """
        # 动图则使用原后缀
        if image.is_gif:
            return image.img_file_suffix

        # 非动图，以配置为先
        return self.download.image.suffix or image.img_file_suffix

    def decide_image_save_dir(self, photo: JmPhotoDetail, ensure_exists=True) -> str:
        """
        根据 dir_rule 计算章节图片保存目录。

        :param photo: 章节详情对象
        :param ensure_exists: 为 True 时自动创建不存在的目录；为 False 时仅计算路径，不产生建目录副作用
        """
        # 使用 self.dir_rule 决定 save_dir
        save_dir = self.dir_rule.decide_image_save_dir(
            photo.from_album,
            photo
        )

        if ensure_exists:
            save_dir = JmcomicText.try_mkdir(save_dir)

        return save_dir

    def decide_image_filepath(self, image: JmImageDetail, consider_custom_suffix=True, ensure_exists=True) -> str:
        """
        计算单张图片的保存文件路径。

        :param image: 图片详情对象
        :param consider_custom_suffix: 是否应用 download.image.suffix 自定义格式后缀
        :param ensure_exists: 为 True 时自动创建保存目录；为 False 时仅计算路径（适合下载前缓存预检），不创建目录
        """
        # 以此决定保存文件夹、后缀、不包含后缀的文件名
        save_dir = self.decide_image_save_dir(image.from_photo, ensure_exists=ensure_exists)
        suffix = self.decide_image_suffix(image) if consider_custom_suffix else image.img_file_suffix
        return os.path.join(save_dir, fix_windir_name(self.decide_image_filename(image)) + suffix)

    def decide_download_cache(self, image: JmImageDetail) -> bool:
        allowed = self.download.image.get('allowed_suffix', None)
        if allowed is not None:
            allowed_suffix_set = {fix_suffix(suffix) for suffix in allowed}
            if image.img_file_suffix not in allowed_suffix_set:
                jm_log(
                    'image.skip',
                    f"跳过下载图片: {image.tag}，因为其后缀'{image.img_file_suffix}'不在允许的后缀集合{allowed_suffix_set}内",
                )
                image.skip = True
        return self.download.cache

    def decide_download_image_decode(self, image: JmImageDetail) -> bool:
        # .gif file needn't be decoded
        if image.is_gif:
            return False

        return self.download.image.decode and JmImageTool.get_num_by_detail(image) != 0

    """
    下面是创建对象相关方法
    """

    @classmethod
    def default_dict(cls) -> Dict:
        return JmModuleConfig.option_default_dict()

    @classmethod
    def default(cls) -> 'JmOption':
        """
        使用默认的 JmOption
        """
        return cls.construct({})

    @classmethod
    def construct(cls, origdic: Dict, cover_default=True) -> 'JmOption':
        dic = cls.merge_default_dict(origdic) if cover_default else origdic

        # log
        log = dic.pop('log', True)
        if not log:
            disable_jm_log()
        elif log == 'pretty':
            enable_pretty_log()

        # version
        version = dic.pop('version', None)
        # noinspection PyTypeChecker
        if version is not None and float(version) >= float(JmModuleConfig.JM_OPTION_VER):
            # 版本号更高，跳过兼容代码
            return cls(**dic)

        # 旧版本option，做兼容
        cls.compatible_with_old_versions(dic)

        return cls(**dic)

    @classmethod
    def compatible_with_old_versions(cls, dic):
        """
        兼容旧的option版本
        """
        # 1: 并发配置项
        dt: dict = dic['download']['threading']
        if 'batch_count' in dt:
            batch_count = dt.pop('batch_count')
            dt['image'] = batch_count

        # 2: 插件配置项 plugin -> plugins
        if 'plugin' in dic:
            dic['plugins'] = dic.pop('plugin')

        # 3: zip 插件 level 参数迁移
        # level 已废弃，打包粒度由所在钩子上下文自动推导
        plugins = dic.get('plugins', {})
        if isinstance(plugins, dict):
            cls._migrate_zip_level(plugins)

    @classmethod
    def _migrate_zip_level(cls, plugins: dict):
        """
        zip 插件 level 参数迁移。

        level 已废弃，打包粒度由所在钩子的上下文自动推导。
        迁移规则：level='album' → 确保在 after_album；其他 → 确保在 after_photo。
        """

        def log_advice(reason, plugins):
            import yaml
            # 意图聚焦：建议配置中只展示相关的 zip 插件，剔除其他无关插件的干扰
            advice_plugins = {}
            for g, plist in plugins.items():
                if not isinstance(plist, list):
                    continue
                zips = [p for p in plist if isinstance(p, dict) and p.get('plugin') == 'zip']
                if zips:
                    advice_plugins[g] = zips

            if not advice_plugins:
                return

            plugins_yml = yaml.dump({'plugins': advice_plugins}, default_flow_style=False, indent=2,
                                    sort_keys=False).strip()

            jm_log('option.migrate',
                   f'[zip 插件迁移] level 参数已过时，建议直接删除。'
                   f'{reason}，建议参考如下的等价新写法：\n'
                   f'```yml\n'
                   f'{plugins_yml}\n'
                   f'```'
                   )

        for group in ['after_album', 'after_photo']:
            plugin_list = plugins.get(group)
            if not isinstance(plugin_list, list):
                continue
            i = 0
            while i < len(plugin_list):
                pinfo = plugin_list[i]
                if not isinstance(pinfo, dict) or pinfo.get('plugin') != 'zip':
                    i += 1
                    continue
                kwargs = pinfo.get('kwargs')
                if not isinstance(kwargs, dict) or 'level' not in kwargs:
                    i += 1
                    continue
                level = kwargs.pop('level')
                if level is None:
                    i += 1
                    continue

                if group == 'after_album' and level != 'album':
                    # after_album + level=photo → 等价迁移到 after_photo
                    plugins.setdefault('after_photo', []).append(pinfo)
                    plugin_list.pop(i)
                    log_advice('你的当前配置为：在本子下载完毕后按章节压缩', plugins)

                elif group == 'after_photo' and level == 'album':
                    # after_photo + level=album → 等价迁移到 after_album
                    plugins.setdefault('after_album', []).append(pinfo)
                    plugin_list.pop(i)
                    log_advice('你的当前配置为：在单章节下载完毕后对全本进行压缩', plugins)

                else:
                    jm_log('option.migrate',
                           '[zip 插件迁移] level 参数已过时，你可以直接删除该参数，不会有任何影响')
                    i += 1

    def deconstruct(self) -> dict:
        dir_rule_dict = {
            'rule': self.dir_rule.rule_dsl,
            'base_dir': self.dir_rule.base_dir,
            'normalize_zh': self.dir_rule.normalize_zh,
        }
        if self.dir_rule.replace is not None:
            dir_rule_dict['replace'] = self.dir_rule.replace
        return {
            'version': JmModuleConfig.JM_OPTION_VER,
            'log': JmModuleConfig.FLAG_ENABLE_JM_LOG,
            'auth': self.deconstruct_auth(),
            'dir_rule': dir_rule_dict,
            'download': self.download.src_dict,
            'client': self.client.src_dict,
            'plugins': self.plugins.src_dict
        }

    """
    下面是文件IO方法
    """

    @classmethod
    def from_file(cls, filepath: str) -> 'JmOption':
        dic: dict = PackerUtil.unpack(filepath)[0]
        dic.setdefault('filepath', filepath)
        return cls.construct(dic)

    def to_file(self, filepath=None):
        if filepath is None:
            filepath = self.filepath

        ExceptionTool.require_true(filepath is not None, "未指定JmOption的保存路径")

        PackerUtil.pack(self.deconstruct(), filepath)

    """
    下面是创建客户端的相关方法
    """

    @field_cache()
    def build_jm_client(self, **kwargs):
        """
        该方法会首次调用会创建JmcomicClient对象，
        然后保存在self中，
        多次调用`不会`创建新的JmcomicClient对象
        """
        return self.new_jm_client(**kwargs)

    def new_jm_client(self,
                      domain_list=None,
                      impl=None,
                      cache=None,
                      domain_retry_strategy=None,
                      **kwargs
                      ) -> Union[JmHtmlClient, JmApiClient]:
        """
        创建新的Client（客户端），不同Client之间的元数据不共享
        """
        from copy import deepcopy

        # 所有需要用到的 self.client 配置项如下
        postman_conf: dict = deepcopy(self.client.postman.src_dict)  # postman dsl 配置

        meta_data: dict = postman_conf['meta_data']  # 元数据

        retry_times: int = self.client.retry_times  # 重试次数

        cache: str = cache if cache is not None else self.client.cache  # 启用缓存

        impl = impl or self.client.impl  # client_key

        if isinstance(impl, type):
            # eg: impl = JmHtmlClient
            # noinspection PyUnresolvedReferences
            impl = impl.client_key

        # start construct client

        # domain
        def decide_domain_list():
            nonlocal domain_list

            if domain_list is None:
                domain_list = self.client.domain

            if not isinstance(domain_list, (list, str)):
                # dict
                domain_list = domain_list.get(impl, [])

            if isinstance(domain_list, str):
                # multi-lines text
                domain_list = str_to_list(domain_list)

            # list or str
            if len(domain_list) == 0:
                domain_list = self.decide_client_domain(impl)

            return domain_list

        explicit_cookies = kwargs.get('cookies')
        # support kwargs overwrite meta_data
        if len(kwargs) != 0:
            meta_data.update(kwargs)

        merged_cookies = self.resolve_auth_cookies(explicit_cookies)
        if merged_cookies is not None:
            meta_data['cookies'] = merged_cookies

        # postman
        postman = Postmans.create(data=postman_conf)

        # client
        clazz = JmModuleConfig.client_impl_class(impl)
        if clazz == AbstractJmClient or not issubclass(clazz, AbstractJmClient):
            raise NotImplementedError(clazz)

        client: JmcomicClient = clazz(
            postman=postman,
            domain_list=decide_domain_list(),
            retry_times=retry_times,
            domain_retry_strategy=domain_retry_strategy,
        )
        client._username = self.auth.get('username')
        client._user_id, client.jwt_token = self._resolve_api_identity(explicit_cookies)

        # enable cache
        CacheRegistry.enable_client_cache_on_condition(self, client, cache)

        # noinspection PyTypeChecker
        return client

    def resolve_auth_cookies(self, extra_cookies: Optional[dict] = None) -> Optional[dict]:
        """
        按优先级从低到高合并 cookies：
        1. client.postman.meta_data.cookies（旧配置兜底）
        2. auth.cookies（顶层 auth 高优先级）
        3. extra_cookies（单次创建客户端显式传参，最高优先级）
        """
        meta_cookies = self.client.postman.meta_data.get('cookies')
        auth_cookies = self.auth.get('cookies')
        if meta_cookies is None and auth_cookies is None and extra_cookies is None:
            return None

        merged = {}
        for item in (meta_cookies, auth_cookies, extra_cookies):
            raw = item.src_dict if isinstance(item, AdvancedDict) else item
            if isinstance(raw, dict):
                merged.update(raw)
        return merged

    def _resolve_api_identity(self, cookies: dict | None) -> tuple[str | None, str | None]:
        """
        移动端用户 ID 和 JWT 只属于当前会话。
        显式替换 AVS 时不继承这两项，补充普通 Cookie 不影响登录态。
        """
        if cookies and AbstractJmClient._overrides_avs(cookies, self.resolve_auth_cookies()):
            return None, None
        return self.auth.get('user_id'), self.auth.get('jwt_token')

    def _is_auth_logged_in(self, is_api: bool) -> bool:
        if not self.auth.get('cookies'):
            return False
        if is_api:
            # 仅要求 user_id 而非强校验 jwt_token，兼容只手动配置 auth.cookies + auth.user_id 的老用户配置；
            # 经 login_with_option_auth(_async) 登录时会自动写入并透传 jwt_token。
            return self.auth.get('user_id') is not None
        return bool(self.auth.get('username'))

    def _get_auth_async_lock(self):
        import asyncio
        loop = asyncio.get_running_loop()
        if self._auth_async_lock is None or self._auth_async_lock_loop is not loop:
            self._auth_async_lock = asyncio.Lock()
            self._auth_async_lock_loop = loop
        return self._auth_async_lock

    def login_with_option_auth(self,
                               impl=None,
                               force: bool = False,
                               client=None,
                               ):
        """
        使用 option.auth 的账号密码执行同步登录，并将登录态（cookies、user_id、jwt_token）写回 option.auth。
        默认幂等（force=False）：若当前目标端所需的登录态已就绪，则直接跳过网络请求。
        优先级：若传入 client，则直接使用该 client 执行登录并同步登录态（忽略 impl）；
        未传入 client 时，按 impl（默认 option.client.impl）新建临时客户端执行登录。
        """
        u = self.auth.get('username')
        p = self.auth.get('password')
        ExceptionTool.require_true(bool(u), '用户名不能为空')
        ExceptionTool.require_true(bool(p), '密码不能为空')

        if client is not None:
            is_api = client.is_api()
        else:
            target_impl = impl if impl is not None else self.client.impl
            if isinstance(target_impl, type):
                target_impl = target_impl.client_key
            is_api = self.client_key_is_given_type(target_impl, JmApiClient)

        if not force and self._is_auth_logged_in(is_api):
            self.sync_client_auth(client)
            return None

        with self._auth_sync_lock:
            if not force and self._is_auth_logged_in(is_api):
                self.sync_client_auth(client)
                return None
            login_client = client if client is not None else self.new_jm_client(impl=target_impl, cache=False)
            resp = login_client.login(u, p)
            self._set_auth(login_client['cookies'], login_client._user_id, login_client.jwt_token)
            self.sync_client_auth(client)
            return resp

    async def login_with_option_auth_async(self,
                                           impl=None,
                                           force: bool = False,
                                           client=None,
                                           ):
        """
        使用 option.auth 的账号密码执行异步登录，并将登录态（cookies、user_id、jwt_token）写回 option.auth。
        默认幂等（force=False）：若当前目标端所需的登录态已就绪，则直接跳过网络请求。
        优先级：若传入 client，则直接使用该 client 执行登录并保留现有连接池（忽略 impl）；
        未传入 client 时，按 impl（默认 option.client.impl）新建临时异步客户端并在登录后关闭。
        """
        u = self.auth.get('username')
        p = self.auth.get('password')
        ExceptionTool.require_true(bool(u), '用户名不能为空')
        ExceptionTool.require_true(bool(p), '密码不能为空')

        temp_client = None if client is not None else self.new_jm_async_client(impl=impl, cache=False)
        login_client = client if client is not None else temp_client
        is_api = login_client.is_api()

        if not force and self._is_auth_logged_in(is_api):
            self.sync_client_auth(client)
            return None

        async with self._get_auth_async_lock():
            if not force and self._is_auth_logged_in(is_api):
                self.sync_client_auth(client)
                return None
            try:
                resp = await login_client.login(u, p)
                self._set_auth(login_client['cookies'], login_client._user_id, login_client.jwt_token)
            finally:
                if temp_client is not None:
                    await temp_client.close()
            self.sync_client_auth(client)
            return resp

    def sync_client_auth(self, client):
        """
        将当前 option.auth（与旧配置 cookies 合并后）同步到指定的同步或异步客户端实例。
        适用于复用通过 new_jm_client / new_jm_async_client 创建的长驻客户端，无需关闭或重建连接池。
        """
        if client is None:
            return client
        merged_cookies = self.resolve_auth_cookies()
        if merged_cookies:
            client['cookies'] = merged_cookies
        client._username = self.auth.get('username')
        client._user_id = self.auth.get('user_id')
        client.jwt_token = self.auth.get('jwt_token')
        return client

    def _sync_cached_client_auth(self):
        cached_client = self.__dict__.get('__cache_build_jm_client__')
        if cached_client is not None:
            self.sync_client_auth(cached_client)

    def update_auth(self,
                    cookies: dict | None = None,
                    user_id: str | None = None,
                    jwt_token: str | None = None,
                    ):
        old_id, old_token = self._resolve_api_identity(cookies)
        self._set_auth(
            cookies,
            old_id if user_id is None else user_id,
            old_token if jwt_token is None else jwt_token,
        )

    def _set_auth(self, cookies: dict | None, user_id: str | None, jwt_token: str | None):
        """
        合并 Cookie，完整替换移动端身份，再刷新已缓存的客户端。
        登录成功时以本次结果为准，网页端登录或移动端未返回的字段直接清空。
        """
        if cookies is not None:
            self.auth.cookies = {**(self.auth.get('cookies') or {}), **cookies}
        self.auth.user_id = str(user_id) if user_id is not None else None
        self.auth.jwt_token = str(jwt_token) if jwt_token else None
        self._sync_cached_client_auth()

    def update_cookies(self, cookies: dict):
        self.update_auth(cookies=cookies)

    # noinspection PyMethodMayBeStatic,PyTypeChecker
    def decide_client_domain(self, client_key: str) -> List[str]:
        def is_client_type(ctype) -> bool:
            return self.client_key_is_given_type(client_key, ctype)

        if is_client_type(JmApiClient):
            # 移动端
            return JmModuleConfig.DOMAIN_API_LIST

        if is_client_type(JmHtmlClient):
            # 网页端
            domain_list = JmModuleConfig.DOMAIN_HTML_LIST
            if domain_list:
                return list(domain_list)
            return [JmModuleConfig.get_html_domain()]

        ExceptionTool.raises(f'没有配置域名，且是无法识别的client类型: {client_key}')

    @classmethod
    def client_key_is_given_type(cls, client_key, ctype: Type[JmcomicClient]):
        if client_key == ctype.client_key:
            return True

        clazz = JmModuleConfig.client_impl_class(client_key)
        if issubclass(clazz, ctype):
            return True

        return False

    @classmethod
    def merge_default_dict(cls, user_dict, default_dict=None):
        """
        深度合并两个字典
        """
        if default_dict is None:
            default_dict = cls.default_dict()

        for key, value in user_dict.items():
            if isinstance(value, dict) and isinstance(default_dict.get(key), dict):
                default_dict[key] = cls.merge_default_dict(value, default_dict[key])
            else:
                default_dict[key] = value
        return default_dict

    # 下面的方法提供面向对象的调用风格

    def download_album(self,
                       album_id,
                       *args,
                       **kwargs,
                       ):
        from .api import download_album
        return download_album(album_id, self, *args, **kwargs)

    def download_photo(self,
                       photo_id,
                       *args,
                       **kwargs,
                       ):
        from .api import download_photo
        return download_photo(photo_id, self, *args, **kwargs)

    def new_jm_async_client(self,
                            cache=None,
                            domain_list: Optional[Union[str, Sequence[str]]] = None,
                            impl=None,
                            **kwargs,
                            ) -> AsyncJmcomicClient:
        """
        通过 Option 配置创建异步客户端。
        从 REGISTRY_ASYNC_CLIENT 注册表查找实现类（配置项: client.async_impl），
        其内部实现逻辑与同步版本的 new_jm_client 保持一致。

        缓存：与同步版本 new_jm_client 相同，依据 client.cache 配置决定是否启用缓存
        （默认 None 即为不缓存），并通过 CacheRegistry.enable_client_cache_on_condition 下发配置。
        """
        if 'domain_retry_strategy' in kwargs:
            raise TypeError('Async client does not support domain_retry_strategy')

        if impl is not None:
            async_impl = impl.client_key if isinstance(impl, type) else impl
            if async_impl in ('html', 'api'):
                async_impl = f'async_{async_impl}'
        elif self.client.async_impl:
            async_impl = self.client.async_impl
            if isinstance(async_impl, type):
                async_impl = async_impl.client_key
            elif async_impl in ('html', 'api'):
                async_impl = f'async_{async_impl}'
        else:
            sync_impl = self.client.impl
            if isinstance(sync_impl, type):
                sync_impl = sync_impl.client_key
            async_impl = f'async_{sync_impl}' if sync_impl in ('html', 'api') else 'async_api'

        clazz = JmModuleConfig.async_client_impl_class(async_impl)
        from .jm_async_client import AbstractAsyncJmClient
        if clazz == AbstractAsyncJmClient or not issubclass(clazz, AsyncJmcomicClient):
            raise NotImplementedError(clazz)

        if domain_list is None:
            client = clazz(self, **kwargs)
        else:
            client = clazz(self, domain_list=domain_list, **kwargs)

        # 启用缓存（与同步版本保持一致）：默认不缓存，由 client.cache 配置决定
        cache = cache if cache is not None else self.client.cache
        CacheRegistry.enable_client_cache_on_condition(self, client, cache)
        return client

    async def download_album_async(self, album_id, *args, **kwargs):
        from .api import download_album_async
        return await download_album_async(album_id, self, *args, **kwargs)

    async def download_photo_async(self, photo_id, *args, **kwargs):
        from .api import download_photo_async
        return await download_photo_async(photo_id, self, *args, **kwargs)

    # 下面的方法为调用插件提供支持

    IMPLICIT_PLUGIN_GROUPS = ('after_init', 'before_album', 'before_photo', 'after_photo', 'after_album')

    def get_implicit_plugins(self, group: str) -> list[dict]:
        """
        根据 option 核心开关动态派生的内置插件列表。

        当前映射关系：
        - after_init: download.progress -> download_progress
        - after_photo: download.metadata -> metadata（前置，确保在 zip/pdf 等打包插件之前落盘）
        - after_album: download.cover -> download_cover

        隐式插件约束规范：
        1. 不污染配置原值：仅在运行期按需派生，不回写 self.plugins.src_dict，保持 to_file() 原值纯净。
        2. 显式配置优先：同阶段已显式配置同名插件（或同目标）时，隐式派生让路，避免重复执行。
        3. 执行顺序固定前置：经由 get_effective_plugins() 拼装，统一排在同阶段显式插件之前。
        4. 单一固定生命周期：每个快捷开关只绑定单一固定生命周期；自定义时机或高级参数改用显式 plugins 配置。
        5. 依赖检查统一收口：所有隐式派生阶段均注册在 IMPLICIT_PLUGIN_GROUPS 中，与显式插件走同一套 check_plugins_dependencies()。
        """
        if group == 'after_init':
            raw_progress = self.download.get('progress', None)
            if not raw_progress:
                return []
            # 用户已显式配置 download_progress 时不重复派生
            explicit_init = self.plugins.src_dict.get('after_init')
            if isinstance(explicit_init, list) and any(
                isinstance(item, dict) and item.get('plugin') == 'download_progress'
                for item in explicit_init
            ):
                return []
            if raw_progress is True:
                return [{'plugin': 'download_progress', 'kwargs': {}}]
            if isinstance(raw_progress, dict):
                return [{'plugin': 'download_progress', 'kwargs': dict(raw_progress)}]
            raise ValueError(f'download.progress 配置类型无效，预期 bool 或 dict，实际为 {type(raw_progress).__name__}')

        if group == 'after_photo':
            raw_metadata = self.download.get('metadata', None)
            if not raw_metadata:
                return []

            from .jm_metadata import normalize_metadata_targets
            targets = normalize_metadata_targets(raw_metadata)
            if not targets:
                return []

            # 若用户已在 plugins 中显式配置了某些 metadata 目标（如自定义 calibre_* 或 jms_format=json），
            # 交由显式插件负责对应目标，隐式插件仅补齐剩余目标。
            # 注意：仅当本次确为整本下载（download_type == 'album'）时才扣除 after_album 显式配置，
            # 避免单话 download_photo 不触发 after_album 导致元数据漏写。
            from .jm_task_context import JTC
            groups_to_check = ('after_photo', 'after_album') if JTC.get_context().get('download_type') == 'album' else ('after_photo',)
            explicit_targets = set()
            for g in groups_to_check:
                explicit_list = self.plugins.src_dict.get(g)
                if not isinstance(explicit_list, list):
                    continue
                for item in explicit_list:
                    if isinstance(item, dict) and item.get('plugin') == 'metadata':
                        kw = item.get('kwargs') or {}
                        raw_t = kw.get('targets', 'jms') if isinstance(kw, dict) else 'jms'
                        explicit_targets.update(normalize_metadata_targets(raw_t))

            remaining_targets = [t for t in targets if t not in explicit_targets]
            if not remaining_targets:
                return []

            return [{
                'plugin': 'metadata',
                'kwargs': {'targets': remaining_targets},
            }]

        if group == 'after_album':
            raw_cover = self.download.get('cover', None)
            if not raw_cover:
                return []
            # 用户已显式配置 download_cover 时不重复派生
            explicit_album = self.plugins.src_dict.get('after_album')
            if isinstance(explicit_album, list) and any(
                isinstance(item, dict) and item.get('plugin') == 'download_cover'
                for item in explicit_album
            ):
                return []
            if raw_cover is True:
                return [{'plugin': 'download_cover', 'kwargs': {'size': ''}}]
            if isinstance(raw_cover, str):
                size = raw_cover.strip()
                return [{'plugin': 'download_cover', 'kwargs': {'size': size}}]
            if isinstance(raw_cover, dict):
                return [{'plugin': 'download_cover', 'kwargs': dict(raw_cover)}]
            raise ValueError(f'download.cover 配置类型无效，预期 bool / str / dict，实际为 {type(raw_cover).__name__}')

        return []

    def get_effective_plugins(self, group: str) -> list[dict]:
        """
        返回指定生命周期阶段实际执行的插件列表：
        隐式派生插件排在用户显式配置的插件之前，不修改 self.plugins 原值。
        """
        implicit = self.get_implicit_plugins(group)
        explicit = self.plugins.get(group, None)
        if not explicit:
            return implicit
        return implicit + list(explicit)

    def check_plugins_dependencies(self) -> None:
        """
        根据 plugins.dependencies_strategy 策略校验或安装已启用插件所需的依赖库。

        支持的策略值：
        - failed-fast（默认）：缺失依赖时快速失败，抛出带清晰解决方案指引的异常。
        - auto-install：缺失依赖时以插件为维度自动调用 pip 安装缺失包。
        - ignore-only-log：缺失依赖时仅打印 warning 日志，不阻断运行。

        具体检查、安装与错误处理逻辑收口于 JmOptionPlugin.check_plugin_dependency。
        """
        # 保证 jm_plugin.py 被加载
        from .jm_plugin import JmOptionPlugin

        strategy = self.plugins.dependencies_strategy
        plugin_registry = JmModuleConfig.REGISTRY_PLUGIN

        groups = list(self.plugins.src_dict.keys())
        for g in self.IMPLICIT_PLUGIN_GROUPS:
            if g not in groups:
                groups.append(g)

        for group in groups:
            raw_explicit = self.plugins.src_dict.get(group)
            if raw_explicit is not None and not isinstance(raw_explicit, list):
                continue

            plist = self.get_effective_plugins(group)
            for pinfo in plist:
                if not isinstance(pinfo, dict):
                    continue

                pclass: Optional[Type[JmOptionPlugin]] = plugin_registry.get(pinfo.get('plugin'), None)
                if pclass is None:
                    continue

                pclass.check_plugin_dependency(pinfo.get('kwargs') or {}, strategy=strategy)

    def call_all_plugin(self, group: str, safe=None, **extra):
        plugin_list: List[dict] = self.get_effective_plugins(group)
        if len(plugin_list) == 0:
            return

        # 保证 jm_plugin.py 被加载
        from .jm_plugin import JmOptionPlugin

        plugin_registry = JmModuleConfig.REGISTRY_PLUGIN
        for pinfo in plugin_list:
            key, kwargs = pinfo['plugin'], pinfo.get('kwargs', None)  # kwargs为None
            pclass: Optional[Type[JmOptionPlugin]] = plugin_registry.get(key, None)

            ExceptionTool.require_true(pclass is not None, f'[{group}] 未注册的plugin: {key}')

            try:
                self.invoke_plugin(pclass, kwargs, extra, pinfo)
            except BaseException as e:
                if safe is True or pinfo.get('safe', True):
                    jm_log('plugin.exception', e)
                else:
                    raise e

    def invoke_plugin(self, pclass, kwargs: Optional[Dict], extra: dict, pinfo: dict):
        # 检查插件的参数类型
        kwargs: dict = self.fix_kwargs(kwargs)
        # 把插件的配置数据kwargs和附加数据extra合并，extra会覆盖kwargs
        if len(extra) != 0:
            kwargs.update(extra)

        # 保证 jm_plugin.py 被加载
        from .jm_plugin import JmOptionPlugin, PluginValidationException

        pclass: Type[JmOptionPlugin]
        plugin: Optional[JmOptionPlugin] = None

        try:
            # 构建插件对象
            plugin: JmOptionPlugin = pclass.build(self)

            # 设置日志开关
            if not pinfo.get('log', True):
                plugin.log_enable = False

            jm_log('plugin.invoke', f'调用插件: [{pclass.plugin_key}]')

            # 调用插件功能
            plugin.invoke(**kwargs)

        except PluginValidationException as e:
            # 插件抛出的参数校验异常
            self.handle_plugin_valid_exception(e, pinfo, kwargs, plugin, pclass)

        except JmcomicException as e:
            # 模块内部异常，通过不是插件抛出的，而是插件调用了例如Client，Client请求失败抛出的
            self.handle_plugin_jmcomic_exception(e, pinfo, kwargs, plugin, pclass)

        except BaseException as e:
            # 为插件兜底，捕获其他所有异常
            self.handle_plugin_unexpected_error(e, pinfo, kwargs, plugin, pclass)

    async def call_all_plugin_async(self, group: str, safe=None, **extra):
        plugin_list: List[dict] = self.get_effective_plugins(group)
        if len(plugin_list) == 0:
            return

        import asyncio
        from .jm_plugin import JmOptionPlugin

        plugin_registry = JmModuleConfig.REGISTRY_PLUGIN
        for pinfo in plugin_list:
            key, kwargs = pinfo['plugin'], pinfo.get('kwargs', None)
            pclass: Optional[Type[JmOptionPlugin]] = plugin_registry.get(key, None)

            ExceptionTool.require_true(pclass is not None, f'[{group}] 未注册的plugin: {key}')

            try:
                await self.invoke_plugin_async(pclass, kwargs, extra, pinfo)
            except asyncio.CancelledError:
                raise
            except BaseException as e:
                if safe is True or pinfo.get('safe', True):
                    jm_log('plugin.exception', e)
                else:
                    raise e

    async def invoke_plugin_async(self, pclass, kwargs: Optional[Dict], extra: dict, pinfo: dict):
        kwargs: dict = self.fix_kwargs(kwargs)
        if len(extra) != 0:
            kwargs.update(extra)

        import asyncio
        from .jm_plugin import JmOptionPlugin, PluginValidationException

        pclass: Type[JmOptionPlugin]
        plugin: Optional[JmOptionPlugin] = None

        try:
            plugin: JmOptionPlugin = pclass.build(self)

            if not pinfo.get('log', True):
                plugin.log_enable = False

            jm_log('plugin.invoke', f'调用插件: [{pclass.plugin_key}]')

            await plugin.async_invoke(**kwargs)

        except PluginValidationException as e:
            self.handle_plugin_valid_exception(e, pinfo, kwargs, plugin, pclass)

        except JmcomicException as e:
            self.handle_plugin_jmcomic_exception(e, pinfo, kwargs, plugin, pclass)

        except asyncio.CancelledError:
            raise

        except BaseException as e:
            self.handle_plugin_unexpected_error(e, pinfo, kwargs, plugin, pclass)

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def handle_plugin_valid_exception(self, e, pinfo: dict, kwargs: dict, _plugin, _pclass):
        from .jm_plugin import PluginValidationException
        e: PluginValidationException

        mode = pinfo.get('valid', self.plugins.valid)

        if mode == 'ignore':
            # ignore
            return

        if mode == 'log':
            # log
            jm_log('plugin.validation',
                   f'插件 [{e.plugin.plugin_key}] 参数校验异常：{e.msg}'
                   )
            return

        if mode == 'raise':
            # raise
            raise e

        # 其他的mode可以通过继承+方法重写来扩展

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def handle_plugin_unexpected_error(self, e, pinfo: dict, kwargs: dict, _plugin, pclass):
        msg = str(e)
        jm_log('plugin.error', f'插件 [{pclass.plugin_key}]，运行遇到未捕获异常，异常信息: [{msg}]', e)
        raise e

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def handle_plugin_jmcomic_exception(self, e, pinfo: dict, kwargs: dict, _plugin, pclass):
        msg = str(e)
        jm_log('plugin.exception', f'插件 [{pclass.plugin_key}] 调用失败，异常信息: [{msg}]', e)
        raise e

    # noinspection PyMethodMayBeStatic
    def fix_kwargs(self, kwargs: Optional[Dict]) -> Dict[str, Any]:
        """
        kwargs将来要传给方法参数，这要求kwargs的key是str类型，
        该方法检查kwargs的key的类型，如果不是str，尝试转为str，不行则抛异常。
        """
        if kwargs is None:
            kwargs = {}
        else:
            ExceptionTool.require_true(
                isinstance(kwargs, dict),
                f'插件的kwargs参数必须为dict类型，而不能是类型: {type(kwargs)}'
            )

        kwargs: dict
        new_kwargs: Dict[str, Any] = {}

        for k, v in kwargs.items():
            if isinstance(v, str):
                newv = JmcomicText.parse_dsl_text(v)
                v = newv

            if isinstance(k, str):
                new_kwargs[k] = v
                continue

            if isinstance(k, (int, float)):
                newk = str(k)
                jm_log('plugin.kwargs', f'插件参数类型转换: {k} ({type(k)}) -> {newk} ({type(newk)})')
                new_kwargs[newk] = v
                continue

            ExceptionTool.raises(
                f'插件kwargs参数类型有误，'
                f'字段: {k}，预期类型为str，实际类型为{type(k)}'
            )

        return new_kwargs

    def wait_all_plugins_finish(self):
        from .jm_plugin import JmOptionPlugin
        for plugin in self.need_wait_plugins:
            plugin: JmOptionPlugin
            plugin.wait_until_finish()
