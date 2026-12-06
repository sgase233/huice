import { useEffect, useRef, useState } from 'react';
import ThemeToggle from '../components/ThemeToggle';
import '../styles/home-demo.css';
import '../styles/login-demo.css';

export default function LoginDemo() {
  const [register, setRegister] = useState(false);
  const [formRegister, setFormRegister] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [company, setCompany] = useState('');
  const [reviewerKey, setReviewerKey] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (register === formRegister) return;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) { setFormRegister(register); return; }
    const timer = window.setTimeout(() => setFormRegister(register), 300);
    return () => window.clearTimeout(timer);
  }, [register, formRegister]);

  useEffect(() => { if (scroll.current) scroll.current.scrollTop = 0; }, [formRegister]);

  function switchMode() {
    setRegister(!register);
    setPassword('');
    setReviewerKey('');
    setNotice('');
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (formRegister && !/^[a-z0-9_.-]{3,32}$/.test(username.trim().toLowerCase())) {
      setNotice('用户名须为 3—32 位字母、数字、下划线、点或连字符。');
      return;
    }
    setNotice(formRegister ? '演示：信息校验通过，未创建账号。' : '演示：表单已提交，未连接登录服务。');
  }

  return <div className="hd login-demo">
    <header className="hd-top"><div className="hd-wrap hd-nav">
      <a className="hd-brand" href="/" aria-label="惠策协同首页"><b>惠</b>惠策协同</a>
      <nav aria-label="主题设置"><ThemeToggle /></nav>
    </div></header>
    <main className="login-demo-main">
      <section className={`login-demo-card${register ? ' is-register' : ''}`} aria-label="登录注册演示">
        <div className="login-demo-form-side">
          <div ref={scroll} className={`login-demo-scroll${register !== formRegister ? ' is-fading' : ''}`} inert={register !== formRegister}>
            <form onSubmit={submit}>
              <h1>{formRegister ? '创建账号' : '登录'}</h1>
              <p className="login-demo-intro">{formRegister ? '填写信息，开始使用惠策协同' : '欢迎回来，继续核对政策信息'}</p>
              {notice && <p className="login-demo-notice" role="status">{notice}</p>}
              <label className="auth-field"><input required autoComplete="username" placeholder="请输入用户名" value={username} onChange={e => setUsername(e.target.value)} /><span>用户名</span></label>
              <label className="auth-field"><input required type="password" minLength={formRegister ? 12 : 1} maxLength={128} autoComplete={formRegister ? 'new-password' : 'current-password'} placeholder={formRegister ? '请输入至少 12 位密码' : '请输入密码'} value={password} onChange={e => setPassword(e.target.value)} /><span>密码</span></label>
              {formRegister && <>
                <label className="auth-field"><input required={!reviewerKey} placeholder="请输入企业名称" value={company} onChange={e => setCompany(e.target.value)} /><span>企业名称</span></label>
                <label className="auth-field"><input required={!!company} placeholder="请输入地区代码" /><span>地区代码</span></label>
                <label className="auth-field"><input required={!!company} placeholder="请输入行业代码" /><span>行业代码</span></label>
                <div className="login-demo-dates"><label>期间开始<input type="date" required defaultValue="2026-01-01" /></label><label>期间结束<input type="date" required defaultValue="2026-12-31" /></label></div>
                <label className="auth-field"><input type="password" placeholder="选填" value={reviewerKey} onChange={e => setReviewerKey(e.target.value)} /><span>审核员注册密钥（仅审核员）</span></label>
                <p className="login-demo-help">企业账号须填写企业名称、地区和行业；审核员可不绑定企业，若填写企业资料则会创建并绑定该企业。用户名规范化后须为 3—32 位字母、数字、下划线、点或连字符。</p>
              </>}
              <button className="login-demo-submit" type="submit">{formRegister ? '注册' : '登录'}</button>
              <p className="login-demo-disclaimer">界面演示，不会创建账号或登录</p>
            </form>
          </div>
        </div>
        <div className="login-demo-overlay"><div className={`login-demo-message${register !== formRegister ? ' is-fading' : ''}`}>
          <h2>{formRegister ? '欢迎回来' : '你好，朋友'}</h2>
          <p>{formRegister ? '已有账号？登录后继续查看政策信息。' : '创建账号，从企业情况出发核对政策信息。'}</p>
          <button type="button" disabled={register !== formRegister} onClick={switchMode}>{formRegister ? '登录' : '注册'}</button>
        </div></div>
      </section>
    </main>
  </div>;
}
