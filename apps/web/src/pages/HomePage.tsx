import { useEffect, useRef } from 'react';
import { HomeAbout, HomeFooter } from '../components/HomeClosing';
import ThemeToggle from '../components/ThemeToggle';
import cover from '../assets/home/review-desk.webp';
import '../styles/home-demo.css';

// Cover photograph: Mohamed Hamdi, Pexels, photo 16282318.
const chapters = [
  {
    title: '填写企业画像', description: '先整理企业的基本情况，让已知事实和待补充的信息一目了然。',
    sheet: '企业基本资料',
    content: <dl className="hd-facts"><div><dt>所属地区</dt><dd>上海市</dd></div><div><dt>所属行业</dt><dd>制造业</dd></div><div><dt>所属期间</dt><dd>2026 年度</dd></div><div><dt>企业规模</dt><dd><em>待补充</em></dd></div></dl>,
  },
  {
    title: '查看政策机会', description: '按政策类型和窗口状态浏览候选事项，找到值得进一步核对的机会。',
    sheet: '政策候选',
    content: <table><thead><tr><th>政策名称</th><th>类型</th><th>窗口状态</th></tr></thead><tbody><tr><td>技术改造支持</td><td>专项支持</td><td>开放中</td></tr><tr><td>研发投入支持</td><td>研发支持</td><td>待确认</td></tr></tbody></table>,
  },
  {
    title: '逐条核对依据', description: '把政策条件和企业事实放在一起。资料不足时，留下待核对项，并保留可回看的依据。',
    sheet: '适用条件核对',
    content: <><dl className="hd-evidence"><div><dt>政策条件</dt><dd>需提供本期研发投入记录</dd></div><div><dt>企业事实</dt><dd>尚未填写本期研发投入</dd></div><div><dt>核对结果</dt><dd><em>待核对</em></dd></div></dl><p className="hd-source">来源　研发投入支持 · 示例条款<br/>对照　企业画像 · 本期研发投入记录</p></>,
  },
  {
    title: '整理准备清单', description: '把需要准备的资料汇成清单，结合对应报告，继续补充材料并安排人工复核。',
    sheet: '材料准备进度',
    content: <><dl className="hd-checklist"><div><dt>企业基本资料</dt><dd>已整理</dd></div><div><dt>本期研发投入记录</dt><dd><em>待补充</em></dd></div></dl><p className="hd-source">对应报告　政策条件核对摘要</p></>,
  },
];

export default function HomePage() {
  const track = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const anchor = location.hash.slice(1);
    if (['how-it-works', 'demo-process', 'about', 'home-main'].includes(anchor)) {
      document.getElementById(anchor)?.scrollIntoView({ behavior: 'instant' });
    }
    const list = track.current!;
    const markers = Array.from(list.querySelectorAll<HTMLElement>('.hd-marker'));
    let frame = 0;
    function update() {
      frame = 0;
      const start = markers[0].getBoundingClientRect().top + 6;
      const end = list.querySelector('.hd-end')!.getBoundingClientRect().top + 6;
      const length = Math.max(1, end - start);
      const focus = innerHeight * 0.48;
      list.style.setProperty('--length', length + 'px');
      list.style.setProperty('--progress', String(Math.max(0, Math.min(1, (focus - start) / length))));
      for (const marker of markers) marker.toggleAttribute('data-reached', marker.getBoundingClientRect().top + 6 <= focus);
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(update); }
    const observer = new ResizeObserver(schedule);
    observer.observe(list);
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    update();
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      cancelAnimationFrame(frame);
    };
  }, []);
  return <div className="hd">
    <a className="skip-link" href="#home-main">跳到主要内容</a>
    <header className="hd-top"><div className="hd-wrap hd-nav">
      <a className="hd-brand" href="/" aria-label="惠策协同首页"><b>惠</b>惠策协同</a>
      <nav aria-label="账号入口"><a href="/#enterprise">登录</a><a href="/?auth=register#enterprise">注册</a><ThemeToggle /></nav>
    </div></header>
    <main id="home-main" tabIndex={-1}>
      <section className="hd-stage"><div className="hd-cover">
        <div className="hd-photo"><img src={cover} alt="在木桌上执笔核对财务资料" fetchPriority="high"/></div>
        <div className="hd-wrap hd-copy"><p className="hd-kicker">企业政策核对工作台</p>
          <h1><span className="home-reveal-line"><span>看懂政策，</span></span><span className="home-reveal-line"><span>从核对依据开始。</span></span></h1>
          <p className="hd-lead">从企业情况出发，查看政策机会、核对适用条件，<br/>整理下一步需要准备的资料。</p>
        </div>
      </div></section>
      <section id="how-it-works" className="hd-wrap hd-process">
        <h2 id="demo-process">把复杂政策，拆成清晰的步骤</h2><p>从了解企业情况到整理材料，每一步都可以回到依据继续核对。以下为流程示例。</p>
        <ol className="hd-track" ref={track}>{chapters.map((chapter, i) => <li key={chapter.title}>
          <span className="hd-marker" aria-hidden="true"/>
          <h3><small>0{i+1}</small>{chapter.title}</h3>
          <div className="hd-detail"><p>{chapter.description}</p><div className="hd-sheet"><h4>{chapter.sheet}</h4>{chapter.content}</div></div>
        </li>)}<li className="hd-end" aria-hidden="true"/></ol>
      </section>
      <HomeAbout workbenchHref="/#enterprise"/>
    </main>
    <HomeFooter/>
  </div>;
}
