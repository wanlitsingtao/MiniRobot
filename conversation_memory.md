# Mini-Agent 对话记忆档案

> 最后更新：2026-08-11 19:21
> 此文件用于跨会话记忆持久化，新会话启动时应首先加载此文件。

---

## 👤 用户信息

| 项目 | 内容 |
|------|------|
| **名称** | 万里（wanli） |
| **角色** | Mini-Agent 项目的开发者/使用者 |
| **其他项目** | `E:\LingMa\WordStyle`（文档/样式相关项目） |

---

## 📂 项目：Mini-Agent 网页交互界面

### 项目位置
`E:\AIPG\Mini-Agent`

### 项目简介
基于 MiniMax 的 AI 助手，支持丰富的工具集和专业技能。核心能力包括：文件操作、Bash执行、MCP工具、专业技能。使用 Progressive Disclosure 动态加载技能，Python环境使用 uv 管理。

### 版本演进历史

#### V1 — 简单演示页面
- **文件**: `workdir/demo_page.html`
- 紫色渐变主题，卡片式布局
- 包含计数器交互、表单填写、提交/重置功能
- 用于 Playwright 自动化测试演示的基础页面

#### V3.1 — Flask + WebSocket 完整后端
- **文件**: `workdir/web_server.py`
- 基于 Flask 框架，使用 simple_websocket 实现 WebSocket
- 消息队列架构：网页输入→队列存储→Claude处理→WebSocket推送
- REST API：/api/send, /api/result, /api/execute, /api/pending
- 运行在 http://127.0.0.1:5000

#### V4.0 — FastAPI + WebSocket 流式对话（当前最新）
- **文件**: `workdir/server_fastapi.py`
- 基于 FastAPI + Uvicorn 框架
- 直接集成 Mini-Agent 核心，初始化 Agent 和所有工具
- WebSocket 流式推送，实时展示思考、工具调用和结果
- 支持异步工具执行和 llm.generate 调用
- 运行在 http://127.0.0.1:5000

### 前端界面
- **主文件**: `dashboard/index.html`
- 现代聊天界面风格，约720行JavaScript
- 紫色主题色系(#6366f1)，响应式设计
- 功能：WebSocket实时通信、消息气泡、工具调用卡片、思考过程展示
- 支持 Markdown 格式渲染（代码块、加粗、行内代码）
- 连接状态指示、Toast通知、欢迎页面提示语

### 测试脚本
| 文件 | 测试内容 |
|------|----------|
| `workdir/test_interaction.py` | Playwright 测试：计数器、表单等基础交互 |
| `workdir/test_dashboard.py` | Playwright 测试：WebSocket、消息发送等聊天功能 |
| `workdir/test_live_dashboard.py` | Playwright 测试：工具选择、消息收发 |
| `workdir/test_taskboard.py` | Playwright 测试：任务看板功能 |

---

## 💡 用户需求与关注点

1. **跨会话记忆持久化**（最高优先级）
   - 用户希望 AI 能在不同会话间保持上下文连续性
   - 用户期望被记住，希望 AI 能"记得我们"
   - 用户询问过"还记得我们吗"、"还记得这个目录吗"
   - 用户明确要求"记住所有的对话内容"

2. **项目完整性**
   - 关注 Mini-Agent 网页界面的完整功能
   - 希望有稳定的交互体验

---

## 🗣️ 对话历史摘要

### 会话1：项目搭建与初始讨论
- 讨论了 Mini-Agent 页面交互界面的版本演进
- 构建了完整的前端聊天界面 dashboard/index.html
- 构建了 Flask 后端 web_server.py
- 讨论了记忆功能和跨会话持久化问题
- 发现当前知识图谱为空，没有之前的记忆记录

### 会话2：V4.0 FastAPI 升级
- 从 Flask 版本升级到 FastAPI + WebSocket 版本
- 构建了 server_fastapi.py 后端
- 实现了流式推送、实时展示思考过程
- 用户对跨会话记忆持久化有强烈需求

### 会话3：记忆确认与新目录提及
- 用户确认 AI 是否记得之前的对话
- 用户提到了新目录 `E:\LingMa\WordStyle`（目前无详细信息）
- 讨论了如何实现跨会话记忆持久化
- 最终用户要求"记住所有的对话内容"

### 会话4：实现启动时自动加载记忆机制
- 创建了 `mini_agent/tools/memory_loader.py` 记忆加载模块
- 支持 JSON/Markdown/JSONL 三种格式
- 集成到 `cli.py` 启动流程步骤7
- 更新 `system_prompt.md` 添加跨会话记忆说明
- 启动时自动注入记忆到 system prompt

### 会话5：记忆验证与WordStyle深度分析
- 验证自动加载机制正常工作，成功加载4个历史会话
- 对 `E:\LingMa\WordStyle` 进行完整代码审计（71个Python文件）
- 发现大量临时脚本需清理、app.py有重复代码

### 会话6：记忆系统V2升级——自动保存+AI主动记忆
- **核心问题**：用户发现退出后新会话无法恢复对话内容
- **根因**：记忆只加载不保存，退出时不会自动存储本次会话
- **解决方案**：
  - 创建 `mini_agent/tools/save_memory_tool.py`：提供 `save_conversation_summary` 和 `update_memory_entities` 两个AI可调用工具
  - 在 `cli.py` 中添加 `_auto_save_session()`：所有退出路径（/exit, quit, Ctrl+C）自动保存
  - 更新 `system_prompt.md`：指导AI在对话结束时主动调用保存工具
  - 更新知识图谱和 JSON/Markdown 存储文件
- **效果**：下次启动时会自动加载包含本次对话的全部6个会话记录

---

## 📝 待办/未完成事项

- [ ] WordStyle项目代码清理：删除临时脚本(fix_*.py, test_*.py, analyze_*.py等)
- [ ] WordStyle项目重构：消除 app.py 中重复的配置常量和工具函数
- [ ] 可能的项目部署上线


### 会话7：分析了WordStyle项目temp_用户问题根因并修复
- 2026-05-15 18:39
- WordStyle问题的根本原因是：Render后端(backend/app/)缺少/users/by-device端点，而data_manager.py的API模式调用此端点失败，导致app.py降级生成temp_用户
- 已确认：Streamlit Cloud Secrets已正确配置USE_SUPABASE=true和BACKEND_URL，config.py正确判定为API模式
- 已确认：Render后端路由中没有/api/admin/users/by-device端点（部署的是外层backend/app/版本）
- 已修复：在backend/app/api/admin.py中添加了/users/by-device端点（通过设备指纹获取或创建用户）
- 已修复：app.py中的降级逻辑改为使用设备指纹MD5生成稳定用户ID并分配免费额度
- 已修复：移除了降级时跳过免费额度领取的限制
- 需要部署后端更改到Render，验证新端点正常工作


### 会话8：全面深入分析WordStyle项目并更新记忆系统
- 2026-05-15 22:49
- 全面分析了WordStyle项目架构: Streamlit前端+FastAPI后端+三种数据模式(local/supabase/api)
- 诊断并验证了KeyError: total_paragraphs_used问题已修复(A PI模式第716行已返回total_paragraphs_used字段)
- 验证了后端所有API端点正常运行: /health✅ /users/by-device✅ /claim-free✅ /users/{id}✅
- 确认数据库中有4个测试用户，所有字段完整
- 记录了12个核心实体到知识图谱: 项目、文件、架构、业务流程、已修复问题、遗留问题等
- 记录了遗留未解决问题清单: 文件清理bug、local模式字段不一致、文档矛盾、支付模拟等


### 会话9：WordStyle段落计数Bug分析：total_paragraphs_used在API模式下无法正确累计
- 2026-05-16 12:24
- 用户7063c43cc2aa转换3个文档（8js1→第一次，8js2+8js3→第二次），管理页面显示"已用段落8424"但这是第二次的段落数，不是累计值
- 根本原因：两个环节导致total_paragraphs_used丢失——(1) 后端/admin.py:176-184的/users/by-device返回不包含total_paragraphs_used (2) data_manager.py:786的_get_or_create_user_by_device硬编码为0
- 完整链路：第一次转换后save_user_data正确保存→st.rerun()页面重渲染→_get_or_create_user_by_device返回total_paragraphs_used=0→第二次转换user_data['total_paragraphs_used']从0开始累加→8424覆盖了数据库中的正确累计值
- 剩余493是正确的（10000-1083-8424=493），结论是total_paragraphs_used每次页面刷新后从0重新开始累加


### 会话10：修复WordStyle样式映射对话框关闭后页面配置消失的bug
- 2026-05-19 15:17
- 问题：样式映射对话框点击确定关闭后，返回转换页面时其他配置（语气转换、应答句等）不见了
- 根因：show_style_mapping_dialog()的"确定"按钮没有调用st.rerun()，导致对话框无法自动关闭
- 用户需手动关闭对话框，这触发了父fragment(render_conversion_config)的重新运行，导致widget状态丢失
- 修复方案：在确定按钮和恢复默认按钮的回调中分别添加st.rerun()
- st.rerun()会触发全局重渲染，使对话框自然关闭，且所有widget从session_state正确恢复
- 符合Streamlit @st.dialog的标准用法（官方示例中也是通过st.rerun()关闭对话框）


### 会话11：分析了WSprj项目评论系统不写入数据库/不显示的根本原因
- 2026-05-21 09:33
- 发现app.py中定义了与comments_manager.py同名的load_comments/add_comment等函数，覆盖了导入的版本
- app.py的本地评论函数路径./comments_data.json与comments_manager.py的data/comments_data.json不一致
- 后端路由设计混乱：/api/comments/comments/submit双重/comments路径
- @st.fragment的刷新机制存在时序问题：set_comment_refresh_needed后未立即触发st.rerun()
- 最可能的直接原因：st.rerun()在@st.fragment内未被正确调用，导致评论写入后列表不刷新
- 建议修复方案：在add_comment成功返回后立即调用st.rerun()，而非设置标记等待下一次渲染


### 会话12：修复了 Mini-Agent 在 Windows 中文系统上因 GBK 编码导致的 "surrogates not allowed" 错误
- 2026-05-26 09:26
- 问题根因: Windows 中文系统 PowerShell 控制台编码为 GBK/GB2312，无法编码 emoji (U+1Fxxx) 等 Unicode 字符
- cli.py 和 agent.py 中大量使用 emoji 表情符号 (📁📄🤖📦🚀📝💾👋✅❌ 等) 进行日志输出
- 当 Python print() 输出 emoji 到 GBK 编码的控制台时触发 UnicodeEncodeError
- 修复方案: 在 cli.py 文件开头添加 stdout/stderr 编码检测和 UTF-8 强制转换
- 使用 io.TextIOWrapper 包装 stdout/stderr，设置 encoding=utf-8, errors=replace
- 修复代码位于 import 语句之前，确保在最早阶段就修正编码
- acp/server.py 入口无此问题
- 验证: 修复后 emoji 可正常输出到控制台，cli.py 语法检查通过


### 会话13：重构了 Mini-Agent Dashboard 前后端消息流架构，解决工具调用符号不友好和最终答案位置错乱问题
- 2026-05-26 09:28
- 用户反馈问题1: 工具调用显示为?? read_file、?? bash 等原始符号，不友好
- 用户反馈问题2: 最终答案不在消息列表底部，被中间过程推到上面，用户需回滚查看
- 根因分析: 旧版将所有assistant_message混在一起推送，没有区分过程消息和最终答案
- 重构server.py: 将消息类型分离为过程消息(thinking/interim_text/tool_calls_batch/tool_start_end/step_end)和最终答案(final_answer)
- 重构index.html: 新增步骤面板(step-panel)展示过程消息，可折叠展开
- 新增finalAnswerEl: 最终答案始终作为独立消息在消息列表最底部显示
- 新增CSS样式: 步骤面板样式、思考toast样式、最终答案强调样式
- done消息后自动清除步骤面板，用户只看到：用户消息 → 最终答案
- 消息流对比: 旧版混杂推送→新版分离推送，过程在上方折叠，答案在底部独立显示
- 验证：前后端所有新消息类型均正确写入，语法检查通过


### 会话14：生成了Mini-Agent Robot界面启动批处理文件(标准版/增强版/桌面快捷方式创建)
- 2026-05-26 09:49
- 生成了3个批处理文件: start-robot.bat(标准版), start-robot-plus.bat(增强版-自动打开浏览器), create-desktop-shortcut.bat(创建桌面快捷方式)
- start-robot.bat: 检查Python环境、虚拟环境、依赖，启动dashboard服务
- start-robot-plus.bat: 基础功能上增加自动打开浏览器 http://127.0.0.1:5002
- create-desktop-shortcut.bat: 交互式选择启动模式，在桌面创建快捷方式
- 所有批处理文件设置了chcp 65001确保UTF-8编码正确显示emoji
- 批处理文件使用ASCII艺术字符画避免GBK编码问题


### 会话15：将 Mini-Agent Robot 配置为 Windows 系统服务（NSSM）
- 2026-05-26 09:52
- 完成 NSSM 下载安装到 C:\nssm\nssm.exe
- MiniAgentRobot 服务已通过命令行注册并启动（管理员权限）
- 服务配置：pythonw.exe dashboard/server.py，PYTHONIOENCODING=utf-8，开机自启
- 服务端口 5002 正常监听中
- 创建了两个批处理文件：install-service.bat（重新安装）和 manage-service.bat（管理面板）
- UTF-8 编码问题已通过 PYTHONIOENCODING 环境变量解决
- 管理面板支持：启动/停止/重启/删除服务、查看日志、打开浏览器


### 会话16：实现了 Mini-Agent Robot 界面的历史会话管理功能（持久化、分组、删除、重命名、导出）
- 2026-05-26 10:14
- 后端 server.py 新增会话持久化管理：save_conversation/load_conversation/list_conversations/delete_conversation_file，存储在 dashboard/conversations/ 目录的 JSON 文件
- WebSocket 协议新增8种消息类型：load_conv/save_conv/delete_conv/rename_conv/export_conv/new_conv/conv_list/conv_loaded/conv_created/conv_renamed/conv_exported
- 前端 index.html 重构：侧边栏改为动态会话列表，按日期分组（今天/昨天/本周/更早）
- 新增功能：会话搜索过滤、右键菜单（重命名/导出/删除）、顶栏标题点击重命名、会话自动保存
- 每次对话完成后自动保存（done 消息触发 saveCurrentConv），切换会话前自动保存当前会话
- 会话导出为 JSON 文件下载
- 服务端保持正常运行在 http://127.0.0.1:5002，已通过 API 验证


### 会话17：排查并修复了 DeepSeek API 返回截断 JSON 导致的 LLM 调用崩溃问题
- 2026-05-26 10:19
- 'Unterminated string' 错误的根本原因是 DeepSeek API 返回的 tool_call.function.arguments JSON 字符串被截断
- 在 openai_client.py 的 _parse_response 中添加了 try/except 捕获 json.loads() 的 JSONDecodeError，并能自动修复常见的截断模式（补全引号和花括号）
- 将 generate() 方法中的 retry 范围从仅包裹 _make_api_request 扩展为包裹 _make_api_request_and_parse，使得 JSON 解析失败时也能触发重试
- 同样的修复也应用到了 anthropic_client.py，保持两个客户端的一致性
- 当前使用 DeepSeek (api.deepseek.com, model: deepseek-chat) 作为 LLM 提供商，配置为 OpenAI 协议
- 增加了日志记录：截断时既记录 warning 日志，修复成功后记录 success 日志，修复失败也记录 error 日志


### 会话18：将 Mini-Agent Robot 界面完整信息写入长期记忆
- 2026-05-26 10:24
- 已将 Robot 界面（Web Dashboard）的完整架构记录到知识图谱
- 涵盖后端 server.py（FastAPI+WebSocket）、前端 index.html（深色科技UI+会话管理）
- 记录了 7 项功能特性：流式输出、思考可视化、工具追踪、历史会话管理、记忆持久化等
- 记录了 3 种启动方式：start-robot.bat、start-robot-plus.bat、Windows 系统服务
- 记录了 MiniAgentRobot 服务的完整配置（NSSM 管理、自动启动、日志路径）
- 建立了 12 条实体关系，完整描述 Robot 界面的组件依赖和运行体系
- 建议未来在涉及 Web 界面、启动部署、服务管理等话题时直接引用这些记忆


### 会话19：背题系统全面改造：统一提交模式、错题逻辑重构、答题统计系统
- 2026-05-27 10:20
- 背题系统(study.py)完全重写为统一提交模式，界面与考试系统(exam.py)完全统一
- 新增每道题答题统计系统(question_stats.json)，记录每题的答对/答错次数
- data_manager.py新增函数: load_question_stats, save_question_stats, get_question_stats, get_all_question_stats, _update_question_stats, clear_question_stats
- add_correct_record改为以最后一次答题为准——答对时从错题库移除该题
- exam.py和study.py的_finish函数中答对题调用add_correct_record移除错题
- study.py比exam.py多一个「查看答案」功能，做题过程中可随时展开/收起答案
- 选项间增加gap:0.5em行距（CSS样式），保证至少单倍行距
- settings.py数据统计页增加答题统计展示(TOP20，按总答题次数降序)
- 所有文件语法检查通过，导入验证成功


### 会话20：exmsys 考试系统重构：导航增加"综合训练"和"模拟考试"两个独立模块
- 2026-05-27 13:15
- 导航菜单：'模拟考试'改为'综合训练'（使用pages/exam.py），新增'模拟考试'菜单项（使用pages/mock_exam.py）
- 新建 pages/mock_exam.py：两科固定规则模拟考试，心理学综合（250题/120分钟/满分100分）+ 咨询实务（210题/120分钟/满分100分），两科独立计时提交
- data_manager.py 新增 MOCK_EXAM_CONFIG 固定配置和 mock_exam_records 记录函数
- 修复 exam.py（综合训练）中的配置键名不一致问题（practice_* -> study_*）
- 模拟考试中的不定项选择题已预留支持，当前题库无不定项数据时不会报错


### 会话21：完成了全国2020年以来轨道交通通信系统、乘客信息系统中标项目信息的整理分析
- 2026-07-02 17:10
- 已读取分析E:\工作目录\通信（含PIS）项目中标（2015-至今）.xlsx文件，共515行数据
- 文件包含30个字段，覆盖2015-2023年通信与PIS项目中标信息
- 核心数据来源为www.rail-transit.com轨道交通网
- 已整理出2020年以来主要通信系统、PIS系统中标厂家及价格数据
- 主要中标厂商包括：河北远东通信、通号通信信息集团、南京熊猫信息、南京轨道交通系统工程、中兴通讯等
- 通信系统平均中标价：专网通信8000-30000万元/线路，公网通信3000-8000万元/线路
- 独立PIS系统平均中标价约1000-4000万元/线路


### 会话22：实现了 CLI 与 Robot 共享记忆和所有会话历史
- 2026-07-07 09:51
- 分析了现有记忆系统：CLI 端保存摘要到 memory_data/conversation_history.json，Robot 端保存完整会话到 dashboard/conversations/，两套系统存储分离
- 修改了 cli.py 的 _auto_save_session()：退出时增加 _sync_cli_conversation_to_dashboard() 函数，将会话完整内容同步到 dashboard/conversations/（标记 source: cli）
- 修改了 dashboard/server.py 的 save_conversation()：自动标记 source: robot
- 修改了 dashboard/server.py 的 run_agent_stream()：完成对话后调用 _sync_robot_memory() 将摘要同步到 memory_data/conversation_history.json（标记 [Robot] 前缀）
- 双向共享机制：CLI 重启时加载 memory_data/ 看到 Robot 对话摘要，Robot 启动时列出 dashboard/conversations/ 看到 CLI 完整会话
- 验证了两个文件的语法和模块导入全部通过


### 会话23：修复了 Robot Web Dashboard 的中断功能缺失和记忆同步不完整问题
- 2026-07-07 10:49
- 用户要求解决两个问题：(1) robot和CLI共享记忆不完整 (2) robot缺少中断功能
- 问题1 - 已有3个robot会话未同步到持久记忆: conv_mqxgoqj0_dxmc(考试系统)、conv_mr39t0vy_22t9(轨道交通数据)、conv_mr8ngrsk_9ql1(Edge登录)
- 修复1: 通过 _fix_robot_memory.py 将3个robot会话摘要补全到 memory_data/conversation_history.json
- 修复2: server.py 中新增 cancel_event (asyncio.Event) 机制，消息循环处理 stop 类型消息
- 修复3: run_agent_stream 在步骤循环开始处和每个工具执行前检查 cancel_event 状态
- 修复4: index.html 新增 ■ 停止按钮 (btn-stop CSS + 按钮元素)，处理中显示，完成后隐藏
- 修复5: index.html 新增 stopAgent() 函数，发送 'stop' 消息给后端并恢复输入状态
- 前端: 发送消息时显示停止按钮，done/error 时隐藏；中断后添加 '⏹️ 已中断' 消息
- 后端: 中断时调用 agent._cleanup_incomplete_messages() 清理不完整消息，然后推送 done
- 所有修改通过语法验证，server.py 编译通过


### 会话24：修复了WordStyle-Desk项目UI的样式映射对话框显示问题
- 2026-07-18 14:16
- 将主界面所有LabelFrame(groupbox)标题文本颜色设置为蓝色(fg=#0000FF)
- 将所有灰色提示文本(fg=gray)改为黑色(fg=black)
- 确认'列表段落（未映射）'标签与Entry输入框已在同一行
- 确认应答句配置中'插入模式'文本已正确显示
- 涉及文件: E:\LingMa\WordStyle-Desk\doc_converter_gui.py


### 会话25：完成了中标数据表的多项调整：从Excel重新导入1393条数据，工程分类已写入备注列，前端表格去掉了控制价和备注列，增加了包含系统列，编辑表单和详情框同步更新
- 2026-07-18 15:29
- 从Excel重新导入1393条中标数据到数据库
- 所有记录的工程分类(category)已写入备注(notes)字段
- 前端表格去掉了控制价列和备注列
- 表格增加了"包含系统"列（显示招标范围bid_scope）
- "分类"列改名为"工程分类"
- 编辑表单去掉了控制价和备注输入框
- 详情模态框去掉了控制价和备注显示


### 会话26：修复RailBuddy web服务并确认运行状态
- 2026-07-19 10:17
- 分析了RailBuddy项目完整代码结构（config.yaml、server.py、database.py、registry.py等）
- 确认服务通过 `python -m railbuddy --web --port 5210` 从 E:\LingMa\railbuddy 目录启动
- 旧进程（PID 21928, 23740, 27404）已强制终止
- 重新启动服务后端口5210正常运行，API返回340条中标数据
- web服务认证成功，数据正常返回


### 会话27：修复了不勾选"清除章/节/篇"时，自动编号标题段落被错误处理的问题
- 2026-07-19 16:04
- {'key': '验证了勾选和未勾选两种模式下的全部标题段落（第三章、第一部分、第一篇、第一节、第六章、第二节）均正确'}


### 会话28：Fixed auto-numbering resolution bug for multi-level placeholders and paragraph counting in heading processing
- 2026-07-19 16:18
- Fixed _resolve_auto_numbering_text in doc_converter.py to properly resolve ALL multi-level numbering placeholders (e.g., %1.%2.%3) instead of only %1 and current level
- Fixed counting loop bug where paragraphs with same numId but different ilvl would not break at the current paragraph, causing paragraphs AFTER the current one to be incorrectly counted
- Self-tested with test.docx both modes: unchecked (保留章节) shows correct auto-numbering text like '第二节 17号线一期乘客信息系统' and '2.1 适用范围' with no remaining % characters
- Checked mode (清除章节) correctly removes chapter markers and auto-numbering from all heading paragraphs


### 会话29：修复清除章/节/篇功能的完整问题排查与修复
- 2026-07-19 21:17
- {'key_points': '修复了清除章/节/篇功能的多个问题：regex模式支持"部分"二字匹配、不勾选时保留章节标记、使用 _resolve_auto_numbering_text 替代直接复制 numPr'}
- {'key_points': '当前测试结果：勾选时 `第二节 17号线一期乘客信息系统` → `17号线一期乘客信息系统` 正确；不勾选时完整保留 `第二节 17号线一期乘客信息系统`'}
- {'key_points': '`第六章 图纸（如有）` 勾选时 → `图纸（如有）` 正确；不勾选时完整保留'}
- {'key_points': '`第三章 合同条款`、`第一部分 合同协议书`、`第一节 15号线乘客信息系统` 均正确处理'}
- {'key_points': '百分号残留问题已修复'}


### 会话30：修复不勾选清除章/节/篇时自动编号被错误解析的问题
- 2026-07-19 21:24
- {'key_points': "修复了不勾选'清除章/节/篇'时自动编号被错误解析的问题"}
- {'key_points': "新增 _is_chapter_style_numbering 方法，仅对章节样式编号（含'第'字）进行解析"}
- {'key_points': '新增 _get_numbering_lvl_text 方法，获取自动编号的 lvlText 模板'}
- {'key_points': '不勾选时，普通数字编号（decimal格式）不再被解析添加到文本前'}
- {'key_points': "'1 .总则' → '.总则'、'2.1 适用范围' → '适用范围'、'1 招标要求' → '招标要求' 等全部修复"}
- {'key_points': "'第二节 17号线一期乘客信息系统' 等章节标记在不勾选时正确保留"}


### 会话31：Fixed heading numbering cleaning issues in document converter - residual artifacts and spacing variants
- 2026-07-19 21:35
- Fixed remove_manual_numbering to handle spaces between digits and separators (e.g. '1 .总则' → '总则')
- Added _clean_residual_numbering_artifacts method to clean stray leading dots/spaces/separators when paragraph has auto-numbering (e.g. '.总则' → '总则', '  概述' → '概述')
- Updated heading branch in copy_paragraph_with_images to call residual cleaning for both checked and unchecked modes when paragraph has auto-numbering
- Verified all test cases: unchecked mode preserves chapter markings and cleans manual numbering; checked mode removes chapter markings and cleans all numbering
- Test results show '总则' instead of '.总则', '概述' instead of ' 概述', '第二节 17号线一期乘客信息系统' preserved in unchecked mode


### 会话32：Fixed style mapping dialog layout and disabled state issues for table/image answer dropdowns
- 2026-07-21 08:51
- Fixed layout misalignment in Step 4 (table/image fallback) of StyleMappingDialog by switching from pack to grid layout with 7 consistent-width columns
- Removed redundant '图片' header label that was causing visual confusion
- Header labels now properly align with corresponding combos below them
- Verified that when '插入应答句' checkbox is unchecked (do_answer=0), table_style_combo2 and image_style_combo2 are properly disabled
- Verified _collect_tbl_img_config() excludes answer_style keys from config when do_answer=0, preventing them from taking effect during conversion
- Tested all state transitions (do_answer toggle, enable_table_style toggle) - all working correctly


### 会话33：修复了列表段落判断中标题段落被误判为列表段落的问题
- 2026-07-22 19:59
- 问题1: 样式为标题1的'招标要求'段落(有numId=6)被错误识别为列表段落，因为代码只在没有pStyle时才检查标题，而标题1段落有pStyle='1'且有编号，_elem_has_numbering返回True导致误判。修复: 在第2484行，先检查is_heading_paragraph，如果是标题段落则不视为列表段落。
- 问题2: '特别提示'段落(numId=0)在非列表段落分支(第2588行)也被应用了list_style样式BN_列表项目符号，因为条件child_numPr is not None没有排除numId=0。修复: 在第2588行增加and _is_list_para条件，确保只有被判断为列表段落的才会应用list_style样式。
- 核心修复有两处: 1) 第2484行: 标题段落不视为列表段落; 2) 第2588行: 非列表段落分支中只有_is_list_para为True时才应用list_style样式。


### 会话34：完成里程数据抓取与统计分析功能验证，确认三任务已完成
- 2026-07-22 21:40
- 里程统计页面已有「📊 触发统计分析」按钮（调用 POST /api/mileage-pool/compute-stats）和「🌐 重新从网上抓取里程数据」按钮（调用 POST /api/fetch-mileage）
- MOT爬虫正常工作，2026年7月成功抓取12个月全国城轨里程数据写入里程池（最新数据：54城/346线/11,848.8km）
- 里程池→统计分析链路完整：里程池(389条)→compute-stats→transit_mileage→年度趋势图显示2026年11848.8km数据
- Wikipedia爬虫因国内网络不可达无法使用
- 系统通过Windows服务（RailBuddyWeb）管理，需用sc.exe stop/start或nssm管理服务启停
- Web服务端口5210运行正常，里程数据已实时更新到趋势图表和统计页面


### 会话35：修复了Robot Dashboard会话保存Bug - 双重push导致消息结构混乱和历史会话丢失
- 2026-07-22 22:44
- 分析了Robot刷新后历史对话丢失、格式混乱的问题
- 定位根因：前端index.html第1940行merged.push重复两次，导致每条消息被保存两次，破坏了user-assistant交替结构
- 修复index.html第1940行：移除重复的merged.push调用
- 修复了两个已损坏的会话文件：conv_mrfxhdhj_hiyl.json（合并连续12个assistant消息）和conv_mrls22jj_ungr.json（合并连续24个user消息）
- 当前服务以NSSM服务模式运行（PID 6448），需管理员权限重启服务使修复生效
- 由于当前终端无管理员权限，修改已写入文件，可手动以管理员权限运行 start-robot.bat 或 manage-service.bat 重启


### 会话36：Migrated desktop doc_converter features to web version - enhanced list paragraph detection, OLE text preservation, hyperlink text support
- 2026-07-24 09:00
- Updated convert_styles() in web doc_converter.py with list/heading detection logic (is_heading_by_outline, _detect_numbering_format for numbered paragraphs) matching desktop version
- Updated _convert_styles_in_memory() with same list/heading detection for in-memory pipeline
- Enhanced OLE/VML handling in copy_paragraph_with_images - now preserves text at original positions with [OLE对象，请手动复制] placeholders instead of generic placeholder
- Added hyperlink (w:hyperlink) text support in heading paragraphs using source_para.text for complete text extraction
- Enhanced list paragraph text handling for both 'style' and 'bullet' modes with hyperlink-aware text extraction
- Normal paragraph text now properly handles hyperlinks with source_para.text fallback
- All 79 methods preserved, syntax verified, functional imports validated
- Web app.py still needs UI/config additions for: remove_chapter_label, list_method, list_style, list_answer_method, list_answer_style, list_answer_bullet, answer_source_style, answer_copy_style, table_answer_style


### 会话37：修复了桌面版样式映射对话框配置不持久化的问题
- 2026-07-24 15:56
- 修复了桌面版(desk/doc_converter_gui.py)样式映射对话框配置不持久化的问题
- Bug: 重新打开样式映射对话框时，配置还原为默认值
- 根因: open_style_mapping 方法中，清除章节标签配置(current_remove_chapter_label)始终从 default_config 加载，未检查文件级配置；所有配置的加载顺序也未正确处理文件级优先
- 修复: 重构了配置加载逻辑，优先从 file_style_maps[target_file] 加载文件级配置，仅当缺失时才回退到 default_config
- 验证: Python语法检查通过
- Web版(components/dialogs/style_mapping.py)的配置加载逻辑已正确处理文件级优先，无需修改


### 会话38：排查并解决 Paint.NET 5.1.12 安装失败（错误1603）问题，根因是系统残留 v3.36 的 MSI Installer 注册表（95个组件引用），通过管理员权限脚本彻底清理后修复
- 2026-07-29 11:37
- 用户安装 D:\迅雷下载\paint.net.5.1.12.install.x64.exe 失败，错误号1603
- 事件日志显示 Error 1316（指定账户已存在）和 Paint.NET v3.36 残留
- 基础检查通过：D盘空间20.71GB、.NET 4.8.09221、msiserver运行中、文件80MB完整
- 发现注册表残留：Uninstall项、Products(UserData+Classes)、Components中95个组件引用指向 D:\Program Files\Paint.NET
- 常规卸载失败（原始MSI文件不存在），简单reg delete因权限和子键/值混用问题部分失败
- 创建3个清理脚本（bat+ps1），通过管理员权限逐步清理：值引用→子键→全部95个组件+产品键
- 最终验证：所有注册表残留清除、安装目录删除、Components搜索0匹配
- 用户可重新运行安装程序


### 会话39：讨论了 Mini-Agent 的 token 溢出问题根因、步骤浪费问题、问题解决原则的建立，以及 Robot 会话重命名持久化 Bug 排查
- 2026-08-05 17:43
- Token 溢出根因是 conversation_history.json 曾积累 297 条记录(363KB)，memory_loader.py 的 18000 字符硬限制已足够防护
- 用户批评 AI 解决问题思路过度分析、浪费步骤和 token 费用，而非步骤数量本身的问题
- 在 system_prompt.md 中新增了「问题解决原则」：先定位根因、直接验证、不猜测不偏离，CLI 和 Robot 共享同一 prompt
- Robot 会话重命名 Bug 根因是 race condition：_auto_save_conv 可能在 rename 写入前触发，用旧标题覆盖新标题
- 转向 RailBuddy 项目完成了多项增强：CAMET 里程抓取器、统计优先级、415 错误修复、行业动态排序修正、临时文件清理


### 会话40：实施 OCR 预处理通道：图片文字提取与 Agent 推理分离，新增 OCR 专用客户端
- 2026-08-11 19:21
- 诊断 Robot 图片文字解析质量差的原因：多模态+推理混杂在同一 LLM 调用中，vision 能力弱
- 方案：图片先经 OCR 专用通道（DeepSeek-chat Vision）提取纯文本，再交给 Agent 推理
- 新建 mini_agent/llm/ocr_client.py：专用 OCR 客户端，temperature=0，批量处理，失败自动回退
- config.yaml 新增 ocr 配置节（model: deepseek-chat, timeout: 60s, max_images_per_call: 5）
- config.py 新增 OCRConfig 类及解析逻辑
- server.py 改造图片处理链路：OCR 成功则纯文本注入，失败则回退多模态模式
- 确认 deepseek-v4-pro（推理）和 deepseek-chat（OCR Vision）当前均可连通
- deepseek-chat 之前不好用是连通性问题，OCR 场景下需求不同（看图写字 vs 复杂推理）
- exmsys 心理咨询技能 115 题已入库，9 条问题（4条截断+5条无答案）待 OCR 改善后重新导入验证

---

## 🔧 技术笔记

- Python环境管理：使用 `uv`（`uv venv`, `uv pip install`, `uv run python`）
- 前端技术：HTML + CSS + JavaScript（原生，无框架）
- 后端框架：FastAPI / Flask
- 实时通信：WebSocket
- 自动化测试：Playwright
