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
    pending_assistants = []  # 收集连续的 assistant 消息
    
    def _flush_assistants():
        """折叠连续的 assistant 消息，只保留最后一条有实质内容的"""
        nonlocal pending_assistants
        if pending_assistants:
            # 从后往前找第一条有实质内容的消息（跳过 "（工具调用）"）
            for content in reversed(pending_assistants):
                stripped = content.strip() if content else ""
                if stripped and stripped != "（工具调用）":
                    msgs.append({"role": "assistant", "content": stripped})
                    pending_assistants = []
                    return
            # 全是工具调用，不保存任何 assistant（user 消息也跳过，保持简洁）
            pending_assistants = []
    
    for m in agent.messages:
        content = m.content or ""
        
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
            pending_assistants.append(content)
    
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
            data = await ws.receive_text()
            msg_data = json.loads(data)
            msg_type = msg_data.get("type", "")

            if msg_type == "stop":
                """中断当前 Agent 执行"""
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

                # 如果有附件，将附件信息附加到文本中
                if attachments:
                    attachment_lines = ["\n\n--- 上传文件 ---"]
                    for att in attachments:
                        url = att.get("url", "")
                        fname = att.get("filename", "")
                        is_img = att.get("is_image", False)
                        if is_img:
                            attachment_lines.append(f"[图片] {fname} → {url}")
                        else:
                            attachment_lines.append(f"[文件] {fname} → {url}")
                    user_text += "\n".join(attachment_lines)

                if not user_text and not attachments:
                    continue

                # 记录会话 ID
                conv_id = msg_data.get("conv_id", "")
                if conv_id and conv_id != current_conv_id:
                    current_conv_id = conv_id

                # 确认收到用户消息
                await ws.send_text(json.dumps({
                    "type": "status",
                    "content": "🤔 正在处理..."
                }))

                # 运行 Agent（流式推送），传入中断事件
                try:
                    await run_agent_stream(agent, ws, user_text, current_conv_id, cancel_event)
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
                    # 清空当前 agent 消息
                    agent.messages = []
                    # 恢复消息到 agent（过滤掉 Assistant Execution Summary）
                    clean_msgs = []
                    for msg in conv_data.get("messages", []):
                        role = msg.get("role", "")
                        content = msg.get("content", "")
                        if content and content.startswith("[Assistant Execution Summary]"):
                            continue  # 跳过自动摘要，不恢复
                        if role == "user":
                            agent.add_user_message(content)
                            clean_msgs.append({"role": "user", "content": content})
                        elif role == "assistant":
                            agent.messages.append(Message(role="assistant", content=content))
                            clean_msgs.append({"role": "assistant", "content": content})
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


async def run_agent_stream(agent, ws, user_text, conv_id=None, cancel_event: asyncio.Event = None):
    """流式运行 Agent，实时推送思考和工具调用

    Args:
        agent: Agent 实例
        ws: WebSocket 连接
        user_text: 用户输入文本
        conv_id: 会话 ID
        cancel_event: 可选的中断事件，设置后中断执行
    """
    # 添加用户消息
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
            await agent._summarize_messages()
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

            # 推送单个工具开始
            try:
                await ws.send_text(json.dumps({
                    "type": "tool_start",
                    "tool": func_name,
                    "step": step
                }))
            except Exception:
                pass
            await asyncio.sleep(0.02)  # 让用户看到"开始执行"的状态

            # 执行
            if func_name not in agent.tools:
                result_content = f"❌ 未知工具: {func_name}"
                result_success = False
            else:
                try:
                    tool = agent.tools[func_name]
                    result = await tool.execute(**arguments)
                    result_content = result.content if result.success else result.error
                    result_success = result.success
                except Exception as e:
                    result_content = f"{type(e).__name__}: {str(e)}"
                    result_success = False

            # 推送工具完成状态
            try:
                await ws.send_text(json.dumps({
                    "type": "tool_end",
                    "tool": func_name,
                    "success": result_success,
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
            uvicorn.run(app, host="127.0.0.1", port=5002, log_level="warning")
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
