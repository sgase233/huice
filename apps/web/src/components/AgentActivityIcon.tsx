import type { WorkbenchAgentStage } from '../api/types';

type AgentStage = Extract<WorkbenchAgentStage, 'ingestion' | 'extraction' | 'profile' | 'explanation'>;

export default function AgentActivityIcon({ stage, active }: { stage: AgentStage; active: boolean }) {
  return <svg className={`agent-activity agent-activity--${stage}${active ? ' is-active' : ''}`} viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {stage === 'ingestion' && <><circle cx="24" cy="24" r="17" /><path className="agent-globe-lines" d="M24 7c-5.5 4.8-8 10.5-8 17s2.5 12.2 8 17m0-34c5.5 4.8 8 10.5 8 17s-2.5 12.2-8 17" /><path d="M8 18h32M8 30h32" /></>}
    {stage === 'extraction' && <><path d="M19 12h21M19 24h21M19 36h21" /><path className="agent-check agent-check--one" d="m7 12 3 3 5-6" /><path className="agent-check agent-check--two" d="m7 24 3 3 5-6" /><path className="agent-check agent-check--three" d="m7 36 3 3 5-6" /></>}
    {stage === 'profile' && <><g className="agent-person-back"><circle cx="32" cy="17" r="5" /><path d="M26 36v-3c0-4 2.7-7 6-7s6 3 6 7v3" /></g><g className="agent-person-front"><circle cx="18" cy="16" r="6" /><path d="M8 36v-3c0-5 4-8 10-8s10 3 10 8v3H8Z" /></g></>}
    {stage === 'explanation' && <><path className="agent-edit-line" d="M8 38h30" /><g className="agent-pencil"><path d="m10 31 3-8L32 4l8 8-19 19-8 3-3-3Z" /><path d="m28 8 8 8M13 23l8 8" /></g></>}
  </svg>;
}
