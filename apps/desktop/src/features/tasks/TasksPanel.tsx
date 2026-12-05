import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FolderPlus,
  ListChecks,
  OctagonAlert,
  Play,
  ShieldCheck,
  StopCircle,
  Trash2,
  Wrench,
  XCircle,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { MarkdownContent } from '@/features/chat/MarkdownContent';
import { ApprovalCard } from '@/features/tasks/ApprovalCard';
import type {
  AgentTaskDetailResponse,
  AgentTaskRecord,
  PendingApprovalPrompt,
  ToolMetadata,
} from '@/types/nova';

interface TasksPanelProps {
  tasks: AgentTaskRecord[];
  activeTaskDetail: AgentTaskDetailResponse | null;
  workspaceRoots: string[];
  tools: ToolMetadata[];
  pendingApproval: PendingApprovalPrompt | null;
  emergencyStopActive: boolean;
  submittingTask: boolean;
  resolvingApproval: boolean;
  taskError: string | null;
  onSubmitTask: (objective: string) => Promise<void>;
  onSelectTask: (taskId: string) => Promise<void>;
  onCancelTask: (taskId: string) => Promise<void>;
  onResolveApproval: (approved: boolean) => Promise<void>;
  onToggleEmergencyStop: (active: boolean) => Promise<void>;
  onAddRoot: (path: string) => Promise<void>;
  onRemoveRoot: (path: string) => Promise<void>;
}

function taskTone(status: string) {
  switch (status) {
    case 'completed':
      return 'success';
    case 'awaiting_approval':
    case 'cancelled':
      return 'warning';
    case 'failed':
      return 'danger';
    case 'executing':
    case 'planning':
    case 'verifying':
      return 'info';
    default:
      return 'neutral';
  }
}

export function TasksPanel({
  tasks,
  activeTaskDetail,
  workspaceRoots,
  tools,
  pendingApproval,
  emergencyStopActive,
  submittingTask,
  resolvingApproval,
  taskError,
  onSubmitTask,
  onSelectTask,
  onCancelTask,
  onResolveApproval,
  onToggleEmergencyStop,
  onAddRoot,
  onRemoveRoot,
}: TasksPanelProps) {
  const [objective, setObjective] = useState('');
  const [newRoot, setNewRoot] = useState('');
  const [showTools, setShowTools] = useState(false);

  const activeTask = activeTaskDetail?.task ?? null;
  const isRunning =
    activeTask !== null &&
    ['queued', 'planning', 'awaiting_approval', 'executing', 'verifying'].includes(
      activeTask.status,
    );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = objective.trim();
    if (!trimmed || submittingTask || emergencyStopActive) return;
    setObjective('');
    await onSubmitTask(trimmed);
  };

  const handleAddRoot = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newRoot.trim();
    if (!trimmed) return;
    setNewRoot('');
    await onAddRoot(trimmed);
  };

  return (
    <div className="space-y-4">
      {/* Objective Submission & Emergency Stop Bar */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">Autonomous Agent Execution</h2>
            <p className="text-xs text-zinc-400">
              Bounded Qwen tool planning, canonical workspace checks, and encrypted action receipts.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setShowTools((v) => !v)}
            >
              <Wrench className="h-3.5 w-3.5" />
              Tools ({tools.length})
            </Button>
            {emergencyStopActive ? (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void onToggleEmergencyStop(false)}
              >
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                Resume Agent
              </Button>
            ) : (
              <Button
                size="sm"
                variant="danger"
                onClick={() => void onToggleEmergencyStop(true)}
              >
                <OctagonAlert className="h-3.5 w-3.5" />
                Emergency Stop
              </Button>
            )}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-wrap gap-2">
          <input
            type="text"
            value={objective}
            onChange={(e) => setObjective(e.target.value)}
            placeholder="Describe a task inside your approved workspaces (e.g. Find README and summarize architecture)..."
            aria-label="Autonomous task objective"
            disabled={emergencyStopActive}
            className="min-w-[260px] flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none disabled:opacity-50"
          />
          {isRunning && activeTask ? (
            <Button
              type="button"
              variant="danger"
              onClick={() => void onCancelTask(activeTask.id)}
            >
              <StopCircle className="h-4 w-4" />
              Stop Task
            </Button>
          ) : null}
          <Button
            type="submit"
            disabled={submittingTask || !objective.trim() || emergencyStopActive}
          >
            <Play className="h-3.5 w-3.5" />
            Run Task
          </Button>
        </form>

        {emergencyStopActive && (
          <div
            role="alert"
            className="mt-3 flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            <OctagonAlert className="h-4 w-4 shrink-0 text-rose-400" />
            Emergency Stop is active. All tool executions and new agent tasks are blocked.
          </div>
        )}

        {taskError && (
          <div
            role="alert"
            className="mt-3 flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
            <span>{taskError}</span>
          </div>
        )}

        {showTools && (
          <div className="mt-3 grid gap-2 border-t border-zinc-800 pt-3 sm:grid-cols-2 lg:grid-cols-3">
            {tools.map((tool) => (
              <div
                key={tool.name}
                className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-2 text-xs"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-mono font-medium text-cyan-300">{tool.name}</span>
                  <Badge tone={tool.permission_category === 'read_only' ? 'success' : 'warning'}>
                    {tool.permission_category}
                  </Badge>
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] text-zinc-400">{tool.description}</p>
              </div>
            ))}
          </div>
        )}
      </Card>

      {pendingApproval && (
        <ApprovalCard
          approval={pendingApproval}
          resolving={resolvingApproval}
          onDecision={onResolveApproval}
        />
      )}

      <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
        {/* Left Column: Approved Workspaces + Task History */}
        <div className="space-y-4">
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Approved Workspaces
              </h3>
              <Badge tone={workspaceRoots.length > 0 ? 'success' : 'warning'}>
                {workspaceRoots.length}
              </Badge>
            </div>
            <form onSubmit={handleAddRoot} className="mb-2 flex gap-1.5">
              <input
                type="text"
                value={newRoot}
                onChange={(e) => setNewRoot(e.target.value)}
                placeholder="D:\dev\nova"
                aria-label="Workspace root path"
                className="min-w-0 flex-1 rounded border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-cyan-500 focus:outline-none"
              />
              <Button size="sm" variant="secondary" type="submit" title="Approve workspace folder">
                <FolderPlus className="h-3.5 w-3.5" />
              </Button>
            </form>
            {workspaceRoots.length === 0 ? (
              <p className="text-xs text-zinc-500">
                No approved folders yet. Add a folder to allow workspace and file tools.
              </p>
            ) : (
              <ul className="space-y-1.5">
                {workspaceRoots.map((root) => (
                  <li
                    key={root}
                    className="flex items-center justify-between gap-2 rounded border border-zinc-800/80 bg-zinc-950/60 px-2 py-1.5 text-[11px]"
                  >
                    <span className="truncate font-mono text-zinc-300" title={root}>
                      {root}
                    </span>
                    <button
                      type="button"
                      aria-label={`Remove workspace ${root}`}
                      onClick={() => void onRemoveRoot(root)}
                      className="text-zinc-500 hover:text-rose-400"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Task History
            </h3>
            {tasks.length === 0 ? (
              <p className="text-xs text-zinc-500">No autonomous tasks executed yet.</p>
            ) : (
              <div className="max-h-72 space-y-1.5 overflow-y-auto" role="list" aria-label="Agent tasks">
                {tasks.map((t) => {
                  const selected = activeTask?.id === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => void onSelectTask(t.id)}
                      className={`w-full rounded-lg border p-2 text-left transition-colors ${
                        selected
                          ? 'border-cyan-500/40 bg-cyan-500/10'
                          : 'border-zinc-800/70 bg-zinc-950/40 hover:bg-zinc-900/70'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <Badge tone={taskTone(t.status)}>{t.status}</Badge>
                        <span className="font-mono text-[10px] text-zinc-500">
                          {t.tool_call_count} tools
                        </span>
                      </div>
                      <div className="mt-1 truncate text-xs font-medium text-zinc-200">
                        {t.objective}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </Card>
        </div>

        {/* Right Column: Plan Preview, Timeline & Action Ledger */}
        <Card className="min-h-[420px]">
          {!activeTaskDetail ? (
            <div className="flex h-full min-h-[360px] items-center justify-center text-center text-xs text-zinc-500">
              Submit a task or select one from Task History to inspect its plan, tool timeline, and verification receipt.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-zinc-800 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Badge tone={taskTone(activeTaskDetail.task.status)}>
                      {activeTaskDetail.task.status}
                    </Badge>
                    <span className="font-mono text-xs text-zinc-400">
                      {activeTaskDetail.task.id}
                    </span>
                  </div>
                  <h3 className="mt-1 text-sm font-semibold text-zinc-100">
                    {activeTaskDetail.task.objective}
                  </h3>
                  {activeTaskDetail.task.plan_rationale && (
                    <p className="mt-0.5 text-xs text-zinc-400">
                      {activeTaskDetail.task.plan_rationale}
                    </p>
                  )}
                </div>
                <div className="text-right font-mono text-[11px] text-zinc-400">
                  <div>
                    Tools: {activeTaskDetail.task.tool_call_count} /{' '}
                    {activeTaskDetail.task.max_tool_calls}
                  </div>
                  <div>Approvals: {activeTaskDetail.task.approval_required_count}</div>
                </div>
              </div>

              {/* Execution Plan Steps */}
              <div>
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  <ListChecks className="h-3.5 w-3.5 text-cyan-400" />
                  Execution Plan
                </div>
                {activeTaskDetail.steps.length === 0 ? (
                  <div className="text-xs text-zinc-500">Generating plan...</div>
                ) : (
                  <ol className="space-y-1.5">
                    {activeTaskDetail.steps.map((step) => (
                      <li
                        key={step.id}
                        className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-3 py-2 text-xs"
                      >
                        <div className="flex items-start gap-2">
                          <span className="mt-0.5 font-mono text-zinc-500">
                            {step.step_index + 1}.
                          </span>
                          <div>
                            <div className="text-zinc-200">{step.title}</div>
                            {step.detail && (
                              <div className="mt-0.5 text-[11px] text-zinc-400">{step.detail}</div>
                            )}
                          </div>
                        </div>
                        <Badge tone={taskTone(step.status)}>{step.status}</Badge>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              {/* Tool Invocations Timeline */}
              <div>
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  <Clock className="h-3.5 w-3.5 text-cyan-400" />
                  Tool Activity & Action Ledger
                </div>
                {activeTaskDetail.invocations.length === 0 ? (
                  <div className="text-xs text-zinc-500">No tool invocations recorded yet.</div>
                ) : (
                  <div className="space-y-2">
                    {activeTaskDetail.invocations.map((inv) => (
                      <div
                        key={inv.id}
                        className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-2.5 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-cyan-300">
                              {inv.tool_name}
                            </span>
                            <Badge tone={taskTone(inv.status)}>{inv.status}</Badge>
                            <Badge
                              tone={
                                inv.permission_decision === 'deny' ||
                                inv.permission_decision === 'rejected_by_user'
                                  ? 'danger'
                                  : 'neutral'
                              }
                            >
                              policy: {inv.permission_decision}
                            </Badge>
                          </div>
                          {inv.duration_ms != null && (
                            <span className="font-mono text-[11px] text-zinc-500">
                              {inv.duration_ms.toFixed(1)} ms
                            </span>
                          )}
                        </div>
                        <div className="mt-1 font-mono text-[11px] text-zinc-400">
                          args: {JSON.stringify(inv.sanitized_args)}
                        </div>
                        {inv.result_summary && (
                          <div className="mt-1 text-emerald-300/90">{inv.result_summary}</div>
                        )}
                        {inv.error_message && (
                          <div className="mt-1 text-rose-300">{inv.error_message}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Verification & Completion Outcome */}
              {(activeTaskDetail.task.summary ||
                activeTaskDetail.task.verification_summary ||
                activeTaskDetail.task.error_message) && (
                <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-3.5">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                      {activeTaskDetail.task.verification_status === 'verified' ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      ) : activeTaskDetail.task.status === 'failed' ? (
                        <XCircle className="h-4 w-4 text-rose-400" />
                      ) : (
                        <Clock className="h-4 w-4 text-cyan-400" />
                      )}
                      Outcome & Verification
                    </div>
                    {activeTaskDetail.task.verification_status && (
                      <Badge
                        tone={
                          activeTaskDetail.task.verification_status === 'verified'
                            ? 'success'
                            : activeTaskDetail.task.verification_status === 'partial'
                              ? 'warning'
                              : 'danger'
                        }
                      >
                        {activeTaskDetail.task.verification_status}
                      </Badge>
                    )}
                  </div>
                  {activeTaskDetail.task.verification_summary && (
                    <div className="mb-2 text-xs text-zinc-400">
                      {activeTaskDetail.task.verification_summary}
                    </div>
                  )}
                  {activeTaskDetail.task.summary && (
                    <MarkdownContent content={activeTaskDetail.task.summary} />
                  )}
                  {activeTaskDetail.task.error_message && (
                    <div className="mt-2 text-xs text-rose-300">
                      [{activeTaskDetail.task.error_code ?? 'ERROR'}]{' '}
                      {activeTaskDetail.task.error_message}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
