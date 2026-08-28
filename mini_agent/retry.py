"""Elegant retry mechanism module

Provides decorators and utility functions to support retry logic for async functions.

Features:
- Supports exponential backoff strategy
- Configurable retry count and intervals
- Supports specifying retryable exception types
- Detailed logging
- Fully decoupled, non-invasive to business code
"""

import asyncio
import functools
import logging
from typing import Any, Callable, Type, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class RetryConfig:
    """Retry configuration class"""

    def __init__(
        self,
        enabled: bool = True,
        max_retries: int = 3,
        initial_delay: float = 1.0,
        max_delay: float = 60.0,
        exponential_base: float = 2.0,
        retryable_exceptions: tuple[Type[Exception], ...] = (Exception,),
    ):
        """
        Args:
            enabled: Whether to enable retry mechanism
            max_retries: Maximum number of retries
            initial_delay: Initial delay time (seconds)
            max_delay: Maximum delay time (seconds)
            exponential_base: Exponential backoff base
            retryable_exceptions: Tuple of retryable exception types
        """
        self.enabled = enabled
        self.max_retries = max_retries
        self.initial_delay = initial_delay
        self.max_delay = max_delay
        self.exponential_base = exponential_base
        self.retryable_exceptions = retryable_exceptions

    def calculate_delay(self, attempt: int) -> float:
        """Calculate delay time (exponential backoff)

        Args:
            attempt: Current attempt number (starting from 0)

        Returns:
            Delay time (seconds)
        """
        delay = self.initial_delay * (self.exponential_base**attempt)
        return min(delay, self.max_delay)


class RetryExhaustedError(Exception):
    """Retry exhausted exception"""

    def __init__(self, last_exception: Exception, attempts: int):
        self.last_exception = last_exception
        self.attempts = attempts
        super().__init__(f"Retry failed after {attempts} attempts. Last error: {str(last_exception)}")


def is_retryable_exception(e: Exception) -> bool:
    """判断异常是否值得重试。

    确定性失败（4xx 客户端错误，除 429 限流外）重试无意义，只会浪费时间和额度：
    - 400 Bad Request（请求格式错误，如 reasoning_content / image_url 格式问题）
    - 401 Unauthorized（密钥无效）
    - 403 Forbidden（权限不足）
    - 404 Not Found
    - 422 Unprocessable Entity

    可重试：
    - 429 Rate Limit（限流，稍后重试可能成功）
    - 5xx（服务端临时错误）
    - 网络超时 / 连接错误（无 status_code 属性，默认重试）

    使用 duck typing 检测 status_code 属性（openai/anthropic 的 APIStatusError 均有该字段），
    避免 retry 模块直接依赖具体 SDK，保持通用性。
    """
    # 1. Try direct status_code attribute
    status = getattr(e, "status_code", None)
    if status is not None and isinstance(status, int):
        # 429 限流和 5xx 服务端错误 → 可重试
        if status == 429 or status >= 500:
            return True
        # 其余 4xx 客户端错误 → 确定性失败，不重试
        return False
    # 2. Try response.status_code (some SDKs store it on the response object)
    response = getattr(e, "response", None)
    if response is not None:
        resp_status = getattr(response, "status_code", None)
        if resp_status is not None and isinstance(resp_status, int):
            if resp_status == 429 or resp_status >= 500:
                return True
            return False
    # 3. Fallback: parse from exception string (e.g. "Error code: 400 - ...")
    #    Belt-and-suspenders for SDK versions where the status_code attribute is
    #    not directly accessible on the raised exception.
    error_str = str(e)
    import re
    match = re.search(r'Error code: (\d{3})', error_str)
    if match:
        code = int(match.group(1))
        if code == 429 or code >= 500:
            return True
        return False
    # 4. No status found (timeout, connection error) → retry
    return True


def async_retry(
    config: RetryConfig | None = None,
    on_retry: Callable[[Exception, int], None] | None = None,
) -> Callable:
    """Async function retry decorator

    Args:
        config: Retry configuration object, uses default config if None
        on_retry: Callback function on retry, receives exception and current attempt number

    Returns:
        Decorator function

    Example:
        ```python
        @async_retry(RetryConfig(max_retries=3, initial_delay=1.0))
        async def call_api():
            # API call code
            pass
        ```
    """
    if config is None:
        config = RetryConfig()

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            last_exception: Exception | None = None

            for attempt in range(config.max_retries + 1):
                try:
                    # Try to execute function
                    return await func(*args, **kwargs)

                except config.retryable_exceptions as e:
                    last_exception = e

                    # 确定性失败（400/401/403/404/422 等）不重试，立即抛出原始异常，
                    # 避免 4 次无意义重试 + 指数退避浪费时间和 API 额度。
                    if not is_retryable_exception(e):
                        logger.warning(
                            f"Function {func.__name__} failed with non-retryable error "
                            f"(status={getattr(e, 'status_code', None)}): {e}"
                        )
                        raise

                    # If this is the last attempt, don't retry
                    if attempt >= config.max_retries:
                        logger.error(f"Function {func.__name__} retry failed, reached maximum retry count {config.max_retries}")
                        raise RetryExhaustedError(e, attempt + 1)

                    # Calculate delay time
                    delay = config.calculate_delay(attempt)

                    # Log
                    logger.warning(
                        f"Function {func.__name__} call {attempt + 1} failed: {str(e)}, "
                        f"retrying attempt {attempt + 2} after {delay:.2f} seconds"
                    )

                    # Call callback function
                    if on_retry:
                        on_retry(e, attempt + 1)

                    # Wait before retry
                    await asyncio.sleep(delay)

            # Should not reach here in theory
            if last_exception:
                raise last_exception
            raise Exception("Unknown error")

        return wrapper

    return decorator
