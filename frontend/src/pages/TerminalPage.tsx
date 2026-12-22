import SidebarContent from "../components/SidebarContent";
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Button, Dropdown, Input, Modal, Popover, Progress, Select, Tooltip } from "antd";
import type { InputRef } from "antd";
import type { MenuProps } from "antd";
import { DeleteOutlined, EditOutlined, EllipsisOutlined, PlusOutlined, SettingOutlined } from "@ant-design/icons";
import { cancelTerminal, confirmTerminal, deleteTerminalConversation, getModels, listTerminalConversations, newTerminalConversation, proposeTerminal, renameTerminalConversation, terminalCapabilities, terminalConversation, terminalTranscript } from "../api/client";
import type { TerminalTask, TerminalApproval, TerminalConversation, TerminalConversationSummary } from "../api/types";
import TerminalEntry from "../components/TerminalEntry";
import OverflowTooltip from "../components/OverflowTooltip";
import { latestRequest } from "../api/latestRequest";

const ACTIVE = ['planning', 'queued', 'running', 'cancelling'];
const YES = ['y', 'yes', '是', '执行', '确认', 'run'];
const NO = ['n', 'no', '否', '取消', '不'];
const ALL_ACKS: TerminalApproval = { risk_acknowledged: true, high_risk_acknowledged: true, network_acknowledged: true };

export default function TerminalPage() {
  const [tasks, setTasks] = useState<TerminalTask[]>([]);
  const [instruction, setInstruction] = useState(''); const [directory, setDirectory] = useState('.');
  const [models, setModels] = useState<string[]>([]); const [model, setModel] = useState('');
  const [caps, setCaps] = useState<Awaited<ReturnType<typeof terminalCapabilities>> | null>(null);
  const [busy, setBusy] = useState(false); const [notice, setNotice] = useState('');
  const [history, setHistory] = useState<string[]>([]); const [historyIndex, setHistoryIndex] = useState(-1);
  const [conversationId, setConversationId] = useState(''); const [conv, setConv] = useState<TerminalConversation | null>(null);
  const [chats, setChats] = useState<TerminalConversationSummary[]>([]);
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null); const inputRef = useRef<InputRef>(null);
  const stickyRef = useRef(true);
  const selected = useRef('');
  const requests = useRef(latestRequest());

  const select = useCallback((id: string) => {
    requests.current.invalidate();
    selected.current = id;
    setConversationId(id); setTasks([]); setConv(null); setInstruction('');
  }, []);
  const scroll = useCallback((force = false) => { const el = bodyRef.current; if (el && (force || stickyRef.current)) el.scrollTop = el.scrollHeight; }, []);
  const load = useCallback(async () => {
    if (selected.current !== conversationId) return;
    const ticket = requests.current.begin();
    try {
      const list = await listTerminalConversations();
      if (!requests.current.current(ticket)) return;
      setChats(list.conversations);
      if (!conversationId) {
        if (list.conversations.length) select(list.conversations[0].conversation_id);
        else { setTasks([]); setConv(null); }
        return;
      }
      const [data, info] = await Promise.all([terminalTranscript(30, conversationId), terminalConversation(conversationId)]);
      if (!requests.current.current(ticket) || info.conversation_id !== conversationId) return;
      setTasks(data.tasks.filter(task => task.conversation_id === conversationId)); setConv(info); setNotice('');
      requestAnimationFrame(() => scroll());
    } catch (e) { if (requests.current.current(ticket)) setNotice(e instanceof Error ? e.message : '终端记录读取失败'); }
  }, [conversationId, select]);
  const anyActive = tasks.some(t => ACTIVE.includes(t.status));
  useEffect(() => { void load(); return () => requests.current.invalidate(); }, [load]);
  // Follow the newest content whenever it arrives, unless the user scrolled up.
  // Timers + ResizeObserver are used because requestAnimationFrame pauses in background tabs.
  useEffect(() => {
    const el = bodyRef.current; if (!el) return;
    const stick = () => scroll();
    stick();
    const timers = [window.setTimeout(stick, 60), window.setTimeout(stick, 300)];
    const observer = new ResizeObserver(stick);
    observer.observe(el);
    return () => { timers.forEach(id => window.clearTimeout(id)); observer.disconnect(); };
  }, [tasks, scroll]);
  useEffect(() => {
    if (!anyActive) return;
    let stopped = false;
    const poll = async () => { await load(); if (!stopped) timer = window.setTimeout(poll, 1500); };
    let timer = window.setTimeout(poll, 1500);
    return () => { stopped = true; clearTimeout(timer); };
  }, [anyActive, load]);
  useEffect(() => {
    void Promise.all([getModels(), terminalCapabilities()])
      .then(([m, c]) => { setModels(m.available.map(x => x.name)); setModel(m.available.some(x => x.name === m.llm) ? m.llm : m.available[0]?.name || ''); setCaps(c); })
      .catch(e => setNotice(e.message));
  }, []);

  const startNew = async () => {
    setBusy(true);
    try {
      const info = await newTerminalConversation(); select(info.conversation_id); setConv(info);
      setChats((await listTerminalConversations()).conversations); setNotice(''); scroll(true);
    } catch (e) { setNotice(e instanceof Error ? e.message : '新开对话失败'); }
    finally { setBusy(false); inputRef.current?.focus(); }
  };
  const switchTo = async (id: string) => {
    if (id === conversationId || busy) return;
    select(id); setNotice(''); stickyRef.current = true;
  };
  const refreshChats = async () => {
    setChats((await listTerminalConversations()).conversations);
  };
  const submitRename = async () => {
    const id = renaming?.id;
    const trimmed = renaming?.value.trim();
    setRenaming(null);
    if (!id || !trimmed) return;
    try { await renameTerminalConversation(id, trimmed); await refreshChats(); }
    catch (e) { setNotice(e instanceof Error ? e.message : '重命名失败'); }
  };
  const removeChat = async (id: string) => {
    if (busy) return;
    try {
      await deleteTerminalConversation(id);
      const remaining = (await listTerminalConversations()).conversations;
      setChats(remaining); setNotice('');
      if (id === conversationId) {
        setTasks([]); setConv(null); setInstruction(''); setHistory([]); setHistoryIndex(-1);
        select(remaining[0]?.conversation_id || '');
      }
    } catch (e) { setNotice(e instanceof Error ? e.message : '删除失败'); }
  };
  const owns = (task: TerminalTask) => !!selected.current && task.conversation_id === selected.current;
  const merge = (next: TerminalTask) => { if (owns(next)) setTasks(prev => prev.some(t => t.task_id === next.task_id) ? prev.map(t => t.task_id === next.task_id ? next : t) : [...prev, next]); };
  const approve = async (task: TerminalTask) => {
    if (!owns(task) || busy) return;
    setBusy(true);
    try { merge(await confirmTerminal(task.task_id, next_hash(task), ALL_ACKS)); setNotice(''); }
    catch (e) { setNotice(e instanceof Error ? e.message : '确认失败'); }
    finally { setBusy(false); void load(); inputRef.current?.focus(); }
  };
  const stop = async (task: TerminalTask) => {
    if (!owns(task) || busy) return;
    setBusy(true);
    try { merge(await cancelTerminal(task.task_id)); setNotice(''); }
    catch (e) { setNotice(e instanceof Error ? e.message : '取消失败'); }
    finally { setBusy(false); void load(); }
  };
  const replan = async (task: TerminalTask) => {
    if (!owns(task) || busy) return;
    setBusy(true);
    try { merge(await proposeTerminal(task.instruction, task.model || model, task.relative_dir || '.', conversationId || undefined)); scroll(true); setNotice(''); }
    catch (e) { setNotice(e instanceof Error ? e.message : '重新规划失败'); }
    finally { setBusy(false); void load(); }
  };
  const waiting = [...tasks].reverse().find(t => t.status === 'awaiting_confirmation');
  const submit = async () => {
    const text = instruction.trim(); if (!text || busy || (conversationId && conv?.conversation_id !== conversationId)) return;
    if (waiting) {
      const answer = text.toLowerCase();
      if (YES.includes(answer)) { setInstruction(''); await approve(waiting); return; }
      if (NO.includes(answer)) { setInstruction(''); await stop(waiting); return; }
      setNotice('当前有待确认的计划：输入 y 执行、n 取消。想换需求请先取消这份计划。'); return;
    }
    if (!model) { setNotice('本机暂无可用模型'); return; }
    setBusy(true);
    try {
      let id = conversationId;
      if (!id) { const created = await newTerminalConversation(); id = created.conversation_id; select(id); setConv(created); }
      merge(await proposeTerminal(text, model, directory, id)); setHistory(h => [...h, text].slice(-50)); setHistoryIndex(-1); setInstruction(''); setNotice(''); scroll(true);
    } catch (e) { setNotice(e instanceof Error ? e.message : '规划失败'); }
    finally { setBusy(false); inputRef.current?.focus(); }
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowUp' && history.length) { event.preventDefault(); const next = historyIndex < 0 ? history.length - 1 : Math.max(0, historyIndex - 1); setHistoryIndex(next); setInstruction(history[next] || ''); }
    if (event.key === 'ArrowDown' && historyIndex >= 0) { event.preventDefault(); const next = historyIndex + 1; if (next >= history.length) { setHistoryIndex(-1); setInstruction(''); } else { setHistoryIndex(next); setInstruction(history[next] || ''); } }
  };
  const convTitle = chats.find(c => c.conversation_id === conversationId)?.title || '新对话';

  const chatMenu = (id: string): MenuProps => ({
    items: [
      { key: 'rename', icon: <EditOutlined />, label: '重命名' },
      { type: 'divider' },
      { key: 'delete', icon: <DeleteOutlined />, label: '删除', danger: true },
    ],
    onClick: ({ key, domEvent }) => {
      domEvent.stopPropagation();
      if (key === 'rename') setRenaming({ id, value: chats.find(c => c.conversation_id === id)?.title ?? '' });
      if (key === 'delete') void removeChat(id);
    },
  });

  const settings = (
    <div className="terminal-settings">
      <span className="settings-label">模型</span>
      <Select aria-label="终端模型" value={model || undefined} placeholder="无模型" onChange={setModel} style={{ width: 160 }}
        options={models.map(m => ({ value: m, label: m }))} />
      <span className="settings-label">相对目录</span>
      <Input aria-label="终端相对目录" maxLength={240} value={directory} onChange={e => setDirectory(e.target.value)} placeholder="相对目录" style={{ width: 160 }} />
    </div>
  );

  return <section className="console-page">
    <SidebarContent><aside className="console-chats">
      <div className="console-chats-head">
        <span className="list-label">最近</span>
      </div>
      <div className="console-chats-list">
        {chats.map(item => (
          <div key={item.conversation_id} className={`console-chat${item.conversation_id === conversationId ? ' active' : ''}`}>
            <OverflowTooltip text={`${item.title} · ${item.task_count} 条记录`} placement="right" className="console-chat-tip">
              <button type="button" className="console-chat-open" onClick={() => void switchTo(item.conversation_id)}>
                <span className="console-chat-title">{item.title}</span>
                <span className="console-chat-meta">{item.task_count} 条 · {shortTime(item.updated_at)}</span>
              </button>
            </OverflowTooltip>
            <Dropdown menu={chatMenu(item.conversation_id)} trigger={['click']} placement="bottomRight">
              <Button className="conversation-more" type="text" size="small" aria-label="会话操作" disabled={busy} icon={<EllipsisOutlined />} />
            </Dropdown>
          </div>
        ))}
        {!chats.length && <p className="t-dim">还没有对话，直接在右侧提问开始。</p>}
      </div>
    </aside></SidebarContent>

    <div className="terminal-window">
      <div className="terminal-titlebar">
        <Tooltip title="新开终端对话">
          <Button type="text" aria-label="新开终端对话" disabled={busy} icon={<PlusOutlined />} onClick={() => void startNew()} />
        </Tooltip>
        <div className="work-title"><OverflowTooltip text={convTitle} className="work-title-tip"><strong>{convTitle}</strong></OverflowTooltip><small>本地 AI 终端 · 改动按需确认</small></div>
        <Popover open={settingsOpen} onOpenChange={setSettingsOpen} trigger="click" placement="bottomRight" content={settings} arrow={false}>
          <Button type="text" aria-label="终端设置" icon={<SettingOutlined />} />
        </Popover>
      </div>
      <div className="terminal-body" ref={bodyRef} onScroll={() => { const el = bodyRef.current; if (el) stickyRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140; }}>
        {!tasks.length && <div className="t-empty">
          <p>这是一个本地 AI 终端。用自然语言描述需求，AI 生成真实命令；只读查询直接执行，会改动文件或系统设置的才让你确认。</p>
          <p className="t-dim">例如：查看电脑内存 · 统计仓库文件数量 · 运行项目测试 · 检查 8092 端口</p>
        </div>}
        {tasks.map(task => <div key={task.task_id} id={`terminal-${task.task_id}`}><TerminalEntry task={task} busy={busy} onConfirm={() => void approve(task)} onCancel={() => void stop(task)} onReplan={() => void replan(task)} /></div>)}
        {notice && <p className="t-fail" role="alert">{notice}</p>}
      </div>
      {waiting && <div className="t-pending-bar">有待确认的计划：在下方输入 <kbd>y</kbd> 执行、<kbd>n</kbd> 取消，或点上方按钮</div>}
      <form className={`terminal-prompt ${waiting ? 'awaiting' : ''}`} onSubmit={event => { event.preventDefault(); void submit(); }}>
        <span className="ps1"><b>❯</b></span>
        <Input
          ref={inputRef}
          aria-label="终端对话输入"
          variant="borderless"
          autoComplete="off"
          spellCheck={false}
          placeholder={waiting ? '待确认：输入 y 执行 / n 取消' : busy ? '处理中…' : '用自然语言描述你想在终端做的事，回车发送'}
          value={instruction}
          disabled={busy || Boolean(conversationId && conv?.conversation_id !== conversationId)}
          onChange={e => setInstruction(e.target.value)}
          onKeyDown={onKeyDown}
        />
      </form>
      <footer className="terminal-foot">
        <span>{caps?.workspace || '读取工作区…'}</span>
        {conv ? <span className="t-usage" title={`模型窗口 ${conv.budget_bytes} 字节：固定提示 ${conv.system_bytes} + 实际送入历史 ${conv.history_bytes}${conv.raw_history_bytes > conv.history_bytes ? `（原始历史 ${conv.raw_history_bytes}，已按预算截断）` : ''}`}>
          上下文 {kb(conv.used_bytes)} / {kb(conv.budget_bytes)}（{conv.percent}%）· 历史 {conv.turns}/{conv.raw_turns} 轮 · 剩 {kb(conv.remaining_bytes)}
        </span> : <span>读取上下文用量…</span>}
        <span>生成式命令 · 只读自动执行 · 改动才确认 · 非交互式 PTY · 计划 10 分钟有效</span>
      </footer>
    </div>

    <aside className="console-summary">
      <header className="summary-heading">对话摘要</header>
      <div className="summary-block">
        <h3>问题目录</h3>
        {tasks.length === 0 && <p className="summary-sub">还没有提问。</p>}
        {tasks.map((t, i) => (
          <OverflowTooltip key={t.task_id} text={`${i + 1}. ${t.instruction}`} placement="left" className="question-tip">
            <button className="question-link"
              onClick={() => document.getElementById(`terminal-${t.task_id}`)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
              {i + 1}. {t.instruction}
            </button>
          </OverflowTooltip>
        ))}
      </div>
      <div className="summary-block">
        <h3>上下文</h3>
        {conv ? <>
          <Progress percent={conv.percent} showInfo={false} size="small" status={conv.percent > 85 ? 'exception' : 'normal'} />
          <p className="summary-line">{kb(conv.used_bytes)} / {kb(conv.budget_bytes)}（{conv.percent}%）</p>
          <p className="summary-sub">固定提示 {kb(conv.system_bytes)} · 历史 {conv.turns}/{conv.raw_turns} 轮</p>
          <p className="summary-sub">剩余 {kb(conv.remaining_bytes)}{conv.raw_history_bytes > conv.history_bytes ? ` · 原始历史 ${kb(conv.raw_history_bytes)}，已裁剪` : ''}</p>
        </> : <p className="summary-sub">读取中…</p>}
      </div>
      <div className="summary-block">
        <h3>当前对话</h3>
        <p className="summary-line">{convTitle}</p>
        <p className="summary-sub">{tasks.length} 条记录 · 模型 {model || '未选择'}</p>
        <p className="summary-sub">目录 {directory}</p>
      </div>
      <div className="summary-block">
        <h3>最近执行</h3>
        {[...tasks].reverse().slice(0, 5).map(task => <div key={task.task_id} className="summary-task">
          <span className={`summary-dot ${task.status}`} />
          <span className="summary-task-text">{task.instruction}</span>
        </div>)}
        {!tasks.length && <p className="summary-sub">本对话还没有执行记录。</p>}
      </div>
      <div className="summary-block">
        <h3>策略</h3>
        <p className="summary-sub">只读查询直接执行；改动文件、装软件、联网需确认。计划 10 分钟内有效，最多 4 步。</p>
      </div>
    </aside>

    <Modal open={!!renaming} title="重命名会话" okText="保存" cancelText="取消"
      onCancel={() => setRenaming(null)} onOk={() => void submitRename()} destroyOnClose>
      <Input autoFocus value={renaming?.value ?? ''} maxLength={80}
        onChange={e => setRenaming(r => r && { ...r, value: e.target.value })}
        onPressEnter={() => void submitRename()} />
    </Modal>
  </section>;
}

function shortTime(iso: string) {
  const d = new Date(iso); const now = new Date();
  if (d.toDateString() === now.toDateString()) return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  return `${d.getMonth() + 1}/${d.getDate()}`;
}
function kb(bytes: number) { return `${(bytes / 1024).toFixed(1)}K`; }
function next_hash(task: TerminalTask) { return task.plan_hash || ''; }
