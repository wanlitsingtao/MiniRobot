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
from mini_agent.tools.memory_loader import load_memory
from mini_agent.tools.save_memory_tool import SaveConversationSummaryTool, UpdateMemoryEntityTool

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
    """保存会话到 JSON 文件"""
    safe_id = _sanitize_id(conv_id)
    if not safe_id:
        return
    filepath = CONVERSATIONS_DIR / f"{safe_id}.json"
    filepath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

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

    # 记忆工具
    tools.append(SaveConversationSummaryTool())
    tools.append(UpdateMemoryEntityTool())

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

    # ===== 注入跨会话记忆 =====
    memory_text = load_memory(str(BASE_DIR))
    if memory_text:
        memory_block = f"""
## 跨会话记忆（历史对话记录）

{memory_text}

"""
        if "## Workspace Context" in system_prompt:
            system_prompt = system_prompt.replace("## Workspace Context", memory_block + "\n## Workspace Context")
        else:
            system_prompt += memory_block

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

            if msg_type == "message":
                user_text = msg_data.get("content", "").strip()
                attachments = msg_data.get("attachments", [])  # 文件附件列表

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

                # 运行 Agent（流式推送）
                await run_agent_stream(agent, ws, user_text, current_conv_id)

            elif msg_type == "load_conv":
                """加载历史会话"""
                conv_id = msg_data.get("conv_id", "")
                conv_data = load_conversation(conv_id)
                if conv_data:
                    # 清空当前 agent 消息
                    agent.messages = []
                    # 恢复消息到 agent
                    for msg in conv_data.get("messages", []):
                        role = msg.get("role", "")
                        content = msg.get("content", "")
                        if role == "user":
                            agent.add_user_message(content)
                        elif role == "assistant":
                            agent.messages.append(Message(role="assistant", content=content))
                    current_conv_id = conv_id
                    current_conv_title = conv_data.get("title", "")
                    conv_title_for_save = current_conv_title
                    conv_messages_for_save = conv_data.get("messages", [])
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
                    # 从 agent 提取消息
                    msgs = []
                    for m in agent.messages:
                        if m.role in ("user", "assistant"):
                            msgs.append({"role": m.role, "content": m.content})
                    title = msg_data.get("title", "") or current_conv_title or (msgs[0]["content"][:50] if msgs else "未命名会话")
                    # 同时保存 title 到会话变量
                    if msg_data.get("title"):
                        current_conv_title = msg_data["title"]
                    save_conversation(conv_id, {
                        "title": title,
                        "messages": msgs,
                        "message_count": len(msgs),
                        "created_at": msg_data.get("created_at", ""),
                        "updated_at": msg_data.get("updated_at", ""),
                    })
                    conv_messages_for_save = msgs
                    conv_title_for_save = title
                    # 发送更新后的会话列表
                    await ws.send_text(json.dumps({
                        "type": "conv_list",
                        "conversations": list_conversations()
                    }))

            elif msg_type == "delete_conv":
                """删除会话"""
                conv_id = msg_data.get("conv_id", "")
                delete_conversation_file(conv_id)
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
                # 清空 agent 消息
                agent.messages = []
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
        # 断开时自动保存
        if current_conv_id and conv_messages_for_save:
            save_conversation(current_conv_id, {
                "title": conv_title_for_save or (conv_messages_for_save[0]["content"][:50] if conv_messages_for_save else "未命名会话"),
                "messages": conv_messages_for_save,
                "message_count": len(conv_messages_for_save),
                "updated_at": "",
            })
    except Exception as e:
        try:
            await ws.send_text(json.dumps({
                "type": "error",
                "content": f"❌ 发生错误: {str(e)}"
            }))
        except:
            pass
    finally:
        await sessions.cleanup(session_id)


async def run_agent_stream(agent, ws, user_text, conv_id=None):
    """流式运行 Agent，实时推送思考和工具调用"""
    # 添加用户消息
    agent.add_user_message(user_text)

    step = 0
    max_steps = agent.max_steps
    all_final_content = ""  # 累积最终回复

    while step < max_steps:
        step += 1

        # 调用 LLM
        tool_list = list(agent.tools.values())

        try:
            response = await agent.llm.generate(
                messages=agent.messages,
                tools=tool_list
            )
        except Exception as e:
            error_msg = f"LLM 调用失败: {str(e)}"
            await ws.send_text(json.dumps({
                "type": "error",
                "content": error_msg
            }))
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

        # 累积最终回复内容
        if response.content:
            all_final_content += response.content

        # 检查是否完成（没有 tool_calls）→ 本轮即是最终回复
        if not response.tool_calls:
            # 先推送思考过程（如果有）
            if response.thinking:
                await ws.send_text(json.dumps({
                    "type": "thinking",
                    "content": response.thinking
                }))
            # 再推送最终回复（文本流式追加，实时更新）
            if all_final_content:
                await ws.send_text(json.dumps({
                    "type": "final_answer",
                    "content": all_final_content
                }))
            # 最后通知完成，附带更新后的会话列表
            await ws.send_text(json.dumps({
                "type": "done"
            }))
            # 推送会话列表更新（完成一轮后刷新）
            try:
                await ws.send_text(json.dumps({
                    "type": "conv_list",
                    "conversations": list_conversations()
                }))
            except:
                pass
            return

        # ---- 有 tool_calls：本轮是中间步骤 ----

        # 推送思考过程（如果有）
        if response.thinking:
            await ws.send_text(json.dumps({
                "type": "thinking",
                "content": response.thinking,
                "step": step
            }))

        # 推送本轮中间文本（轻量显示，不作为最终答案）
        if response.content:
            await ws.send_text(json.dumps({
                "type": "interim_text",
                "content": response.content,
                "step": step
            }))

        # 推送本轮使用的工具列表（折叠显示）
        tool_names = [tc.function.name for tc in response.tool_calls]
        await ws.send_text(json.dumps({
            "type": "tool_calls_batch",
            "tools": tool_names,
            "step": step
        }))

        # 逐个执行 tool calls，推送结果
        for tool_call in response.tool_calls:
            func_name = tool_call.function.name
            arguments = tool_call.function.arguments

            # 推送单个工具开始
            await ws.send_text(json.dumps({
                "type": "tool_start",
                "tool": func_name,
                "step": step
            }))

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
            await ws.send_text(json.dumps({
                "type": "tool_end",
                "tool": func_name,
                "success": result_success,
                "step": step
            }))

            # 添加 tool 消息到 agent
            tool_msg = Message(
                role="tool",
                content=result_content,
                tool_call_id=tool_call.id,
                name=func_name,
            )
            agent.messages.append(tool_msg)

        # 推送步骤结束
        await ws.send_text(json.dumps({
            "type": "step_end",
            "step": step
        }))

    # 超过最大步骤
    all_final_content += "\n\n⚠️ 已达到最大步骤限制，任务可能未完成。"
    await ws.send_text(json.dumps({
        "type": "final_answer",
        "content": all_final_content
    }))
    await ws.send_text(json.dumps({
        "type": "done"
    }))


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
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    print(f"  ╔══════════════════════════════════════════╗")
    print(f"  ║     🚀 Mini-Agent Web Dashboard         ║")
    print(f"  ║     FastAPI + WebSocket 实时流式对话    ║")
    print(f"  ╚══════════════════════════════════════════╝")
    print(f"  [*] 模型: {config.llm.model}")
    print(f"  [*] 地址: http://127.0.0.1:5002")
    print(f"  [*] 特点: 实时流式、思考可视化、工具调用追踪")
    print(f"  [*] Ctrl+C 停止服务\n")

    uvicorn.run(app, host="127.0.0.1", port=5002, log_level="warning")
