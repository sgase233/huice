import { useMemo, useState } from 'react';
import { Background, Controls, Handle, Position, ReactFlow, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { Enterprise, PolicyAssessment, PolicyDetail } from '../api/types';
import { factLabels, factUnitLabels } from '../demo';
import { buildPolicyGraph, type PolicyNode } from './policyGraphModel';
import StatusBadge from './StatusBadge';
import './policyGraph.css';

const resultLabels: Record<string, string> = { satisfied: '条件初步满足', not_satisfied: '不满足条件', insufficient_evidence: '还缺资料', conflict: '待人工核对', matched: '初步匹配', not_matched: '暂不匹配' };

function GraphNode({ data }: NodeProps<PolicyNode>) {
  const select = data.select as (id: string) => void;
  const id = data.nodeId as string;
  const gate = data.kind === 'gate';
  return <div className={`policy-node policy-node--${data.kind}`}>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <button type="button" className="policy-node-button" onClick={() => select(id)} aria-label={`${data.label}，查看详情`}>
      {gate ? <><strong>{data.label}</strong><small>{data.detail}</small></> : <><span className="policy-node-kind">{data.kind === 'condition' ? '条件' : data.kind === 'criterion' ? '条款' : data.kind === 'outcome' ? '待遇' : '待核对'}</span><strong className="policy-node-label">{data.label}</strong>{data.status && <small className={`policy-node-status status-${data.status}`}>{resultLabels[data.status] ?? '状态未知'}</small>}</>}
      <span role="tooltip" className="policy-node-tooltip">{data.detail}</span>
    </button>
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>;
}
const nodeTypes = { policy: GraphNode };

function Evidence({ spans }: { spans: { quote: string; sourceUrl: string; sourceVersion: string; page: number | null; section: string | null; textHash: string }[] }) {
  return <section><h4>政策原文依据</h4>{spans.length ? spans.map((source, i) => <blockquote key={i}><p>{source.quote}</p><a href={source.sourceUrl} target="_blank" rel="noreferrer">官方原文</a> · {source.sourceVersion} {source.section} {source.page && `第 ${source.page} 页`}<details><summary>查看原文校验信息</summary>{source.textHash}</details></blockquote>) : <p>未提供原文引用。</p>}</section>;
}

export default function PolicyGraph({ policy, assessment, enterprise, factVersion }: { policy: PolicyDetail; assessment?: PolicyAssessment; enterprise: Enterprise | null; factVersion?: string }) {
  const [selected, setSelected] = useState<string | null>(null);
  const graph = useMemo(() => buildPolicyGraph(policy, assessment), [policy, assessment]);
  const nodes = useMemo(() => graph.nodes.map(node => ({ ...node, data: { ...node.data, nodeId: node.id, select: setSelected } })), [graph]);
  const node = graph.nodes.find(item => item.id === selected);
  const criterion = policy.criteria.find(item => item.id === node?.data.criterionId);
  const result = assessment?.criteriaResults.find(item => item.criterionId === criterion?.id);
  const outcome = policy.outcomes?.find(item => item.outcomeId === node?.data.outcomeId);
  const outcomeResult = assessment?.outcomes?.find(item => item.outcomeId === outcome?.outcomeId);
  return <section className="policy-graph" aria-label="资格逻辑树"><div className="policy-graph-heading"><div><h2>资格逻辑树</h2><p>从左至右查看条件、逻辑关系与政策待遇。点击节点查看依据。</p></div><span>只读画板</span></div>
    {assessment?.validity === 'stale' && <p className="notice warning">以下为历史判断，依据已失效，请重新分析。</p>}
    {!graph.nodes.length ? <p>当前政策版本暂无结构化条款，请查看政策原文。</p> : <div className={`policy-graph-layout${node ? ' has-detail' : ''}`}><div className="policy-graph-canvas" aria-label="政策逻辑节点画板"><ReactFlow nodes={nodes} edges={graph.edges} nodeTypes={nodeTypes} nodesDraggable={false} nodesConnectable={false} elementsSelectable deleteKeyCode={null} fitView fitViewOptions={{ padding: 0.2, maxZoom: 1 }} minZoom={0.1} maxZoom={1.5} proOptions={{ hideAttribution: false }}><Background gap={24} size={1} /><Controls showInteractive={false} /></ReactFlow></div>
    {node && <aside className="policy-graph-detail" aria-label="节点详情"><div className="policy-graph-detail-head"><h3>节点详情</h3><button type="button" onClick={() => setSelected(null)} aria-label="关闭节点详情">关闭</button></div><h4>{node.data.label}</h4><p>{node.data.detail}</p>
      {criterion && <><p>所属条款：{criterion.title}</p>{node.data.kind === 'criterion' && result && <><StatusBadge result={result.result} validity={assessment?.validity} /><p>{result.reason}</p>{result.factRefs.map((ref, i) => { const fact = factVersion === enterprise?.factVersion ? enterprise?.facts.find(f => f.key === ref.key && f.period.startDate === ref.period.startDate && f.period.endDate === ref.period.endDate) : undefined; return <p key={i}>{factLabels[ref.key]}（{ref.period.startDate} 至 {ref.period.endDate}）：{fact ? `${fact.value === null ? '未知' : typeof fact.value === 'boolean' ? (fact.value ? '是' : '否') : fact.value} ${factUnitLabels[fact.unit]} · ${fact.source === 'user_input' ? '用户填写' : '合成材料'}` : factVersion === enterprise?.factVersion ? '未填写' : '历史事实不可用'}</p>; })}{result.calculation && <section aria-label="计算过程"><h4>计算过程</h4><p>公式：{result.calculation.formula}</p>{result.calculation.inputs.map((input, i) => <p key={i}>{factLabels[input.factRef.key]}（{input.factRef.period.startDate} 至 {input.factRef.period.endDate}）：{input.value ?? '未知'}</p>)}<p>中间值：{result.calculation.intermediateValues.join('、') || '无'}</p><p>结果：{result.calculation.value ?? '未知'} {factUnitLabels[result.calculation.unit]}</p></section>}</>}<Evidence spans={result?.evidenceRefs ?? criterion.sourceSpans} /></>}
      {outcome && <><p>{outcome.description}</p><p>{outcomeResult ? resultLabels[outcomeResult.status] : assessment ? '本次分析未提供待遇结果' : '尚未分析'}</p><p>{outcome.relationship === 'exclusive' ? '与同组待遇互斥' : outcome.relationship === 'stackable' ? '可叠加' : '待遇关系未说明'}</p>{outcomeResult?.note && <p>{outcomeResult.note}</p>}{outcomeResult?.missing.map((ref, i) => <p key={i}>缺少：{factLabels[ref.key]}（{ref.period.startDate} 至 {ref.period.endDate}）</p>)}{(outcomeResult?.policyAmount ?? outcome.benefitAmount) != null && <p>政策标准金额：{outcomeResult?.policyAmount ?? outcome.benefitAmount} 元</p>}{(outcomeResult?.policyCap ?? outcome.benefitCap) != null && <p>政策上限：{outcomeResult?.policyCap ?? outcome.benefitCap} 元</p>}{outcomeResult?.estimatedAmount != null && <p>企业估算金额：{outcomeResult.estimatedAmount} 元</p>}{outcomeResult?.estimateNote && <p>{outcomeResult.estimateNote}</p>}{outcome.benefitRatio != null && <p>政策比例：{outcome.benefitRatio}（基数：{outcome.benefitBase ? factLabels[outcome.benefitBase] : '未提供'}）</p>}{outcome.benefitNote && <p>{outcome.benefitNote}</p>}<p>政策标准或估算金额不代表实际到账。</p><Evidence spans={outcome.sourceSpans} /></>}
    </aside>}</div>}
  </section>;
}
