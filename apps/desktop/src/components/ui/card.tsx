import * as React from 'react';
import { cn } from '@/lib/utils';

export function Card({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'rounded-xl border border-zinc-800/90 bg-zinc-900/60 p-4 shadow-sm backdrop-blur',
        className,
      )}
      {...props}
    />
  );
}
