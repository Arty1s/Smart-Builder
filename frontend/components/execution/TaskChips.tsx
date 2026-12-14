"use client";

import React from "react";

function chipValue(task: any, ...keys: string[]): string | null {
  for (const key of keys) {
    const parts = key.split(".");
    let cur: any = task;
    for (const part of parts) {
      if (cur == null) return null;
      cur = cur[part];
    }
    if (cur != null && String(cur).trim() !== "") return String(cur);
  }
  return null;
}

function chipsFor(task: any): string[] {
  const chips: string[] = [];
  const model = chipValue(task, "assigned_model_name", "model_name", "model_id", "assigned_model_id");
  if (model) chips.push(model);
  const stage = chipValue(task, "metadata.stage", "stage", "workflow_stage", "workflowStage");
  if (stage) chips.push(stage);
  const role = chipValue(task, "agent_role", "role", "agent.role", "agentRole");
  if (role) chips.push(role);
  return chips;
}

function normalizeTasks(props: any): any[] {
  if (Array.isArray(props.tasks)) return props.tasks;
  if (Array.isArray(props.items)) return props.items;
  if (Array.isArray(props.timeline)) return props.timeline;
  if (props.task) return [props.task];
  // Support a single task passed as the component props themselves.
  if (
    props.assigned_model_name != null ||
    props.assigned_model_id != null ||
    props.model_id != null ||
    props.metadata?.stage != null ||
    props.stage != null ||
    props.agent_role != null ||
    props.role != null
  ) {
    return [props];
  }
  return [];
}

export default function TaskChips(props: any) {
  const tasks = normalizeTasks(props);
  if (tasks.length === 0) return null;
  return (
    <div className={`flex flex-col gap-2 ${props.className || ""}`}>
      {tasks.map((task, idx) => {
        const chips = chipsFor(task);
        const title =
          task?.title ?? task?.name ?? task?.task ?? task?.task_text ?? task?.id ?? task?.task_id;
        if (chips.length === 0 && title == null) return null;
        return (
          <div key={task?.id ?? task?.task_id ?? idx} className="flex flex-wrap items-center gap-2">
            {title != null && String(title).trim() !== "" ? (
              <span className="text-sm font-medium text-[var(--text)]">{String(title)}</span>
            ) : null}
            {chips.map((chip, i) => (
              <span
                key={`${chip}-${i}`}
                className="inline-flex items-center rounded-full border border-[var(--border)] bg-[var(--panel-2)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]"
                title={chip}
              >
                {chip}
              </span>
            ))}
          </div>
        );
      })}
    </div>
  );
}

export { chipsFor, normalizeTasks };
