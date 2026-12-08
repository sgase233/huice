import dagre from '@dagrejs/dagre';
import type { Edge, Node } from '@xyflow/react';
import { validExpression } from '../api/client';
import type { Expression, PolicyAssessment, PolicyDetail } from '../api/types';
import { factLabels, factUnitLabels } from '../demo';

export type GraphData = { kind: 'condition' | 'criterion' | 'outcome' | 'gate' | 'unknown'; label: string; detail: string; criterionId?: string; outcomeId?: string; status?: string; [key: string]: unknown };
export type PolicyNode = Node<GraphData, 'policy'>;
const compare = { lt: '小于', lte: '小于或等于', eq: '等于', gte: '大于或等于', gt: '大于', ne: '不等于' };

export function expressionText(e: Exclude<Expression, { op: 'and' | 'or' | 'not' }>): string {
  if (e.op === 'manual_review') return `人工核查：${e.reason}`;
  const period = e.period === 'assessment' ? '评估期间' : `${e.period.startDate} 至 ${e.period.endDate}`;
  if (e.op === 'industry_exclusion') return `${period}：排除行业代码 ${e.excluded.join('、')}`;
  const name = e.op === 'quarterly_average' ? (e.metric === 'assets' ? '季度平均资产' : '季度平均从业人数') : factLabels[e.factKey];
  const value = typeof e.value === 'boolean' ? (e.value ? '是' : '否') : e.value;
  return `${period}：${name} ${compare[e.comparator]} ${value} ${'unit' in e ? factUnitLabels[e.unit] : ''}`.trim();
}

export function buildPolicyGraph(policy: PolicyDetail, assessment?: PolicyAssessment): { nodes: PolicyNode[]; edges: Edge[] } {
  const nodes: PolicyNode[] = [], edges: Edge[] = [];
  const prefix = `${policy.id}:${policy.version}:`;
  const add = (id: string, data: GraphData) => { nodes.push({ id: prefix + id, type: 'policy', position: { x: 0, y: 0 }, data }); return prefix + id; };
  const connect = (source: string, target: string) => edges.push({ id: `${source}->${target}`, source, target, type: 'smoothstep', markerEnd: { type: 'arrowclosed' as const } });
  const criterionIds = new Map<string, string>();
  for (const criterion of policy.criteria) {
    const walk = (e: Expression, path: string): string => {
      if (e.op === 'and' || e.op === 'or' || e.op === 'not') {
        const gate = add(`${criterion.id}:${path}`, { kind: 'gate', label: e.op.toUpperCase(), detail: e.op === 'and' ? '全部满足' : e.op === 'or' ? '满足任一项' : '条件不成立', criterionId: criterion.id });
        const children = e.op === 'not' ? [e.child] : e.children;
        children.forEach((child, i) => connect(walk(child, `${path}.${i}`), gate));
        return gate;
      }
      const text = expressionText(e);
      return add(`${criterion.id}:${path}`, { kind: 'condition', label: text, detail: text, criterionId: criterion.id });
    };
    const source = validExpression(criterion.expression) ? walk(criterion.expression, 'root') : add(`${criterion.id}:invalid`, { kind: 'unknown', label: '规则结构无法识别', detail: '请查看政策原文核对条件。', criterionId: criterion.id });
    const result = assessment?.criteriaResults.find(item => item.criterionId === criterion.id);
    const end = add(`${criterion.id}:result`, { kind: 'criterion', label: criterion.title, detail: criterion.title, criterionId: criterion.id, status: result?.result });
    connect(source, end); criterionIds.set(criterion.id, end);
  }
  for (const outcome of policy.outcomes ?? []) {
    const roots: string[] = [];
    for (const key of ['all', 'any', 'none'] as const) {
      const ids = outcome.when[key]; if (!ids.length) continue;
      const gate = add(`outcome:${outcome.outcomeId}:${key}`, { kind: 'gate', label: key === 'all' ? 'AND' : 'OR', detail: key === 'all' ? '全部满足' : key === 'any' ? '满足任一项' : '以下任一条件成立', outcomeId: outcome.outcomeId });
      ids.forEach((id, index) => {
        const source = criterionIds.get(id) ?? add(`outcome:${outcome.outcomeId}:${key}:missing:${index}`, { kind: 'unknown', label: '引用条件不可用', detail: '待遇引用的条件未在此政策版本中找到。', outcomeId: outcome.outcomeId });
        connect(source, gate);
      });
      if (key === 'none') { const not = add(`outcome:${outcome.outcomeId}:not`, { kind: 'gate', label: 'NOT', detail: '以上情形均不能成立', outcomeId: outcome.outcomeId }); connect(gate, not); roots.push(not); } else roots.push(gate);
    }
    const result = assessment?.outcomes?.find(item => item.outcomeId === outcome.outcomeId);
    const end = add(`outcome:${outcome.outcomeId}:result`, { kind: 'outcome', label: outcome.title, detail: outcome.description, outcomeId: outcome.outcomeId, status: result?.status });
    if (roots.length > 1) { const gate = add(`outcome:${outcome.outcomeId}:combine`, { kind: 'gate', label: 'AND', detail: '各组约束均需成立', outcomeId: outcome.outcomeId }); roots.forEach(root => connect(root, gate)); connect(gate, end); }
    else if (roots.length === 1) connect(roots[0], end);
  }
  const graph = new dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
  graph.setGraph({ rankdir: 'LR', nodesep: 38, ranksep: 80, marginx: 30, marginy: 30 });
  nodes.forEach(node => { const gate = node.data.kind === 'gate'; graph.setNode(node.id, { width: gate ? 76 : 210, height: gate ? 76 : 88 }); });
  edges.forEach(edge => graph.setEdge(edge.source, edge.target)); dagre.layout(graph);
  nodes.forEach(node => { const point = graph.node(node.id); const gate = node.data.kind === 'gate'; node.position = { x: point.x - (gate ? 38 : 105), y: point.y - (gate ? 38 : 44) }; });
  return { nodes, edges };
}
