import { useEffect, useState } from 'react';
import AgentActivityIcon from './AgentActivityIcon';
import { baseUrl, setWorkbenchChannel, setWorkbenchObserver } from '../api/client';
import type { WorkbenchAgentEvent, WorkbenchAgentStage } from '../api/types';

type Operation = { group: 'profile-save' | 'operation'; sequence: number; event?: WorkbenchAgentEvent; previous?: string; finished?: boolean; success?: boolean };
const labels: Record<WorkbenchAgentStage, string> = {
  ingestion: '政策采集智能体', extraction: '条款解析智能体', profile: '企业画像智能体',
  evaluation: '规则引擎', explanation: '政策解释智能体', operation: '政策分析',
};
const actions: Record<WorkbenchAgentStage, string> = {
  ingestion: '读取政策正文和附件', extraction: '提取申报条件和原文依据', profile: '整理企业画像',
  evaluation: '核对政策条件', explanation: '生成政策判断说明', operation: '处理政策分析',
};
const stages = Object.keys(labels);
const states = ['started', 'completed', 'degraded', 'failed'];

export function ProgressCard({ event, outcome, previous, leaving = false }: { event: WorkbenchAgentEvent; outcome: string; previous?: string; leaving?: boolean }) {
  return <div className={`workbench-progress-card${leaving ? ' is-leaving' : ''}`}><div className="workbench-progress-copy"><strong>{labels[event.stage]} · {outcome}</strong>{event.index && event.total && <p key="count">正在处理第 {event.index} 项政策，共 {event.total} 项</p>}{previous && <p key="previous">{previous}</p>}</div>{(event.stage === 'ingestion' || event.stage === 'extraction' || event.stage === 'profile' || event.stage === 'explanation') && <AgentActivityIcon stage={event.stage} active={!leaving && event.state === 'started'} />}</div>;
}

export function ProgressEntry({ item }: { item: Operation }) {
  const event = item.event!;
  const outcome = item.finished ? (item.success ? '已完成' : '未完成，请查看操作提示') : event.state === 'started' ? `正在${actions[event.stage]}` : event.state === 'completed' ? `${actions[event.stage]}已完成` : event.state === 'degraded' ? '说明暂不可用，正在继续处理' : '处理遇到问题';
  const [shown, setShown] = useState({ event, outcome, previous: item.previous });
  const [old, setOld] = useState<typeof shown | null>(null);
  useEffect(() => {
    if (shown.event.stage !== event.stage) {
      setOld(shown);
      setShown({ event, outcome, previous: item.previous });
    } else setShown({ event, outcome, previous: item.previous });
  }, [event, outcome, item.previous]);
  useEffect(() => { if (old) { const timer = setTimeout(() => setOld(null), 2200); return () => clearTimeout(timer); } }, [old]);
  return <div className="workbench-progress-stack">{old && <ProgressCard {...old} leaving />}<ProgressCard key={shown.event.stage} {...shown} /></div>;
}

export default function WorkbenchProgress({ identity }: { identity: string }) {
  const [operations, setOperations] = useState<Record<string, Operation>>({});
  useEffect(() => {
    const timers = new Set<ReturnType<typeof setTimeout>>();
    let disposed = false;
    const source = new EventSource(`${baseUrl}/workbench/agent-events`, { withCredentials: true });
    setWorkbenchObserver({
      start: (id, group) => setOperations(current => ({ ...current, [id]: { group, sequence: 0 } })),
      finish: (id, success) => {
        if (disposed) return;
        setOperations(current => current[id] ? { ...current, [id]: { ...current[id], finished: true, success } } : current);
        const timer = setTimeout(() => { setOperations(current => { const next = { ...current }; delete next[id]; return next; }); timers.delete(timer); }, 3500);
        timers.add(timer);
      },
    });
    source.addEventListener('ready', event => {
      try { const data: unknown = JSON.parse((event as MessageEvent).data); setWorkbenchChannel(data && typeof data === 'object' && 'channelId' in data && typeof data.channelId === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(data.channelId) ? data.channelId : null); } catch { setWorkbenchChannel(null); }
    });
    source.addEventListener('agent', event => {
      try {
        const data = JSON.parse((event as MessageEvent).data) as WorkbenchAgentEvent;
        if (!data || typeof data.operationId !== 'string' || !Number.isInteger(data.sequence) || data.sequence < 1 || !stages.includes(data.stage) || !states.includes(data.state) || (data.index !== undefined && (!Number.isInteger(data.index) || data.index < 1)) || (data.total !== undefined && (!Number.isInteger(data.total) || data.total < 1)) || (data.index !== undefined && data.total !== undefined && data.index > data.total)) return;
        setOperations(current => {
          const old = current[data.operationId];
          if (!old || data.sequence <= old.sequence) return current;
          const previous = old.event?.state === 'completed' && old.event.stage !== data.stage ? `${labels[old.event.stage]}已完成` : old.previous;
          return { ...current, [data.operationId]: { ...old, event: data, sequence: data.sequence, previous } };
        });
      } catch { /* 忽略无法识别的展示事件，业务请求独立完成。 */ }
    });
    source.onerror = () => setWorkbenchChannel(null);
    return () => { disposed = true; source.close(); setWorkbenchChannel(null); setWorkbenchObserver(null); timers.forEach(clearTimeout); setOperations({}); };
  }, [identity]);
  const entries = Object.entries(operations);
  const latestSave = entries.filter(([, item]) => item.group === 'profile-save' && item.event).at(-1)?.[0];
  const visible = entries.filter(([id, item]) => item.event && (item.group !== 'profile-save' || id === latestSave));
  if (!visible.length) return null;
  return <aside className="workbench-progress" aria-label="工作台处理进度" aria-live="polite">{visible.map(([id, item]) => <ProgressEntry key={id} item={item} />)}</aside>;
}
