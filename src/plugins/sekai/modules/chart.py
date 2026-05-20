from ...utils import *
from ..common import *
from ..handler import *
from ..asset import *
from ..draw import *
from .music import *
from ..gameapi import *
from src.pjsekai import scores as pjsekai_scores
import gzip

# ======================= 处理逻辑 ======================= #

CHART_CACHE_PATH = SEKAI_ASSET_DIR + "/chart/{region}/{mid}_{diff}.png"
CHART_ASSET_DIR = f"{SEKAI_ASSET_DIR}/chart_asset"
CHART_CSS_DIR = "src/pjsekai/scores/css"

NOTE_SIZES = {
    'easy': 2.0,
    'normal': 1.5,
    'hard': 1.25,
    'expert': 1.0,
    'master': 0.875,
    'append': 0.875,
}

# 生成谱面图片
async def generate_music_chart(
    ctx: SekaiHandlerContext, 
    music_id: int,
    difficulty: str,
    need_reply: bool = True,
    random_clip_length_rate: float = None,
    style_sheet: str = 'black',
    use_cache: bool = True,
    refresh: bool = False,
    skill: bool = False
) -> Image.Image:
    if use_cache:
        await ctx.add_region_lock(f"chart_{music_id}_{difficulty}_{skill}")
    # 带技能与不带技能的缓存分开
    cache_path_suffix = difficulty if not skill else f"{difficulty}_skill"
    cache_path = CHART_CACHE_PATH.format(region=ctx.region, mid=music_id, diff=cache_path_suffix)
    create_parent_folder(cache_path)
    if use_cache and not refresh and os.path.exists(cache_path):
        return open_image(cache_path)

    # 获取信息
    music = await ctx.md.musics.find_by_id(music_id)
    assert_and_reply(music, f'曲目 {music_id} 不存在')

    music_title = music['title']
    cn_title = await get_music_trans_title(music_id, 'cn', None)
    if cn_title:
        music_title += f'({cn_title})'

    if music['composer'] == music['arranger']:
        artist = music['composer']
    elif music['composer'] in music['arranger'] or music['composer'] == '-':
        artist = music['arranger']
    elif music['arranger'] in music['composer'] or music['arranger'] == '-':
        artist = music['composer']
    else:
        artist = '%s / %s' % (music['composer'], music['arranger'])
    playlevel = '?'
    if diff_info := await get_music_diff_info(ctx, music_id):
        playlevel = diff_info.level.get(difficulty, '?')

    logger.info(f'生成谱面图片 mid={music_id} {difficulty}')
    if need_reply:
        # desc = "谱面图片" if not skill else "技能预览图片"
        desc = "谱面图片"
        await ctx.asend_reply_msg(f'正在生成【{ctx.region.upper()}-{music_id}】{music_title} - {difficulty.upper()} {playlevel} 的{desc}...')

    asset_name = music['assetbundleName']
    jacket = await ctx.rip.img(f"music/jacket/{asset_name}_rip/{asset_name}.png")
    jacket = get_image_b64(jacket)

    note_host = os.path.abspath(f'{CHART_ASSET_DIR}/notes')

    sus_path = await ctx.rip.get_asset_cache_path(f"music/music_score/{music_id:04d}_01_rip/{difficulty}", allow_error=False)
    
    # music_meta 显示技能时同时可以显示技能的加成效果和fever的效果
    music_meta = None
    if skill:
        music_metas = find_by(await music_meta_jsons[ctx.region].get(), "music_id", music_id, mode='all')
        if music_metas:
            music_meta = find_by(music_metas, "difficulty", difficulty)
        # assert_and_reply(music_meta, f'歌曲{music_id}难度{difficulty}暂无技能信息')

    with TempFilePath('svg') as svg_path:
        def get_svg(style_sheet):
            score = pjsekai_scores.Score.open(sus_path, encoding='UTF-8')

            if random_clip_length_rate is not None:
                clip_len = int(len(score.notes) * random_clip_length_rate)
                clip_start = random.randint(0, len(score.notes) - clip_len)
                start_note_bar = score.notes[clip_start].bar
                score.notes = score.notes[clip_start: clip_start + clip_len]
                for note in score.notes:
                    note.bar -= start_note_bar
                score.events = []
                score._init_notes()
                score._init_events()    

            score.meta = pjsekai_scores.score.Meta(
                title=f"[{ctx.region.upper()}-{music_id}] {music_title}",
                artist=artist,
                difficulty=difficulty,
                playlevel=str(playlevel),
                jacket=jacket,
                songid=str(music_id),
            )
            style_sheet = Path(f'{CHART_CSS_DIR}/{style_sheet}.css').read_text()
            drawing = pjsekai_scores.Drawing(
                score=score,
                style_sheet=style_sheet,
                note_host=f'file://{note_host}',
                skill=skill,
                music_meta=music_meta,
                target_segment_seconds=config.get('chart.target_segment_seconds'),
            )
            drawing.svg().saveas(svg_path)
        await run_in_pool(get_svg, style_sheet)

        # 渲染svg
        img = await download_and_convert_svg(f"file://{os.path.abspath(svg_path)}")
        if random_clip_length_rate:
            img = img.crop((0, 0, img.size[0], img.size[1] - 260))

        MAX_RES = config.get('chart.max_resolution')
        if img.size[0] * img.size[1] > MAX_RES[0] * MAX_RES[1]:
            img = resize_keep_ratio(img, max_size=MAX_RES[0] * MAX_RES[1], mode='wxh')
        logger.info(f'生成 mid={music_id} {difficulty} 谱面图片完成')

        if use_cache:
            img.save(cache_path)
        return img


# 生成自制谱图片
async def generate_custom_music_score_chart(
    ctx: SekaiHandlerContext, 
    custom_music_score_id: str, 
    style_sheet: str = 'black',
    need_reply: bool = True,
) -> Image.Image:
    assert get_gameapi_config(ctx).custom_music_score_api_url, '不支持该区服的自制谱查询'
    url = get_gameapi_config(ctx).custom_music_score_api_url.format(custom_music_score_id=custom_music_score_id)
    data = await request_gameapi(url + '?with_chart=1')
    assert_and_reply(data, f'找不到自制谱\"{custom_music_score_id}\"')

    chart_data = data['chart']
    if not chart_data:
        # 官方自制谱
        score_type = '官方'
        score_info = await ctx.md.custom_music_score_official_creators.find_by('scoreId', custom_music_score_id)
        assert_and_reply(score_info, f'找不到官方自制谱\"{custom_music_score_id}\"')
        creator_info = await ctx.md.custom_music_score_official_creator_profiles.find_by('id', score_info['customMusicScoreOfficialCreatorProfileId'])

        music_id = score_info['musicId']
        usre_id = None
        user_name = creator_info['name']
        diff = score_info['musicDifficultyType']
        level = score_info['playLevel']
        desc = score_info['description']
        publish_at = datetime.fromtimestamp(score_info['publishedStartAt'] / 1000)

        chart_bytes = await ctx.rip.get_asset(f"score_maker/custom_score/{custom_music_score_id}/full")
        b64_text = chart_bytes.decode('ascii').strip()
        chart_json_bytes = gzip.decompress(base64.b64decode(b64_text))
        chart_data = loads_json(chart_json_bytes.decode('utf-8'))

    else:
        # 玩家自制谱
        score_type = '社区'

        music_id = data['musicId']
        usre_id = data['userId']
        user_name = data['userName']
        diff = data['musicDifficultyType']
        level = data['playLevel']
        desc = data['description']
        publish_at = datetime.fromtimestamp(data['publishedAt'] / 1000)

    review_count = data['reviewCount']
    play_count = data['playCount']
    fc_rate = data['fullComboRate']

    music = await ctx.md.musics.find_by_id(music_id)
    assert_and_reply(music, f'曲目 {music_id} 不存在')
    music_title = music['title']
    cn_title = await get_music_trans_title(music_id, 'cn', None)
    if cn_title:
        music_title += f'({cn_title})'
    asset_name = music['assetbundleName']
    jacket = await ctx.rip.img(f"music/jacket/{asset_name}_rip/{asset_name}.png")
    jacket = get_image_b64(jacket)

    logger.info(f'生成{score_type}自制谱图片 id={custom_music_score_id}')
    if need_reply:
        await ctx.asend_reply_msg(f'正在生成【{ctx.region.upper()}-{music_id}】{score_type}自制谱 by {user_name} 的图片...')

    note_host = os.path.abspath(f'{CHART_ASSET_DIR}/notes')

    with TempFilePath('svg') as svg_path:
        def get_svg(style_sheet):
            score = pjsekai_scores.ScoreJson.load(chart_data)
            score.meta = pjsekai_scores.score.Meta(
                title=f"[{ctx.region.upper()}-{music_id}] {score_type}自制谱 by {user_name} ({publish_at.strftime('%Y-%m-%d')})",
                artist=None,
                difficulty=diff,
                playlevel=str(level),
                jacket=jacket,
                songid=str(music_id),
                subtitle=f"{custom_music_score_id} | Review: {review_count} Play: {play_count} FC: {fc_rate:.1f}% | “{desc}”"
            )
            style_sheet = Path(f'{CHART_CSS_DIR}/{style_sheet}.css').read_text()
            drawing = pjsekai_scores.Drawing(
                score=score,
                style_sheet=style_sheet,
                note_host=f'file://{note_host}',
                target_segment_seconds=config.get('chart.target_segment_seconds'),
            )
            drawing.svg().saveas(svg_path)
        await run_in_pool(get_svg, style_sheet)

        # 渲染svg
        img = await download_and_convert_svg(f"file://{os.path.abspath(svg_path)}")

        MAX_RES = config.get('chart.max_resolution')
        if img.size[0] * img.size[1] > MAX_RES[0] * MAX_RES[1]:
            img = resize_keep_ratio(img, max_size=MAX_RES[0] * MAX_RES[1], mode='wxh')
        logger.info(f'生成{score_type}自制谱图片 id={custom_music_score_id} 完成')

        return img


# ======================= 指令处理 ======================= #

# 谱面查询
pjsk_chart = SekaiCmdHandler([
    "/pjsk chart",
    "/谱面查询", "/铺面查询", "/谱面预览", "/铺面预览", "/谱面", "/铺面", "/查谱面", "/查铺面", "/查谱",
    "/技能预览", "/自制谱预览", "/自制谱面预览", "/自制谱", "/自制铺预览", "/自制铺面预览", "/自制铺",
])
pjsk_chart.check_cdrate(cd).check_wblist(gbl)
@pjsk_chart.handle()
async def _(ctx: SekaiHandlerContext):
    query = ctx.get_args().strip()
    assert_and_reply(query, MUSIC_SEARCH_HELP)

    if len(query) > 20 and all(c.isascii() and (c.isalnum() or c in '-_') for c in query):
        chart_image = await generate_custom_music_score_chart(ctx, query, need_reply=False)
        return await ctx.asend_reply_msg(await get_image_cq(chart_image, low_quality=True))

    refresh = False
    if 'refresh' in query:
        refresh = True
        query = query.replace('refresh', '').strip()
    
    skill = True
    diff, query = extract_diff(query)
    ret = await search_music(ctx, query, MusicSearchOptions(diff=diff))

    mid, title = ret.music['id'], ret.music['title']

    msg = ""
    try:
        msg = await get_image_cq(
            await generate_music_chart(
                ctx, mid, diff, 
                refresh=refresh, 
                use_cache=True,
                style_sheet=config.get('chart.style_sheet_name'),
                skill=skill,
                need_reply=False,
            ),
            low_quality=True,
        )
    except Exception as e:
        logger.print_exc(f"获取 mid={mid} {diff} 的谱面失败")
        return await ctx.asend_reply_msg(f"获取指定曲目\"{title}\"难度{diff}的谱面失败: {e}")
        
    msg += ret.candidate_msg
    return await ctx.asend_reply_msg(msg.strip())

