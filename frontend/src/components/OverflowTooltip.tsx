import { useCallback, useEffect, useRef, useState } from "react";
import { Tooltip } from "antd";
import type { ReactNode } from "react";
import type { TooltipProps } from "antd";

/** Show a tooltip with the full text only when the rendered child actually overflows. */
export default function OverflowTooltip({
  text,
  children,
  placement = "top",
  className = "",
}: {
  text: string;
  children: ReactNode;
  placement?: TooltipProps["placement"];
  className?: string;
}) {
  const wrapRef = useRef<HTMLSpanElement>(null);
  const [overflow, setOverflow] = useState(false);
  const [open, setOpen] = useState(false);

  const check = useCallback(() => {
    const node = wrapRef.current?.firstElementChild as HTMLElement | null;
    if (!node) return false;
    const isOverflowing = node.scrollWidth > node.clientWidth + 1;
    setOverflow(isOverflowing);
    if (!isOverflowing) setOpen(false);
    return isOverflowing;
  }, []);

  useEffect(() => {
    check();
    const node = wrapRef.current?.firstElementChild as HTMLElement | null;
    if (!node) return;
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => check()) : null;
    observer?.observe(node);
    window.addEventListener("resize", check);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", check);
    };
  }, [check, text]);

  return (
    <Tooltip
      title={text}
      placement={placement}
      open={overflow && open}
      mouseEnterDelay={0.15}
      onOpenChange={next => {
        if (!next) {
          setOpen(false);
          return;
        }
        const isOverflowing = check();
        setOverflow(isOverflowing);
        setOpen(isOverflowing);
      }}
    >
      <span
        ref={wrapRef}
        className={`overflow-tip${className ? ` ${className}` : ""}`}
        onMouseEnter={check}
      >
        {children}
      </span>
    </Tooltip>
  );
}
