import { useEffect, useState } from "react";
import { Button } from "antd";
import type { ProbeEvent } from "../api/providers";

export type ProbeState = {
  model?: string;
  started: number;
  times: Partial<Record<ProbeEvent["stage"], number>>;
  finished?: number;
  cancelled?: boolean;
  error?: string;
};

function duration(ms: number) {
  return ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(2) + " 秒";
}

export function ProbeStatus({ state, cancel }: { state: ProbeState; cancel: () => void }) {
  const { model, times, started, finished, error, cancelled } = state;
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (finished !== undefined) return;
    const timer = setInterval(() => setElapsed(Math.round(performance.now() - started)), 200);
    return () => clearInterval(timer);
  }, [started, finished]);
  const running = finished === undefined;
  const title = cancelled ? "已停止等待" : error ? "验证失败" : !running ?
    (model ? "连接成功 · 流式回复完整" : "已获取模型列表") :
    times.content !== undefined ? "正在接收流式回复…" :
    times.headers !== undefined ? (model ? "正在等待首字…" : "正在读取模型列表…") :
    "正在等待服务响应…";
  return <div className={'probe-status ' + (error ? 'failed' : !running && !cancelled ? 'passed' : '')}>
    <div className="row-gap">
      <strong role="status">{title}</strong>
      <span>{duration(finished ?? elapsed)}</span>
      {running && <Button size="small" className="push-right" onClick={cancel}>取消</Button>}
    </div>
    <div>{model || "模型目录"}
      {times.headers !== undefined && <> · 响应头 {duration(times.headers)}</>}
      {times.content !== undefined && <> · 首字 {duration(times.content)}</>}
      {times.ok_reply !== undefined && !error && !cancelled && <> · 回复 OK</>}
    </div>
    {error && <div role="alert">{error}</div>}
    {cancelled && model && <div>已发送的请求仍可能计费。</div>}
  </div>;
}
