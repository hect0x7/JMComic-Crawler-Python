# 配置文件指南

## 1. 配置前需知

* option有`默认值`，你配置文件中的配置项会覆盖`默认值`。因此你只需要添加感兴趣的配置项即可。

* 你也可以使用下面的代码来得到option的默认值。你可以删除其中的大部分配置项，只保留你要覆盖的配置项。

```python
from jmcomic import JmOption
JmOption.default().to_file('./option.yml') # 创建默认option，导出为option.yml文件
```

## 2. option常规配置项

```yaml
# 开启jmcomic的日志输出，默认为true
# 对日志有需求的可进一步参考文档 → https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/11_log_custom/
log: true

# 帐号与登录配置（默认均为 null，即未登录状态访问 JM）
# 禁漫大部分本子下载无需登录；少部分敏感题材、个人收藏夹、每日签到需要登录。
# 支持「账号密码」与「浏览器 cookies」两种方式（二选一，不要同时配置；值支持写成 ${环境变量名}）。
# 更多登录指南详见专门文档 → https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/17_login/
auth:
  # 【推荐】方式 1：配置账号密码，调用 download_album 等下载接口时会自动登录（网页端/APP端通用，推荐）
  username: null
  password: null

  # 方式 2：配置浏览器 cookies，只需配置 AVS 一项（仅适用于网页端 impl: html）
  # 特别注意：cookies 区分域名（https://github.com/hect0x7/JMComic-Crawler-Python/issues/104）
  # 假如访问的是 18comic.vip，配置的 cookies 就必须来自 18comic.vip，不能用 jm-comic.club 的；
  # 若配置后没有效果，大概率是配置的 cookies 与实际访问域名不一致。
  # 示例:
  # cookies:
  #   AVS: qkwehjjasdowqeq
  cookies: null

# 配置客户端相关
client:
  # impl: 客户端实现类，默认为 api（JmModuleConfig.DEFAULT_CLIENT_IMPL）
  # 可配置:
  #  api  - 表示APP端（默认，不限ip兼容性好）
  #  html - 表示网页端（限制ip地区但效率高）
  impl: api
  
  # async_impl: 指定异步客户端的底层实现类，默认为 null（自动跟随上面的 impl：html -> async_html，api 及其他 -> async_api）
  # 也可显式指定为 async_api 或 async_html
  # 注意: 配置此项不会自动开启异步下载，你必须在代码中调用 _async 相关方法
  async_impl: null

  # domain: 禁漫域名配置，一般无需配置，jmcomic会根据上面的impl自动设置相应域名
  # 该配置项需要和上面的impl结合使用，因为禁漫网页端和APP端使用的是不同域名，
  # 所以配置是一个dict结构，key是impl的值，value是域名列表，表示这个impl走这些域名。
  # 域名列表的使用顺序是：每次请求优先选历史失败次数最少的域名（失败多的节点自动后置），单次请求失败后最多额外切换/重试 retry_times 次。
  # 下面是示例：（注意下面这些域名可能会过时，不一定能用）
  domain:
    html:
      - 18comic.vip
      - 18comic.org
    api:
      - www.jmapiproxyxxx.vip

  # retry_times: 单次请求失败后的额外重试次数（主站接口与图片下载通用，总尝试上限为 1 + retry_times；设为 0 则失败立即返回不重试），默认为5
  retry_times: 5

  # cache: 是否开启客户端级别的缓存，用于缓存已经请求过的元数据（如本子详情、搜索结果等），减少重复网络请求。
  # 支持以下几种配置值（详见 CacheRegistry 类）：
  #   - null 或 false (默认值): 关闭缓存，每次请求都重新发起。
  #   - true 或 level_option: 开启 option 级别缓存，同一个 option 派生的所有 client 共享同一份缓存。
  #   - level_client: 开启 client 级别缓存，每个 client 维持各自独立的缓存字典，互不干扰。
  cache: null


  # postman: 请求配置
  postman:
    meta_data:
      # proxies: 代理配置，默认是 system，表示使用系统代理。
      # 以下的写法都可以:
      # proxies: null # 不使用代理
      # proxies: clash
      # proxies: v2ray
      # proxies: 127.0.0.1:7890
      # proxies:
      #   http: 127.0.0.1:7890
      #   https: 127.0.0.1:7890
      proxies: system

      # cookies: 历史兼容字段，不建议使用；请改用顶层的 auth.cookies（优先级更高）
      cookies: null

# 下载配置
download:
  cache: true # 如果要下载的文件在磁盘上已存在，不用再下一遍了吧？默认为true
  image:
    decode: true # JM的原图是混淆过的，要不要还原？默认为true
    suffix: .jpg # 把图片都转为.jpg格式，默认为null，表示不转换。
    # allowed_suffix: 只下载指定原始后缀的图片，默认为 null（全部下载）。例如只想下动图时设为 ['.gif']
    allowed_suffix: null
  threading:
    # image: 同时下载的图片数，默认是20张图
    # 数值大，下得快，配置要求高，对禁漫压力大
    # 数值小，下得慢，配置要求低，对禁漫压力小
    # PS: 禁漫网页一次最多请求50张图
    image: 20
    # photo: 同时下载的章节数，不配置默认是cpu的线程数。例如8核16线程的cpu → 16.
    photo: 16
  # metadata: 下载时顺带在章节目录生成漫画元数据（书名/作者/标签/章节等），方便看本工具识别，默认 null 不开启。
  #   - true: 给 jm-view-server (jms) 本地看本使用（生成 meta_jm.yml）
  #   - 列表写法: 可同时面向多个软件，可选 jms / comicinfo(Komga、Kavita等) / calibre
  #     例如: metadata: [jms, comicinfo, calibre]
  metadata: null
  # cover: 下载本子时顺带在 dir_rule 确定的本子根目录保存封面 cover.jpg，默认 null 不开启。
  #   - true: 按详情页原尺寸保存封面
  #   - '_3x4': 下载搜索页 3x4 封面（也可按需指定尺寸后缀）
  #   - 字典写法: 可自定义尺寸或封面存放路径，例如:
  #     cover:
  #       size: '_3x4'
  #       dir_rule:
  #         base_dir: D:/a/b/c/
  #         rule: 'Bd/Atitle/{Aid}_cover.jpg'
  cover: null
  # progress: 开启终端下载进度条（需先安装 pip install rich），默认 null 不开启。
  #   - true: 使用默认日志与进度条配置
  #   - 字典写法: 可自定义日志行为，例如 { enable_log_file: false, terminal_log_lines: 6 }
  progress: null



# 文件夹规则配置，决定图片文件存放在你的电脑上的哪个文件夹
dir_rule:
  # base_dir: 根目录。
  # 此配置也支持引用环境变量，例如
  # base_dir: ${JM_DIR}/下载文件夹/
  base_dir: D:/a/b/c/

  # rule: 目录层级与命名规则，格式为 Bd（静态）+ 多段 DSL（动态），段与段之间用 / 分割。
  # 每段 DSL 代表一个目录名规则，可以引用本子或者章节的属性。
  # 比如，你写 Ptitle，就代表使用章节的标题 来命名这一层文件夹
  # 本子属性使用 Axxx、章节属性 使用 Pxxx，如果需要组合使用，比如 既要本子属性又要章节属性，那就用 python 的 f-string 语法组合
  # 常用示例:
  #   rule: Bd / [JM{Pid}] {Ptitle}                       # 根目录 / [JM章节id] 章节名称 / 图片（默认，防多章同名覆盖）
  #   rule: Bd / Ptitle                                   # 根目录 / 章节名称 / 图片（仅建议单章本子）
  #   rule: Bd / Atitle / Pindextitle                     # 根目录 / 本子标题 / 第X話 章节名称 / 图片
  #   rule: Bd / Aid / Pindex                             # 根目录 / 本子id / 章节序号 / 图片
  #   rule: Bd / Aauthor / [JM{Aid}-第{Pindex}章]-{Ptitle} # 根目录 / 本子作者 / 组合规则 ——— 例如：[JM350234-第2章]-董卓上
  # 详细教程见 → https://jmcomic.readthedocs.io/zh-cn/latest/tutorial/9_custom_download_dir_name/
  rule: Bd / [JM{Pid}] {Ptitle}

  # normalize_zh: 可选。控制是否对目录/文件名中的中文进行繁简体规范化。
  #   - None（默认）：不做任何转换，保持历史行为
  #   - zh-cn：将中文文本规范为简体
  #   - zh-tw：将中文文本规范为繁体
  # 该功能依赖可选库 `zhconv`（非必需），若未安装或转换失败，程序会回退到原字符串并继续工作，不会影响下载流程。
  #
  # replace: 可选。对解析出的文件夹名进行文本替换，格式为 { 原文: 替换后文本 }，默认 null。
  # 示例：
  # dir_rule:
  #   base_dir: D:/a/b/c/
  #   rule: Bd / Ptitle
  #   normalize_zh: zh-cn
  #   replace:
  #     kyockcho: きょくちょ
```

## 3. option插件配置项

* **插件配置中的kwargs参数支持引用环境变量，语法为 ${环境变量名}**

> **💡 依赖安装建议**：
> 
> 部分插件可能需要安装额外依赖，这里推荐：
> 
> - **纯小白 / 完全不关心具体依赖的用户**：推荐直接在终端执行一键安装插件依赖全家桶：
>   ```bash
>   pip install jmcomic[plugins]
>   ```
> - **关注环境体积 / 仅需特定功能的用户**：无需安装全家桶，只需在用到具体插件时按需安装对应依赖即可。也可通过下面的 `plugins.dependencies_strategy` 配置处理策略。

```yaml
# 插件的配置示例
plugins:
  # dependencies_strategy: 插件依赖缺失时的处理策略（默认: failed-fast）
  #   - failed-fast (默认): 启动阶段直接报错并提示安装命令
  #   - auto-install: 启动时自动调用 pip 安装缺失依赖
  #   - ignore-only-log: 缺失时仅打印警告日志，初始化阶段不报错
  dependencies_strategy: failed-fast

  after_init:
    - plugin: usage_log # 实时打印硬件占用率的插件
      # log: false # 选填。所有的插件都可以配置 `log: false` 以关闭该插件执行时产生的日志输出，默认是 true
      kwargs:
        interval: 0.5 # 间隔时间
        enable_warning: true # 占用过大时发出预警

    - plugin: find_update # 只下载新章插件
      kwargs:
        145504: 290266 # 下载本子145504的章节290266以后的新章

    - plugin: client_proxy # 客户端实现类代理插件，不建议非开发人员使用
      kwargs:
        proxy_client_key: photo_concurrent_fetcher_proxy # 代理类的client_key
        whitelist: [ api, ] # 白名单，当client.impl匹配白名单时才代理

    - plugin: auto_set_browser_cookies # 自动获取浏览器cookies，详见插件类代码→AutoSetBrowserCookiesPlugin
      kwargs:
        browser: chrome
        domain: 18comic.vip
    
    # v2.5.0 引入的插件
    # 可以启动一个服务器，可以在浏览器上查看本子
    # 基于flask框架，需要安装额外库: [pip install jm-view-server]
    # 源码：https://github.com/hect0x7/jm-view-server
    - plugin: jm_server 
      kwargs:
        password: '3333' # 服务器访问密码
        base_dir: D:/a/b/c/ # 根目录，默认使用dir_rule.base_dir
        
        # 下面是高级配置，不配置也可以
        
        # run下的参数是flask框架的app对象的run方法参数，详见flask文档
        run:
          host: 0.0.0.0 # 默认接收所有ip的请求
          port: 80 # 服务器端口，默认为80
          debug: false # 是否开启debug模式，默认为false
          
        # 支持重写背景图片，可以使用你喜欢的背景图片作为背景
        img_overwrite:
          bg.jpg: D:/浏览器的背景图
          m_bg.jpeg: D:/移动设备浏览器的背景图

    - plugin: subscribe_album_update # 自动订阅本子并下载、发送邮件通知的插件
      kwargs:
        download_if_has_update: true
        email_notify: # 参数说明见下【发送qq邮件插件】
          msg_from: aaa@qq.com
          msg_to: aaa@qq.com
          password: dkjlakdjlkas
          title: album update !!!
          content: album update !!!
        album_photo_dict:
          324930: 424507

  before_album:
    # 等价于上方 download.cover（推荐直接使用 download.cover 简写；两者同时配置时以此处为准）
    - plugin: download_cover # 额外下载本子封面的插件
      kwargs:
        size: '_3x4' # 可选项，禁漫搜索页的封面图尺寸是 4x3，和详情页不一样，想下搜索页的封面就设置此项
        dir_rule: # 封面图存放路径规则，写法同上
          base_dir: D:/a/b/c/
          rule: 'Bd/Atitle/{Aid}_cover.jpg'
    

  after_album: # 事件（插件被调用的时机）
    - plugin: zip # 压缩文件插件
      kwargs:
        # 压缩文件插件，配在不同事件下面，效果不一样。可以选择配在 after_album 或者 after_photo 下
        #   配置在 after_album 下 → 整个本子合并为一个压缩文件
        #   配置在 after_photo 下 → 每个章节各一个压缩文件
        # 只打包本次成功下载（含缓存命中）的图片，使用图片插件处理后的路径，不包含目录中的其他文件。

        zip_dir: D:/jmcomic/zip/ # 压缩文件存放的文件夹
        suffix: zip # 压缩包后缀名，默认 zip，支持 zip 或 7z
        filename_rule: "[JM{Aid}]{Atitle}" # 整本导出的默认值，同单段 DSL 规则；改到 after_photo 时用 "[JM{Pid}]{Ptitle}"
        # 也可使用 dir_rule 统一指定目录与文件名（优先于 zip_dir / filename_rule / suffix）：
        # dir_rule:
        #   base_dir: D:/jmcomic-download/
        #   rule: 'Bd / zip / JM{Aid}-{Atitle}.zip' # 设置压缩文件夹规则，Bd指代base_dir，中间zip表示在{base_dir}下创建一个名为zip的文件夹，JM{Aid}-{Atitle}.zip 表示压缩文件的命名规则(需显式写出后缀名)

        delete_original_file: true # 压缩成功后，仅删除本次已打包的图片及其空目录
        
        # 在v2.6.0及以后版本，zip插件还支持设置密码和加密方式，使用encrypt配置项，该配置是可选的，示例如下：
        # 配置 encrypt 时必须填写 password 或 type: random，空映射 encrypt: {} 会报错。
        # 1. 给压缩包设置一个指定密码
        # encrypt:
        #   password: 123456
        # 2. 设置随机生成的密码。该密码会在日志中打印出来，并附着到zip的压缩文件注释里
        # encrypt:
        #   type: random
        # 配置密码时，type和password二选一必填
        
        # 插件还支持使用7z加密，这种方式会加密压缩包文件头，只有输入了密码才能查看压缩包文件列表，隐私性最好。
        # 使用encrypt.impl配置项开启7z格式加密，如果不配置，默认仍使用zip格式。
        # 使用7z格式时记得把压缩包后缀名指定为7z。
        # 示例如下:
        # suffix: 7z
        # encrypt:
        #   impl: 7z
        #   type: random # type和password二选一必填，和上面一样
        # 需要提醒的是，7z没有压缩文件注释，因此如果设置随机密码，密码就只会存在于日志中，请注意及时保存密码。
         
    
    # 删除重复文件插件
    # 参考 → [https://github.com/hect0x7/JMComic-Crawler-Python/issues/244]
    - plugin: delete_duplicated_files
      kwargs:
        # limit: 必填，表示对md5出现次数的限制
        limit: 3
        # 如果文件的md5的出现次数 >= limit，是否要删除
        # 如果delete_original_file不配置，此插件只会打印信息，不会执行其他操作
        # 如果limit=1, delete_original_file=true 效果会是删除所有文件 
        delete_original_file: true

    - plugin: send_qq_email # 发送qq邮件插件
      kwargs:
        msg_from: ${EMAIL} # 发件人
        msg_to: aaa@qq.com # 收件人
        password: dkjlakdjlkas # 发件人的授权码
        title: jmcomic # 标题
        content: jmcomic finished !!! # 内容

    # 常规场景推荐直接使用上方 download.metadata: [calibre]；此处用于自定义路径与字段
    # impl by @yifenliwu https://github.com/yifenliwu/jmcomic-calibre
    - plugin: calibre_metadata # 生成 Calibre 元数据
      kwargs:
        dir_rule:
          rule: 'Bd / Aid / metadata.opf' # 保存到 base_dir/本子ID/metadata.opf
          base_dir: './'
        include_cover: true # 同时下载封面
        fields:
          language: zh # 自定义元数据字段

  main:
    - plugin: favorite_folder_export # 导出收藏夹插件
      log: false
      kwargs:
        max_retry: 2 # 失败后重试次数，0 表示不重试
        zip_enable: true # 对导出文件进行压缩
        zip_filepath: ${JM_DOWNLOAD_DIR}/export.zip # 压缩文件路径
        zip_password: ${ZIP_PASSWORD} # 压缩密码
  
  before_photo:
    - plugin: skip_photo_with_few_images # 跳过下载章节图片数量过少的章节。一些韩漫的章节是公告，没有实际内容，就可以用该插件来跳过下载这些章节。
      kwargs:
        at_least_image_count: 3 # 至少要有多少张图，才下载此章节

  after_photo:
    # 等价于上方 download.metadata（推荐直接使用简写；如需切换 json 格式或自定义 calibre 参数再使用此插件，同时配置时以此处为准）
    - plugin: metadata
      kwargs:
        targets: [jms, comicinfo] # 目标软件列表，可选 jms / comicinfo / calibre，默认 jms
        jms_format: yaml # jms 元数据文件格式：yaml（默认，meta_jm.yml）或 json（meta_jm.json）
        calibre_include_cover: false # 仅当 targets 包含 calibre 时生效
        calibre_fields: # 仅当 targets 包含 calibre 时生效
          language: zh

    # 把章节的所有图片合并为一个pdf的插件
    # 使用前需要安装依赖库: [pip install img2pdf]
    # 配在 after_photo 为按章合并（可用 Pxxx/Axxx），配在 after_album 为整本合并（只能用 Axxx）
    - plugin: img2pdf
      kwargs:
        pdf_dir: D:/pdf/ # pdf存放文件夹
        filename_rule: "[JM{Pid}]{Ptitle}" # 按章导出的默认值，同单段 DSL 规则；改到 after_album 时用 "[JM{Aid}]{Atitle}"
        # write_metadata: true # 默认将书名/作者/简介/标签写入 PDF 文档属性，设为 false 可关闭
        # 不加密时省略 encrypt；配置空映射会报错，加密依赖与密码会在生成 PDF 前检查。
        encrypt: # 可选：设置 pdf 密码（依赖: pip install pikepdf；与 zip 一样支持 password 指定密码或 type: random 随机密码）
          password: 123
          # type: random
  
    # long_img插件是把所有图片合并为一个png长图，效果和img2pdf类似
    # 同样支持配在 after_photo 或 after_album
    # 插件来源：https://github.com/hect0x7/JMComic-Crawler-Python/pull/294
    - plugin: long_img
      kwargs:
        img_dir: D:/pdf/ # 长图存放文件夹
        filename_rule: "[JM{Pid}]{Ptitle}" # 按章导出的默认值，同单段 DSL 规则；改到 after_album 时用 "[JM{Aid}]{Atitle}"
  
```
