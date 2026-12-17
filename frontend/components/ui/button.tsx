import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { twMerge } from "tailwind-merge";
const style = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed text-sm px-4 h-10 whitespace-nowrap",
  {
    variants: {
      variant: {
        primary: "bg-blue-600 text-white hover:bg-blue-700",
        secondary:
          "bg-white border border-slate-200 text-slate-800 hover:bg-slate-50",
        danger: "bg-red-600 text-white hover:bg-red-700",
        ghost: "hover:bg-slate-100 text-slate-600",
      },
    },
    defaultVariants: { variant: "primary" },
  },
);
export function Button({
  className,
  variant,
  asChild,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof style> & { asChild?: boolean }) {
  const C = asChild ? Slot : "button";
  return <C className={twMerge(style({ variant }), className)} {...props} />;
}
