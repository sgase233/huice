import { describe, expect, it } from 'vitest';
import type { PolicyDetail } from '../api/types';
import { buildPolicyGraph } from '../components/policyGraphModel';

const leaf = (reason: string) => ({ op: 'manual_review', reason });
const policy = { id: 'p', version: 'v1', criteria: [
  { id: 'c1', title: '条件一', expression: { op: 'and', children: [leaf('长条件一'), { op: 'not', child: { op: 'or', children: [leaf('二'), leaf('三')] } }] }, sourceSpans: [] },
  { id: 'c2', title: '条件二', expression: leaf('四'), sourceSpans: [] },
], outcomes: [
  { outcomeId: 'o1', title: '待遇一', description: '说明', when: { all: ['c1'], any: ['c2'], none: ['c1', 'c2'] }, sourceSpans: [] },
  { outcomeId: 'o2', title: '待遇二', description: '说明', when: { all: ['c1'], any: [], none: [] }, sourceSpans: [] },
] } as unknown as PolicyDetail;

describe('政策图结构', () => {
  it('保留嵌套关系、共享条款和 all/any/none 联合约束', () => {
    const graph = buildPolicyGraph(policy);
    const find = (suffix: string) => graph.nodes.find(n => n.id.endsWith(suffix))!;
    const edge = (from: string, to: string) => graph.edges.some(e => e.source === find(from).id && e.target === find(to).id);
    expect(edge('c1:root.1.0', 'c1:root.1')).toBe(true);
    expect(find('c1:root.1').data.label).toBe('NOT');
    expect(edge('outcome:o1:none', 'outcome:o1:not')).toBe(true);
    expect(edge('outcome:o1:not', 'outcome:o1:combine')).toBe(true);
    expect(edge('outcome:o1:all', 'outcome:o1:combine')).toBe(true);
    expect(edge('outcome:o1:any', 'outcome:o1:combine')).toBe(true);
    expect(edge('c1:result', 'outcome:o2:all')).toBe(true);
    expect(graph.nodes.filter(n => n.id.endsWith('c1:result'))).toHaveLength(1);
    for (const e of graph.edges) expect(graph.nodes.find(n => n.id === e.source)!.position.x).toBeLessThan(graph.nodes.find(n => n.id === e.target)!.position.x);
  });
  it('未知规则和缺失引用可见，不编造节点状态', () => {
    const p = { ...policy, criteria: [{ ...policy.criteria[0], expression: { op: 'unsupported' } }], outcomes: [{ ...policy.outcomes![0], when: { all: ['missing'], any: [], none: [] } }] } as unknown as PolicyDetail;
    const graph = buildPolicyGraph(p);
    expect(graph.nodes.filter(n => n.data.kind === 'unknown')).toHaveLength(2);
    expect(graph.nodes.every(n => !n.data.status)).toBe(true);
  });
});
