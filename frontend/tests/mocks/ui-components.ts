/**
 * Mock implementations for UI components.
 * These mocks preserve the essential behavior while simplifying rendering for tests.
 */
import React from "react"

export const mockButton = {
  Button: ({ asChild, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { asChild?: boolean; variant?: string; size?: string; children?: React.ReactNode }) =>
    asChild && React.isValidElement(props.children)
      ? React.cloneElement(props.children as React.ReactElement<Record<string, unknown>>, { ...props, children: undefined, ...(props.children as React.ReactElement<Record<string, unknown>>).props })
      : React.createElement("button", props, props.children),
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

const TooltipOpenContext = React.createContext(true)

export const mockTooltip = {
  // Honours a controlled `open` so InfoTooltip's click-to-toggle is testable;
  // uncontrolled tooltips render their content (hover can't be simulated).
  Tooltip: ({ children, open }: { children: React.ReactNode; open?: boolean }) =>
    React.createElement(TooltipOpenContext.Provider, { value: open ?? true }, children),
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => children,
  TooltipContent: ({ children }: { children: React.ReactNode }) =>
    React.useContext(TooltipOpenContext) ? React.createElement("div", { role: "tooltip" }, children) : null,
  TooltipProvider: ({ children }: { children: React.ReactNode }) => children,
}
