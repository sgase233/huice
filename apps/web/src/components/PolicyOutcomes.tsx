import type { PolicyAssessment, PolicyDetail } from '../api/types';
import { factLabels } from '../demo';

const statuses = { matched: '初步匹配', not_matched: '暂不匹配', insufficient_evidence: '还缺资料', conflict: '待人工核对' } as const;
const relationships = { unspecified: '待遇关系未说明', exclusive: '与同组待遇互斥', stackable: '可叠加' } as const;
const groups = [['all', '以下条件全部满足'], ['any', '以下条件至少满足一项'], ['none', '以下情形均不能发生']] as const;

export default function PolicyOutcomes({ policy, assessment }: { policy: PolicyDetail; assessment?: PolicyAssessment }) {
  if (!policy.outcomes?.length) return null;
  return <section className="policy-outcomes" aria-label="条件与政策待遇">
    <h2>条件与政策待遇</h2>
    {assessment?.benefitSummary && <p>{assessment.benefitSummary}</p>}
    {assessment?.validity === 'stale' && <p className="notice warning">以下为历史判断，依据已失效，请重新分析。</p>}
    {policy.outcomes.map(outcome => {
      const result = assessment?.outcomes?.find(item => item.outcomeId === outcome.outcomeId);
      return <article className="outcome" key={outcome.outcomeId}>
        <h3>{outcome.title}</h3><p>{outcome.description}</p>
        <p><strong>{result ? statuses[result.status] : assessment ? '本次分析未提供待遇结果' : '尚未分析'}</strong> · {relationships[outcome.relationship ?? 'unspecified']}</p>
        {groups.map(([key, label]) => outcome.when[key].length > 0 && <div key={key}><h4>{label}</h4><ul>{outcome.when[key].map(id => {
          const criterion = policy.criteria.find(item => item.id === id);
          const condition = result?.conditions.find(item => item.criterionId === id);
          const conditionText = condition ? { satisfied: '条件满足', not_satisfied: '条件不满足', insufficient_evidence: '还缺资料', conflict: '待人工核对' }[condition.result] : null;
          return <li key={id}>{criterion?.title ?? '引用的条件不可用'}{conditionText && `：${conditionText}`}</li>;
        })}</ul></div>)}
        {result?.note && <p>{result.note}</p>}
        {result?.missing.length ? <p>缺少的企业信息：{result.missing.map(ref => `${factLabels[ref.key]}（${ref.period.startDate} 至 ${ref.period.endDate}）`).join('、')}</p> : null}
        {result?.policyAmount != null && <p>政策标准金额：{result.policyAmount} 元</p>}
        {result?.policyCap != null && <p>政策上限：{result.policyCap} 元</p>}
        {result?.estimatedAmount != null && <p>企业估算金额：{result.estimatedAmount} 元</p>}
        {result?.estimateNote && <p>{result.estimateNote}</p>}
        {!result && outcome.benefitAmount != null && <p>政策标准金额：{outcome.benefitAmount} 元</p>}
        {!result && outcome.benefitCap != null && <p>政策上限：{outcome.benefitCap} 元</p>}
        {outcome.benefitRatio != null && <p>政策比例：{outcome.benefitRatio}（基数：{outcome.benefitBase ? factLabels[outcome.benefitBase] : '未提供'}）</p>}
        {!result && (outcome.benefitAmount != null || outcome.benefitCap != null) && <p>政策标准金额或上限不代表企业实际可得金额。</p>}
        {outcome.benefitNote && <p>{outcome.benefitNote}</p>}
        {outcome.sourceSpans.map((source, index) => <blockquote key={index}><p>{source.quote}</p><a href={source.sourceUrl} target="_blank" rel="noreferrer">待遇原文</a> · {source.sourceVersion} {source.section} {source.page && `第 ${source.page} 页`}</blockquote>)}
      </article>;
    })}
  </section>;
}
