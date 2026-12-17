import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"
import { FOCUS_RING } from "@/lib/theme"

const buttonVariants = cva(
  cn(
    "inline-flex items-center justify-center gap-2 rounded-md text-sm font-medium transition-all duration-200 disabled:pointer-events-none disabled:opacity-40 cursor-pointer select-none",
    FOCUS_RING
  ),
  {
    variants: {
      variant: {
        default:
          "bg-purple-600 text-white hover:bg-purple-500 shadow-purple-glow hover:shadow-purple-glow active:scale-95",
        secondary:
          "bg-bg-elevated text-text-primary border border-bg-border hover:border-purple-600/50 hover:bg-bg-card",
        ghost: "text-text-secondary hover:text-text-primary hover:bg-bg-elevated",
        destructive:
          "bg-danger-600/20 text-danger-400 border border-danger-600/30 hover:bg-danger-600/30",
        green:
          "bg-green-500 text-bg-base font-semibold hover:bg-green-400 shadow-green-glow active:scale-95",
        outline:
          "border border-purple-600/50 text-purple-300 hover:bg-purple-600/10 hover:border-purple-500",
        link: "text-purple-400 underline-offset-4 hover:underline p-0 h-auto",
      },
      size: {
        default: "h-9 px-4 py-2 max-md:min-h-11",
        xs: "h-6 px-2 text-xs",
        sm: "h-7 px-3 text-xs max-md:min-h-11",
        lg: "h-11 px-6 text-base",
        icon: "h-9 w-9 max-md:min-h-11 max-md:min-w-11",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  /** Render the child element (a `<Link>`, an `<a>`) with button styling. */
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button"
    return <Comp ref={ref} className={cn(buttonVariants({ variant, size, className }))} {...props} />
  }
)
Button.displayName = "Button"

export { Button, buttonVariants }
