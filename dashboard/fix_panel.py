#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
改造步骤面板：thinking + interim_text 注入到步骤面板内
done后折叠为"已完成"条
"""
import re

with open('dashboard/index.html', 'r', encoding='utf-8') as f:
    content = f.read()

# =========================================================
# 1. 替换 showThinking 函数 
# =========================================================
old_showThinking = """function showThinking(text) {
  setStatus('busy', '🤔 思考中...');
  // 在消息流中实时显示思考过程（类似DeepSeek风格）
  if (!thinkingMsgEl || !document.body.contains(thinkingMsgEl)) {
    const now = new Date();
    const time = now.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    const div = document.createElement('div');
    div.className = 'message assistant thinking-message';
    div.dataset.role = 'assistant';
    div.innerHTML = '<div class="msg-avatar">🤖</div><div class="msg-body"><div class="msg-bubble thinking-bubble"><div class="thinking-header">💭 思考过程 <span class="thinking-toggle">▾</span></div><div class="thinking-content">' + escHtml(text) + '</div></div><div class="msg-time">' + time + '</div></div>';
    // 插入到 finalAnswer 之前（如果有），否则追加到末尾
    if (finalAnswerEl && document.body.contains(finalAnswerEl)) {
      messagesEl.insertBefore(div, finalAnswerEl);
    } else {
      messagesEl.appendChild(div);
    }
    thinkingMsgEl = div;
    // 点击折叠/展开思考内容
    const header = div.querySelector('.thinking-header');
    const content = div.querySelector('.thinking-content');
    header.addEventListener('click', () => {
      const isVisible = content.style.display !== 'none';
      content.style.display = isVisible ? 'none' : 'block';
      header.querySelector('.thinking-toggle').textContent = isVisible ? '▸' : '▾';
    });
    scrollToBottom();
  } else {
    // 更新已有思考内容
    const content = thinkingMsgEl.querySelector('.thinking-content');
    if (content) content.textContent = text;
    scrollToBottom();
  }
}"""

new_showThinking = """function showThinking(text) {
  setStatus('busy', '🤔 思考中...');
  // 将思考内容注入到当前步骤面板中
  const panel = ensureStepPanel();
  if (!panel) return;
  // 找当前步骤（最后一个 step-progress）
  let stepEl = panel.querySelector('.step-progress:last-child');
  if (!stepEl) {
    // 没有步骤时创建一个兜底步骤
    stepEl = document.createElement('div');
    stepEl.className = 'step-progress';
    stepEl.innerHTML = '<div class="step-header"><span class="step-icon">🤔</span><span class="step-label">思考中...</span><span class="step-toggle">▾</span></div><div class="step-detail"></div>';
    panel.appendChild(stepEl);
    const header = stepEl.querySelector('.step-header');
    const detail = stepEl.querySelector('.step-detail');
    header.addEventListener('click', () => {
      const isVisible = detail.style.display !== 'none';
      detail.style.display = isVisible ? 'none' : 'block';
      header.querySelector('.step-toggle').textContent = isVisible ? '▸' : '▾';
    });
  }
  const detail = stepEl.querySelector('.step-detail');
  if (!detail) return;
  
  // 查找或创建 thinking-block
  let thinkBlock = detail.querySelector('.step-thinking');
  if (!thinkBlock) {
    thinkBlock = document.createElement('div');
    thinkBlock.className = 'step-thinking';
    thinkBlock.innerHTML = '<div class="step-thinking-header">💭 思考 <span class="thinking-toggle" style="font-size:10px;margin-left:auto;">▾</span></div><div class="step-thinking-content">' + escHtml(text) + '</div>';
    detail.insertBefore(thinkBlock, detail.firstChild);
    // 折叠切换
    const hdr = thinkBlock.querySelector('.step-thinking-header');
    const cnt = thinkBlock.querySelector('.step-thinking-content');
    hdr.addEventListener('click', () => {
      const vis = cnt.style.display !== 'none';
      cnt.style.display = vis ? 'none' : 'block';
      hdr.querySelector('.thinking-toggle').textContent = vis ? '▸' : '▾';
    });
  } else {
    const cnt = thinkBlock.querySelector('.step-thinking-content');
    if (cnt) cnt.textContent = text;
  }
}"""

if old_showThinking in content:
    content = content.replace(old_showThinking, new_showThinking)
    print("✅ showThinking 替换成功")
else:
    print("❌ showThinking 未找到!")
    idx = content.find('function showThinking')
    print(f"  位置: {idx}")
    if idx >= 0:
        print(f"  附近内容: {content[idx:idx+200]}")

# =========================================================
# 2. 替换 showInterimText 函数
# =========================================================
old_showInterim = """function showInterimText(text) {
  if (!interimMsgEl || !document.body.contains(interimMsgEl)) {
    const now = new Date();
    const time = now.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    const div = document.createElement('div');
    div.className = 'message assistant interim-message';
    div.dataset.role = 'assistant';
    div.innerHTML = '<div class="msg-avatar">🤖</div><div class="msg-body"><div class="msg-bubble interim-bubble">' + escHtml(text) + '</div><div class="msg-time">' + time + '</div></div>';
    if (finalAnswerEl && document.body.contains(finalAnswerEl)) {
      messagesEl.insertBefore(div, finalAnswerEl);
    } else {
      messagesEl.appendChild(div);
    }
    interimMsgEl = div;
    scrollToBottom();
  } else {
    const bubble = interimMsgEl.querySelector('.msg-bubble');
    if (bubble) bubble.textContent = text;
    scrollToBottom();
  }
}"""

new_showInterim = """function showInterimText(text) {
  setStatus('busy', '处理中...');
  // 将中间文本注入到当前步骤面板中
  const panel = ensureStepPanel();
  if (!panel) return;
  let stepEl = panel.querySelector('.step-progress:last-child');
  if (!stepEl) {
    stepEl = document.createElement('div');
    stepEl.className = 'step-progress';
    stepEl.innerHTML = '<div class="step-header"><span class="step-icon">📋</span><span class="step-label">处理中...</span><span class="step-toggle">▾</span></div><div class="step-detail"></div>';
    panel.appendChild(stepEl);
    const header = stepEl.querySelector('.step-header');
    const detail = stepEl.querySelector('.step-detail');
    header.addEventListener('click', () => {
      const isVisible = detail.style.display !== 'none';
      detail.style.display = isVisible ? 'none' : 'block';
      header.querySelector('.step-toggle').textContent = isVisible ? '▸' : '▾';
    });
  }
  const detail = stepEl.querySelector('.step-detail');
  if (!detail) return;
  
  // 查找或创建 interim-block
  let interimBlock = detail.querySelector('.step-interim');
  if (!interimBlock) {
    interimBlock = document.createElement('div');
    interimBlock.className = 'step-interim';
    interimBlock.innerHTML = '<div class="step-interim-content">' + escHtml(text) + '</div>';
    detail.appendChild(interimBlock);
  } else {
    const cnt = interimBlock.querySelector('.step-interim-content');
    if (cnt) cnt.textContent = text;
  }
}"""

if old_showInterim in content:
    content = content.replace(old_showInterim, new_showInterim)
    print("✅ showInterimText 替换成功")
else:
    print("❌ showInterimText 未找到!")
    idx = content.find('function showInterimText')
    print(f"  位置: {idx}")
    if idx >= 0:
        print(f"  附近内容: {content[idx:idx+200]}")

# =========================================================
# 3. 修改 done 处理：折叠步骤面板而非移除
# =========================================================
old_done_handler = """    case 'done':
      isProcessing = false;
      setStatus('online', '已连接');
      inputEl.disabled = false;
      btnSend.disabled = false;
      document.getElementById('btnAttach').disabled = false;
      inputEl.focus();
      // 1. 立即移除步骤面板
      removeStepPanel();
      // 2. 折叠思考过程（可展开查看）
      collapseThinkingMsg();
      // 3. 折叠中间文本（可展开查看）
      collapseInterimMsg();
      // 4. 确保最终答案可见并滚动到视图
      if (finalAnswerEl && document.body.contains(finalAnswerEl)) {
        setTimeout(() => {
          finalAnswerEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          scrollToBottom();
        }, 50);
      } else {
        // 如果 finalAnswerEl 不存在（极少情况），尝试查找或创建
        const lastAssistant = messagesEl.querySelector('.message.assistant:not(.thinking-message):not(.interim-message)');
        if (lastAssistant) {
          finalAnswerEl = lastAssistant;
          finalAnswerEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      }
      // 5. 清空临时引用
      thinkingMsgEl = null;
      interimMsgEl = null;
      // 6. 滚动到底部
      setTimeout(() => { scrollToBottom(); }, 100);
      // 7. 异步保存会话（不阻塞 UI）
      setTimeout(() => { saveCurrentConv(); }, 200);
      break;"""

new_done_handler = """    case 'done':
      isProcessing = false;
      setStatus('online', '已连接');
      inputEl.disabled = false;
      btnSend.disabled = false;
      document.getElementById('btnAttach').disabled = false;
      inputEl.focus();
      // 1. 折叠步骤面板为「已完成」条（类似WorkBuddy风格）
      collapseStepPanelToDone();
      // 2. 确保最终答案可见并滚动到视图
      if (finalAnswerEl && document.body.contains(finalAnswerEl)) {
        setTimeout(() => {
          finalAnswerEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          scrollToBottom();
        }, 50);
      } else {
        const lastAssistant = messagesEl.querySelector('.message.assistant:not(.thinking-message):not(.interim-message)');
        if (lastAssistant) {
          finalAnswerEl = lastAssistant;
          finalAnswerEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      }
      // 3. 清空临时引用
      thinkingMsgEl = null;
      interimMsgEl = null;
      // 4. 滚动到底部
      setTimeout(() => { scrollToBottom(); }, 100);
      // 5. 异步保存会话（不阻塞 UI）
      setTimeout(() => { saveCurrentConv(); }, 200);
      break;"""

if old_done_handler in content:
    content = content.replace(old_done_handler, new_done_handler)
    print("✅ done handler 替换成功")
else:
    print("❌ done handler 未找到!")
    idx = content.find("case 'done':")
    print(f"  位置: {idx}")
    if idx >= 0:
        print(f"  附近: {content[idx:idx+300]}")

# =========================================================
# 4. 添加 collapseStepPanelToDone 函数（在 collapseStepPanel 后面）
# =========================================================
old_collapsePanel_end = """// 折叠后滚动到消息列表底部，确保最终答案可见
  scrollToBottom();
}"""

new_collapsePanel_end = """// 折叠后滚动到消息列表底部，确保最终答案可见
  scrollToBottom();
}

// WorkBuddy风格：将步骤面板折叠为一个「已完成」条
function collapseStepPanelToDone() {
  const panel = currentStepEl;
  if (!panel || !document.body.contains(panel)) return;
  
  // 保存所有原始内容
  const stepsHtml = panel.innerHTML;
  const stepCount = panel.querySelectorAll('.step-progress').length;
  
  // 清空面板
  panel.innerHTML = '';
  
  // 创建折叠控制条（类似WorkBuddy的「已完成 >」风格）
  const doneBar = document.createElement('div');
  doneBar.className = 'step-progress';
  doneBar.style.marginBottom = '0';
  doneBar.innerHTML = '<div class="step-header" style="padding:10px 14px;cursor:pointer;">' +
    '<span class="step-icon" style="color:var(--success);">✅</span>' +
    '<span class="step-label" style="font-weight:600;flex:1;">已完成</span>' +
    '<span style="color:var(--text-muted);font-size:12px;margin-right:8px;">' + stepCount + ' 步</span>' +
    '<span class="step-toggle" style="color:var(--text-muted);font-size:12px;">▸</span>' +
    '</div>' +
    '<div class="step-detail" style="display:none;border-top:1px solid var(--border-light);padding:6px 14px 10px;">' +
    stepsHtml +
    '</div>';
  
  panel.appendChild(doneBar);
  
  // 点击展开/折叠
  const header = doneBar.querySelector('.step-header');
  const detail = doneBar.querySelector('.step-detail');
  header.addEventListener('click', () => {
    const isVisible = detail.style.display !== 'none';
    detail.style.display = isVisible ? 'none' : 'block';
    header.querySelector('.step-toggle').textContent = isVisible ? '▸' : '▾';
  });
  
  // 滚动到消息列表底部
  scrollToBottom();
}"""

if old_collapsePanel_end in content:
    content = content.replace(old_collapsePanel_end, new_collapsePanel_end)
    print("✅ collapseStepPanelToDone 添加成功")
else:
    print("❌ collapseStepPanel_end 未找到!")
    idx = content.find("scrollToBottom();\n}")
    print(f"  最后出现的 scrollToBottom: {content.rfind('scrollToBottom();')}")

# =========================================================
# 5. 移除不再需要的 collapseThinkingMsg / collapseInterimMsg / expandInterimMsg 引用
#    但保留函数定义以避免引用错误
# =========================================================

# =========================================================
# 6. 修改 thinking/interim 相关消息类型的 CSS 样式注释
# =========================================================

with open('dashboard/index.html', 'w', encoding='utf-8') as f:
    f.write(content)
print("\n✅ 全部写入完成！")
