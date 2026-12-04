import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'
const buttonVariants=cva('inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-700 disabled:opacity-40 disabled:pointer-events-none',{variants:{variant:{default:'bg-teal-800 text-white hover:bg-teal-900',outline:'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50',ghost:'text-slate-600 hover:bg-slate-100'},size:{default:'h-10 px-4',sm:'h-8 px-3 text-xs'}},defaultVariants:{variant:'default',size:'default'}})
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>,VariantProps<typeof buttonVariants>{disabledReason?:string}
export const Button=React.forwardRef<HTMLButtonElement,ButtonProps>(({className,variant,size,disabledReason,...props},ref)=>{
 const id=React.useId(),reason=props.disabled?(disabledReason||'Действие пока недоступно. Проверьте параметры этого блока.'):undefined
 const button=<button ref={ref} className={twMerge(clsx(buttonVariants({variant,size}),className))} {...props} title={reason??props.title} aria-describedby={[props['aria-describedby'],reason?id:undefined].filter(Boolean).join(' ')||undefined}/>
 return reason?<span className="button-with-reason" tabIndex={0} role="group" aria-describedby={id} title={reason}>{button}<span className="disabled-reason" id={id}>{reason}</span></span>:button
})
Button.displayName='Button'
