/**
 * Mock implementations for UI components.
 * These mocks preserve the essential behavior while simplifying rendering for tests.
 */
import React from "react"

export const mockButton = {
  Button: (props: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: string; size?: string; children?: React.ReactNode }) =>
    React.createElement("button", props, props.children),
}

export const mockDialog = {
  Dialog: ({ open, children }: { open?: boolean; children: React.ReactNode }) =>
    open ? React.createElement("div", { role: "dialog" }, children) : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  DialogHeader: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  DialogTitle: ({ children }: { children: React.ReactNode }) => React.createElement("h2", null, children),
  DialogDescription: ({ children }: { children: React.ReactNode }) => React.createElement("p", null, children),
  DialogFooter: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
}

export const mockSelect = {
  Select: ({ children, onValueChange }: { children: React.ReactNode; onValueChange?: (value: string) => void }) =>
    React.createElement("select", { onChange: (e: React.ChangeEvent<HTMLSelectElement>) => onValueChange?.(e.target.value) }, children),
  SelectTrigger: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  SelectValue: ({ placeholder }: { placeholder?: string }) => React.createElement("span", null, placeholder),
  SelectContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("option", { value }, children),
}

export const mockTabs = {
  Tabs: ({ children, defaultValue }: { children: React.ReactNode; defaultValue?: string }) =>
    React.createElement("div", { "data-default-value": defaultValue }, children),
  TabsList: ({ children }: { children: React.ReactNode }) => React.createElement("div", { role: "tablist" }, children),
  TabsTrigger: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("button", { role: "tab", "data-value": value }, children),
  TabsContent: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("div", { role: "tabpanel", "data-value": value }, children),
}

export const mockTooltip = {
  Tooltip: ({ children }: { children: React.ReactNode }) => children,
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => children,
  TooltipContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", { role: "tooltip" }, children),
  TooltipProvider: ({ children }: { children: React.ReactNode }) => children,
}
