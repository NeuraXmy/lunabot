from ..utils import *
from datetime import datetime, timedelta, timezone


logger = get_logger("Game")
file_db = get_file_db("data/game/db.json", logger)
gbl = get_group_black_list(file_db, logger, 'game')


# ================================ 基米包更新播报 ================================ #

hajimi_sub = GroupSubHelper('hajimi', file_db, logger)
hajimi_update_lock = asyncio.Lock()


# 获取基米包更新列表截图
async def get_hajimi_update_image(version: str) -> bytes:
    async with PlaywrightPage({'locale': 'zh-CN', 'device_scale_factor': 1.5}) as page:
        await page.goto('https://hajiminr.fun/?compose=1#/news', wait_until='domcontentloaded')
        await page.locator('[data-tour="nav-news"]').click()
        await page.get_by_role('heading', name=f'v{version}', exact=True).wait_for()
        await page.get_by_role('radio', name='列表').click()
        wall = page.locator('.news-wall')
        await wall.locator('.release-group').first.wait_for()
        # 展开滚动区域，隐藏上一版本入口
        height = await wall.evaluate("""async wall => {
            wall.querySelector('.release-next')?.remove()
            wall.style.padding = '24px'
            await document.fonts.ready
            return wall.scrollHeight
        }""")
        await page.set_viewport_size({'width': 1280, 'height': height + 200})
        return await wall.screenshot(animations='disabled')


# 检查基米包更新
@repeat_with_interval(15 * 60, '基米包更新播报', logger)
async def check_hajimi_update(group_id: int = None):
    # 避免订阅时的检查和定时检查同时播报
    async with hajimi_update_lock:
        group_ids = hajimi_sub.get_all() if group_id is None else [group_id]
        await push_hajimi_update([gid for gid in group_ids if gbl.check_id(gid)])


async def push_hajimi_update(group_ids: list[int]):
    if not group_ids:
        return

    # 官网的 version 只表示正式版，updates 首项为含 beta 的最新公告
    data = await download_json('https://hajiminr.fun/api/announcements')
    if not data['updates']:
        return
    update = data['updates'][0]
    version = update['version']
    if '前瞻' in version:
        return
    date = update['date'].replace('-', '.')
    publish_time = datetime.strptime(date, '%Y.%m.%d %H:%M' if ':' in date else '%Y.%m.%d')
    now = datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)
    if not timedelta(0) <= now - publish_time < timedelta(days=1):
        return

    # 按群记录已发送版本，发送失败的群下次检查时重试
    group_ids = [gid for gid in group_ids if file_db.get(f'hajimi_version.{gid}') != version]
    if not group_ids:
        return
    image = await get_hajimi_update_image(version)
    msg = str(MessageSegment.text(f"基米包已更新v{version}")) + await get_image_cq(image, low_quality=True)
    for group_id in group_ids:
        if not hajimi_sub.is_subbed(group_id) or not gbl.check_id(group_id):
            continue
        try:
            if await send_group_msg_by_bot(group_id, msg):
                file_db.set(f'hajimi_version.{group_id}', version)
        except Exception as e:
            logger.print_exc(f"向群 {group_id} 播报基米包更新失败")


# 订阅基米包更新
sub_hajimi = CmdHandler(['/订阅基米包更新'], logger)
sub_hajimi.check_group().check_wblist(gbl).check_superuser()
@sub_hajimi.handle()
async def _(ctx: HandlerContext):
    if not hajimi_sub.sub(ctx.group_id):
        return await ctx.asend_reply_msg('本群已订阅基米包更新播报')
    await ctx.asend_reply_msg('本群订阅基米包更新播报成功')
    try:
        await check_hajimi_update(ctx.group_id)
    except Exception as e:
        logger.print_exc(f"群 {ctx.group_id} 订阅后检查基米包更新失败")


# 取消订阅基米包更新
unsub_hajimi = CmdHandler(['/取消基米包更新'], logger)
unsub_hajimi.check_group().check_wblist(gbl).check_superuser()
@unsub_hajimi.handle()
async def _(ctx: HandlerContext):
    if not hajimi_sub.unsub(ctx.group_id):
        return await ctx.asend_reply_msg('本群未订阅基米包更新播报')
    return await ctx.asend_reply_msg('本群取消订阅基米包更新播报成功')
