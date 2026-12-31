import { useEffect, useRef, useState } from "react";
import type { CSSProperties, KeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { Button, Menu, Tooltip } from "antd";
import {
  AuditOutlined,
  ApiOutlined,
  BookOutlined,
  CodeOutlined,
  DatabaseOutlined,
  GlobalOutlined,
  HistoryOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import type { MenuProps } from "antd";
import ChatPage from "./pages/ChatPage";
import DocumentsPage from "./pages/DocumentsPage";
import RunsPage from "./pages/RunsPage";
import JobsPage from "./pages/JobsPage";
import TerminalPage from "./pages/TerminalPage";
import BrowserPage from "./pages/BrowserPage";
import MemoryPage from "./pages/MemoryPage";
import PrecheckPage from "./pages/PrecheckPage";
import ProvidersPage from "./pages/ProvidersPage";

const NAV: MenuProps["items"] = [
  { key: "/", icon: <MessageOutlined />, label: "对话" },
  { key: "/documents", icon: <DatabaseOutlined />, label: "知识库" },
  { key: "/precheck", icon: <AuditOutlined />, label: "材料预审" },
  { key: "/terminal", icon: <CodeOutlined />, label: "AI终端" },
  { key: "/browser", icon: <GlobalOutlined />, label: "浏览器读取" },
  { key: "/memory", icon: <BookOutlined />, label: "项目记忆" },
  { key: "/jobs", icon: <UnorderedListOutlined />, label: "任务中心" },
  { key: "/runs", icon: <HistoryOutlined />, label: "执行记录" },
  { key: "/providers", icon: <ApiOutlined />, label: "模型服务" },
];

const TITLES: Record<string, string> = {
  "/": "对话",
  "/documents": "知识库",
  "/precheck": "材料预审 · 实验",
  "/terminal": "AI终端 · 实验",
  "/browser": "浏览器读取 · 实验",
  "/memory": "项目记忆",
  "/jobs": "任务中心",
  "/runs": "执行记录",
  "/providers": "模型服务",
};

const SIDEBAR_WIDTH_KEY = "local-agent-sidebar-width";
const SIDEBAR_MIN_WIDTH = 168;
const SIDEBAR_MAX_WIDTH = 380;
const SIDEBAR_DEFAULT_WIDTH = 216;

function clampSidebarWidth(value: number): number {
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(value)));
}

function loadSidebarWidth(): number {
  if (typeof window === "undefined") return SIDEBAR_DEFAULT_WIDTH;
  try {
    const raw = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
    const maxForViewport = Math.max(SIDEBAR_MIN_WIDTH, Math.min(SIDEBAR_MAX_WIDTH, window.innerWidth - 260));
    if (Number.isFinite(raw) && raw > 0) return Math.min(clampSidebarWidth(raw), maxForViewport);
  } catch {
    /* localStorage can be unavailable in restricted contexts. */
  }
  return SIDEBAR_DEFAULT_WIDTH;
}

export default function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(() =>
    typeof window !== "undefined" && window.matchMedia("(max-width: 760px)").matches,
  );
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const onChange = (event: MediaQueryListEvent) => setCollapsed(event.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  const [sidebarWidth, setSidebarWidth] = useState(loadSidebarWidth);
  const [resizing, setResizing] = useState(false);
  const resizeRef = useRef<{ startX: number; startWidth: number } | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(sidebarWidth));
    } catch {
      /* Ignore storage restrictions; width still persists for this session. */
    }
  }, [sidebarWidth]);

  useEffect(() => {
    if (!resizing) return;
    const previousCursor = document.body.style.cursor;
    const previousSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    const onMove = (event: PointerEvent) => {
      const drag = resizeRef.current;
      if (!drag) return;
      setSidebarWidth(clampSidebarWidth(drag.startWidth + event.clientX - drag.startX));
    };
    const stop = () => {
      resizeRef.current = null;
      setResizing(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousSelect;
    };
  }, [resizing]);

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (collapsed) return;
    event.preventDefault();
    resizeRef.current = { startX: event.clientX, startWidth: sidebarWidth };
    setResizing(true);
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const handleResizeKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setSidebarWidth(value => clampSidebarWidth(value - 16));
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setSidebarWidth(value => clampSidebarWidth(value + 16));
    } else if (event.key === "Home") {
      event.preventDefault();
      setSidebarWidth(SIDEBAR_MIN_WIDTH);
    } else if (event.key === "End") {
      event.preventDefault();
      setSidebarWidth(SIDEBAR_MAX_WIDTH);
    }
  };

  const selected = location.pathname === "/" ? "/" : `/${location.pathname.split("/")[1]}`;

  return (
    <div className={`layout${collapsed ? " sidebar-collapsed" : ""}`}
      style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}>
      <aside className="sidebar" aria-label="主导航">
        <div className="brand-row">
          {!collapsed && <span className="brand">local-agent</span>}
          <Tooltip title={collapsed ? "展开导航" : "收起导航"} placement="right">
            <Button
              className="sidebar-toggle"
              type="text"
              size="small"
              aria-label={collapsed ? "展开导航" : "收起导航"}
              aria-expanded={!collapsed}
              onClick={() => setCollapsed(value => !value)}
              icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            />
          </Tooltip>
        </div>
        {!collapsed && <span className="brand-sub">本地优先 · 离线可用</span>}
        <Menu
          mode="inline"
          inlineCollapsed={collapsed}
          selectedKeys={[selected]}
          items={NAV}
          onClick={({ key }) => navigate(key)}
          aria-label="主导航菜单"
        />
        <div id="sidebar-conversations" className="sidebar-conversations" />
        <div className="side-user">
          <span className="side-avatar">L</span>
          {!collapsed && (
            <span className="side-user-text">
              <b>本机</b>
              <small>无需登录</small>
            </span>
          )}
        </div>
        {!collapsed && (
          <div
            className={`sidebar-resizer${resizing ? " resizing" : ""}`}
            role="separator"
            aria-orientation="vertical"
            aria-label="调整侧边栏宽度"
            aria-valuemin={SIDEBAR_MIN_WIDTH}
            aria-valuemax={SIDEBAR_MAX_WIDTH}
            aria-valuenow={sidebarWidth}
            title="拖动调整侧边栏宽度，双击恢复默认"
            tabIndex={0}
            onPointerDown={startResize}
            onDoubleClick={() => setSidebarWidth(SIDEBAR_DEFAULT_WIDTH)}
            onKeyDown={handleResizeKey}
          />
        )}
      </aside>
      <main className="content" aria-label={TITLES[selected] || "工作台"}>
        <Routes>
          <Route path="/" element={<ChatPage />} />
          <Route path="/terminal" element={<TerminalPage />} />
          <Route path="/providers" element={<ProvidersPage />} />
          <Route path="/browser" element={<BrowserPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/precheck" element={<PrecheckPage />} />
          <Route path="/precheck/rules" element={<PrecheckPage />} />
          <Route path="/rules" element={<Navigate to="/precheck/rules" replace />} />
          <Route path="/runs" element={<RunsPage />} />
        </Routes>
      </main>
    </div>
  );
}
