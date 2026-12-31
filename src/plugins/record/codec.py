"""消息与通知的 content 编码，供插件和离线迁移脚本共用。"""
import orjson
import zstandard


# 旧记录和普通短 JSON 存为 TEXT。BLOB 首字节区分纯文本消息和 Zstd 帧。
_TEXT = b'T'
_ZSTD = b'Z'
_compressor = zstandard.ZstdCompressor(level=3)
_decompressor = zstandard.ZstdDecompressor()


def encode_content(value) -> str | bytes:
    raw = orjson.dumps(value)
    # 仅省略固定结构，带额外字段的消息必须完整保留。
    if isinstance(value, list) and len(value) == 1:
        seg = value[0]
        if isinstance(seg, dict) and list(seg) == ['type', 'data'] and seg['type'] == 'text':
            data = seg['data']
            if isinstance(data, dict) and list(data) == ['text'] and isinstance(data['text'], str):
                text = _TEXT + data['text'].encode('utf-8')
                if len(text) < 128:
                    return text
                return min(text, _ZSTD + _compressor.compress(raw), key=len)

    if len(raw) >= 128:
        compressed = _ZSTD + _compressor.compress(raw)
        if len(compressed) < len(raw):
            return compressed
    return raw.decode('utf-8')


def decode_content(content: str | bytes):
    if isinstance(content, bytes):
        if content.startswith(_TEXT):
            return [{'type': 'text', 'data': {'text': content[1:].decode('utf-8')}}]
        if content.startswith(_ZSTD):
            content = _decompressor.decompress(content[1:])
    return orjson.loads(content)
