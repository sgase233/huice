import { useEffect, useRef, useState } from 'react';
import { api, ApiRequestError, invalidateRequests, setCsrfToken } from './api/client';
import type { SessionResponse } from './api/types';
import RealApp from './RealApp';
import ThemeToggle from './components/ThemeToggle';
import './styles/home-demo.css';
import './styles/login-demo.css';

function AuthLayout({ children }: { children: React.ReactNode }) {
  return <div className="app-shell"><header className="site-header"><div className="header-inner"><a className="brand" href="/" aria-label="惠策协同首页"><span className="brand-mark" aria-hidden="true">惠</span><span><strong>惠策协同</strong><small>企业政策核对工作台</small></span></a><ThemeToggle /></div></header><main className="main-content auth-content">{children}</main></div>;
}

export default function AuthApp() {
  const [session, setSession] = useState<SessionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [gate, setGate] = useState(false);
  const [mode, setMode] = useState<'login' | 'register'>(() =>
    new URLSearchParams(location.search).get('auth') === 'register' ? 'register' : 'login'
  );
  const [shownMode, setShownMode] = useState(mode);
  const formScroll = useRef<HTMLDivElement>(null);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [company, setCompany] = useState('');
  const [region, setRegion] = useState('');
  const [industry, setIndustry] = useState('');
  const [start, setStart] = useState('2026-01-01');
  const [end, setEnd] = useState('2026-12-31');
  const [reviewerKey, setReviewerKey] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (mode === shownMode) return;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) { setShownMode(mode); return; }
    const timer = window.setTimeout(() => setShownMode(mode), 300);
    return () => window.clearTimeout(timer);
  }, [mode, shownMode]);
  useEffect(() => { if (formScroll.current) formScroll.current.scrollTop = 0; }, [shownMode]);

  function showError(error: unknown) {
    if (error instanceof ApiRequestError && error.code === 'STALE_REQUEST') return;
    if (error instanceof ApiRequestError && (error.code === 'DEMO_SESSION_REQUIRED' || error.code === 'DEMO_SESSION_INVALID')) setNotice('演示门禁已失效，请从演示入口重新进入后重试。');
    else if (error instanceof ApiRequestError && (error.code === 'SESSION_INVALID' || error.code === 'UNAUTHENTICATED')) setNotice('会话已失效，请重新登录。');
    else if (error instanceof ApiRequestError) {
      const fields = Array.isArray(error.details.fieldErrors) ? error.details.fieldErrors : [];
      const messages = fields.filter((item): item is Record<string, unknown> => !!item && typeof item === 'object' && !Array.isArray(item)).map(item => [item.field, item.message].filter(value => typeof value === 'string' && value).join('：')).filter(Boolean);
      setNotice([error.message, ...messages, error.traceId ? `追踪 ID：${error.traceId}` : ''].filter(Boolean).join('；'));
    } else setNotice(error instanceof Error ? error.message : '请求失败，请重试。');
  }
  function clearForm() { setUsername(''); setPassword(''); setReviewerKey(''); setCompany(''); setRegion(''); setIndustry(''); }
  function accept(value: SessionResponse) { setCsrfToken(value.csrfToken); setSession(value); setGate(false); clearForm(); }
  function restoreError(error: unknown) {
    // A valid demo identity is not a user session; #61 returns ROLE_FORBIDDEN for /auth/me.
    if (error instanceof ApiRequestError && error.code === 'ROLE_FORBIDDEN') { setGate(false); setSession(null); setCsrfToken(null); setNotice('请登录账号。'); return; }
    if (error instanceof ApiRequestError && (error.code === 'DEMO_SESSION_REQUIRED' || error.code === 'DEMO_SESSION_INVALID')) { setGate(true); showError(error); return; }
    if (error instanceof ApiRequestError && error.code === 'SESSION_INVALID') { setSession(null); setCsrfToken(null); setGate(false); setNotice('会话已失效，请重新登录。'); return; }
    if (error instanceof ApiRequestError && error.code === 'UNAUTHENTICATED') { setGate(false); return; }
    if (!(error instanceof ApiRequestError && (error.code === 'SESSION_INVALID' || error.code === 'UNAUTHENTICATED'))) showError(error);
  }
  useEffect(() => {
    const handle = (event: Event) => {
      const code = (event as CustomEvent<string>).detail;
      invalidateRequests();
      if (code === 'DEMO_SESSION_REQUIRED' || code === 'DEMO_SESSION_INVALID') { setGate(true); setNotice('演示门禁已失效，请从演示入口重新进入后重试。'); }
      else { setCsrfToken(null); setSession(null); setGate(false); clearForm(); setNotice('会话已失效，请重新登录。'); }
    };
    window.addEventListener('huice-auth-error', handle);
    return () => window.removeEventListener('huice-auth-error', handle);
  }, []);
  useEffect(() => {
    let active = true;
    api.currentSession().then(result => { if (active) accept(result.data); }).catch(error => { if (active) restoreError(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); if (busy) return; setBusy(true); setNotice('');
    try {
      if (mode === 'register') {
        if (!/^[a-z0-9_.-]{3,32}$/.test(username.trim().toLowerCase())) { setNotice('用户名须为 3—32 位字母、数字、下划线、点或连字符。'); return; }
        const period = { startDate: start, endDate: end };
        const registeredPassword = password;
        const result = await api.register({ username: username.trim().toLowerCase(), password: registeredPassword, ...(company ? { enterprise: { nameSynthetic: company, period, facts: [{ key: 'region', value: region, unit: 'code', period, source: 'user_input' }, { key: 'industry', value: industry, unit: 'code', period, source: 'user_input' }] } } : {}), ...(reviewerKey ? { reviewerSignupKey: reviewerKey } : {}) });
        setUsername(result.data.user.username); setPassword(registeredPassword); setMode('login'); setReviewerKey(''); setNotice('注册成功，请登录。');
      } else accept((await api.login({ username, password })).data);
    } catch (error) { showError(error); } finally { setBusy(false); }
  }
  if (loading) return <AuthLayout><p>正在恢复会话…</p></AuthLayout>;
  if (gate) return <AuthLayout><section className="panel"><h1>演示入口已失效</h1><p role="alert">{notice}</p><a href="/">返回演示入口</a><button onClick={() => { setLoading(true); void api.currentSession().then(result => accept(result.data)).catch(restoreError).finally(() => setLoading(false)); }}>重新检查会话</button></section></AuthLayout>;
  if (session) return <RealApp key={session.user.id} user={session.user} onLogout={async () => { await api.logout(); invalidateRequests(); setSession(null); setCsrfToken(null); clearForm(); setNotice('已退出。'); }} onChangePassword={async (currentPassword, newPassword) => { await api.changePassword({ currentPassword, newPassword }); invalidateRequests(); setSession(null); setCsrfToken(null); clearForm(); setNotice('密码已更新，请重新登录。'); }} onEnterpriseCreated={id => setSession(current => current ? { ...current, user: { ...current.user, enterpriseId: id } } : current)} />;
  return <div className="hd login-demo">
    <header className="hd-top"><div className="hd-wrap hd-nav">
      <a className="hd-brand" href="/" aria-label="惠策协同首页"><b>惠</b>惠策协同</a>
      <nav aria-label="主题设置"><ThemeToggle /></nav>
    </div></header>
    <main className="login-demo-main">
      <section className={`login-demo-card${mode === 'register' ? ' is-register' : ''}`} aria-label="登录注册">
        <div className="login-demo-form-side">
          <div ref={formScroll} className={`login-demo-scroll${mode !== shownMode ? ' is-fading' : ''}`} inert={mode !== shownMode}>
            <form onSubmit={event => void submit(event)}>
              <h1>{shownMode === 'login' ? '登录' : '注册'}</h1>
              <p className="login-demo-intro">{shownMode === 'register' ? '填写信息，开始使用惠策协同' : '欢迎回来，继续核对政策信息'}</p>
              {notice && <p className="login-demo-notice" role="alert">{notice}</p>}
              <label className="auth-field"><input placeholder="请输入用户名" required value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /><span>用户名</span></label>
              <label className="auth-field"><input placeholder="请输入密码" type="password" required minLength={shownMode === 'register' ? 12 : 1} maxLength={128} value={password} onChange={e => setPassword(e.target.value)} autoComplete={shownMode === 'register' ? 'new-password' : 'current-password'} /><span>密码</span></label>
              {shownMode === 'register' && <>
                <label className="auth-field"><input placeholder="请输入企业名称" required={!reviewerKey} value={company} onChange={e => setCompany(e.target.value)} /><span>企业名称</span></label>
                <label className="auth-field"><input placeholder="请输入地区代码" required={!!company} value={region} onChange={e => setRegion(e.target.value)} /><span>地区代码</span></label>
                <label className="auth-field"><input placeholder="请输入行业代码" required={!!company} value={industry} onChange={e => setIndustry(e.target.value)} /><span>行业代码</span></label>
                <div className="login-demo-dates"><label>期间开始<input type="date" required value={start} onChange={e => setStart(e.target.value)} /></label><label>期间结束<input type="date" required value={end} onChange={e => setEnd(e.target.value)} /></label></div>
                <label className="auth-field"><input placeholder="请输入审核员注册密钥（选填）" type="password" value={reviewerKey} onChange={e => setReviewerKey(e.target.value)} /><span>审核员注册密钥（仅审核员）</span></label>
                <p className="login-demo-help">企业账号须填写企业名称、地区和行业；审核员可不绑定企业，若填写企业资料则会创建并绑定该企业。用户名规范化后须为 3—32 位字母、数字、下划线、点或连字符。</p>
              </>}
              <button className="login-demo-submit" disabled={busy}>{shownMode === 'login' ? '登录' : '注册'}</button>
            </form>
          </div>
        </div>
        <div className="login-demo-overlay"><div className={`login-demo-message${mode !== shownMode ? ' is-fading' : ''}`}>
          <h2>{shownMode === 'register' ? '欢迎回来' : '你好，朋友'}</h2>
          <p>{shownMode === 'register' ? '已有账号？登录后继续查看政策信息。' : '创建账号，从企业情况出发核对政策信息。'}</p>
          <button type="button" aria-label={shownMode === 'login' ? '注册账号' : '返回登录'} disabled={busy || mode !== shownMode} onClick={() => { setPassword(''); setReviewerKey(''); setMode(mode === 'login' ? 'register' : 'login'); setNotice(''); }}>{shownMode === 'login' ? '注册' : '登录'}</button>
        </div></div>
      </section>
    </main>
  </div>;
}
