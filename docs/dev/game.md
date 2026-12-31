# 游戏服务（game）

[通用开发规范](./plugins.md) · [插件源码](../../src/plugins/game/__init__.py) · [用户帮助](../../helps/game.md)

## 服务接入

`game` 采用群黑名单模式，默认开启。通过 `/game off` 关闭服务会暂停本群播报并保留订阅。`/game on` 恢复服务，`/game status` 查询状态。插件数据保存在 `data/game/db.json`。

## 基米包更新播报

### 订阅与触发

仅 Bot 超级管理员可在群内使用 `/订阅基米包更新` 和 `/取消基米包更新`。`GroupSubHelper('hajimi', ...)` 按群维护订阅。

- 订阅成功后先回复确认，再调用 `check_hajimi_update(ctx.group_id)`，只检查当前群。重复订阅不会触发检查。检查失败时保留订阅，等待定时任务重试。
- 定时任务每 15 分钟调用 `check_hajimi_update()`，检查所有订阅群。两个入口共用 `hajimi_update_lock`，避免并发重复播报。过滤掉关闭服务的群后，若没有目标群就跳过请求。

### 版本判断与发送

1. `push_hajimi_update` 用 `download_json` 读取[公告接口](https://hajiminr.fun/api/announcements)。顶层 `version` 只代表正式版，取 `updates[0]` 才能包含最新 beta 版。首项标有“前瞻”时跳过本轮。
2. 按北京时间解析发布时间，只有日期时取当天零点。仅处理已发布且距今不足 24 小时的版本。根据 `hajimi_version.<群号>` 排除已收到该版本的群，取消订阅后重新订阅仍沿用该记录。
3. 有待发送的群时，`get_hajimi_update_image(version)` 用 `PlaywrightPage` 打开[公告页](https://hajiminr.fun/?compose=1#/news)，点击公告导航，等待版本标题匹配后切换到列表。按内容高度调整视口，去掉上一版入口，截取 `.news-wall`。
4. 用 `get_image_cq(image, low_quality=True)` 转换一次图片，拼在“基米包已更新v{版本号}”之后。发送前逐群复查订阅和服务状态，仅在 `send_group_msg_by_bot` 返回成功结果后记录版本。

### 复核方法

- 在项目 Python 环境中初始化 NoneBot 并加载 `nonebot_plugin_apscheduler`。读取公告后直接调用 `get_hajimi_update_image(version)`，把返回的 PNG 字节写到 `sandbox/` 下，无需连接 QQ。
- 将图片标题、分组条数和末条内容与接口数据对照。站点改版时优先检查公告导航、列表控件及滚动区域。
- 用临时数据库和模拟发送验证新订阅只检查本群、重复订阅不触发检查，以及订阅检查和定时任务同时触发时同一群只收到一次播报。
