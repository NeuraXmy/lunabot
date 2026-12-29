# 功能插件开发流程

## 1. 找到项目中的对应实现

`pyproject.toml` 将 `src/plugins` 设为插件目录。新增功能插件时在该目录创建 `<插件名>/__init__.py`。从仓库根目录运行项目，以便读取相对路径下的配置和资源。

| 需要了解的功能 | 参考位置 |
| --- | --- |
| 黑名单服务、浏览器页面 | `src/plugins/bird/__init__.py` |
| 群聊内的超管指令 | `src/plugins/water/__init__.py` 中的 `autowater` |
| 定时任务与主动群发 | `src/plugins/alive/__init__.py` |
| 指令权限、群订阅、消息发送 | `src/plugins/utils/handler.py` |
| 文件数据库、请求、定时循环、浏览器 | `src/plugins/utils/utils.py` |
| 帮助目录与图片缓存 | `src/plugins/helper/__init__.py` |

## 2. 接入服务与指令

沿用 `from ..utils import *`，在模块开头用 `get_logger` 和 `get_file_db` 初始化日志与数据存储。有配置需求时沿用 `Config` 和对应的示例配置。按功能分段，先写处理逻辑，再用 `CmdHandler` 注册指令。

以 `src/plugins/game/__init__.py` 为例，三个机制各自负责一件事。

- `get_group_black_list(file_db, logger, 'game')` 注册默认开启的服务和 `/game on`、`/game off`、`/game status`。关闭服务暂停播报，保留订阅。
- `check_group().check_wblist(gbl).check_superuser()` 限制指令使用场景和身份。项目默认允许超管绕过服务名单，后台发送时仍需用 `gbl.check_id(group_id)` 判断。
- `GroupSubHelper` 按群保存订阅，并接入退群清理。使用当前消息的 `ctx.group_id`，根据 `sub` 和 `unsub` 的返回值反馈重复操作。

## 3. 基米包更新播报的数据流

1. `repeat_with_interval` 的间隔单位是秒。每 15 分钟筛选已订阅且服务开启的群，没有目标群就跳过请求。
2. 用 `download_json` 读取[公告接口](https://hajiminr.fun/api/announcements)。顶层 `version` 只代表正式版，官网将 `updates[0]` 展示为最新公告。保留 beta 编号，跳过标注“前瞻”的公告。发布时间按北京时间解释，只有日期时按当天零点计算。
3. 仅当发布时间在最近 24 小时内且还有群未收到该版本时，使用 `PlaywrightPage` 打开[公告页](https://hajiminr.fun/?compose=1#/news)。显式点击公告导航，等待版本标题匹配后切换到列表。页面含内部滚动区域，按内容高度调整视口，去掉上一版入口后截取 `.news-wall`。
4. 用 `get_image_cq(image, low_quality=True)` 转换一次图片。除非另有说明，所有图片发送功能都默认传入 `low_quality=True`。逐群发送前再次检查订阅和服务状态。`send_group_msg_by_bot` 在限流或无可用账号时可能返回空值，收到成功结果后才写入 `hajimi_version.<群号>`。下轮仍符合条件的群可以重试。

## 4. 帮助和复核

- 在 `helps/main.md` 添加目录链接。`/help` 从各文档首行读取服务名，`/help game` 按文件名查找文档。沿用现有的分隔线和三级标题，标题下一行用反引号列出指令，方便 `CmdHandler.update_help_docs` 识别单条指令帮助。
- 使用项目 Python 环境检查插件导入。需要单独预览时，先初始化 NoneBot 并加载 `nonebot_plugin_apscheduler`，读取公告后直接调用 `get_hajimi_update_image(version)`，把返回的 PNG 字节写到仓库外。无需连接 QQ 或改动真实订阅。
- 将图片标题、分组条数和末条内容与接口数据对照。站点改版时优先检查公告导航、列表控件及滚动区域。按任务要求提供样图复核。
- 提交前查看 `git diff --cached --check` 和 `git diff --cached --stat`。按约定提交、推送后核对分支状态。
