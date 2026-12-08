// Crownlab's own title bar (the window has no Windows frame): name in text, drag to move, double-click to maximize,
// and four real window buttons. It takes the theme's colours, so it is white with dark buttons in light mode and dark
// with light buttons in dark mode. Thin edges around the page resize the window. Outside the app (tests, Storybook)
// the bar is drawn but the buttons are off: there is no window to move.
import { useEffect, useState, type ReactNode } from "react"
import { Crown, Maximize2, Minimize2, Minus, Square, Copy, X } from "lucide-react"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { call, inApp, onWindow, type WindowState } from "@/lib/bridge"
import { cn } from "@/lib/utils"

const NAME = "Crownlab"

export function useWindowState() {
  const [w, setW] = useState<WindowState>({ maximized: false, fullscreen: false, minimized: false, active: true, title: NAME })
  useEffect(() => {
    if (!inApp()) return
    call<WindowState>("win_state").then(setW).catch(() => {})
    const off = onWindow(setW)
    return () => { off() }
  }, [])
  return w
}

function WinButton({ label, onClick, danger, children, disabled }: { label: string; onClick: () => void; danger?: boolean; children: ReactNode; disabled?: boolean }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button type="button" aria-label={label} onClick={onClick} disabled={disabled}
          onDoubleClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}
          className={cn("inline-flex h-full w-[46px] items-center justify-center text-foreground/80 transition-colors outline-none",
            "hover:bg-foreground/[0.08] focus-visible:bg-foreground/[0.10] disabled:pointer-events-none disabled:opacity-40 [&_svg]:size-[15px]",
            danger && "hover:bg-[#c42b1c] hover:text-white focus-visible:bg-[#c42b1c] focus-visible:text-white")}>
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  )
}

export function TitleBar({ children }: { children?: ReactNode }) {
  const w = useWindowState()
  const app = inApp()
  const run = (name: string) => () => { call(name).catch(() => {}) }
  return (
    <div className="flex h-9 shrink-0 select-none items-stretch border-b border-sidebar-border bg-sidebar text-sidebar-foreground"
      data-testid="titlebar">
      <div className="flex min-w-0 flex-1 items-center gap-3 pl-4"
        onMouseDown={(e) => { if (e.button === 0 && app && e.detail === 1) call("win_move").catch(() => {}) }}
        onDoubleClick={() => { if (app) call("win_max").catch(() => {}) }}>
        <Crown aria-hidden className="size-4 text-primary" />
        <span className="text-[13px] font-semibold tracking-[0.01em]">{NAME}</span>
        {children}
      </div>
      <div className="flex items-stretch" role="group" aria-label="Window">
        <WinButton label={w.fullscreen ? "Exit full screen (F11)" : "Full screen (F11)"} onClick={run("win_fullscreen")} disabled={!app}>
          {w.fullscreen ? <Minimize2 /> : <Maximize2 />}
        </WinButton>
        <WinButton label="Minimize" onClick={run("win_min")} disabled={!app || w.fullscreen}><Minus /></WinButton>
        <WinButton label={w.maximized ? "Restore" : "Maximize"} onClick={run("win_max")} disabled={!app}>
          {w.maximized ? <Copy className="-scale-x-100" /> : <Square />}
        </WinButton>
        <WinButton label="Close" onClick={run("win_close")} danger disabled={!app}><X /></WinButton>
      </div>
    </div>
  )
}

/** Invisible edges and corners that start a system resize (normal windows only). */
export function ResizeEdges() {
  const w = useWindowState()
  if (!inApp() || w.maximized || w.fullscreen) return null
  const zones: { edges: string[]; cls: string }[] = [
    { edges: ["top"], cls: "top-0 left-2 right-2 h-[5px] cursor-ns-resize" },
    { edges: ["bottom"], cls: "bottom-0 left-2 right-2 h-[5px] cursor-ns-resize" },
    { edges: ["left"], cls: "left-0 top-2 bottom-2 w-[5px] cursor-ew-resize" },
    { edges: ["right"], cls: "right-0 top-2 bottom-2 w-[5px] cursor-ew-resize" },
    { edges: ["top", "left"], cls: "top-0 left-0 size-2.5 cursor-nwse-resize" },
    { edges: ["bottom", "right"], cls: "bottom-0 right-0 size-2.5 cursor-nwse-resize" },
    { edges: ["top", "right"], cls: "top-0 right-0 size-2.5 cursor-nesw-resize" },
    { edges: ["bottom", "left"], cls: "bottom-0 left-0 size-2.5 cursor-nesw-resize" },
  ]
  return (
    <>
      {zones.map((z) => (
        <div key={z.edges.join("-")} aria-hidden className={cn("fixed z-[100]", z.cls)}
          onMouseDown={(e) => { if (e.button === 0) { e.preventDefault(); call("win_resize", z.edges).catch(() => {}) } }} />
      ))}
    </>
  )
}
