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
  const details = approval.execution_details ?? null;
  const isProjectCodeExec =
    Boolean(details?.executes_project_code) || approval.tool_name === 'project.run_tests';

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

      {isProjectCodeExec ? (
        <div className="mt-3 rounded-lg border border-red-500/40 bg-red-950/35 px-3 py-2 text-xs text-red-100">
          <p className="font-semibold text-red-200">Executes Project-Controlled Code</p>
          <p className="mt-0.5 text-red-100/90">
            {details?.warning ??
              'Running this test suite will execute project-controlled scripts and code inside the selected project directory.'}
          </p>
        </div>
      ) : null}

      <dl className="mt-3 grid grid-cols-[140px_1fr] gap-y-1.5 text-xs">
        <dt className="text-zinc-400">Task ID</dt>
        <dd className="font-mono text-zinc-300">{approval.task_id}</dd>
        <dt className="text-zinc-400">Proposed Tool</dt>
        <dd className="font-mono text-zinc-100">{approval.tool_name}</dd>
        <dt className="text-zinc-400">Affected Target</dt>
        <dd className="break-all font-mono text-amber-100">{approval.target_resource}</dd>
        {details?.profile ? (
          <>
            <dt className="text-zinc-400">Test Profile</dt>
            <dd className="font-mono text-zinc-100">{details.profile}</dd>
          </>
        ) : null}
        {details?.project_dir ? (
          <>
            <dt className="text-zinc-400">Project Directory</dt>
            <dd className="break-all font-mono text-zinc-100">{details.project_dir}</dd>
          </>
        ) : null}
        {details?.executable ? (
          <>
            <dt className="text-zinc-400">Resolved Executable</dt>
            <dd className="break-all font-mono text-zinc-100">
              {details.executable}
              {details.executable_origin ? (
                <span className="ml-2 text-[11px] text-cyan-300">
                  ({details.executable_origin})
                </span>
              ) : null}
            </dd>
          </>
        ) : null}
        {details?.command ? (
          <>
            <dt className="text-zinc-400">Resolved Command</dt>
            <dd className="break-all font-mono text-amber-100">{details.command}</dd>
          </>
        ) : null}
        {details?.env_keys && details.env_keys.length > 0 ? (
          <>
            <dt className="text-zinc-400">Environment Keys</dt>
            <dd className="break-all font-mono text-zinc-300">{details.env_keys.join(', ')}</dd>
          </>
        ) : null}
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
