import { useEffect, useRef, useState, type FormEvent } from 'react';
import EyeTracker from '../components/EyeTracker';
import '../styles/eye-tracker.css';
import '../styles/assistant-demo.css';
type Item = { key: string; label: string; value: string; old: string; source: string; selected: boolean };
const examples = ['研发费用 12 万元', '2026 年研发费用 12 万元，营业收入 300 万元'];
const initial: Record<string, string> = { rd: '100000', revenue: '2500000' };
export default function AssistantDemoPage() {
  const messagesEnd = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const [messages, setMessages] = useState<{ role: string; text: string }[]>([]);
  const [input, setInput] = useState('');
  const [pending, setPending] = useState('');
  const [draft, setDraft] = useState<Item[] | null>(null);
  const [saved, setSaved] = useState(initial);
  const [status, setStatus] = useState('');
  useEffect(() => { messagesEnd.current?.scrollIntoView({ block: 'nearest' }); }, [messages]);
  function chooseExample(example: string) { setInput(example); inputRef.current?.focus(); }
  function create(source: string, revenue: boolean) {
    setDraft([{ key: 'rd', label: '研发费用', value: '120000', old: saved.rd, source, selected: true }, ...(revenue ? [{ key: 'revenue', label: '营业收入', value: '3000000', old: saved.revenue, source, selected: true }] : [])]);
    return '已按示例整理出模拟草稿，请核对字段、期间和数值。';
  }
  function send(event: FormEvent) {
    event.preventDefault(); const text = input.trim(); if (!text || draft) return;
    let answer: string;
    if (pending && /^(2026|2026年|2026 年|2026全年|2026年全年)$/.test(text)) { answer = create(`${pending}；${text}`, false); setPending(''); }
    else if (text === examples[0]) { setPending(text); answer = '这笔研发费用属于哪个年度？请回复“2026年”。'; }
    else if (text === examples[1]) { setPending(''); answer = create(text, true); }
    else if (text === '@惠说惠做') { const previous = [...messages].reverse().find(message => message.role === 'user' && examples.includes(message.text)); answer = pending ? '还需要确认研发费用的年度，请回复“2026年”。' : previous ? create(previous.text === examples[0] ? `${previous.text}；2026年` : previous.text, previous.text === examples[1]) : '请先使用页面提供的示例输入企业情况，再进行整理。'; }
    else answer = '当前是固定示例演示，暂不识别自由输入。请使用下方示例，或在追问时回复“2026年”。';
    setMessages(current => [...current, { role: 'user', text }, { role: 'assistant', text: answer }]); setInput(''); setStatus('');
  }
  const selected = draft?.filter(item => item.selected) ?? [];
  const invalid = selected.some(item => !/^\d+(\.\d{1,2})?$/.test(item.value));
  function update(index: number, changes: Partial<Item>) { setDraft(current => current?.map((item, i) => i === index ? { ...item, ...changes } : item) ?? null); }
  function save() { if (!selected.length || invalid) return; setSaved(current => ({ ...current, ...Object.fromEntries(selected.map(item => [item.key, item.value])) })); setStatus(`已模拟保存 ${selected.length} 项；仅更新所选字段及对应期间，真实企业画像未改变。`); setDraft(null); }
  return <section className="assistant-page page-block">
    <div className="assistant-notice" role="note"><strong>模拟体验</strong><span>仅支持下方固定示例，不连接助手服务，不会写入真实企业画像；刷新或离开页面后清空。</span></div>
    <div className={`assistant-layout${draft ? ' has-draft' : ''}`}><section className="assistant-conversation" aria-label="助手对话">
      <div className="assistant-heading"><div><h2>对话</h2><p>从一段企业情况开始</p></div><span>示例数据</span></div>
      <div className="assistant-messages" aria-live="polite"><div className="assistant-message"><span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span><div><strong>惠说惠做</strong><p>你好，我可以帮你整理企业画像。试试下方示例，看看补充和确认的过程。</p></div></div>{messages.map((message, index) => <div className={`assistant-message ${message.role === 'user' ? 'is-user' : ''}`} key={index}>{message.role === 'assistant' && <span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span>}<div>{message.role === 'assistant' && <strong>惠说惠做</strong>}<p>{message.text}</p></div></div>)}<div ref={messagesEnd} /></div>
      {status && <p className="notice" role="status">{status}</p>}
      <div className="assistant-examples"><span>试试示例</span>{[...examples, '@惠说惠做'].map(example => <button type="button" className="text-button" key={example} disabled={!!draft} onClick={() => chooseExample(example)}>{example}</button>)}</div>
      <form onSubmit={send} className="assistant-compose" onClick={event => { if (event.target instanceof HTMLElement && !event.target.closest('button')) inputRef.current?.focus(); }}><textarea aria-label="输入企业情况" ref={inputRef} id="assistant-input" rows={3} value={input} disabled={!!draft} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} placeholder="选择示例，或输入 @惠说惠做" /><div className="assistant-compose-tools"><button className="button assistant-send" type="submit" aria-label="发送" disabled={!input.trim() || !!draft}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg></button></div></form>
    </section>{draft && <aside className="assistant-draft" aria-label="画像草稿"><div className="assistant-heading"><div><h2>画像草稿</h2><p>选择需要保存的字段</p></div><span>{draft ? `${selected.length} 项已选` : '等待整理'}</span></div>
      {draft && <><p className="assistant-hint">以下数值均为模拟数据，确认前请核对。</p>{draft.map((item, index) => <div className="assistant-item" key={item.key}><label className="inline-check"><input type="checkbox" checked={item.selected} onChange={event => update(index, { selected: event.target.checked })} />{item.label}</label><p className="assistant-meta">2026 年 · 人民币</p><p className="assistant-meta">模拟原值：{item.old} 元</p><label>建议值（元）<input aria-label={`${item.label}建议值（元）`} value={item.value} inputMode="decimal" onChange={event => update(index, { value: event.target.value })} /></label><details><summary>查看来源</summary><p>{item.source}</p></details></div>)}{invalid && <p className="form-error" role="alert">所选金额请输入非负数字，最多保留两位小数。</p>}<div className="assistant-actions"><button className="button button-secondary" onClick={() => { setDraft(null); setStatus('已丢弃模拟草稿，真实企业画像未改变。'); }}>丢弃草稿</button><button className="button" disabled={!selected.length || invalid} onClick={save}>模拟保存 {selected.length} 项</button></div><p className="assistant-hint">一次确认模拟整批保存，仅覆盖勾选的字段及对应期间。</p></>}
    </aside>}</div>
  </section>;
}
