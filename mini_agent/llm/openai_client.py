"""OpenAI LLM client implementation."""

import json
import logging
from typing import Any

from openai import AsyncOpenAI

from ..retry import RetryConfig, async_retry
from ..schema import FunctionCall, LLMResponse, Message, TokenUsage, ToolCall
from .base import LLMClientBase

logger = logging.getLogger(__name__)


class OpenAIClient(LLMClientBase):
    """LLM client using OpenAI's protocol.

    This client uses the official OpenAI SDK and supports:
    - Reasoning content (configurable via enable_thinking; ENABLED by default)
    - Tool calling
    - Retry logic

    NOTE on thinking mode: DeepSeek-style models (deepseek-v4-pro / deepseek-reasoner)
    return a `reasoning_content` field and REQUIRE it to be passed back unchanged on
    every subsequent multi-turn request, otherwise the API rejects with 400
    ("reasoning_content in the thinking mode must be passed back"). This is satisfied
    by (1) always passing back `msg.thinking` as `reasoning_content` in the request,
    and (2) the agent's message-history summarization preserving the most recent N
    rounds verbatim (including reasoning_content) so the field is never dropped.

    Thinking mode is ENABLED by default for programming/complex-reasoning tasks.
    For pure instruction-following tasks it can be disabled to save tokens.
    """

    def __init__(
        self,
        api_key: str,
        api_base: str = "https://api.minimaxi.com/v1",
        model: str = "MiniMax-M2.5",
        retry_config: RetryConfig | None = None,
        enable_thinking: bool = True,
    ):
        """Initialize OpenAI client.

        Args:
            api_key: API key for authentication
            api_base: Base URL for the API (default: MiniMax OpenAI endpoint)
            model: Model name to use (default: MiniMax-M2.5)
            retry_config: Optional retry configuration
            enable_thinking: Whether to enable thinking/reasoning mode.
                Defaults to True (enabled) for programming/complex-reasoning tasks.
                When True, the client passes `thinking={"type": "enabled"}` to the
                API and passes back each assistant message's `reasoning_content`.
        """
        super().__init__(api_key, api_base, model, retry_config)
        self.enable_thinking = enable_thinking

        # Initialize OpenAI client with explicit timeouts
        # Default httpx timeout is 300s — way too long; we set aggressive timeouts.
        # Read timeout (60s) is deliberately shorter than the agent loop's LLM_TIMEOUT (120s)
        # to give the retry mechanism at least one attempt before the outer timeout fires.
        import httpx
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=api_base,
            timeout=httpx.Timeout(
                connect=10.0,
                read=60.0,
                write=30.0,
                pool=5.0,
            ),
            max_retries=0,  # Disable SDK-level retries — we handle retries ourselves
        )

    async def _make_api_request(
        self,
        api_messages: list[dict[str, Any]],
        tools: list[Any] | None = None,
    ) -> Any:
        """Execute API request (core method that can be retried).

        Args:
            api_messages: List of messages in OpenAI format
            tools: Optional list of tools

        Returns:
            OpenAI ChatCompletion response (full response including usage)

        Raises:
            Exception: API call failed
        """
        params = {
            "model": self.model,
            "messages": api_messages,
        }

        # Thinking-mode control.
        # ENABLED by default: the agent's summarization now preserves recent rounds
        # verbatim (incl. reasoning_content), satisfying DeepSeek's passback requirement.
        if self.enable_thinking:
            params["extra_body"] = {"thinking": {"type": "enabled"}}
        else:
            params["extra_body"] = {"thinking": {"type": "disabled"}}

        if tools:
            params["tools"] = self._convert_tools(tools)

        # Use OpenAI SDK's chat.completions.create
        # NOTE: Added timeout to prevent hanging indefinitely
        import asyncio
        try:
            response = await asyncio.wait_for(
                self.client.chat.completions.create(**params),
                timeout=180  # 3 minutes max for a single API call
            )
        except asyncio.TimeoutError:
            raise TimeoutError(f"DeepSeek API request timed out after 180 seconds (model={self.model})")
        # Return full response to access usage info
        return response

    def _convert_tools(self, tools: list[Any]) -> list[dict[str, Any]]:
        """Convert tools to OpenAI format.

        Args:
            tools: List of Tool objects or dicts

        Returns:
            List of tools in OpenAI dict format
        """
        result = []
        for tool in tools:
            if isinstance(tool, dict):
                # If already a dict, check if it's in OpenAI format
                if "type" in tool and tool["type"] == "function":
                    result.append(tool)
                else:
                    # Assume it's in Anthropic format, convert to OpenAI
                    result.append(
                        {
                            "type": "function",
                            "function": {
                                "name": tool["name"],
                                "description": tool["description"],
                                "parameters": tool["input_schema"],
                            },
                        }
                    )
            elif hasattr(tool, "to_openai_schema"):
                # Tool object with to_openai_schema method
                result.append(tool.to_openai_schema())
            else:
                raise TypeError(f"Unsupported tool type: {type(tool)}")
        return result

    def _convert_messages(self, messages: list[Message]) -> tuple[str | None, list[dict[str, Any]]]:
        """Convert internal messages to OpenAI format.

        Args:
            messages: List of internal Message objects

        Returns:
            Tuple of (system_message, api_messages)
            Note: OpenAI includes system message in the messages array
        """
        api_messages = []

        for msg in messages:
            if msg.role == "system":
                # OpenAI includes system message in messages array
                api_messages.append({"role": "system", "content": msg.content})
                continue

            # For user messages
            if msg.role == "user":
                api_messages.append({"role": "user", "content": msg.content})

            # For assistant messages
            elif msg.role == "assistant":
                assistant_msg = {"role": "assistant"}

                # Add content if present
                if msg.content:
                    assistant_msg["content"] = msg.content

                # Add tool calls if present
                if msg.tool_calls:
                    tool_calls_list = []
                    for tool_call in msg.tool_calls:
                        tool_calls_list.append(
                            {
                                "id": tool_call.id,
                                "type": "function",
                                "function": {
                                    "name": tool_call.function.name,
                                    "arguments": json.dumps(tool_call.function.arguments),
                                },
                            }
                        )
                    assistant_msg["tool_calls"] = tool_calls_list

                # IMPORTANT: Pass back reasoning_content for thinking-mode models.
                # DeepSeek (deepseek-v4-pro / deepseek-reasoner) requires the previous
                # turn's reasoning_content to be passed back in multi-turn conversations,
                # otherwise it returns 400:
                #   "The reasoning_content in the thinking mode must be passed back to the API."
                # NOTE: The correct field name is "reasoning_content" (NOT OpenAI o1's
                # "reasoning_details", which DeepSeek does not recognize).
                # When thinking mode is enabled, EVERY assistant message must carry a
                # reasoning_content field (even an empty string). Missing it on any
                # assistant message (summary messages, restored messages, intermittent
                # empty responses) triggers the 400 above. When disabled, never add it
                # so a stale field from a previous session does not leak through.
                if self.enable_thinking:
                    assistant_msg["reasoning_content"] = msg.thinking or ""

                # IMPORTANT: OpenAI/DeepSeek API requires assistant messages to have
                # either 'content' or 'tool_calls'. If both are missing (e.g., LLM
                # returned empty content with no tool calls), set content to empty string
                # to prevent 400 errors like "content or tool_calls must be set".
                if "content" not in assistant_msg and "tool_calls" not in assistant_msg:
                    assistant_msg["content"] = ""

                api_messages.append(assistant_msg)

            # For tool result messages
            elif msg.role == "tool":
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id,
                        "content": msg.content,
                    }
                )

        return None, api_messages

    def _prepare_request(
        self,
        messages: list[Message],
        tools: list[Any] | None = None,
    ) -> dict[str, Any]:
        """Prepare the request for OpenAI API.

        Args:
            messages: List of conversation messages
            tools: Optional list of available tools

        Returns:
            Dictionary containing request parameters
        """
        _, api_messages = self._convert_messages(messages)

        return {
            "api_messages": api_messages,
            "tools": tools,
        }

    def _parse_response(self, response: Any) -> LLMResponse:
        """Parse OpenAI response into LLMResponse.

        Args:
            response: OpenAI ChatCompletion response (full response object)

        Returns:
            LLMResponse object
        """
        # Get message from response
        message = response.choices[0].message

        # Extract text content
        text_content = message.content or ""

        # Extract thinking content.
        # DeepSeek (deepseek-v4-pro / deepseek-reasoner) returns reasoning in a
        # "reasoning_content" field (a plain string, exposed via model_extra).
        # OpenAI o1 models instead use "reasoning_details" (a list of blocks).
        # Support both field names for compatibility.
        thinking_content = ""
        rc = getattr(message, "reasoning_content", None)
        if rc:
            thinking_content = rc if isinstance(rc, str) else str(rc)
        else:
            details = getattr(message, "reasoning_details", None)
            if details:
                # reasoning_details is a list of reasoning blocks
                for detail in details:
                    if hasattr(detail, "text"):
                        thinking_content += detail.text

        # Extract tool calls
        tool_calls = []
        if message.tool_calls:
            for tool_call in message.tool_calls:
                # Parse arguments from JSON string
                # Note: Some LLM providers (e.g., DeepSeek) may return truncated
                # JSON strings due to response length limits or streaming issues.
                # This causes json.loads() to throw JSONDecodeError.
                arguments = {}
                try:
                    arguments = json.loads(tool_call.function.arguments)
                except json.JSONDecodeError as e:
                    # Log the error and use partial/incomplete arguments
                    logger.warning(
                        "Tool call '%s' has incomplete JSON arguments (%s). "
                        "Attempting to recover partial arguments...",
                        tool_call.function.name, str(e)
                    )
                    # Attempt to fix common truncation patterns:
                    # 1. Missing closing braces: {"key": "value" -> {"key": "value"}
                    # 2. Missing closing quote: {"key": "val -> {"key": "val"}
                    # 3. Truncated mid-string: {"path": "README -> {"path": "README"}
                    raw = tool_call.function.arguments
                    # Try adding closing quotes and braces progressively
                    fixed = raw
                    # Fix unclosed string at end
                    if fixed.count('"') % 2 == 1:
                        fixed += '"'
                    # Fix unclosed dict/object at end
                    open_braces = fixed.count('{') - fixed.count('}')
                    for _ in range(max(0, open_braces)):
                        fixed += '}'
                    # Also fix unclosed arrays at end
                    open_brackets = fixed.count('[') - fixed.count(']')
                    for _ in range(max(0, open_brackets)):
                        fixed += ']'
                    try:
                        arguments = json.loads(fixed)
                        logger.warning("Successfully recovered partial arguments via fixup.")
                    except json.JSONDecodeError:
                        logger.error(
                            "Failed to recover tool call arguments for '%s'. "
                            "Raw: %s...",
                            tool_call.function.name, raw[:200]
                        )
                        # If we can't fix the JSON, skip this tool call entirely
                        # instead of sending empty dict that causes DeepSeek 400 error
                        logger.warning(
                            "Skipping tool call '%s' due to unrecoverable truncated JSON.",
                            tool_call.function.name
                        )
                        continue  # Skip this malformed tool call

                tool_calls.append(
                    ToolCall(
                        id=tool_call.id,
                        type="function",
                        function=FunctionCall(
                            name=tool_call.function.name,
                            arguments=arguments,
                        ),
                    )
                )

        # Extract token usage from response
        usage = None
        if hasattr(response, "usage") and response.usage:
            usage = TokenUsage(
                prompt_tokens=response.usage.prompt_tokens or 0,
                completion_tokens=response.usage.completion_tokens or 0,
                total_tokens=response.usage.total_tokens or 0,
            )

        return LLMResponse(
            content=text_content,
            thinking=thinking_content if thinking_content else ("" if self.enable_thinking else None),
            tool_calls=tool_calls if tool_calls else None,
            finish_reason="stop",  # OpenAI doesn't provide finish_reason in the message
            usage=usage,
        )

    async def _make_api_request_and_parse(
        self,
        api_messages: list[dict[str, Any]],
        tools: list[Any] | None = None,
    ) -> LLMResponse:
        """Make API request AND parse response in one retriable unit.

        This ensures that if _parse_response fails (e.g., due to truncated JSON
        from the LLM), the entire call is retried, giving the LLM a chance to
        return a complete response on the next attempt.

        Args:
            api_messages: List of messages in OpenAI format
            tools: Optional list of tools

        Returns:
            LLMResponse containing the generated content
        """
        response = await self._make_api_request(api_messages, tools)
        return self._parse_response(response)

    async def generate(
        self,
        messages: list[Message],
        tools: list[Any] | None = None,
    ) -> LLMResponse:
        """Generate response from OpenAI LLM.

        Args:
            messages: List of conversation messages
            tools: Optional list of available tools

        Returns:
            LLMResponse containing the generated content
        """
        # Prepare request
        request_params = self._prepare_request(messages, tools)

        # Make API request with retry logic
        # NOTE: The retry wraps BOTH _make_api_request AND _parse_response.
        # This is important because if _parse_response fails (e.g., truncated
        # JSON from the LLM), we want to retry the entire request to give the
        # LLM a chance to return a complete response.
        if self.retry_config.enabled:
            # Apply retry logic
            retry_decorator = async_retry(config=self.retry_config, on_retry=self.retry_callback)
            api_call = retry_decorator(self._make_api_request_and_parse)
            response = await api_call(
                request_params["api_messages"],
                request_params["tools"],
            )
        else:
            # Don't use retry
            response = await self._make_api_request_and_parse(
                request_params["api_messages"],
                request_params["tools"],
            )

        return response
