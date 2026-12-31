from typing import BinaryIO, List, Union
from PIL import Image, ImageSequence
import numpy as np
from pathlib import Path


# ============================ 透明GIF处理 ============================ #
def _gif_mask(image: Image.Image, threshold: int) -> Image.Image:
    return image.convert('RGBA').getchannel('A').point(lambda a: 255 if a <= threshold else 0)


def _gif_frame(rgb: Image.Image, mask: Image.Image) -> Image.Image:
    # 用已有的可见色填充透明区域，避免隐藏的 RGB 参与选色。
    y, x = divmod(int(np.asarray(mask).argmin()), rgb.width)
    rgb.paste(rgb.getpixel((x, y)), mask=mask)
    indexed = rgb.quantize(255)
    # 所有帧都用索引 0 表示透明背景，保留纯黑等可见颜色。
    palette = indexed.getpalette()
    data = indexed.tobytes().translate(bytes(range(1, 256)) + b'\0')
    result = Image.frombytes('P', rgb.size, data)
    result.putpalette([0, 0, 0] + palette)
    result.paste(0, mask=mask)
    result.info['transparency'] = 0
    return result


def _save_transparent_gif(images, durations, save_file, alpha_threshold):
    masks = [_gif_mask(image, alpha_threshold) for image in images]
    # 透明区域变化时必须清空画布，并防止 Pillow 删除全不透明帧的透明索引。
    clear = any(not np.array_equal(mask, masks[0]) for mask in masks[1:])
    frames = []
    previous = None
    for image, mask in zip(images, masks):
        rgb = image.convert('RGB')
        rgb.info.clear()
        if previous is not None and not clear and rgb.getcolors(256) is None:
            # 局部更新的 GIF 解码后可能超过 256 色，量化前先移除不变的像素。
            same = np.all(np.asarray(rgb) == np.asarray(previous), axis=2)
            mask.paste(255, mask=Image.fromarray(same))
        previous = rgb
        if clear or mask.getbbox():
            frames.append(_gif_frame(rgb.copy(), mask))
        else:
            frames.append(rgb.quantize(256))

    if clear:
        # Pillow 用首帧的背景色计算后续帧的裁剪范围。若它与可见色相同，
        # 例如纯黑描边，就可能误裁掉边缘。选一个所有帧均未使用的背景色。
        colors = set()
        for frame in frames:
            palette = bytes(frame.getpalette())
            colors.update(palette[i:i + 3] for i in range(3, len(palette), 3))
        index = 0
        while index.to_bytes(3, 'big') in colors:
            index += 1
        background = index.to_bytes(3, 'big')
        for frame in frames:
            frame.putpalette(background + bytes(frame.getpalette()[3:]))

    frames[0].save(
        save_file, format='GIF', save_all=True, append_images=frames[1:],
        duration=durations, disposal=2 if clear else 1, optimize=not clear, loop=0,
    )


# ============================ 工具函数 ============================ #

def open_image(file_path: Union[str, Path], load=True) -> Image.Image:
    """
    打开图片文件并返回PIL Image对象，默认直接load
    """
    img = Image.open(file_path)
    if load:
        img.load()
    return img

def is_animated(image: Union[str, Image.Image]) -> bool:
    """
    检查图片是否为动图
    """
    if isinstance(image, str):
        return image.endswith(".gif")
    if isinstance(image, Image.Image):
        return hasattr(image, 'is_animated') and image.is_animated
    return False

def get_gif_duration(img: Image.Image) -> int:
    """
    获取GIF的帧间隔
    """
    return img.info.get('duration', 50)

def gif_to_frames(img: Image.Image) -> List[Image.Image]:
    """
    从GIF图像中提取所有帧
    """
    return [frame.copy() for frame in ImageSequence.Iterator(img)]

def save_transparent_gif(image_or_frames: Union[Image.Image, List[Image.Image]], duration: int | list[int], save_path: str | BinaryIO, alpha_threshold: float = 0.5):
    """
    从帧序列保存透明GIF
    """
    alpha_threshold = max(0.0, min(1.0, alpha_threshold))
    alpha_threshold = int(alpha_threshold * 255)
    if isinstance(image_or_frames, Image.Image):
        if is_animated(image_or_frames):
            image_or_frames = gif_to_frames(image_or_frames)
        else:
            image_or_frames = [image_or_frames]
    _save_transparent_gif(image_or_frames, duration, save_path, alpha_threshold)

def save_transparent_static_gif(img: Image, save_path: str, alpha_threshold: float=0.5):
    """
    保存静态透明GIF图像
    """
    return save_transparent_gif(img, duration=50, save_path=save_path, alpha_threshold=alpha_threshold)

def save_apng(images: List[Image.Image], save_path: str, duration=50, loop=0):
    """
    将RGBA图像列表保存为APNG文件
    Args:
        images: PIL Image对象列表
        output_path: 输出文件路径
        duration: 每帧持续时间（毫秒）
        loop: 循环次数（0表示无限循环）
    """
    if not images:
        raise ValueError("图像列表不能为空")
    rgba_images = []
    for img in images:
        img = img.convert('RGBA')
        rgba_images.append(img)
    rgba_images[0].save(
        save_path,
        format='PNG',
        save_all=True,
        append_images=rgba_images[1:],
        duration=duration,
        loop=loop
    )

def multiply_image_by_color(img: Image.Image, color: tuple) -> Image.Image:
    """
    将图像的每个像素乘以指定颜色的RGB值，A通道保持不变
    """
    if img.mode.upper() not in ['RGB', 'RGBA']:
        img = img.convert('RGBA')
    channel = 4 if img.mode.upper() == 'RGBA' else 3
    img_np = np.array(img, dtype=np.float32)
    if len(color) == 3:
        color = (*color, 255)
    color_np = np.array(color[:channel], dtype=np.float32)
    img_np = img_np * color_np / 255
    img_np = np.clip(img_np, 0, 255).astype(np.uint8)
    return Image.fromarray(img_np, mode=img.mode)

def mix_image_by_color(img: Image.Image, color: tuple) -> Image.Image:
    """
    将图像与指定颜色混合，使用颜色的A通道作为混合因子
    """
    if img.mode.upper() not in ['RGB', 'RGBA']:
        img = img.convert('RGBA')
    assert len(color) == 4, "Color must be a tuple of 4 elements (R, G, B, A)"
    # 仅混合 RGB 部分，用 A 作为混合因子
    factor = color[3] / 255.0
    color_np = np.array(color[:3], dtype=np.float32)
    img_np = np.array(img, dtype=np.float32)
    img_np[..., :3] = img_np[..., :3] * (1 - factor) + color_np * factor
    img_np = np.clip(img_np, 0, 255).astype(np.uint8)
    return Image.fromarray(img_np, mode=img.mode)

def adjust_image_alpha_inplace(img: Image.Image, value: Union[int, float], method: str):
    """
    调整图像的透明度（原地修改）
    """
    assert method in ('set', 'multiply')
    if isinstance(value, float):
        value = int(value * 255)
    if img.mode.upper() not in ['RGBA']:
        img = img.convert('RGBA')
    alpha_channel = img.split()[-1]
    if method == 'set':
        alpha_channel = Image.new('L', img.size, value)
    elif method == 'multiply':
        alpha_channel = Image.eval(alpha_channel, lambda a: int(a * value / 255))
    img.putalpha(alpha_channel)

def center_crop_by_aspect_ratio(img: Image.Image, aspect_ratio: float):
    """
    根据给定的宽高比裁剪图像中心部分
    """
    if img.mode.upper() not in ['RGB', 'RGBA']:
        img = img.convert('RGBA')
    width, height = img.size
    target_width = width
    target_height = int(width / aspect_ratio)
    if target_height > height:
        target_height = height
        target_width = int(height * aspect_ratio)
    left = (width - target_width) // 2
    top = (height - target_height) // 2
    right = left + target_width
    bottom = top + target_height
    return img.crop((left, top, right, bottom))

