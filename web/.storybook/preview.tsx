import { definePreview } from "@storybook/react-vite"
import addonDocs from "@storybook/addon-docs"
import { useEffect } from "react"
import { TooltipProvider } from "@/components/ui/tooltip"
import "../src/index.css"

function Themed({ theme, children }: { theme: string; children: React.ReactNode }) {
  useEffect(() => { document.documentElement.classList.toggle("dark", theme === "dark") }, [theme])
  return <div className="bg-background p-6 text-foreground">{children}</div>
}

export default definePreview({
  addons: [addonDocs()],
  globalTypes: {
    theme: { description: "Light or dark", toolbar: { title: "Theme", icon: "mirror", items: ["light", "dark"], dynamicTitle: true } },
  },
  initialGlobals: { theme: "light" },
  decorators: [(Story, ctx) => <TooltipProvider><Themed theme={ctx.globals.theme as string}><Story /></Themed></TooltipProvider>],
  parameters: { layout: "fullscreen", controls: { matchers: { color: /(background|color)$/i } } },
})
