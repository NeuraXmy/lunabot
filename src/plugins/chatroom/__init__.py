from ..record.sql import query_recent_msg, query_notice_by_range
from ..record import before_record_hook, before_record_notice_hook
from ..utils import *
from ..utils.rpc import *


config = Config('chatroom')
logger = get_logger("Chatroom")
file_db = get_file_db("data/chatroom/db.json", logger)


def process_msg(msg):
    if isinstance(msg['time'], datetime):
        msg['time'] = msg['time'].timestamp()

def process_notice(notice):
    if isinstance(notice['time'], datetime):
        notice['time'] = notice['time'].timestamp()


def get_md5(s):
    import hashlib
    m = hashlib.md5()
    m.update(s.encode())
    return m.hexdigest()

# ------------------------------ 新聊天 ------------------------------ #

# 为每个客户端分别存储的新消息
message_pool = {}
notice_pool = {}

# 记录新消息
@before_record_hook
async def record_new_message(bot: Bot, event: MessageEvent):
    if not is_group_msg(event): return
    group_id = event.group_id
    user_name = get_user_name_by_event(event)

    max_message_cache_count = config.get('max_message_cache_count', 100)

    for cid, group_msgs in message_pool.items():
        # print(f"add msg {event.message_id} of group {group_id} to {cid}")
        if group_id not in group_msgs:
            group_msgs[group_id] = []
        group_msgs[group_id].append({
            'msg_id': event.message_id,
            'time': event.time,
            'user_id': event.user_id,
            'nickname': user_name,
            'msg': get_msg(event),
        })
        if len(group_msgs[group_id]) > max_message_cache_count:
            group_msgs[group_id] = group_msgs[group_id][-max_message_cache_count:]

# 记录新通知
@before_record_notice_hook
async def record_new_notice(bot: Bot, notice: dict):
    if not (group_id := notice.get('group_id')): return

    max_notice_cache_count = config.get('max_notice_cache_count', 100)

    for cid, group_notices in notice_pool.items():
        if group_id not in group_notices:
            group_notices[group_id] = []
        group_notices[group_id].append(notice)
        if len(group_notices[group_id]) > max_notice_cache_count:
            group_notices[group_id] = group_notices[group_id][-max_notice_cache_count:]


# ------------------------------ RPC Handler ------------------------------ #
        
RPC_SERVICE = 'chatroom'

def on_connect(session: RpcSession):
    message_pool[session.id] = {}
    notice_pool[session.id] = {}

def on_disconnect(session: RpcSession):
    if session.id in message_pool:
        del message_pool[session.id]
    if session.id in notice_pool:
        del notice_pool[session.id]

start_rpc_service(
    host=config.get('host'),
    port=config.get('port'),
    token=config.get('token'),
    name=RPC_SERVICE,
    logger=logger,
    on_connect=on_connect,
    on_disconnect=on_disconnect
)
        

# echo测试
@rpc_method(RPC_SERVICE, 'echo')
async def handle_echo(cid, message):
    return f'{cid} {message}'

# 延迟echo测试
@rpc_method(RPC_SERVICE, 'echo_delay')
async def handle_echo_delay(cid, message, delay):
    await asyncio.sleep(delay)
    return f'{cid} {message}'

# 获取群组列表
@rpc_method(RPC_SERVICE, 'get_group_list')
async def handle_get_group_list(cid):
    return await get_all_bot_group_list()

# 获取群组信息
@rpc_method(RPC_SERVICE, 'get_group')
async def handle_get_group(cid, group_id):
    bot = await aget_group_bot(group_id, raise_exc=True)
    return await get_group(bot, group_id)

# 获取多个群成员昵称
@rpc_method(RPC_SERVICE, 'get_group_member_names')
async def handle_get_group_member_names(cid, group_id, user_ids):
    names = []
    for uid in user_ids:
        try:
            name = await get_group_member_name(group_id, uid)
        except Exception as e:
            name = None
        names.append(name)
    return names

# 发送群消息
@rpc_method(RPC_SERVICE, 'send_group_msg')
async def handle_send_group_msg(cid, group_id, message):
    bot = await aget_group_bot(group_id, raise_exc=True)
    if isinstance(message, str):
        message=Message(message)
    return await bot.send_group_msg(group_id=int(group_id), message=message)

# 从数据库获取群聊天记录
@rpc_method(RPC_SERVICE, 'get_group_history_msg_and_notice')
async def handle_get_group_history_msg_and_notice(cid, group_id, limit):
    msgs = await query_recent_msg(group_id, limit)
    min_time = min(msg['time'] for msg in msgs)
    for msg in msgs:
        process_msg(msg)
    notices = await query_notice_by_range(group_id, min_time, None)
    for notice in notices:
        process_notice(notice)
    return msgs, notices

# 获取群新消息，获取后清空
@rpc_method(RPC_SERVICE, 'get_group_new_msg_and_notice')
async def handle_get_group_new_msg_and_notice(cid, group_id):
    group_id = int(group_id)
    if group_id not in message_pool[cid]:
        new_msg = []
    else:
        new_msg = message_pool[cid][group_id]
        message_pool[cid][group_id] = []
        for msg in new_msg:
            process_msg(msg)
    if group_id not in notice_pool[cid]:
        new_notice = []
    else:
        new_notice = notice_pool[cid][group_id]
        notice_pool[cid][group_id] = []
        for notice in new_notice:
            process_notice(notice)
    return new_msg, new_notice

# 获取客户端数据
@rpc_method(RPC_SERVICE, 'get_client_data')
async def handle_get_client_data(cid, name):
    try:
        return load_json(f'data/chatroom/client_data/{name}.json')
    except:
        return None
    
# 设置客户端数据
@rpc_method(RPC_SERVICE, 'set_client_data')
async def handle_set_client_data(cid, name, data):
    if not data['opened_group'] and not data['cur_group_id']:
        return True
    dump_json(data, f'data/chatroom/client_data/{name}.json')
    return True

# 获取消息
@rpc_method(RPC_SERVICE, 'get_msg')
async def handle_get_msg(cid, group_id, msg_id):
    try:
        bot = await aget_group_bot(group_id, raise_exc=True)
        msg_obj = await get_msg_obj_by_bot(bot, msg_id)
        return {
            'msg_id': msg_obj['message_id'],
            'time': msg_obj['time'],
            'user_id': msg_obj['sender']['user_id'],
            'nickname': msg_obj['sender']['nickname'],
            'msg': msg_obj['message'],
        }
    except Exception as e:
        logger.warning(f"rpc获取消息失败: {get_exc_desc(e)}")
        return None

# 获取转发消息
@rpc_method(RPC_SERVICE, 'get_forward_msg')
async def handle_get_forward_msg(cid, group_id, forward_id):
    try:
        bot = await aget_group_bot(group_id, raise_exc=True)
        msgs = (await get_forward_msg(bot, forward_id))['messages']
        return [{
            'msg_id': msg['message_id'],
            'time': msg['time'],
            'user_id': msg['sender']['user_id'],
            'nickname': msg['sender']['nickname'],
            'msg': msg['message'],
        } for msg in msgs]
    except Exception as e:
        logger.warning(f"rpc获取转发消息失败: {get_exc_desc(e)}")
        return None

group_msg_segments = {}

# 清空分段消息
@rpc_method(RPC_SERVICE, 'clear_group_msg_split')
async def handle_clear_group_msg_split(cid):
    if cid in group_msg_segments:
        del group_msg_segments[cid]
    return True

# 上传分段发送群消息的片段
@rpc_method(RPC_SERVICE, 'upload_group_msg_split')
async def handle_upload_group_msg_split(cid, message, index):
    if cid not in group_msg_segments:
        group_msg_segments[cid] = {}
    segments = group_msg_segments[cid]
    segments[index] = message
    return len(segments)
    
# 连接片段并发送
@rpc_method(RPC_SERVICE, 'send_group_msg_split')
async def handle_send_group_msg_split(cid, group_id, md5, is_str):
    segments = group_msg_segments[cid]
    message = ''.join([segments[i] for i in range(len(segments))])
    del group_msg_segments[cid]
    if get_md5(message) != md5:
        raise Exception("MD5 Verification Failed")
    if not is_str:
        message = loads_json(message)
    else:
        message = Message(message)
    bot = await aget_group_bot(group_id, raise_exc=True)
    return await bot.send_group_msg(group_id=int(group_id), message=message)

