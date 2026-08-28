"""OCR 专用客户端 —— 使用 DeepSeek Vision 模型提取图片中的文字。

与主 LLM 调用完全分离，单一职责：接收图片 → 返回纯文本。
"""

import base64
import logging
from pathlib import Path
from typing import Any

import httpx
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

# OCR 专用提示词 —— 逐字逐句精确提取
OCR_SYSTEM_PROMPT = """你是一个专业的 OCR 文字提取引擎。你的唯一任务是从图片中逐字逐句提取所有可见文字。

规则：
1. **逐字提取**：每一个字符都原样输出，不总结、不概括、不转述
2. **保持结构**：题号、题干、选项、表格、列表等保持原始层级和换行
3. **选项格式**：选择题选项保持 A. B. C. D. E. 等原始格式
4. **不遗漏**：页眉、页脚、注释、图片中的嵌入文字都要提取
5. **不编造**：看不清的文字标注为 [模糊]，不要猜测
6. **只输出文字**：不添加任何解释、问候、确认语句"""

OCR_USER_PROMPT_TEMPLATE = """请提取以下 {image_count} 张图片中的全部文字。
按照图片顺序输出，每张图片的文字之间用 "---" 分隔。

特别注意：
- 这些是考试题库的截图，包含题号、题干、选项和答案
- 请保持每道题的完整结构：题号 + 题干 + 选项（A/B/C/D/E）+ 答案
- 多选题的多个正确选项不要合并，保持原始标注"""


class OCRClient:
    """OCR 专用客户端。

    使用 DeepSeek Vision（或兼容 OpenAI 协议的多模态模型）提取图片文字。
    与主 Agent 的 LLM 调用完全独立，互不影响。
    """

    def __init__(
        self,
        api_key: str,
        api_base: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        timeout: float = 60.0,
        max_images_per_call: int = 5,
    ):
        """初始化 OCR 客户端。

        Args:
            api_key: API 密钥
            api_base: API 基础 URL
            model: 视觉模型名称（默认 deepseek-chat 支持多模态）
            timeout: 单次 API 调用超时（秒）
            max_images_per_call: 单次调用最多处理的图片数（超过则分批）
        """
        self.api_key = api_key
        self.api_base = api_base.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.max_images_per_call = max_images_per_call

        # 初始化 OpenAI 客户端（DeepSeek 兼容 OpenAI 协议）
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=f"{self.api_base}/v1",
            timeout=httpx.Timeout(
                connect=10.0,
                read=timeout,
                write=30.0,
                pool=5.0,
            ),
            max_retries=1,
        )

    async def extract_text(self, image_paths: list[str | Path]) -> str:
        """从图片中提取文字。

        Args:
            image_paths: 图片文件路径列表

        Returns:
            提取到的全部文字（多张图片按顺序用分隔符隔开）

        Raises:
            FileNotFoundError: 图片文件不存在
            ValueError: 图片列表为空
            Exception: API 调用失败
        """
        if not image_paths:
            raise ValueError("image_paths 不能为空")

        # 转为 Path 对象并验证存在
        paths = [Path(p) for p in image_paths]
        for p in paths:
            if not p.exists():
                raise FileNotFoundError(f"图片文件不存在: {p}")

        # 如果图片数量超过单次上限，分批处理
        all_texts: list[str] = []
        for i in range(0, len(paths), self.max_images_per_call):
            batch = paths[i : i + self.max_images_per_call]
            batch_text = await self._extract_batch(batch)
            all_texts.append(batch_text)

        return "\n\n---\n\n".join(all_texts)

    async def _extract_batch(self, image_paths: list[Path]) -> str:
        """处理一批图片（不超过 max_images_per_call 张）。

        Args:
            image_paths: 图片路径列表（已验证存在）

        Returns:
            提取到的文字
        """
        # 构建多模态消息的 content blocks
        content_blocks: list[dict[str, Any]] = []

        # 用户指令
        user_text = OCR_USER_PROMPT_TEMPLATE.format(image_count=len(image_paths))
        content_blocks.append({"type": "text", "text": user_text})

        # 逐张图片编码为 base64
        for img_path in image_paths:
            img_bytes = img_path.read_bytes()
            img_b64 = base64.b64encode(img_bytes).decode("ascii")
            ext = img_path.suffix.lower()
            mime_map = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
                ".bmp": "image/bmp",
            }
            mime_type = mime_map.get(ext, "image/png")

            content_blocks.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime_type};base64,{img_b64}",
                    "detail": "high",
                },
            })

        # 调用 API
        import asyncio

        try:
            response = await asyncio.wait_for(
                self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": OCR_SYSTEM_PROMPT},
                        {"role": "user", "content": content_blocks},
                    ],
                    max_tokens=16384,
                    temperature=0.0,  # OCR 不需要创造性
                ),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError:
            logger.error("OCR 调用超时（%s 秒），图片: %s", self.timeout, [p.name for p in image_paths])
            raise TimeoutError(
                f"OCR 文字提取超时（{self.timeout}秒），请检查网络或减小图片尺寸"
            )
        except Exception as e:
            logger.error("OCR API 调用失败: %s", e)
            raise

        # 提取文字
        text = response.choices[0].message.content or ""
        logger.info(
            "OCR 完成: %d 张图片 → %d 字符",
            len(image_paths), len(text)
        )
        return text


# 全局单例（由 server.py 初始化）
_ocr_client: OCRClient | None = None


def get_ocr_client() -> OCRClient | None:
    """获取全局 OCR 客户端实例。"""
    return _ocr_client


def init_ocr_client(
    api_key: str,
    api_base: str = "https://api.deepseek.com",
    model: str = "deepseek-chat",
    timeout: float = 60.0,
    max_images_per_call: int = 5,
) -> OCRClient:
    """初始化全局 OCR 客户端。

    Args:
        api_key: API 密钥
        api_base: API 基础 URL
        model: 视觉模型名称
        timeout: 超时时间（秒）
        max_images_per_call: 单次调用最大图片数

    Returns:
        OCRClient 实例
    """
    global _ocr_client
    _ocr_client = OCRClient(
        api_key=api_key,
        api_base=api_base,
        model=model,
        timeout=timeout,
        max_images_per_call=max_images_per_call,
    )
    logger.info("OCR 客户端已初始化: model=%s, api_base=%s", model, api_base)
    return _ocr_client
