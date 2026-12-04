export function HomeAbout({ workbenchHref = "#enterprise" }) {
  return <section className="home-about" id="about"><div className="home-wrap home-about-grid"><div><h2>结论之外，<br />更要看见依据。</h2><p>政策核对需要结合企业事实、政策原文与人工复核。惠策协同帮助整理信息，让需要补充和核实的地方更清楚。</p></div><div className="home-about-detail"><h3>使用前请了解</h3><p>政策信息用于辅助整理，不构成税务专业意见。办理前请核对官方通知，并咨询财税专业人员。</p><a href={workbenchHref}>进入工作台 <span aria-hidden="true">→</span></a></div></div></section>;
}

export function HomeFooter() {
  return <footer className="home-footer"><div className="home-wrap"><strong>惠策协同</strong><span>让政策信息更清晰，让每一步核对有迹可循。</span></div></footer>;
}
