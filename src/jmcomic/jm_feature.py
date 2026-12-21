"""
该文件存放的是 Feature 机制

Feature 用于封装复杂、高级的功能特性，例如pdf导出插件，以前用户需要知道插件名称，调用时机，option插件参数等等，使用feature相当于包办了这些。

用法:
    from jmcomic import download_album, Feature

    # 最简单
    download_album(id, option, extra=Feature.export_pdf)

    # 带自定义参数
    download_album(id, option, extra=Feature.export_pdf(pdf_dir='./output'))

    # 多个 Feature（列表 / 运算符均可）
    download_album(id, option, extra=[Feature.export_pdf, Feature.export_zip])
    download_album(id, option, extra=Feature.export_pdf + Feature.export_zip)
"""
from .jm_plugin import *
from .jm_task_context import JTC


class Feature:
    """
    下载特性。传入 download_album / download_photo 的 extra 参数，
    下载完成后自动执行。

    Feature 记录在 downloader 上，由 downloader 在 after_album / after_photo
    钩子中根据当前 TaskContext 的 download_type 自动判断是否执行。
    """

    # 关联插件键；非插件类 Feature 默认为 None
    plugin_key: str | None = None

    # 类型声明（保证 IDE 自动补全）
    export_pdf: 'PluginFeature'
    export_zip: 'PluginFeature'
    export_long_img: 'PluginFeature'
    export_metadata: 'PluginFeature'

    @property
    def jm_task_context(self) -> dict:
        """Return the current invocation's isolated task-context snapshot."""
        return JTC.get_context()

    def should_invoke(self, when: str) -> bool:
        """
        判断在当前钩子(when)下是否应该执行。
        默认返回 True（任何钩子都执行）。子类可覆写来限制执行时机。

        :param when: 当前触发的钩子名称，如 'after_album', 'after_photo'
        :returns: 是否应该执行
        """
        return True

    def invoke(self, option: JmOption, when: str, **kwargs):
        """
        执行此 Feature。子类需实现该方法。

        :param option: 当前的 JmOption
        :param when: 钩子回调时机，如 'after_album', 'after_photo'
        :param kwargs: album, photo, downloader 等回调参数
        """
        raise NotImplementedError

    # ---- 组合运算符，统一返回 FeatureChain ----

    def __add__(self, other):
        return FeatureChain.combine(self, other)

    def __or__(self, other):
        return FeatureChain.combine(self, other)

    def __and__(self, other):
        return FeatureChain.combine(self, other)

    def to_list(self):
        return [self]


class PluginFeature(Feature):
    """
    插件特性。封装 jmcomic 的插件，在 invoke 时调用相应的插件类。
    参数根据当前钩子动态适配，无需写死。
    """

    def __init__(self, plugin_key, **kwargs):
        self.plugin_key = plugin_key
        self.kwargs = dict(kwargs)

    def should_invoke(self, when: str) -> bool:
        """
        默认根据 TaskContext 中的顶层下载类型推导执行时机：
        album → after_album, photo → after_photo
        """
        download_type = self.jm_task_context.get('download_type')
        return when == f'after_{download_type}'

    def __call__(self, **kwargs):
        """带自定义参数，返回新实例（继承默认参数）"""
        new_kwargs = self.kwargs.copy()
        new_kwargs.update(kwargs)
        new_instance = type(self)(self.plugin_key, **new_kwargs)
        return new_instance

    def invoke(self, option: JmOption, when: str, **extra):
        """
        执行此 Feature 对应的插件。
        根据当前钩子动态适配 filename_rule 等参数。
        """
        pclass: type = JmModuleConfig.REGISTRY_PLUGIN.get(self.plugin_key)
        ExceptionTool.require_true(pclass is not None,
                                   f'PluginFeature 引用了未注册的插件: {self.plugin_key}, when {when}')

        plugin_kwargs: dict = self._adapt_plugin_kwargs(option, when)

        option.invoke_plugin(
            pclass=pclass,
            kwargs=plugin_kwargs,
            extra=extra,
            pinfo={'plugin': self.plugin_key, 'kwargs': plugin_kwargs},
        )

    async def async_invoke(self, option: JmOption, when: str, **extra):
        """异步执行此 Feature 对应的插件，原生支持插件的 async_invoke（如异步封面下载）。"""
        pclass: type = JmModuleConfig.REGISTRY_PLUGIN.get(self.plugin_key)
        ExceptionTool.require_true(pclass is not None,
                                   f'PluginFeature 引用了未注册的插件: {self.plugin_key}, when {when}')

        plugin_kwargs: dict = self._adapt_plugin_kwargs(option, when)

        await option.invoke_plugin_async(
            pclass=pclass,
            kwargs=plugin_kwargs,
            extra=extra,
            pinfo={'plugin': self.plugin_key, 'kwargs': plugin_kwargs},
        )

    def _adapt_plugin_kwargs(self, option: JmOption, when: str) -> dict:
        """
        根据 when 动态确定以下插件参数:
        filename_rule
        """
        from .jm_plugin import JmOptionPlugin
        kwargs = self.kwargs.copy()
        if self.plugin_key == 'metadata':
            return kwargs

        kwargs.setdefault('filename_rule', JmOptionPlugin.default_export_filename_rule(when == 'after_album'))

        # 动态适配导出目录：当且仅当用户未自定义目录时，根据插件类型自动将 dir 导向 option.dir_rule.base_dir
        if self.plugin_key == 'zip':
            kwargs.setdefault('zip_dir', option.dir_rule.base_dir)
        elif self.plugin_key == 'img2pdf':
            kwargs.setdefault('pdf_dir', option.dir_rule.base_dir)
        elif self.plugin_key == 'long_img':
            kwargs.setdefault('img_dir', option.dir_rule.base_dir)

        return kwargs

    def __repr__(self):
        if self.kwargs:
            args = ', '.join(f'{k}={v!r}' for k, v in self.kwargs.items())
            return f'PluginFeature({self.plugin_key!r}, {args})'
        return f'PluginFeature({self.plugin_key!r})'


class FeatureChain:
    """多个 Feature 的组合"""

    def __init__(self, features):
        self._features = features

    @classmethod
    def combine(cls, left, right):
        return cls(left.to_list() + right.to_list())

    def __add__(self, other):
        return FeatureChain.combine(self, other)

    def __or__(self, other):
        return FeatureChain.combine(self, other)

    def __and__(self, other):
        return FeatureChain.combine(self, other)

    def to_list(self):
        return list(self._features)

    def __repr__(self):
        return f'FeatureChain({self._features})'


# 内置的 PluginFeature
Feature.export_pdf = PluginFeature(Img2pdfPlugin.plugin_key)
Feature.export_zip = PluginFeature(ZipPlugin.plugin_key)
Feature.export_long_img = PluginFeature(LongImgPlugin.plugin_key)
Feature.export_metadata = PluginFeature(MetadataPlugin.plugin_key)
