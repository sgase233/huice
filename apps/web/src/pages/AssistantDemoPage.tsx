import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react';
import EyeTracker from '../components/EyeTracker';
import '../styles/eye-tracker.css';
import '../styles/assistant-demo.css';
type Message = { role: 'user' | 'assistant'; text: string; attachments?: string[]; draft?: Item[] };
type Item = { key: string; label: string; value: string; source: string; selected: boolean };
const examples = ['研发费用 12 万元', '2026 年研发费用 12 万元，营业收入 300 万元'];
const initial: Record<string, string> = { rd: '100000', revenue: '2500000' };

function AssistantReply({ message, onOpen }: { message: Message; onOpen: (button: HTMLButtonElement) => void }) {
  const [phase, setPhase] = useState<'thinking' | 'typing' | 'done'>('thinking');
  const [visible, setVisible] = useState(0);
  const characters = Array.from(message.text);
  const contentRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let interval = 0;
    const timeout = window.setTimeout(() => {
      if (matchMedia('(prefers-reduced-motion: reduce)').matches) { setVisible(characters.length); setPhase('done'); return; }
      let count = 0;
      setPhase('typing');
      interval = window.setInterval(() => {
        count += 1;
        setVisible(count);
        if (count >= characters.length) { window.clearInterval(interval); setPhase('done'); }
      }, 18);
    }, 2500);
    return () => { window.clearTimeout(timeout); window.clearInterval(interval); };
  }, [message.text]);
  useLayoutEffect(() => {
    const list = contentRef.current?.closest<HTMLElement>('.assistant-messages');
    if (list && list.scrollHeight - list.scrollTop - list.clientHeight < 100) list.scrollTop = list.scrollHeight;
  }, [visible, phase]);
  return <div className="assistant-message" aria-busy={phase !== 'done'}><span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span><div ref={contentRef}><strong>惠说惠做</strong>
    {phase === 'thinking' ? <div className="assistant-thinking" aria-label="助手正在思考"><span /><span /><span /></div> : <p>{characters.slice(0, visible).join('')}</p>}
    {phase === 'done' && message.draft && <button type="button" className="assistant-draft-card" onClick={event => onOpen(event.currentTarget)}><strong>画像草稿</strong><span>2026 年 · {message.draft.map(item => item.label).join('、')}</span><span>点击查看与修改 →</span></button>}
  </div></div>;
}

export default function AssistantDemoPage() {
  const messagesList = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [fileError, setFileError] = useState('');
  const [messages, setMessages] = useState<Message[]>([]);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const newChatDialog = useRef<HTMLDialogElement>(null);
  const originRef = useRef<HTMLButtonElement | null>(null);
  const closingRef = useRef(false);
  const draftScroll = useRef<HTMLDivElement>(null);
  const [activeItem, setActiveItem] = useState(0);
  const [activeDraft, setActiveDraft] = useState<number | null>(null);
  const [source, setSource] = useState('');
  const [input, setInput] = useState('');
  const [pending, setPending] = useState('');
  const [saved, setSaved] = useState(initial);
  const [status, setStatus] = useState<{ text: string; id: number } | null>(null);
  useLayoutEffect(() => { const list = messagesList.current; if (list) list.scrollTop = list.scrollHeight; }, [messages.length]);
  useEffect(() => { if (!status) return; const timer = window.setTimeout(() => setStatus(null), 3000); return () => window.clearTimeout(timer); }, [status]);
  useLayoutEffect(() => {
    const input = inputRef.current; if (!input) return;
    const resize = () => { input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight, 160)}px`; input.style.overflowY = input.scrollHeight > 160 ? 'auto' : 'hidden'; };
    resize();
    const observer = new ResizeObserver(resize);
    if (input.parentElement) observer.observe(input.parentElement);
    return () => observer.disconnect();
  }, [input]);
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (activeDraft === null || !dialog || dialog.open) return;
    dialog.showModal();
    const origin = originRef.current?.getBoundingClientRect();
    const target = dialog.getBoundingClientRect();
    if (!origin || !target.width || !target.height || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const transform = `translate(${origin.left - target.left}px, ${origin.top - target.top}px) scale(${origin.width / target.width}, ${origin.height / target.height})`;
    const animation = dialog.animate([{ transform, opacity: .55 }, { transform: 'none', opacity: 1 }], { duration: 380, easing: 'cubic-bezier(.16, 1, .3, 1)' });
    return () => animation.cancel();
  }, [activeDraft]);
  function chooseExample(example: string) { setInput(example); inputRef.current?.focus(); }
  function newChat() {
    setMessages([]); setSource(''); setPending(''); setInput(''); setFiles([]); setFileError(''); setStatus(null);
    if (fileRef.current) fileRef.current.value = '';
    newChatDialog.current?.close();
  }
  function send(event: FormEvent) {
    event.preventDefault(); const text = input.trim(); if (!text && !files.length) return;
    let answer: string;
    let newDraft: Item[] | undefined;
    if (!text) answer = '附件仅作界面演示，尚未发送或读取文件。';
    else if (text === '@惠说惠做') {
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
    if (text && files.length) answer += ' 附件仅作界面演示，尚未发送或读取文件。';
    setMessages(current => [...current, { role: 'user', text, ...(files.length ? { attachments: files.map(file => file.name) } : {}) }, { role: 'assistant', text: answer, ...(newDraft ? { draft: newDraft } : {}) }]); setInput(''); setFiles([]); setFileError(''); if (fileRef.current) fileRef.current.value = '';
  }
  const draft = activeDraft === null ? undefined : messages[activeDraft]?.draft;
  const selected = draft?.filter(item => item.selected) ?? [];
  const invalid = selected.some(item => !/^\d+(\.\d{1,2})?$/.test(item.value));
  function update(index: number, changes: Partial<Item>) { setMessages(current => current.map((message, i) => i === activeDraft ? { ...message, draft: message.draft?.map((item, j) => j === index ? { ...item, ...changes } : item) } : message)); }
  function closeDraft() {
    const dialog = dialogRef.current;
    if (!dialog?.open || closingRef.current) return;
    dialog.getAnimations().forEach(animation => animation.cancel());
    const origin = originRef.current?.getBoundingClientRect();
    const target = dialog.getBoundingClientRect();
    if (!origin || !target.width || !target.height || matchMedia('(prefers-reduced-motion: reduce)').matches) { dialog.close(); return; }
    closingRef.current = true;
    const transform = `translate(${origin.left - target.left}px, ${origin.top - target.top}px) scale(${origin.width / target.width}, ${origin.height / target.height})`;
    const animation = dialog.animate([{ transform: 'none', opacity: 1 }, { transform, opacity: .55 }], { duration: 220, easing: 'cubic-bezier(.4, 0, 1, 1)' });
    void animation.finished.then(() => { dialog.close(); closingRef.current = false; }, () => { closingRef.current = false; });
  }
  function save() { if (!selected.length || invalid) return; setSaved(current => ({ ...current, ...Object.fromEntries(selected.map(item => [item.key, item.value])) })); setStatus({ text: `已模拟保存 ${selected.length} 项`, id: Date.now() }); closeDraft(); }
  function openDraft(index: number, button: HTMLButtonElement) { originRef.current = button; setActiveItem(0); setActiveDraft(index); }
  function selectItem(index: number) {
    setActiveItem(index);
    draftScroll.current?.querySelectorAll<HTMLElement>('.assistant-item')[index]?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' });
  }
  function syncItem() {
    const scroller = draftScroll.current; if (!scroller) return;
    const items = Array.from(scroller.querySelectorAll<HTMLElement>('.assistant-item'));
    const anchor = scroller.getBoundingClientRect().top + scroller.clientHeight * .4;
    const index = items.reduce((best, item, i) => Math.abs(item.getBoundingClientRect().top - anchor) < Math.abs(items[best].getBoundingClientRect().top - anchor) ? i : best, 0);
    if (items.length) setActiveItem(index);
  }
  return <section className="assistant-page page-block">
    <div className="assistant-notice" role="note"><strong>模拟体验</strong><span>仅支持下方固定示例，不连接助手服务，不会写入真实企业画像；刷新或离开页面后清空。</span></div>
    <div className="assistant-layout"><section className="assistant-conversation" aria-label="助手对话">
      <div className="assistant-heading"><div><h2>对话</h2><p>从一段企业情况开始</p></div><div className="assistant-heading-actions"><span>示例数据</span><button type="button" className="assistant-new-chat" onClick={() => newChatDialog.current?.showModal()}>新建会话</button></div></div>
      <div ref={messagesList} className="assistant-messages" aria-live="polite"><div className="assistant-message"><span className="assistant-avatar assistant-eye" aria-hidden="true"><EyeTracker size={32} shape="Ball" eyeScale={1.5} idle /></span><div><strong>惠说惠做</strong><p>你好，我可以帮你整理企业画像。试试下方示例，看看补充和确认的过程。</p></div></div>{messages.map((message, index) => message.role === 'assistant' ? <AssistantReply key={index} message={message} onOpen={button => openDraft(index, button)} /> : <div className="assistant-message is-user" key={index}><div>{message.text && <p>{message.text}</p>}{message.attachments && <p className="assistant-message-files">附件（未发送）：{message.attachments.join('、')}</p>}</div></div>)}</div>
      {status && <div key={status.id} className="assistant-toast" role="status">{status.text}</div>}
      <div className="assistant-composer-area"><div className="assistant-examples"><span>试试示例</span>{[...examples, '@惠说惠做'].map(example => <button type="button" className="text-button" key={example} onClick={() => chooseExample(example)}>{example}</button>)}</div>
      <form onSubmit={send} className="assistant-compose" onClick={event => { if (event.target instanceof HTMLElement && !event.target.closest('button') && event.target.tagName !== 'INPUT') inputRef.current?.focus(); }}>
        {files.length > 0 && <div className="assistant-attachments" aria-label="待发送附件">{files.map((file, index) => <span key={`${file.name}-${index}`} className="assistant-attachment">{file.name}<button type="button" className="assistant-attachment-remove" aria-label={`移除${file.name}`} onClick={() => setFiles(current => current.filter((_, i) => i !== index))}>×</button></span>)}</div>}
        {fileError && <p className="form-error" role="alert">{fileError}</p>}
        <textarea aria-label="输入企业情况" ref={inputRef} id="assistant-input" rows={1} value={input} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} placeholder="选择示例，或输入 @惠说惠做" />
        <div className="assistant-compose-tools"><div className="assistant-attach-wrap"><input ref={fileRef} type="file" accept=".txt,.pdf,text/plain,application/pdf,image/*" multiple hidden onChange={event => { const chosen = Array.from(event.target.files ?? []); const valid = chosen.filter(file => (/\.(txt|pdf|png|jpe?g|gif|webp|bmp|svg|avif|heic|heif)$/i.test(file.name) || file.type.startsWith('image/'))); setFiles(current => [...current, ...valid]); setFileError(valid.length === chosen.length ? '' : '仅支持 TXT、PDF 和图片文件。'); event.target.value = ''; }} /><button type="button" className="assistant-attach" aria-label="添加文件" aria-describedby="assistant-file-tip" onClick={() => fileRef.current?.click()}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></button><span role="tooltip" id="assistant-file-tip" className="assistant-file-tip">支持 TXT、PDF 和图片文件</span></div><button className="button assistant-send" type="submit" aria-label="发送" disabled={!input.trim() && !files.length}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg></button></div>
      </form></div>
    </section></div>
    <dialog ref={newChatDialog} className="assistant-new-chat-dialog" aria-labelledby="new-chat-title" aria-describedby="new-chat-description"><h2 id="new-chat-title">新建会话？</h2><p id="new-chat-description">当前对话和未保存的草稿将被清空，已模拟保存的画像保留。</p><div className="assistant-new-chat-actions"><button type="button" autoFocus onClick={() => newChatDialog.current?.close()}>取消</button><button type="button" onClick={newChat}>确定</button></div></dialog>
    <dialog ref={dialogRef} className="assistant-draft" aria-labelledby="assistant-draft-title" onClose={() => setActiveDraft(null)} onCancel={event => { event.preventDefault(); closeDraft(); }}>
      {draft && <><div className="assistant-draft-scroll" ref={draftScroll} onScroll={syncItem}><div className="assistant-heading"><div><h2 id="assistant-draft-title">画像草稿</h2><p>选择需要保存的字段</p></div><button type="button" className="assistant-draft-close" aria-label="关闭" onClick={closeDraft}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg></button></div>
      <p className="assistant-hint">以下数值均为模拟数据，确认前请核对。</p>{draft.map((item, index) => <div className="assistant-item" key={item.key}><label className="inline-check"><input type="checkbox" checked={item.selected} onChange={event => update(index, { selected: event.target.checked })} />{item.label}</label><p className="assistant-meta">2026 年 · 人民币</p><p className="assistant-meta">模拟原值：{saved[item.key]} 元</p><label>建议值（元）<input aria-label={`${item.label}建议值（元）`} value={item.value} inputMode="decimal" onChange={event => update(index, { value: event.target.value })} /></label><details><summary>查看来源</summary><p>{item.source}</p></details></div>)}{invalid && <p className="form-error" role="alert">所选金额请输入非负数字，最多保留两位小数。</p>}<div className="assistant-actions"><button className="button" disabled={!selected.length || invalid} onClick={save}>保存</button></div><p className="assistant-hint">一次确认模拟整批保存，仅覆盖勾选的字段及对应期间。</p></div><nav className="assistant-draft-index" aria-label="草稿项目索引">{draft.map((item, index) => <button type="button" key={item.key} className="assistant-index-button" aria-label={`跳转到${item.label}`} aria-current={activeItem === index ? 'location' : undefined} onClick={() => selectItem(index)}><span className="assistant-index-label">{item.label}</span><span className="assistant-index-line" /></button>)}</nav></>}
    </dialog>
  </section>;
}
