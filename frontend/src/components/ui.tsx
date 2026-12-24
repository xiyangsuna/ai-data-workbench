/* shadcn/ui 风格组件（源码进仓、Radix 原语 + Tailwind + cva），按 shadcn 官方模式手写适配本项目 token */
import * as React from 'react'
import * as SelectPrimitive from '@radix-ui/react-select'
import * as ProgressPrimitive from '@radix-ui/react-progress'
import * as SeparatorPrimitive from '@radix-ui/react-separator'
import { cva, type VariantProps } from 'class-variance-authority'
import { Check, ChevronDown } from 'lucide-react'
import { cn } from '../lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-[13px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/60 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0',
  { variants: { variant: {
      default: 'bg-neutral-900 text-white shadow-sm hover:bg-neutral-700',
      secondary: 'bg-white text-neutral-800 border border-neutral-200 shadow-sm hover:bg-neutral-50',
      ghost: 'text-neutral-600 hover:bg-neutral-100 hover:text-neutral-900',
    }, size: { default: 'h-8 px-3', sm: 'h-7 px-2.5 text-xs', icon: 'h-8 w-8' } },
    defaultVariants: { variant: 'default', size: 'default' } })
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {}
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(({ className, variant, size, ...p }, ref) =>
  <button ref={ref} className={cn(buttonVariants({ variant, size }), className)} {...p} />)
Button.displayName = 'Button'

export function Badge({ className, tone = 'gray', ...p }: React.HTMLAttributes<HTMLSpanElement> & { tone?: 'green'|'red'|'blue'|'gray'|'amber' }) {
  const tones = { green: 'bg-emerald-50 text-emerald-700 ring-emerald-200', red: 'bg-red-50 text-red-700 ring-red-200',
    blue: 'bg-blue-50 text-blue-700 ring-blue-200', amber: 'bg-amber-50 text-amber-700 ring-amber-200',
    gray: 'bg-neutral-100 text-neutral-600 ring-neutral-200' }
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-px text-[11.5px] font-medium leading-5 ring-1 ring-inset', tones[tone], className)} {...p} />
}

export function Card({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('rounded-[10px] border border-neutral-200/90 bg-white shadow-[0_1px_2px_rgba(16,24,40,.04)]', className)} {...p} />
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn('animate-pulse rounded-md bg-neutral-100', className)} />
}

export function Separator({ className }: { className?: string }) {
  return <SeparatorPrimitive.Root className={cn('h-px w-full bg-neutral-200/80', className)} />
}

export function Progress({ value, className }: { value: number; className?: string }) {
  return (
    <ProgressPrimitive.Root value={value} className={cn('relative h-1.5 w-full overflow-hidden rounded-full bg-neutral-100', className)}>
      <ProgressPrimitive.Indicator className="h-full bg-neutral-900 transition-transform duration-500 ease-out"
        style={{ transform: `translateX(-${100 - Math.min(100, Math.max(0, value))}%)` }} />
    </ProgressPrimitive.Root>
  )
}

/* Radix Select（shadcn Select 模式）：value 用 __all__ 哨兵表示「全部」，对外仍是空串 */
export function FilterSelect({ value, onChange, options, ariaLabel }: {
  value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; ariaLabel: string
}) {
  return (
    <SelectPrimitive.Root value={value === '' ? '__all__' : value}
      onValueChange={(v) => onChange(v === '__all__' ? '' : v)}>
      <SelectPrimitive.Trigger aria-label={ariaLabel}
        className="flex h-8 min-w-[132px] items-center justify-between gap-2 rounded-md border border-neutral-200 bg-white px-2.5 text-[13px] shadow-sm transition-colors hover:bg-neutral-50 focus:outline-none focus:ring-2 focus:ring-indigo-500/50 data-[state=open]:ring-2 data-[state=open]:ring-indigo-500/50">
        <SelectPrimitive.Value />
        <SelectPrimitive.Icon><ChevronDown className="size-3.5 text-neutral-400" /></SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content position="popper" sideOffset={4}
          className="z-50 max-h-72 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-neutral-200 bg-white p-1 shadow-[0_12px_32px_-12px_rgba(16,24,40,.18)]">
          <SelectPrimitive.Viewport>
            {options.map((o) => (
              <SelectPrimitive.Item key={o.value || '__all__'} value={o.value === '' ? '__all__' : o.value}
                className="relative flex cursor-pointer select-none items-center rounded-md py-1.5 pl-7 pr-2 text-[13px] outline-none data-[highlighted]:bg-neutral-100 data-[state=checked]:font-medium">
                <span className="absolute left-2 flex size-3.5 items-center justify-center">
                  <SelectPrimitive.ItemIndicator><Check className="size-3.5" /></SelectPrimitive.ItemIndicator>
                </span>
                <SelectPrimitive.ItemText>{o.label}</SelectPrimitive.ItemText>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  )
}
