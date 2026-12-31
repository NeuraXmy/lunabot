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

- 按默认启用策略选择 `get_group_black_list`（默认开启）或 `get_group_white_list`（默认关闭）。服务开关与群订阅分别管理。
- 群聊超管指令可沿用 `check_group().check_wblist(gbl).check_superuser()`。超管默认可以绕过服务名单，后台任务需单独调用 `gbl.check_id(group_id)` 判断服务状态。
- 使用 `GroupSubHelper` 按群保存订阅并接入退群清理。根据 `sub` 和 `unsub` 的返回值反馈重复操作。

## 3. 定时任务与消息发送

- `repeat_with_interval` 的间隔单位是秒。先筛选目标群，再执行网络请求和图片渲染。多个入口触发同一任务时，注意并发重复发送。
- 除非另有说明，发送图片使用 `get_image_cq(image, low_quality=True)`。同一轮向多个群发送相同图片时可复用转换结果。
- 主动群发使用 `send_group_msg_by_bot`，逐群处理异常。限流或无可用账号时可能返回空值，需要去重的任务应在发送成功后记录状态。

## 4. 帮助和复核

- 新增服务时更新 `helps/main.md`。`/help` 从各文档首行读取服务名，`/help <插件名>` 按文件名查找文档。沿用现有的分隔线和三级标题，标题下一行用反引号列出指令，方便 `CmdHandler.update_help_docs` 识别单条指令帮助。
- 使用项目 Python 环境检查插件导入，按功能验证关键行为。图片功能使用实际渲染路径生成样图，检查内容和裁切。
- 开发、复核产生的临时文件（样图、测试输出等）统一存放到仓库根目录的 `sandbox/` 下，该目录已被 `.gitignore` 忽略。不要写到仓库外（如 `/mnt`）或 `data/` 运行数据目录。
- 提交前查看 `git diff --cached --check` 和 `git diff --cached --stat`。按约定提交、推送后核对分支状态。

## 插件开发文档

每个功能插件在 `docs/dev/<插件名>.md` 中记录服务接入、各功能的实现与复核方法。同一插件新增功能时追加章节，新增插件文档时在此处添加链接。

- [游戏服务（game）](./game.md)
- [图片处理服务（imgtool）](./imgtool.md)
- [群消息记录服务（record）](./record.md)
