import { useEffect, useRef, useState, type FormEvent } from 'react';
import EyeTracker from '../components/EyeTracker';
import '../styles/eye-tracker.css';
import '../styles/assistant-demo.css';
type Message = { role: 'user' | 'assistant'; text: string; draft?: Item[] };
type Item = { key: string; label: string; value: string; source: string; selected: boolean };
const examples = ['研发费用 12 万元', '2026 年研发费用 12 万元，营业收入 300 万元'];
const initial: Record<string, string> = { rd: '100000', revenue: '2500000' };
export default function AssistantDemoPage() {
  const messagesEnd = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [activeDraft, setActiveDraft] = useState<number | null>(null);
  const [source, setSource] = useState('');
  const [input, setInput] = useState('');
  const [pending, setPending] = useState('');
  const [saved, setSaved] = useState(initial);
  const [status, setStatus] = useState<{ text: string; id: number } | null>(null);
  useEffect(() => { messagesEnd.current?.scrollIntoView({ block: 'nearest' }); }, [messages]);
  useEffect(() => { if (!status) return; const timer = window.setTimeout(() => setStatus(null), 3000); return () => window.clearTimeout(timer); }, [status]);
  function chooseExample(example: string) { setInput(example); inputRef.current?.focus(); }
  function send(event: FormEvent) {
    event.preventDefault(); const text = input.trim(); if (!text) return;
    let answer: string;
    let newDraft: Item[] | undefined;
    if (text === '@惠说惠做') {
      if (pending) answer = '还需要确认研发费用的年度，请回复“2026年”。';
      else if (!source) answer = '请先使用页面提供的示例输入企业情况，再进行整理。';
      else {
        newDraft = [{ key: 'rd', label: '研发费用', value: '120000', source, selected: true }, ...(source === examples[1] ? [{ key: 'revenue', label: '营业收入', value: '3000000', source, selected: true }] : [])];
        answer = '已整理出模拟画像草稿，点击卡片核对并保存。';
      }
    } else if (text === examples[0]) {
      setPending(text); setSource(''); answer = '这笔研发费用属于哪个年度？请回复“2026年”。';
    } else if (text === examples[1]) {
      setPending(''); setSource(text); answer = '已记录示例信息。需要整理画像时，请发送“@惠说惠做”。';
    } else if (pending && /^(2026|2026年|2026 年|2026全年|2026年全年)$/.test(text)) {
      setSource(`${pending}；${text}`); setPending(''); answer = '已补充年度。需要整理画像时，请发送“@惠说惠做”。';
    } else answer = '当前是固定示例演示，暂不识别自由输入。请使用下方示例，或在追问时回复“2026年”。';
    setMessages(current => [...current, { role: 'user', text }, { role: 'assistant', text: answer, ...(newDraft ? { draft: newDraft } : {}) }]); setInput('');
  }
  const draft = activeDraft === null ? undefined : messages[activeDraft]?.draft;
  const selected = draft?.filter(item => item.selected) ?? [];
  const invalid = selected.some(item => !/^\d+(\.\d{1,2})?$/.test(item.value));
  function update(index: number, changes: Partial<Item>) { setMessages(current => current.map((message, i) => i === activeDraft ? { ...message, draft: message.draft?.map((item, j) => j === index ? { ...item, ...changes } : item) } : message)); }
  function save() { if (!selected.length || invalid) return; setSaved(current => ({ ...current, ...Object.fromEntries(selected.map(item => [item.key, item.value])) })); setStatus({ text: `已模拟保存 ${selected.length} 项`, id: Date.now() }); dialogRef.current?.close(); }
  function openDraft(index: number) { setActiveDraft(index); dialogRef.current?.showModal(); }
  return <section className="assistant-page page-block">
    <div className="assistant-notice" role="note"><strong>模拟体验</strong><span>仅支持下方固定示例，不连接助手服务，不会写入真实企业画像；刷新或离开页面后清空。</span></div>
    <div className="assistant-layout"><section className="assistant-conversation" aria-label="助手对话">
      <div className="assistant-heading"><div><h2>对话</h2><p>从一段企业情况开始</p></div><span>示例数据</span></div>
      <div className="assistant-messages" aria-live="polite"><div className="assistant-message"><span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span><div><strong>惠说惠做</strong><p>你好，我可以帮你整理企业画像。试试下方示例，看看补充和确认的过程。</p></div></div>{messages.map((message, index) => <div className={`assistant-message ${message.role === 'user' ? 'is-user' : ''}`} key={index}>{message.role === 'assistant' && <span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span>}<div>{message.role === 'assistant' && <strong>惠说惠做</strong>}<p>{message.text}</p>{message.draft && <button type="button" className="assistant-draft-card" onClick={() => openDraft(index)}><strong>画像草稿</strong><span>2026 年 · {message.draft.map(item => item.label).join('、')}</span><span>点击查看与修改 →</span></button>}</div></div>)}<div ref={messagesEnd} /></div>
      {status && <div key={status.id} className="assistant-toast" role="status">{status.text}</div>}
      <div className="assistant-examples"><span>试试示例</span>{[...examples, '@惠说惠做'].map(example => <button type="button" className="text-button" key={example} onClick={() => chooseExample(example)}>{example}</button>)}</div>
      <form onSubmit={send} className="assistant-compose" onClick={event => { if (event.target instanceof HTMLElement && !event.target.closest('button')) inputRef.current?.focus(); }}><textarea aria-label="输入企业情况" ref={inputRef} id="assistant-input" rows={3} value={input} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} placeholder="选择示例，或输入 @惠说惠做" /><div className="assistant-compose-tools"><button className="button assistant-send" type="submit" aria-label="发送" disabled={!input.trim()}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg></button></div></form>
    </section></div>
    <dialog ref={dialogRef} className="assistant-draft" aria-labelledby="assistant-draft-title" onClose={() => setActiveDraft(null)}>
      {draft && <><div className="assistant-heading"><div><h2 id="assistant-draft-title">画像草稿</h2><p>选择需要保存的字段</p></div><button type="button" className="button button-secondary" onClick={() => dialogRef.current?.close()}>关闭</button></div>
      <p className="assistant-hint">以下数值均为模拟数据，确认前请核对。</p>{draft.map((item, index) => <div className="assistant-item" key={item.key}><label className="inline-check"><input type="checkbox" checked={item.selected} onChange={event => update(index, { selected: event.target.checked })} />{item.label}</label><p className="assistant-meta">2026 年 · 人民币</p><p className="assistant-meta">模拟原值：{saved[item.key]} 元</p><label>建议值（元）<input aria-label={`${item.label}建议值（元）`} value={item.value} inputMode="decimal" onChange={event => update(index, { value: event.target.value })} /></label><details><summary>查看来源</summary><p>{item.source}</p></details></div>)}{invalid && <p className="form-error" role="alert">所选金额请输入非负数字，最多保留两位小数。</p>}<div className="assistant-actions"><button className="button" disabled={!selected.length || invalid} onClick={save}>模拟保存 {selected.length} 项</button></div><p className="assistant-hint">一次确认模拟整批保存，仅覆盖勾选的字段及对应期间。</p></>}
    </dialog>
  </section>;
}
