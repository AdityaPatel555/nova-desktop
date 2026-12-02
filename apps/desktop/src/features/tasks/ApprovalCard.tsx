import { AlertTriangle, Check, ShieldAlert, X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import type { PendingApprovalPrompt } from '@/types/nova';

interface ApprovalCardProps {
  approval: PendingApprovalPrompt;
  resolving: boolean;
  onDecision: (approved: boolean) => Promise<void>;
}

export function ApprovalCard({ approval, resolving, onDecision }: ApprovalCardProps) {
  return (
    <div
      role="dialog"
      aria-label="Tool execution approval required"
      className="rounded-xl border border-amber-500/50 bg-amber-950/25 p-4 text-sm shadow-lg"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold text-amber-200">
          <ShieldAlert className="h-4 w-4 text-amber-400" />
          Approval Required Before Execution
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="warning">Risk: {approval.risk_level}</Badge>
          <Badge tone={approval.reversible ? 'info' : 'danger'}>
            {approval.reversible ? 'Reversible' : 'Non-reversible'}
          </Badge>
        </div>
      </div>

      <dl className="mt-3 grid grid-cols-[120px_1fr] gap-y-1.5 text-xs">
        <dt className="text-zinc-400">Proposed Tool</dt>
        <dd className="font-mono text-zinc-100">{approval.tool_name}</dd>
        <dt className="text-zinc-400">Affected Target</dt>
        <dd className="break-all font-mono text-amber-100">{approval.target_resource}</dd>
        <dt className="text-zinc-400">Why Required</dt>
        <dd className="text-zinc-200">{approval.reason}</dd>
      </dl>

      <div className="mt-3 flex items-center justify-between gap-3 border-t border-amber-500/20 pt-3">
        <div className="flex items-center gap-1.5 text-[11px] text-amber-200/80">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          Authoritative decision is enforced by the Rust host PermissionBroker.
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="danger"
            disabled={resolving}
            onClick={() => void onDecision(false)}
          >
            <X className="h-3.5 w-3.5" />
            Deny
          </Button>
          <Button
            size="sm"
            disabled={resolving}
            onClick={() => void onDecision(true)}
          >
            <Check className="h-3.5 w-3.5" />
            Approve
          </Button>
        </div>
      </div>
    </div>
  );
}
