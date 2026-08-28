"""
Mini-Agent Web Dashboard Server
独立后端：基于 FastAPI + WebSocket，提供精美聊天界面
"""
import sys
import os
import json
import asyncio
import io
from pathlib import Path

# 确保能找到 mini_agent 包
BASE_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BASE_DIR))

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from mini_agent import Agent, LLMClient, Message
from mini_agent.config import Config
from mini_agent.llm.ocr_client import init_ocr_client, get_ocr_client
from mini_agent.schema import LLMProvider
from mini_agent.tools.base import Tool
from mini_agent.tools.bash_tool import BashKillTool, BashOutputTool, BashTool
from mini_agent.tools.file_tools import EditTool, ReadTool, WriteTool
from mini_agent.tools.note_tool import SessionNoteTool
from mini_agent.tools.mcp_loader import load_mcp_tools_async
from mini_agent.tools.skill_tool import create_skill_tools
from mini_agent.tools.memory_loader import save_conversation_summary
# from mini_agent.tools.save_memory_tool import SaveConversationSummaryTool, UpdateMemoryEntityTool  # Robot 不使用

# ===== 配置 =====
config = Config.load()
WORKSPACE_DIR = BASE_DIR / config.agent.workspace_dir
DASHBOARD_DIR = Path(__file__).parent
CONVERSATIONS_DIR = DASHBOARD_DIR / "conversations"
CONVERSATIONS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Mini-Agent Dashboard")

# ===== 挂载静态文件 =====
app.mount("/static", StaticFiles(directory=str(DASHBOARD_DIR)), name="static")


# ===== 会话持久化管理 =====
def _sanitize_id(name: str) -> str:
    """清理ID，只保留安全字符"""
    import re
    return re.sub(r'[^a-zA-Z0-9_-]', '', name)[:64]

def save_conversation(conv_id: str, data: dict):
    """保存会话到 JSON 文件，自动标记来源为 robot"""
    safe_id = _sanitize_id(conv_id)
    if not safe_id:
        return
    # 标记来源（除非已存在标记）
    if "source" not in data:
        data["source"] = "robot"
    filepath = CONVERSATIONS_DIR / f"{safe_id}.json"
    filepath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def _extract_clean_messages(agent, final_answer: str = None) -> list:
    """从 agent.messages 提取干净的 user/assistant 交替消息列表
    
    这是保存会话的权威数据源。跳过 system、tool 和摘要消息，
    确保 user 和 assistant 严格交替。
    
    连续多个 assistant 消息只保留最后一条有实质内容的（结论），
    跳过中间的 "（工具调用）" 占位和碎片化输出。
    
    Args:
        agent: Agent 实例
        final_answer: 最终答案内容。如果提供，用它替代所有中间 assistant 消息，
                      确保保存的是用户实际看到的最终答案，而非中间思考碎片。
    """
    msgs = []
    pending_user = None
    pending_assistants = []  # 收集连续的 assistant 消息（(content, thinking) 元组）
    
    def _flush_assistants():
        """折叠连续的 assistant 消息，只保留最后一条有实质内容的"""
        nonlocal pending_assistants
        if pending_assistants:
            # 从后往前找第一条有实质内容的消息（跳过 "（工具调用）"）
            for content, thinking in reversed(pending_assistants):
                stripped = content.strip() if content else ""
                if stripped and stripped != "（工具调用）":
                    entry = {"role": "assistant", "content": stripped}
                    # 保留 reasoning_content（thinking），否则重连后 DeepSeek 思考模式
                    # 会因缺失 reasoning_content 而报 400
                    # Always save thinking field (even empty) for reasoning_content round-trip
                    entry["thinking"] = thinking
                    msgs.append(entry)
                    pending_assistants = []
                    return
            # 全是工具调用，不保存任何 assistant（user 消息也跳过，保持简洁）
            pending_assistants = []
    
    for m in agent.messages:
        content = m.content or ""
        # 统一为字符串：多模态 list content（图片 blocks）转为 JSON 字符串，
        # 否则下面的 content.startswith 会抛 "'list' object has no attribute 'startswith'"
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        
        # 跳过系统消息
        if m.role == "system":
            continue
        # 跳过工具消息（中间过程，不是对话内容）
        if m.role == "tool":
            continue
        # 跳过自动生成的摘要
        if content.startswith("[Assistant Execution Summary]"):
            continue
        
        if m.role == "user":
            # 遇到 user 消息前，先处理累积的 assistant 消息
            _flush_assistants()
            
            if pending_user is not None:
                msgs.append({"role": "user", "content": pending_user})
            pending_user = content
            
        elif m.role == "assistant":
            # 正常收集 assistant 消息（不再因 final_answer 跳过全部历史消息）
            if pending_user is not None:
                msgs.append({"role": "user", "content": pending_user})
                pending_user = None
            thinking = getattr(m, "thinking", None) or ""
            pending_assistants.append((content, thinking))
    
    # 处理末尾未配对的 user 消息
    if pending_user is not None:
        msgs.append({"role": "user", "content": pending_user})
    _flush_assistants()
    
    # 如果有最终答案，替换最后一条 assistant 消息（而非追加，避免重复）
    if final_answer and final_answer.strip():
        if msgs and msgs[-1]["role"] == "assistant":
            msgs[-1]["content"] = final_answer.strip()
        else:
            msgs.append({"role": "assistant", "content": final_answer.strip()})
    
    return msgs

def _restore_agent_messages(agent, conv_data: dict):
    """从会话数据恢复 agent.messages（保留 system 消息）

    Robot 每个 WebSocket 连接对应独立 Agent，重连后需从文件恢复对话历史。
    恢复时保留 system 消息，避免 Agent 丢失系统提示词导致后续行为异常。
    """
    # 保留 system 消息（Agent 初始化时 messages[0] 是 system prompt）
    system_msgs = [m for m in agent.messages if m.role == "system"]
    agent.messages = system_msgs.copy()

    for msg in conv_data.get("messages", []):
        role = msg.get("role", "")
        content = msg.get("content", "")
        if not isinstance(content, str):
            continue
        # 跳过自动摘要，不恢复（这些是中间执行过程摘要，不是对话内容）
        if content.startswith("[Assistant Execution Summary]"):
            continue
        if role == "user":
            agent.add_user_message(content)
        elif role == "assistant":
            # 恢复 reasoning_content（thinking），否则 DeepSeek 思考模式会在重连后
            # 因缺失 reasoning_content 而报 400
            # Preserve "" (empty string) consistently rather than collapsing to None,
            # so the reasoning_content round-trip stays intact for thinking-mode models.
            thinking = msg.get("thinking", "")
            agent.messages.append(Message(role="assistant", content=content, thinking=thinking))
    return agent.messages

def _merge_saved_messages(existing_msgs: list, new_msgs: list) -> list:
    """合并新旧消息，防止重连后 agent 历史丢失导致覆盖已有完整会话

    场景：WebSocket 频繁断开重连时，若 load_conv 恢复与用户发送消息发生竞态，
    新 agent 的 messages 可能只包含最新一轮。此时 new_msgs 是"全新追加"的尾部，
    而 existing_msgs 是旧完整历史，需要拼接而非覆盖。

    策略：
    - new_msgs 第一条 user 在 existing 中找不到 → 全新追加，直接拼接
    - 找到 → 从该位置起 new_msgs 更完整，返回 existing[:idx] + new_msgs
    """
    if not existing_msgs:
        return new_msgs
    if not new_msgs:
        return existing_msgs

    # 取 new_msgs 第一条 user 消息作为锚点
    first_user = None
    for m in new_msgs:
        if m.get("role") == "user":
            first_user = m.get("content", "")
            break
    if first_user is None:
        return existing_msgs

    # 在 existing 中定位该 user 消息
    idx = -1
    for i, m in enumerate(existing_msgs):
        if m.get("role") == "user" and m.get("content", "") == first_user:
            idx = i
            break

    if idx == -1:
        # new_msgs 是全新的（agent 丢失了历史），拼接旧历史 + 新消息
        return existing_msgs + new_msgs
    # new_msgs 从 idx 起更完整，保留 existing 前面的部分 + new_msgs
    return existing_msgs[:idx] + new_msgs

def load_conversation(conv_id: str) -> dict:
    """从 JSON 文件加载会话"""
    safe_id = _sanitize_id(conv_id)
    filepath = CONVERSATIONS_DIR / f"{safe_id}.json"
    if filepath.exists():
        return json.loads(filepath.read_text(encoding="utf-8"))
    return None

def list_conversations() -> list:
    """列出所有历史会话摘要"""
    convs = []
    for f in sorted(CONVERSATIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            convs.append({
                "id": f.stem,
                "title": data.get("title", "未命名会话"),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
                "message_count": data.get("message_count", 0),
            })
        except:
            continue
    return convs

def delete_conversation_file(conv_id: str):
    """删除会话文件"""
    safe_id = _sanitize_id(conv_id)
    filepath = CONVERSATIONS_DIR / f"{safe_id}.json"
    if filepath.exists():
        filepath.unlink()

def generate_conv_id() -> str:
    """生成唯一会话 ID"""
    import time, hashlib
    raw = f"conv_{time.time_ns()}"
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def _auto_save_conv(agent, conv_id: str, final_answer: str = None):
    """自动保存会话 — 多层降级策略确保任何情况下都能持久化
    
    从 run_agent_stream 闭包中提取为独立函数，使得 WebSocket 异常路径也能调用。
    
    降级层级：
    1. 优先用 final_answer（用户看到的最终答案）
    2. 如为空，回退到保留所有 assistant 消息（不传 final_answer）
    3. 如仍为空，至少保留 user 消息
    4. 完全为空则创建占位
    """
    if not conv_id:
        return
    try:
        final = final_answer.strip() if final_answer else None
        msgs = _extract_clean_messages(agent, final_answer=final)
        
        # 降级策略 1：如果提取为空（异常/中断路径），不传 final_answer 保留所有
        if not msgs:
            msgs = _extract_clean_messages(agent)
        
        # 降级策略 2：如果仍为空，至少保存所有 user 消息
        if not msgs:
            for m in agent.messages:
                if m.role == "user" and m.content and m.content.strip():
                    msgs.append({"role": "user", "content": m.content.strip()})
        
        # 降级策略 3：完全为空，创建占位
        if not msgs:
            msgs = [{"role": "user", "content": "(空会话)"}]
        
        existing = load_conversation(conv_id)
        # 【核心修复】合并已有消息，防止重连竞态导致 agent 历史丢失覆盖完整会话
        if existing and existing.get("messages"):
            msgs = _merge_saved_messages(existing["messages"], msgs)
        # 优先保留已有标题（可能已被重命名）
        if existing and existing.get("title") and existing["title"] != "未命名会话":
            title = existing["title"]
        else:
            title = msgs[0]["content"][:50] if msgs else "未命名会话"
        data = {
            "title": title,
            "messages": msgs,
            "message_count": len(msgs),
            "updated_at": "",
        }
        # 保留已有的 created_at（如果存在）
        if existing and existing.get("created_at"):
            data["created_at"] = existing["created_at"]
        
        save_conversation(conv_id, data)
        import sys as _sys
        _sys.stderr.write(f"[SAVE] 会话已自动保存: {conv_id} ({len(msgs)}条消息)\n")
        _sys.stderr.flush()
    except Exception as e:
        import sys as _sys
        _sys.stderr.write(f"[WARN] 自动保存失败: {e}\n")
        _sys.stderr.flush()


# ===== Agent 初始化 =====
async def init_agent_for_ws():
    """初始化 Agent 实例（WebSocket 用）"""
    tools = []

    # Bash 工具
    if config.tools.enable_bash:
        tools.append(BashTool())
        tools.append(BashOutputTool())
        tools.append(BashKillTool())

    # 文件工具
    if config.tools.enable_file_tools:
        tools.append(ReadTool())
        tools.append(WriteTool())
        tools.append(EditTool())

    # 笔记工具
    if config.tools.enable_note:
        tools.append(SessionNoteTool())

    # 记忆工具 — Robot 不注入，每个会话独立
    # SaveConversationSummaryTool 和 UpdateMemoryEntityTool 仅 CLI 端使用
    pass

    # 技能工具
    if config.tools.enable_skills:
        skill_result = create_skill_tools(config.tools.skills_dir)
        # create_skill_tools 返回 (tools_list, loader) 元组
        if isinstance(skill_result, tuple):
            skill_tools_list = skill_result[0]
        else:
            skill_tools_list = skill_result
        tools.extend(skill_tools_list)

    # MCP 工具
    if config.tools.enable_mcp:
        try:
            mcp_tools = await load_mcp_tools_async(config.tools.mcp_config_path)
            if mcp_tools:
                tools.extend(mcp_tools)
        except Exception as e:
            print(f"[WARN] MCP 加载失败: {e}")

    # 读取系统提示词
    system_prompt_path = BASE_DIR / "mini_agent" / "config" / "system_prompt.md"
    system_prompt = system_prompt_path.read_text(encoding="utf-8") if system_prompt_path.exists() else "You are Mini-Agent."

    # ===== Robot 不注入跨会话记忆 =====
    # Robot 每个会话独立运行，只聚焦当前会话场景
    # 跨会话记忆只供 CLI 端使用（CLI 端通过 cli.py 注入）
    # 但保留 _sync_robot_memory 写入功能，确保 CLI 端能看到 Robot 的对话摘要

    # 创建 LLM 客户端
    # 注意：config.llm.retry 是 Pydantic 配置模型 (mini_agent.config.RetryConfig)
    # 需要转换为 mini_agent.retry.RetryConfig（包含 retryable_exceptions 字段）
    from mini_agent.retry import RetryConfig as RetryConfigBase
    retry_cfg = RetryConfigBase(
        enabled=config.llm.retry.enabled,
        max_retries=config.llm.retry.max_retries,
        initial_delay=config.llm.retry.initial_delay,
        max_delay=config.llm.retry.max_delay,
        exponential_base=config.llm.retry.exponential_base,
        retryable_exceptions=(Exception,),
    )
    llm = LLMClient(
        api_key=config.llm.api_key,
        provider=LLMProvider(config.llm.provider),
        api_base=config.llm.api_base,
        model=config.llm.model,
        retry_config=retry_cfg,
        enable_thinking=config.llm.enable_thinking,
    )

    # 创建 Agent
    agent = Agent(
        llm_client=llm,
        system_prompt=system_prompt,
        tools=tools,
        max_steps=config.agent.max_steps,
        workspace_dir=str(WORKSPACE_DIR),
        token_limit=80000,
    )

    # 初始化 OCR 客户端（图片文字提取专用通道，与主 LLM 独立）
    if config.ocr.enabled and config.ocr.api_key:
        init_ocr_client(
            api_key=config.ocr.api_key,
            api_base=config.ocr.api_base,
            model=config.ocr.model,
            timeout=config.ocr.timeout,
            max_images_per_call=config.ocr.max_images_per_call,
        )

    return agent, tools


# ===== 会话管理器 =====
class SessionManager:
    """管理多个 WebSocket 会话的 Agent 实例"""
    
    def __init__(self):
        self._sessions = {}  # session_id -> (agent, tools)
        self._lock = asyncio.Lock()
    
    async def get_or_create(self, session_id: str):
        async with self._lock:
            if session_id not in self._sessions:
                agent, tools = await init_agent_for_ws()
                self._sessions[session_id] = (agent, tools)
            return self._sessions[session_id]
    
    async def cleanup(self, session_id: str):
        async with self._lock:
            if session_id in self._sessions:
                del self._sessions[session_id]

sessions = SessionManager()


# ===== WebSocket 流式对话 =====
@app.websocket("/ws/chat")
async def websocket_chat(ws: WebSocket):
    await ws.accept()

    # 生成会话 ID
    session_id = id(ws)
    current_conv_id = None  # 前端传来的会话ID
    current_conv_title = ""  # 当前会话标题
    conv_messages_for_save = []  # 累积消息用于保存
    conv_title_for_save = ""  # 保存的标题

    # 取消事件（用于中断 agent 执行）
    cancel_event = asyncio.Event()

    # 后台心跳任务：每 25 秒发送一次 ping，防止代理/浏览器关闭空闲连接
    async def keepalive():
        while True:
            try:
                await asyncio.sleep(25)
                await ws.send_text(json.dumps({"type": "ping"}))
            except Exception:
                # 连接已断开（如系统屏保触发休眠、网络断开）：设置取消事件，
                # 让正在执行的 agent 在下一个检查点尽快停止，避免无人接收时继续空转浪费额度。
                cancel_event.set()
                break

    keepalive_task = asyncio.create_task(keepalive())

    # 【P0-1 修复】消息队列 + 独立接收任务
    # 原实现 `while True: await ws.receive_text()` 在 message 分支调用 run_agent_stream 时会阻塞，
    # 导致 stop 信号无法被及时读取，只能等 agent 自然结束。改为独立接收任务后，
    # stop 信号与客户端断开能即时设置 cancel_event，让执行中的 agent 在下个检查点停止。
    msg_queue = asyncio.Queue()

    async def receiver():
        while True:
            try:
                data = await ws.receive_text()
            except WebSocketDisconnect:
                # 客户端断开（如系统屏保触发浏览器休眠）：立即设置取消事件，
                # 让仍在执行的 agent 尽快在检查点停止，避免无人接收时继续空转浪费额度。
                cancel_event.set()
                await msg_queue.put(None)  # 断开信号
                return
            except Exception:
                cancel_event.set()
                await msg_queue.put(None)
                return
            try:
                msg_data = json.loads(data)
            except Exception:
                continue
            # stop 信号即时生效，不等主循环调度（主循环可能正阻塞在 run_agent_stream）
            if msg_data.get("type") == "stop":
                cancel_event.set()
            await msg_queue.put(msg_data)

    receiver_task = asyncio.create_task(receiver())

    try:
        # 发送连接成功消息
        await ws.send_text(json.dumps({
            "type": "connected",
            "content": "WebSocket 已连接"
        }))

        # 初始化 Agent
        agent, tools = await sessions.get_or_create(session_id)
        tool_names = [t.name for t in tools]

        await ws.send_text(json.dumps({
            "type": "status",
            "content": "✅ Agent 已就绪",
            "tools": tool_names,
            "tool_count": len(tools)
        }))

        # 发送会话列表
        await ws.send_text(json.dumps({
            "type": "conv_list",
            "conversations": list_conversations()
        }))

        while True:
            item = await msg_queue.get()
            if item is None:
                # 客户端断开信号（receiver 捕获 WebSocketDisconnect 后放入 None）
                print(f"[WS] 客户端 {session_id} 断开连接")
                # 断开时自动保存（原来依赖 except WebSocketDisconnect，现已失效）
                if current_conv_id:
                    _auto_save_conv(agent, current_conv_id)
                break
            msg_data = item
            msg_type = msg_data.get("type", "")

            if msg_type == "stop":
                """中断当前 Agent 执行（cancel_event 已在 receiver 中即时设置）"""
                cancel_event.set()
                await ws.send_text(json.dumps({
                    "type": "status",
                    "content": "⏹️ 正在中断..."
                }))
                await ws.send_text(json.dumps({
                    "type": "done"
                }))
                continue

            elif msg_type == "message":
                user_text = msg_data.get("content", "").strip()
                attachments = msg_data.get("attachments", [])  # 文件附件列表

                # 【核心修复】收到新消息时重置中断事件
                # 解决：上次停止后 cancel_event 仍为 set 状态，导致后续消息无法执行的问题
                cancel_event.clear()

                # 【任务续接检测】用户说"继续"时，注入结构化的续接上下文
                continuation_keywords = ["继续", "接着", "续接", "resume", "continue", "接着做", "接着干", "往下做"]
                is_continuation = any(kw in user_text for kw in continuation_keywords)
                if is_continuation:
                    agent_msg_count = len(agent.messages)
                    has_prior_work = agent_msg_count > 2  # 系统消息 + 至少一轮对话
                    if has_prior_work:
                        continuation_context = _build_continuation_context(agent)
                        user_text = continuation_context + "\n\n" + user_text

                # 处理附件：图片通过 OCR 提取文字后注入，文件以文本引用附加
                multimodal_message = None  # 默认纯文本模式
                if attachments:
                    image_attachments = []
                    file_attachments = []
                    for att in attachments:
                        url = att.get("url", "")
                        fname = att.get("filename", "")
                        is_img = att.get("is_image", False)
                        if is_img:
                            image_attachments.append({"url": url, "filename": fname})
                        else:
                            file_attachments.append({"url": url, "filename": fname})

                    # 【OCR 预处理】图片文字提取专用通道
                    # 使用独立于主 LLM 的视觉模型提取图片文字，避免多模态 + 推理混杂导致质量下降
                    if image_attachments:
                        ocr_client = get_ocr_client()
                        ocr_text_parts = []
                        ocr_failed = False

                        if ocr_client is not None:
                            # 收集图片文件路径
                            img_paths = []
                            for img in image_attachments:
                                img_local_name = img["url"].lstrip("/uploads/")
                                img_path = UPLOAD_DIR / img_local_name
                                if img_path.exists():
                                    img_paths.append(img_path)
                                else:
                                    ocr_text_parts.append(f"[图片未找到] {img['filename']}")

                            if img_paths:
                                try:
                                    ocr_result = await ocr_client.extract_text(img_paths)
                                    ocr_text_parts.append(ocr_result)
                                    print(f"[OCR] 成功: {len(img_paths)} 张图片 → {len(ocr_result)} 字符")
                                except Exception as e:
                                    print(f"[OCR] 失败: {e}，降级为纯文本提示")
                                    ocr_failed = True
                        else:
                            # OCR 客户端未初始化（配置关闭或密钥缺失），降级为纯文本提示
                            ocr_failed = True

                        if ocr_failed:
                            # 【修复】主 LLM 为纯文本模型（DeepSeek 等），不支持 image_url 内容类型。
                            # 原「回退到多模态模式」会构造 image_url 消息发给主 LLM，导致 400 错误：
                            #   "unknown variant image_url, expected text"
                            # 因此 OCR 失败时降级为纯文本提示，绝不向主 LLM 发送图片内容。
                            _missing = [img["filename"] for img in image_attachments
                                        if not (UPLOAD_DIR / img["url"].lstrip("/uploads/")).exists()]
                            _missing_note = f"（未找到图片：{', '.join(_missing)}）" if _missing else ""
                            ocr_fallback_note = (
                                "【图片文字提取失败】当前 OCR 通道未能识别上传图片中的文字，"
                                "且主模型为纯文本模型，无法直接读取图片。"
                                f"请直接以文字描述图片内容后重试。{_missing_note}"
                            )
                            if user_text:
                                user_text = f"{user_text}\n\n{ocr_fallback_note}"
                            else:
                                user_text = ocr_fallback_note
                            multimodal_message = None  # 纯文本模式，绝不发送 image_url
                        else:
                            # OCR 成功：将提取的文字注入到用户消息
                            ocr_text = "\n\n---\n\n".join(ocr_text_parts)
                            ocr_prefix = (
                                "【以下内容由 OCR 从上传图片中自动提取，请基于此文字内容回答问题。"
                                "提取可能存在个别错误，如有歧义请指出。】\n\n"
                            )
                            if user_text:
                                user_text = f"{user_text}\n\n{ocr_prefix}{ocr_text}"
                            else:
                                user_text = f"{ocr_prefix}{ocr_text}"
                            multimodal_message = None  # 纯文本模式，不需要多模态
                    else:
                        multimodal_message = None

                    # 文件附件：附加文本引用
                    if file_attachments:
                        file_lines = ["\n\n--- 上传文件 ---"]
                        for f in file_attachments:
                            file_lines.append(f"[文件] {f['filename']} → {f['url']}")
                        file_text = "\n".join(file_lines)
                        if multimodal_message is not None:
                            # 多模态模式：追加文本到已有的 content blocks
                            multimodal_message.content.append({"type": "text", "text": file_text})
                        else:
                            user_text += file_text

                if not user_text and not attachments:
                    continue

                # 记录会话 ID
                conv_id = msg_data.get("conv_id", "")
                if conv_id and conv_id != current_conv_id:
                    current_conv_id = conv_id

                # 【核心修复】重连竞态保护：若 agent 尚未加载当前会话历史
                # （重连后前端 load_conv 与用户发消息竞争，可能 message 先到），
                # 此处先自动从文件恢复历史，避免后续保存时用只有一轮的消息覆盖完整会话。
                if current_conv_id:
                    user_msg_count = sum(1 for m in agent.messages if m.role == "user")
                    if user_msg_count == 0:
                        _conv_data = load_conversation(current_conv_id)
                        if _conv_data and _conv_data.get("messages"):
                            _restore_agent_messages(agent, _conv_data)

                # 确认收到用户消息
                await ws.send_text(json.dumps({
                    "type": "status",
                    "content": "🤔 正在处理..."
                }))

                # 运行 Agent（流式推送），传入中断事件
                try:
                    await run_agent_stream(agent, ws, user_text, current_conv_id, cancel_event, user_message=multimodal_message)
                except Exception as e:
                    # 兜底捕获：防止 run_agent_stream 中未捕获的异常导致整个 WebSocket 连接崩溃
                    error_msg = f"Agent 执行异常: {type(e).__name__}: {str(e)}"
                    print(f"[ERROR] run_agent_stream 未捕获异常: {error_msg}")
                    import traceback
                    traceback.print_exc()
                    try:
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "content": error_msg
                        }))
                        await ws.send_text(json.dumps({
                            "type": "done"
                        }))
                    except Exception:
                        pass

            elif msg_type == "load_conv":
                """加载历史会话"""
                conv_id = msg_data.get("conv_id", "")
                conv_data = load_conversation(conv_id)
                if conv_data:
                    # 【修复】恢复消息到 agent（保留 system 消息，过滤掉摘要）
                    _restore_agent_messages(agent, conv_data)
                    clean_msgs = []
                    for msg in conv_data.get("messages", []):
                        role = msg.get("role", "")
                        content = msg.get("content", "")
                        if not isinstance(content, str):
                            content = json.dumps(content, ensure_ascii=False)
                        if content and content.startswith("[Assistant Execution Summary]"):
                            continue  # 跳过自动摘要，不恢复
                        if role in ("user", "assistant"):
                            clean_msgs.append({"role": role, "content": content})
                    current_conv_id = conv_id
                    current_conv_title = conv_data.get("title", "")
                    conv_title_for_save = current_conv_title
                    conv_messages_for_save = clean_msgs
                    await ws.send_text(json.dumps({
                        "type": "conv_loaded",
                        "conv_id": conv_id,
                        "messages": conv_data.get("messages", []),
                        "title": conv_data.get("title", "未命名会话")
                    }))
                else:
                    await ws.send_text(json.dumps({
                        "type": "error",
                        "content": f"会话 {conv_id} 不存在"
                    }))

            elif msg_type == "save_conv":
                """手动保存当前会话"""
                conv_id = msg_data.get("conv_id", "")
                if conv_id and conv_id == current_conv_id:
                    # 【修复】优先使用 agent.messages（权威数据源），确保 user/assistant 严格交替
                    # 前端 DOM 提取的数据不可靠（可能丢失消息、顺序错乱），仅作为降级方案
                    if agent.messages and len(agent.messages) > 1:
                        msgs = _extract_clean_messages(agent)
                    else:
                        # 降级方案：agent 无消息时（如页面刷新后），使用前端传来的消息
                        msgs = msg_data.get("messages") or []
                    
                    # 标题优先级：
                    # 1. 前端传来的 title（最直接）
                    # 2. 当前后端变量 current_conv_title
                    # 3. 文件中已有的标题（可能是之前重命名的）
                    # 4. 第一条消息截取
                    front_title = msg_data.get("title", "") or ""
                    if front_title:
                        title = front_title
                        current_conv_title = front_title
                    elif current_conv_title:
                        title = current_conv_title
                    else:
                        # 尝试从文件读取已有标题
                        existing = load_conversation(conv_id)
                        if existing and existing.get("title"):
                            title = existing["title"]
                            current_conv_title = title
                        else:
                            title = msgs[0]["content"][:50] if msgs else "未命名会话"
                            current_conv_title = title
                    
                    # 【核心修复】合并已有消息，防止 agent 历史丢失（重连竞态）覆盖完整会话
                    existing = load_conversation(conv_id)
                    if existing and existing.get("messages"):
                        msgs = _merge_saved_messages(existing["messages"], msgs)

                    # 确保 msgs 中不含中间过程内容
                    save_conversation(conv_id, {
                        "title": title,
                        "messages": msgs,
                        "message_count": len(msgs),
                        "created_at": msg_data.get("created_at", ""),
                        "updated_at": msg_data.get("updated_at", ""),
                    })
                    conv_messages_for_save = msgs
                    conv_title_for_save = title
                    # 非静默保存时才刷新会话列表（切换会话时 silent=true，避免列表跳动）
                    if not msg_data.get("silent"):
                        await ws.send_text(json.dumps({
                            "type": "conv_list",
                            "conversations": list_conversations()
                        }))

            elif msg_type == "delete_conv":
                """删除会话"""
                conv_id = msg_data.get("conv_id", "")
                delete_conversation_file(conv_id)
                # 【修复】如果删除的是当前会话，清除服务端状态
                # 否则 _auto_save_conv 会在断开/异常时用旧 ID 重建文件
                if conv_id == current_conv_id:
                    current_conv_id = ""
                    current_conv_title = ""
                    conv_messages_for_save = []
                    conv_title_for_save = ""
                await ws.send_text(json.dumps({
                    "type": "conv_list",
                    "conversations": list_conversations()
                }))

            elif msg_type == "rename_conv":
                """重命名会话"""
                conv_id = msg_data.get("conv_id", "")
                new_title = msg_data.get("title", "")
                if conv_id == current_conv_id:
                    current_conv_title = new_title
                    conv_title_for_save = new_title
                conv_data = load_conversation(conv_id)
                if conv_data:
                    conv_data["title"] = new_title
                    save_conversation(conv_id, conv_data)
                    await ws.send_text(json.dumps({
                        "type": "conv_renamed",
                        "conv_id": conv_id,
                        "title": new_title
                    }))
                    await ws.send_text(json.dumps({
                        "type": "conv_list",
                        "conversations": list_conversations()
                    }))

            elif msg_type == "new_conv":
                """新建会话"""
                conv_id = msg_data.get("conv_id", generate_conv_id())
                # 清空 agent 消息和标记
                agent.messages = []
                agent._final_answer_msg_index = None
                current_conv_id = conv_id
                current_conv_title = ""
                conv_messages_for_save = []
                conv_title_for_save = ""
                await ws.send_text(json.dumps({
                    "type": "conv_created",
                    "conv_id": conv_id
                }))

            elif msg_type == "clear":
                # 清空对话历史
                agent.messages = [agent.messages[0]] if agent.messages else []
                agent._final_answer_msg_index = None
                # 同时清空会话保存文件
                if current_conv_id:
                    conv_messages_for_save = []
                    save_conversation(current_conv_id, {
                        "title": current_conv_title or "未命名会话",
                        "messages": [],
                        "message_count": 0,
                        "updated_at": "",
                    })
                    await ws.send_text(json.dumps({
                        "type": "conv_list",
                        "conversations": list_conversations()
                    }))
                await ws.send_text(json.dumps({
                    "type": "cleared",
                    "content": "✅ 对话历史已清空"
                }))

            elif msg_type == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))

            elif msg_type == "export_conv":
                """导出会话"""
                conv_id = msg_data.get("conv_id", "")
                conv_data = load_conversation(conv_id)
                if conv_data:
                    await ws.send_text(json.dumps({
                        "type": "conv_exported",
                        "conv_id": conv_id,
                        "data": conv_data
                    }))

    except WebSocketDisconnect:
        print(f"[WS] 客户端 {session_id} 断开连接")
        # 断开时自动保存：使用统一的持久化函数
        if current_conv_id:
            _auto_save_conv(agent, current_conv_id)
    except Exception as e:
        # 未预期的异常也要保存
        if current_conv_id:
            _auto_save_conv(agent, current_conv_id)
        try:
            await ws.send_text(json.dumps({
                "type": "error",
                "content": f"❌ 发生错误: {str(e)}"
            }))
        except:
            pass
    finally:
        keepalive_task.cancel()
        try:
            await keepalive_task
        except asyncio.CancelledError:
            pass
        receiver_task.cancel()
        try:
            await receiver_task
        except (asyncio.CancelledError, Exception):
            pass
        await sessions.cleanup(session_id)


def _sync_robot_memory(agent, user_text: str, step_count: int, final_answer: str = ""):
    """同步 Robot 端对话摘要到 memory_data/conversation_history.json

    Args:
        agent: Agent 实例（包含消息历史）
        user_text: 本轮用户消息文本
        step_count: 执行步数
        final_answer: AI 最终回复内容（用于提取实际完成的工作）
    """
    import re as _re
    msg_count = len(agent.messages)
    if msg_count < 2:
        return

    # 提取用户话题
    user_topics = []
    for m in agent.messages[1:]:
        if m.role == "user" and m.content:
            content = m.content.strip()
            if len(content) > 10:
                first_line = content.split("\n")[0]
                if len(first_line) > 80:
                    first_line = first_line[:77] + "..."
                user_topics.append(first_line)
                if len(user_topics) >= 3:
                    break

    key_points = [f"用户讨论了: {user_topics[0] if user_topics else user_text[:60]}"]
    key_points.append(f"共{msg_count}条消息，{step_count}步执行")

    # 【核心】从 final_answer 中提取实际完成的工作内容
    accomplishments = []
    if final_answer and final_answer.strip():
        fa = final_answer.strip()
        # 匹配 "修复了/完成了/实现了/解决了/已..." "创建了/添加了/更新了/修改了/重构了..." 等关键完成句
        patterns = [
            r'(?:修复了?|完成了?|实现了?|解决了?|已(?:修复|完成|实现|解决))[^。\n]{10,120}',
            r'(?:创建了?|添加了?|更新了?|修改了?|重构了?|删除了?|优化了?)[^。\n]{10,120}',
        ]
        for pat in patterns:
            for m in _re.findall(pat, fa):
                if m not in accomplishments:
                    accomplishments.append(m)
                if len(accomplishments) >= 5:
                    break
            if len(accomplishments) >= 5:
                break

    if accomplishments:
        for i, acc in enumerate(accomplishments[:5]):
            key_points.append(f"完成事项{i+1}: {acc}")
    elif final_answer and final_answer.strip():
        # 无结构化匹配时，取 final_answer 前 200 字作为摘要
        summary = final_answer.strip()[:200].replace('\n', ' ').strip()
        if len(final_answer.strip()) > 200:
            summary += "..."
        key_points.append(f"结果摘要: {summary}")

    key_points.append("来源: Robot Web Dashboard")

    summary_text = user_topics[0][:80] if user_topics else user_text[:80]

    save_conversation_summary(
        str(BASE_DIR),
        {
            "summary": f"[Robot] {summary_text}",
            "key_points": key_points,
        }
    )
    acc_count = len(accomplishments)
    print(f"[MEMORY] Robot对话摘要已同步到 memory_data (含{acc_count}项完成事项)")


def _build_continuation_context(agent) -> str:
    """从 agent.messages 构建结构化的任务续接上下文

    核心目的：让 AI 在"继续"时不必从大量历史消息中自行推断已完成哪些步骤，
    而是直接获得一份清晰的已完成工作清单和中断点。

    Returns:
        结构化的续接提示文本
    """
    lines = ["[任务续接指令 — 结构化检查点]\n"]
    lines.append("⚠️ 你之前的任务执行被中断了。以下是**精确的已完成工作清单**，请逐条确认后从断点继续。\n")

    # === 1. 提取原始任务 ===
    original_task = ""
    for m in agent.messages:
        if m.role == "user" and m.content:
            content = m.content if isinstance(m.content, str) else ""
            # 跳过系统注入的续接指令
            if content and not content.startswith("[任务续接指令"):
                original_task = content[:600]
                break

    if original_task:
        lines.append("## 原始任务")
        lines.append(f"{original_task}\n")

    # === 2. 提取已完成的步骤（工具调用 → 工具结果） ===
    lines.append("## 已完成步骤清单")
    step_num = 0
    tool_results = {}  # tool_call_id -> result_content

    # 先收集所有 tool 结果
    for m in agent.messages:
        if m.role == "tool" and m.tool_call_id:
            content = m.content if isinstance(m.content, str) else str(m.content)
            tool_results[m.tool_call_id] = content[:500]  # 保留前500字符

    # 再遍历 assistant 消息中的 tool_calls
    for m in agent.messages:
        if m.role == "assistant" and m.tool_calls:
            for tc in m.tool_calls:
                step_num += 1
                fname = tc.function.name
                try:
                    args = json.dumps(tc.function.arguments, ensure_ascii=False)
                    if len(args) > 200:
                        args = args[:200] + "..."
                except Exception:
                    args = str(tc.function.arguments)[:200]

                # 找到对应的工具结果
                result = tool_results.get(tc.id, "(结果未找到)")
                result_preview = result[:200].replace("\n", " ") if len(result) > 200 else result.replace("\n", " ")

                lines.append(f"  {step_num}. **{fname}**")
                lines.append(f"     参数: {args}")
                lines.append(f"     结果: {result_preview}")

    if step_num == 0:
        lines.append("  (无已执行的工具调用)\n")
    else:
        lines.append(f"\n  共 {step_num} 个步骤已完成\n")

    # === 3. 提取中断点（最后一条有实质内容的 assistant 消息） ===
    last_assistant_content = ""
    for m in reversed(agent.messages):
        if m.role == "assistant":
            content = m.content if isinstance(m.content, str) else ""
            if content and not content.startswith("[Assistant Execution Summary]") and content != "（工具调用）":
                last_assistant_content = content[:800]
                break

    if last_assistant_content:
        lines.append("## 中断时的状态（最后一条 AI 回复）")
        lines.append(f"{last_assistant_content}\n")

    # === 4. 明确的行为指令 ===
    lines.append("## 续接行为要求")
    lines.append("1. **先逐条确认**：阅读上述「已完成步骤清单」，确认哪些步骤确实已完成")
    lines.append("2. **识别断点**：根据「中断时的状态」，判断任务卡在哪一步")
    lines.append("3. **从断点继续**：从下一个未完成的步骤开始执行")
    lines.append("4. **严禁重复**：已完成的步骤不要重新执行（如读取文件、创建文件等）")
    lines.append("5. **聚焦未完成**：只关注尚未完成的部分，不要重新分析整个任务")

    return "\n".join(lines)


async def run_agent_stream(agent, ws, user_text, conv_id=None, cancel_event: asyncio.Event = None, user_message: Message = None):
    """流式运行 Agent，实时推送思考和工具调用

    Args:
        agent: Agent 实例
        ws: WebSocket 连接
        user_text: 用户输入文本（用于日志/摘要）
        conv_id: 会话 ID
        cancel_event: 可选的中断事件，设置后中断执行
        user_message: 可选，预构建的 Message（用于多模态图片消息）
    """
    # 添加用户消息
    if user_message is not None:
        agent.messages.append(user_message)
    else:
        agent.add_user_message(user_text)

    step = 0
    max_steps = agent.max_steps
    final_answer_content = ""  # 仅保存最终回复（不累加中间步骤的思考碎片）
    final_answer_index = None  # 记录最终答案在 agent.messages 中的索引

    # LLM 调用超时时间（从配置文件读取）
    LLM_TIMEOUT = config.agent.llm_timeout

    while step < max_steps:
        step += 1

        # 检查是否收到中断信号
        if cancel_event and cancel_event.is_set():
            # 清理不完整的消息
            agent._cleanup_incomplete_messages()
            try:
                await ws.send_text(json.dumps({
                    "type": "status",
                    "content": "⏹️ 已中断"
                }))
                await ws.send_text(json.dumps({
                    "type": "done"
                }))
            except Exception:
                pass
            _auto_save_conv(agent, conv_id)
            return

        # 检查并摘要消息历史，防止上下文超长
        try:
            # 内部包含 LLM 调用，必须加超时防止 API 挂起导致整个 agent 卡死
            await asyncio.wait_for(
                agent._summarize_messages(),
                timeout=LLM_TIMEOUT
            )
        except asyncio.TimeoutError:
            print(f"[WARN] 消息摘要超时（>{LLM_TIMEOUT}s），跳过摘要继续执行")
        except Exception as e:
            print(f"[WARN] 消息摘要失败: {e}")

        # 调用 LLM（带超时保护）
        tool_list = list(agent.tools.values())

        try:
            # 使用 asyncio.wait_for 给 LLM 调用加上超时
            response = await asyncio.wait_for(
                agent.llm.generate(
                    messages=agent.messages,
                    tools=tool_list
                ),
                timeout=LLM_TIMEOUT
            )
        except asyncio.TimeoutError:
            error_msg = f"LLM 调用超时（超过 {LLM_TIMEOUT} 秒无响应），任务已终止"
            print(f"[ERROR] {error_msg}")
            # 清理不完整的 assistant 消息
            agent._cleanup_incomplete_messages()
            try:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "content": error_msg
                }))
                await ws.send_text(json.dumps({
                    "type": "done"
                }))
            except Exception:
                pass
            _auto_save_conv(agent, conv_id)
            return
        except Exception as e:
            error_msg = f"LLM 调用失败: {str(e)}"
            print(f"[ERROR] {error_msg}")
            try:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "content": error_msg
                }))
                await ws.send_text(json.dumps({
                    "type": "done"
                }))
            except Exception:
                pass
            _auto_save_conv(agent, conv_id)
            return

        # 累计 token
        if response.usage:
            agent.api_total_tokens = response.usage.total_tokens

        # 添加 assistant 消息
        assistant_msg = Message(
            role="assistant",
            content=response.content,
            thinking=response.thinking,
            tool_calls=response.tool_calls,
        )
        agent.messages.append(assistant_msg)

        # 只保留最终回复内容（不累加中间步骤的思考碎片）
        # 中间步骤的 response.content 是模型在调用工具前的"自言自语"，
        # 不应混入最终答案。只有最后一轮（无 tool_calls）的 content 才是用户看到的答案。
        if response.content:
            final_answer_content = response.content

        # 检查是否完成（没有 tool_calls）→ 本轮即是最终回复
        if not response.tool_calls:
            print(f"[DEBUG] 完成! step={step}, content存在={bool(response.content)}, final_answer长度={len(final_answer_content)}")
            agent._final_answer_msg_index = len(agent.messages) - 1  # 记录最终答案位置
            # 先推送思考过程（如果有）
            if response.thinking:
                try:
                    await ws.send_text(json.dumps({
                        "type": "thinking",
                        "content": response.thinking
                    }))
                except Exception:
                    pass
            # 再推送最终回复（文本流式追加，实时更新）
            final_content = final_answer_content or response.content or "(无文本回复)"
            print(f"[DEBUG] final_answer content length={len(final_content)}, preview={final_content[:100]}")
            try:
                await ws.send_text(json.dumps({
                    "type": "final_answer",
                    "content": final_content
                }))
            except Exception:
                pass
            await asyncio.sleep(0.05)  # 确保最终答案渲染完成
            # 最后通知完成
            try:
                await ws.send_text(json.dumps({
                    "type": "done"
                }))
            except Exception:
                pass
            # 推送会话列表更新（完成一轮后刷新）
            try:
                await ws.send_text(json.dumps({
                    "type": "conv_list",
                    "conversations": list_conversations()
                }))
            except:
                pass

            # 同步本轮对话摘要到 memory_data/conversation_history.json
            # 这样 CLI 端重启时也能看到 Robot 端的对话历史
            try:
                _sync_robot_memory(agent, user_text, step, final_answer_content)
            except Exception as e:
                print(f"[WARN] 同步记忆失败: {e}")

            # 【核心】后端自动保存会话 — 每次回复完成立即持久化
            _auto_save_conv(agent, conv_id, final_answer_content)

            return

        # ---- 有 tool_calls：本轮是中间步骤 ----

        # 推送思考过程（如果有）
        if response.thinking:
            try:
                await ws.send_text(json.dumps({
                    "type": "thinking",
                    "content": response.thinking,
                    "step": step
                }))
            except Exception:
                pass
            await asyncio.sleep(0.03)  # 给浏览器渲染时间

        # 推送本轮中间文本（轻量显示，不作为最终答案）
        if response.content:
            try:
                await ws.send_text(json.dumps({
                    "type": "interim_text",
                    "content": response.content,
                    "step": step
                }))
            except Exception:
                pass
            await asyncio.sleep(0.03)

        # 推送本轮使用的工具列表（可折叠显示）
        tool_names = [tc.function.name for tc in response.tool_calls]
        try:
            await ws.send_text(json.dumps({
                "type": "tool_calls_batch",
                "tools": tool_names,
                "step": step
            }))
        except Exception:
            pass
        await asyncio.sleep(0.03)  # 让浏览器有时间渲染步骤面板

        # 逐个执行 tool calls，推送结果
        for tool_call in response.tool_calls:
            # 每个工具执行前检查中断
            if cancel_event and cancel_event.is_set():
                agent._cleanup_incomplete_messages()
                try:
                    await ws.send_text(json.dumps({
                        "type": "status",
                        "content": "⏹️ 已中断"
                    }))
                    await ws.send_text(json.dumps({
                        "type": "done"
                    }))
                except Exception:
                    pass
                _auto_save_conv(agent, conv_id)
                return

            func_name = tool_call.function.name
            arguments = tool_call.function.arguments

            # 推送单个工具开始（含参数，让用户看到具体在做什么）
            try:
                args_str = json.dumps(arguments, ensure_ascii=False)
                if len(args_str) > 200:
                    args_str = args_str[:200] + "..."
            except Exception:
                args_str = ""
            try:
                await ws.send_text(json.dumps({
                    "type": "tool_start",
                    "tool": func_name,
                    "args": args_str,
                    "step": step
                }))
            except Exception:
                pass
            await asyncio.sleep(0.02)  # 让用户看到"开始执行"的状态

            # 执行 — 带超时保护，防止工具执行无限挂起
            if func_name not in agent.tools:
                result_content = f"❌ 未知工具: {func_name}"
                result_success = False
            else:
                try:
                    tool = agent.tools[func_name]
                    # 工具执行超时（bash 工具自身有 120s 超时，此处作为兜底保护）
                    TOOL_TIMEOUT = 180  # 3 分钟硬超时，防止任何工具无限挂起
                    result = await asyncio.wait_for(
                        tool.execute(**arguments),
                        timeout=TOOL_TIMEOUT
                    )
                    result_content = result.content if result.success else result.error
                    result_success = result.success
                except asyncio.TimeoutError:
                    result_content = f"⏱️ 工具执行超时（>{TOOL_TIMEOUT}s）: {func_name}"
                    result_success = False
                except Exception as e:
                    result_content = f"{type(e).__name__}: {str(e)}"
                    result_success = False

            # 推送工具完成状态（含结果摘要，让用户看到执行结果）
            try:
                result_preview = str(result_content)
                if len(result_preview) > 300:
                    result_preview = result_preview[:300] + "..."
            except Exception:
                result_preview = ""
            try:
                await ws.send_text(json.dumps({
                    "type": "tool_end",
                    "tool": func_name,
                    "success": result_success,
                    "result": result_preview,
                    "step": step
                }))
            except Exception:
                pass
            await asyncio.sleep(0.02)  # 让用户看到结果状态

            # 添加 tool 消息到 agent
            tool_msg = Message(
                role="tool",
                content=result_content,
                tool_call_id=tool_call.id,
                name=func_name,
            )
            agent.messages.append(tool_msg)

        # 推送步骤结束
        try:
            await ws.send_text(json.dumps({
                "type": "step_end",
                "step": step
            }))
        except Exception:
            pass
        await asyncio.sleep(0.03)

    # 超过最大步骤
    if agent.messages:
        agent._final_answer_msg_index = len(agent.messages) - 1
    final_answer_content += "\n\n⚠️ 已达到最大步骤限制，任务可能未完成。"
    try:
        await ws.send_text(json.dumps({
            "type": "final_answer",
            "content": final_answer_content
        }))
        await ws.send_text(json.dumps({
            "type": "done"
        }))
    except Exception:
        pass
    _auto_save_conv(agent, conv_id, final_answer_content)

    # 超过最大步骤时也同步记忆
    try:
        _sync_robot_memory(agent, user_text, max_steps, final_answer_content)
    except Exception as e:
        print(f"[WARN] 同步记忆失败: {e}")


# ===== 文件上传 =====
UPLOAD_DIR = DASHBOARD_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

# 提供上传文件的访问
from fastapi.responses import FileResponse as FastFileResponse

@app.get("/uploads/{filename:path}")
async def get_upload(filename: str):
    """提供上传文件的访问"""
    filepath = UPLOAD_DIR / filename
    # 安全校验：防止路径穿越
    try:
        filepath = filepath.resolve()
        if not str(filepath).startswith(str(UPLOAD_DIR.resolve())):
            return JSONResponse(status_code=403, content={"error": "Forbidden"})
        if filepath.exists():
            return FastFileResponse(str(filepath))
    except Exception:
        pass
    return JSONResponse(status_code=404, content={"error": "Not found"})

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    """上传文件/图片，返回访问 URL"""
    try:
        import uuid
        import re
        # 清理文件名中的特殊字符，保留原始感觉
        safe_filename = re.sub(r'[^\w\.\-\u4e00-\u9fff]', '_', file.filename or "file")
        ext = os.path.splitext(safe_filename)[1] or ""
        safe_name = f"{uuid.uuid4().hex[:12]}_{safe_filename}"
        filepath = UPLOAD_DIR / safe_name
        
        # 写入文件
        content = await file.read()
        filepath.write_bytes(content)
        
        # 判断是否为图片
        is_image = ext.lower() in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.svg')
        
        return {
            "success": True,
            "url": f"/uploads/{safe_name}",
            "filename": file.filename,
            "size": len(content),
            "is_image": is_image,
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"success": False, "error": str(e)}
        )


# ===== REST API =====

@app.get("/")
async def get_index():
    return FileResponse(str(DASHBOARD_DIR / "index.html"))


@app.get("/api/status")
async def get_status():
    return {
        "status": "ready",
        "model": config.llm.model,
        "version": "1.0-dashboard",
        "tools_enabled": {
            "bash": config.tools.enable_bash,
            "file": config.tools.enable_file_tools,
            "note": config.tools.enable_note,
            "skills": config.tools.enable_skills,
            "mcp": config.tools.enable_mcp,
        }
    }


# ===== 启动 =====
if __name__ == "__main__":
    import time
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    print(f"  ╔══════════════════════════════════════════╗")
    print(f"  ║     🚀 Mini-Agent Web Dashboard         ║")
    print(f"  ║     FastAPI + WebSocket 实时流式对话    ║")
    print(f"  ╚══════════════════════════════════════════╝")
    print(f"  [*] 模型: {config.llm.model}")
    print(f"  [*] 地址: http://127.0.0.1:5002")
    print(f"  [*] 特点: 实时流式、思考可视化、工具调用追踪")
    print(f"  [*] Ctrl+C 停止服务\n")

    # 端口重试机制：如果端口被占用，等待 2 秒后重试（最多 5 次）
    # 解决：旧进程崩溃后端口尚未释放，NSSM 立即重启新进程导致绑定失败
    max_retries = 5
    retry_delay = 2
    last_error = None

    for attempt in range(1, max_retries + 1):
        try:
            # 禁用协议层 ping：uvicorn 默认 ws_ping_interval=20s / ws_ping_timeout=20s，
            # 浏览器切后台/标签页冻结/电脑睡眠时 20 秒内回不了 pong，服务端会主动断开连接（1011），
            # 导致正在执行的任务结果无法推送、前端频繁断线。前端已有应用层心跳（30s ping + 自动重连），
            # 协议层 ping 纯属冗余，故关闭。
            uvicorn.run(
                app,
                host="127.0.0.1",
                port=5002,
                log_level="warning",
                ws_ping_interval=None,
                ws_ping_timeout=None,
            )
            break  # 正常启动，退出重试循环
        except Exception as e:
            error_text = str(e)
            last_error = e
            # 仅对端口占用错误进行重试
            if "10048" in error_text or "address already in use" in error_text.lower():
                print(f"  [WARN] 端口 5002 被占用，{retry_delay}秒后重试... (尝试 {attempt}/{max_retries})")
                time.sleep(retry_delay)
            else:
                # 其他错误直接抛出
                print(f"  [ERROR] 启动失败: {error_text}")
                raise

    if last_error:
        print(f"  [ERROR] 端口 5002 绑定失败，请检查是否有其他进程占用")
        print(f"  可执行: netstat -ano | findstr :5002 查看占用进程")
